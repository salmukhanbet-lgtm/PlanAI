import streamlit as st
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.patches as patches
from matplotlib.patches import Polygon
from matplotlib.patches import Arc
import plotly.graph_objects as go
import ezdxf
import io
import json
import re
import math

from google import genai
from streamlit_drawable_canvas import st_canvas


# =====================================================
# 1. БЕТ БАПТАУЛАРЫ
# =====================================================

st.set_page_config(
    page_title="PlanAI — Үй жобалау",
    page_icon="🏠",
    layout="wide"
)

st.title("🏠 PlanAI — AI үй жобалау")
st.caption("Бір қабатты тікбұрышты немесе L-тәрізді үйдің бастапқы архитектуралық жоспарын жасаңыз, өңдеңіз және экспорттаңыз")


# =====================================================
# 2. БАСТАПҚЫ ҮЙ ЖОСПАРЫ: 20 × 10 М
# =====================================================

ROOM_COLUMNS = ["Бөлме", "Ұзындығы", "Ені", "X", "Y"]
ROOM_REQUIREMENT_COLUMNS = ["Бөлме атауы", "Саны", "Қалаған ауданы (м²)", "Қосымша талап"]


COLORS = [
    "#D8EAF5", "#FCE4D6", "#E2F0D9", "#FFF2CC",
    "#E4DFEC", "#DDEBF7", "#F4CCCC", "#D9EAD3",
    "#FCE5CD", "#CFE2F3"
]

OPENING_COLUMNS = [
    "Түрі", "Бөлме", "Қабырға",
    "Қашықтық", "Ені", "Биіктігі", "Ашылуы", "Ілмек"
]

if "rooms" not in st.session_state:
    st.session_state.rooms = pd.DataFrame(columns=ROOM_COLUMNS)

if "room_requirements" not in st.session_state:
    st.session_state.room_requirements = pd.DataFrame(columns=ROOM_REQUIREMENT_COLUMNS)

if "openings" not in st.session_state:
    st.session_state.openings = pd.DataFrame(columns=OPENING_COLUMNS)

if "version" not in st.session_state:
    st.session_state.version = 0

if "ai_message" not in st.session_state:
    st.session_state.ai_message = ""

# Жаңа бос-бастапқы жоба схемасы: бұрынғы нұсқадан қалған дайын бөлмелерді бір рет тазарту.
if st.session_state.get("room_schema_version") != 2:
    st.session_state.rooms = pd.DataFrame(columns=ROOM_COLUMNS)
    st.session_state.room_requirements = pd.DataFrame(columns=ROOM_REQUIREMENT_COLUMNS)
    st.session_state.openings = pd.DataFrame(columns=OPENING_COLUMNS)
    st.session_state.ai_message = ""
    st.session_state.room_schema_version = 2


# =====================================================
# 3. БӨЛМЕ ДЕРЕКТЕРІН ТЕКСЕРУ
# =====================================================

def clean_rooms(df):
    df = df.copy()

    required = ["Бөлме", "Ұзындығы", "Ені", "X", "Y"]

    for col in required:
        if col not in df.columns:
            raise ValueError(f"Кестеде «{col}» бағаны жоқ.")

    df["Бөлме"] = df["Бөлме"].fillna("Бөлме").astype(str)

    for col in ["Ұзындығы", "Ені", "X", "Y"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    if df[["Ұзындығы", "Ені", "X", "Y"]].isna().any().any():
        raise ValueError("Өлшемдер мен координаталар сан болуы керек.")

    if (df["Ұзындығы"] <= 0).any() or (df["Ені"] <= 0).any():
        raise ValueError("Бөлме өлшемдері нөлден үлкен болуы керек.")

    if (df["Ұзындығы"] > 100).any() or (df["Ені"] > 100).any():
        raise ValueError("Бөлме өлшемі 100 метрден аспауы керек.")

    if (df["X"] < 0).any() or (df["Y"] < 0).any():
        raise ValueError("X және Y координаталары теріс болмауы керек.")

    if df["Бөлме"].duplicated().any():
        raise ValueError("Бөлме атаулары қайталанбауы керек.")

    return df.reset_index(drop=True)


def get_house_size(df):
    if df.empty:
        return 0.0, 0.0

    max_x = float((df["X"] + df["Ұзындығы"]).max())
    max_y = float((df["Y"] + df["Ені"]).max())

    return max_x, max_y


def check_collisions(df):
    collisions = []

    for i in range(len(df)):
        for j in range(i + 1, len(df)):
            a = df.iloc[i]
            b = df.iloc[j]

            overlap_x = (
                a["X"] < b["X"] + b["Ұзындығы"] - 0.001
                and a["X"] + a["Ұзындығы"] > b["X"] + 0.001
            )

            overlap_y = (
                a["Y"] < b["Y"] + b["Ені"] - 0.001
                and a["Y"] + a["Ені"] > b["Y"] + 0.001
            )

            if overlap_x and overlap_y:
                collisions.append(
                    f"{a['Бөлме']} және {b['Бөлме']}"
                )

    return collisions


# =====================================================
# 4. БӨЛМЕЛЕРДІ АВТОМАТТЫ ТҮЙІСТІРУ
# =====================================================

def snap_rooms(df, grid=0.1, tolerance=0.35, house_length=None, house_width=None):
    """
    Пайдаланушы қойған координаталарды негізге алады.
    Бөлмені бастапқы орнынан тек аз қашықтыққа жылжытып,
    жақын тұрған қабырғаларды түйістіреді. Өлшемдерді өзгертпейді.
    Бір батырма басқанда бірнеше рет қайта жылжып, орыннан орынға
    ауып кетпеуі үшін әр бөлме бір рет қана түзетіледі.
    """
    result = clean_rooms(df).reset_index(drop=True)
    original = result.copy(deep=True)
    eps = 1e-6

    if result.empty:
        return result

    # Үй шекаралары берілсе, сол шекарадан шығатын кандидаттарды қабылдамау.
    def inside(x, y, length, width):
        if house_length is not None and (
            x < -eps or x + length > float(house_length) + eps
        ):
            return False
        if house_width is not None and (
            y < -eps or y + width > float(house_width) + eps
        ):
            return False
        return True

    def overlaps_at(i, nx, ny):
        a = result.iloc[i]
        al = float(a["Ұзындығы"])
        aw = float(a["Ені"])
        for j, b in result.iterrows():
            if i == j:
                continue
            bx, by = float(b["X"]), float(b["Y"])
            bl, bw = float(b["Ұзындығы"]), float(b["Ені"])
            overlap_x = nx < bx + bl - eps and nx + al > bx + eps
            overlap_y = ny < by + bw - eps and ny + aw > by + eps
            if overlap_x and overlap_y:
                return True
        return False

    # Әр бөлмені бастапқы координатасына қатысты бір рет қана тексереміз.
    # Қозғалыс tolerance шамасынан аспайды; ең аз қозғалыс таңдалады.
    for i in range(len(result)):
        room = original.iloc[i]
        x, y = float(room["X"]), float(room["Y"])
        length, width = float(room["Ұзындығы"]), float(room["Ені"])

        candidates = {(x, y)}
        gx = round(x / grid) * grid
        gy = round(y / grid) * grid
        candidates.add((gx, y))
        candidates.add((x, gy))
        candidates.add((gx, gy))

        for j, other in original.iterrows():
            if i == j:
                continue
            ox, oy = float(other["X"]), float(other["Y"])
            olen, owid = float(other["Ұзындығы"]), float(other["Ені"])
            # Тік және көлденең қабырғаларды түйістіру.
            candidates.update({
                (ox + olen, y), (ox - length, y),
                (x, oy + owid), (x, oy - width),
                (ox + olen, oy), (ox - length, oy),
                (ox, oy + owid), (ox, oy - width)
            })

        valid = []
        for nx, ny in candidates:
            nx, ny = round(float(nx), 4), round(float(ny), 4)
            distance = math.hypot(nx - x, ny - y)
            if distance > tolerance + eps:
                continue
            if not inside(nx, ny, length, width):
                continue
            if overlaps_at(i, nx, ny):
                continue

            # Түйісетін қабырғалар санын бағалау.
            touching = 0
            for j, other in original.iterrows():
                if i == j:
                    continue
                ox, oy = float(other["X"]), float(other["Y"])
                olen, owid = float(other["Ұзындығы"]), float(other["Ені"])
                vertical = (
                    (abs(nx - (ox + olen)) < 0.01 or
                     abs(nx + length - ox) < 0.01) and
                    min(ny + width, oy + owid) - max(ny, oy) > 0.01
                )
                horizontal = (
                    (abs(ny - (oy + owid)) < 0.01 or
                     abs(ny + width - oy) < 0.01) and
                    min(nx + length, ox + olen) - max(nx, ox) > 0.01
                )
                if vertical or horizontal:
                    touching += 1

            # Алдымен көбірек қабырғамен түйісетін, содан соң аз жылжитын нұсқа.
            valid.append((-touching, distance, nx, ny))

        if valid:
            valid.sort()
            _, _, best_x, best_y = valid[0]
            result.at[i, "X"] = best_x
            result.at[i, "Y"] = best_y

    result = clean_rooms(result).reset_index(drop=True)

    # Соңғы тексеріс: ешбір бөлме шекарадан шықпасын және қабаттаспасын.
    if house_length is not None or house_width is not None:
        for _, r in result.iterrows():
            if not inside(float(r["X"]), float(r["Y"]),
                          float(r["Ұзындығы"]), float(r["Ені"])):
                raise ValueError(f"«{r['Бөлме']}» үй шекарасынан шығып кетеді.")
    collisions = check_collisions(result)
    if collisions:
        raise ValueError("Түйістіру кезінде қабаттасу пайда болды: " + ", ".join(collisions))

    return result


# =====================================================
# 6. GEMINI AI АРҚЫЛЫ ЖОСПАР ЖАСАУ
# =====================================================

def arrange_rooms(df, house_length, house_width):
    """Бөлмелерді сыртқы шекара ішінде саңылаусыз, түйісетін қатарларға жинайды.

    Бөлмелердің ұсынылған өлшемдері бастапқы бағдар ретінде алынады.
    Тікбұрышты үйдің толық ауданын саңылаусыз жабу үшін қатар биіктігі
    және әр қатардағы соңғы бөлменің ұзындығы қажет болғанда түзетіледі.
    """
    df = clean_rooms(df)
    house_length = float(house_length)
    house_width = float(house_width)
    if house_length <= 0 or house_width <= 0:
        raise ValueError("Үйдің ұзындығы мен ені нөлден үлкен болуы керек.")
    if df.empty:
        raise ValueError("Орналастыратын бөлмелер тізімі бос.")

    # Бір қатарға бөлмелерді бастапқы ұзындықтары бойынша сыйғанша жинаймыз.
    rows = []
    current = []
    used_length = 0.0
    for idx in range(len(df)):
        room_length = float(df.loc[idx, "Ұзындығы"])
        room_width = float(df.loc[idx, "Ені"])
        if room_length > house_length and room_width <= house_length:
            room_length, room_width = room_width, room_length
        if room_length > house_length + 0.001:
            raise ValueError(
                f"«{df.loc[idx, 'Бөлме']}» бөлмесінің ұзындығы үйдің "
                f"{house_length:g} м ұзындығына сыймайды."
            )
        if current and used_length + room_length > house_length + 0.001:
            rows.append(current)
            current = []
            used_length = 0.0
        current.append((idx, room_length, room_width))
        used_length += room_length
    if current:
        rows.append(current)

    # Қатар биіктіктерін үйдің толық еніне пропорционалды түрде келтіреміз.
    raw_heights = [max(item[2] for item in row) for row in rows]
    total_raw = sum(raw_heights)
    if total_raw <= 0:
        raise ValueError("Бөлме ендері дұрыс берілмеген.")
    row_heights = [h * house_width / total_raw for h in raw_heights]

    # Тым жіңішке қатарлар — физикалық тұрғыдан жарамсыз нәтиже.
    if any(h < 1.2 for h in row_heights):
        raise ValueError(
            "Бөлмелер саны мен өлшемдері берілген үйге саңылаусыз "
            "орналастыруға тым тығыз. Үй өлшемін үлкейтіңіз немесе "
            "бөлмелер санын/талаптарын азайтыңыз."
        )

    result = df.copy()
    for numeric_col in ["Ұзындығы", "Ені", "X", "Y"]:
        result[numeric_col] = result[numeric_col].astype(float)
    y = 0.0
    for row_index, row in enumerate(rows):
        row_height = row_heights[row_index]
        lengths = [item[1] for item in row]
        total_length = sum(lengths)
        # Қатардың барлық ұзындығы сыртқы шекараға дейін жетуі керек.
        if total_length <= 0:
            raise ValueError("Қатар ұзындығын есептеу мүмкін болмады.")
        widths_x = [value * house_length / total_length for value in lengths]
        x = 0.0
        for position, (idx, _, _) in enumerate(row):
            room_x_length = widths_x[position]
            result.loc[idx, "X"] = x
            result.loc[idx, "Y"] = y
            result.loc[idx, "Ұзындығы"] = room_x_length
            result.loc[idx, "Ені"] = row_height
            x += room_x_length
        y += row_height

    # Дөңгелектеу қателігін соңғы қатар/бөлмеге қалдырмай, шекараны дәл бекітеміз.
    last_row = rows[-1]
    last_idx = last_row[-1][0]
    result.loc[last_idx, "Ұзындығы"] = (
        house_length - float(result.loc[last_idx, "X"])
    )
    final_row_height = house_width - float(result.loc[last_idx, "Y"])
    for idx, _, _ in last_row:
        result.loc[idx, "Ені"] = final_row_height

    result = clean_rooms(result)
    if check_collisions(result):
        raise ValueError("Автоматты орналастыруда бөлмелер қабаттасып кетті.")

    # Әр бөлме шекара ішінде және бөлмелер ауданы үй ауданын толық жабуы тиіс.
    for _, room in result.iterrows():
        if (room["X"] < -0.001 or room["Y"] < -0.001 or
            room["X"] + room["Ұзындығы"] > house_length + 0.001 or
            room["Y"] + room["Ені"] > house_width + 0.001):
            raise ValueError("Бөлмелердің бірі үйдің сыртқы шекарасынан асып кетті.")
    room_area = float((result["Ұзындығы"] * result["Ені"]).sum())
    house_area = house_length * house_width
    if abs(room_area - house_area) > max(0.01, house_area * 0.0001):
        raise ValueError("Бөлмелер үй аумағын толық жаппай тұр; бос орын қалды.")
    return result


def add_connected_hall_space(plan, house_length, house_width):
    """Дәлізге жанасатын ірі бос тікбұрыштарды қосымша ортақ холл ретінде белгілейді.

    Бұл бөлмелерді созбайды және бос аумақтың бәрін жалған түрде толтырмайды.
    Дәлізге қосылмаған немесе тым тар қалдықтар бос/резерв аймақ болып қалады.
    """
    plan = plan.copy().reset_index(drop=True)
    L, W = float(house_length), float(house_width)
    xs = sorted(set([0.0, L] + [float(v) for v in plan["X"]] +
                    [float(v) for v in (plan["X"] + plan["Ұзындығы"])]))
    ys = sorted(set([0.0, W] + [float(v) for v in plan["Y"]] +
                    [float(v) for v in (plan["Y"] + plan["Ені"])]))
    if len(xs) < 2 or len(ys) < 2:
        return plan

    # Бос ұяшықтарды горизонталь жолақтарға біріктіреміз.
    runs = []
    for yi in range(len(ys) - 1):
        y0, y1 = ys[yi], ys[yi + 1]
        active = None
        for xi in range(len(xs) - 1):
            x0, x1 = xs[xi], xs[xi + 1]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            occupied = any(
                float(r["X"]) - 1e-6 <= cx <= float(r["X"] + r["Ұзындығы"]) + 1e-6
                and float(r["Y"]) - 1e-6 <= cy <= float(r["Y"] + r["Ені"]) + 1e-6
                for _, r in plan.iterrows()
            )
            if not occupied and active is None:
                active = [x0, x1, y0, y1]
            elif not occupied and active is not None:
                active[1] = x1
            elif occupied and active is not None:
                runs.append(tuple(active)); active = None
        if active is not None:
            runs.append(tuple(active))

    # Бірдей X аралығы бар көршілес жолақтарды тігінен біріктіреміз.
    merged = []
    for rect in runs:
        found = None
        for i, old in enumerate(merged):
            if abs(old[0] - rect[0]) < 1e-6 and abs(old[1] - rect[1]) < 1e-6 and abs(old[3] - rect[2]) < 1e-6:
                found = i; break
        if found is None:
            merged.append(list(rect))
        else:
            merged[found][3] = rect[3]

    hall_ids = [i for i, n in enumerate(plan["Бөлме"].astype(str).str.lower())
                if "дәліз" in n or "холл" in n or "кіреберіс" in n or "тамбур" in n]
    candidates = sorted(merged, key=lambda r: (r[1]-r[0])*(r[3]-r[2]), reverse=True)
    added = []
    for x0, x1, y0, y1 in candidates:
        dx, dy = x1-x0, y1-y0
        if min(dx, dy) < 1.1 or dx*dy < 2.0:
            continue
        touches_hall = False
        for i in hall_ids:
            r = plan.iloc[i]
            overlap_y = min(y1, r["Y"]+r["Ені"]) - max(y0, r["Y"])
            overlap_x = min(x1, r["X"]+r["Ұзындығы"]) - max(x0, r["X"])
            if ((abs(x0-(r["X"]+r["Ұзындығы"])) < 0.26 or abs(x1-r["X"]) < 0.26) and overlap_y >= 0.6) or \
               ((abs(y0-(r["Y"]+r["Ені"])) < 0.26 or abs(y1-r["Y"]) < 0.26) and overlap_x >= 0.6):
                touches_hall = True; break
        if not touches_hall:
            continue
        added.append({"Бөлме": "Холл / ортақ қозғалыс аймағы", "Ұзындығы": dx,
                      "Ені": dy, "X": x0, "Y": y0})
        # Келесі бос тікбұрыш осы жаңа холлға да жанаса алады.
        hall_ids.append(len(plan) + len(added) - 1)
        plan = pd.concat([plan, pd.DataFrame([added[-1]])], ignore_index=True)
    return clean_rooms(plan)


def auto_repair_rooms(df, house_length, house_width):
    """Шекарадан шыққан/қабаттасқан бөлмелерді автоматты түрде қайта орналастырады."""
    df = clean_rooms(df).reset_index(drop=True)
    L, W = float(house_length), float(house_width)
    if L <= 0 or W <= 0:
        raise ValueError("Үй өлшемдері нөлден үлкен болуы керек.")
    if df.empty:
        raise ValueError("Түзететін бөлмелер жоқ.")

    # Бірінші кезекте бөлмелердің ұсынылған өлшемдерін сақтап қалуға тырысамыз.
    prepared = df.copy()
    for i in range(len(prepared)):
        a = float(prepared.at[i, "Ұзындығы"])
        b = float(prepared.at[i, "Ені"])
        # Қажет болса бөлмені 90° бұрамыз.
        if a > L and b <= L:
            a, b = b, a
        # Бөлме жеке өзі де шекараға сыймаса, өлшемін пропорционалды кішірейтеміз.
        scale = min(1.0, L / max(a, 0.001), W / max(b, 0.001))
        prepared.at[i, "Ұзындығы"] = max(0.5, a * scale)
        prepared.at[i, "Ені"] = max(0.5, b * scale)
        prepared.at[i, "X"] = 0.0
        prepared.at[i, "Y"] = 0.0

    try:
        fixed = arrange_rooms(prepared, L, W)
    except Exception:
        # Күрделі/тым көп бөлме болса, үй аумағын тең тікбұрышты торға бөлеміз.
        n = len(prepared)
        cols = max(1, min(n, int(round((n * L / W) ** 0.5))))
        rows_count = int(math.ceil(n / cols))
        base_h = W / rows_count
        fixed = prepared.copy()
        index = 0
        y = 0.0
        for r in range(rows_count):
            count = min(cols, n - index)
            row_h = W - y if r == rows_count - 1 else base_h
            x = 0.0
            for c in range(count):
                cell_w = L - x if c == count - 1 else L / count
                fixed.at[index, "X"] = x
                fixed.at[index, "Y"] = y
                fixed.at[index, "Ұзындығы"] = cell_w
                fixed.at[index, "Ені"] = row_h
                x += cell_w
                index += 1
            y += row_h
        fixed = clean_rooms(fixed)

    # Соңғы геометриялық тексеріс.
    for _, room in fixed.iterrows():
        if (room["X"] < -0.001 or room["Y"] < -0.001 or
            room["X"] + room["Ұзындығы"] > L + 0.001 or
            room["Y"] + room["Ені"] > W + 0.001):
            raise ValueError(f"«{room['Бөлме']}» бөлмесін үй шекарасына сыйғызу мүмкін болмады.")
    overlaps = check_collisions(fixed)
    if overlaps:
        raise ValueError("Автоматты түзетуден кейін қабаттасу қалды: " + ", ".join(overlaps))
    return fixed


def extract_house_dimensions(prompt, default_length, default_width):
    """Мәтіндегі 15x12, 15×12 м немесе ұзындық/ені жазылған өлшемді анықтайды."""
    text = str(prompt or "")
    number = r"(\d+(?:[.,]\d+)?)"

    # Ең жиі қолданылатын жазылу: 15x12 м, 15 × 12, 15х12м.
    match = re.search(
        rf"(?<![\d]){number}\s*[xх×*]\s*{number}\s*(?:м|метр)?\b",
        text,
        flags=re.IGNORECASE
    )
    if match:
        length = float(match.group(1).replace(",", "."))
        width = float(match.group(2).replace(",", "."))
        if 1 <= length <= 100 and 1 <= width <= 100:
            return length, width, True

    # Балама жазылу: ұзындығы 15 м, ені 12 м.
    length_match = re.search(
        rf"ұзындығы\s*[:=]?\s*{number}\s*(?:м|метр)?",
        text, flags=re.IGNORECASE
    )
    width_match = re.search(
        rf"ені\s*[:=]?\s*{number}\s*(?:м|метр)?",
        text, flags=re.IGNORECASE
    )
    if length_match and width_match:
        length = float(length_match.group(1).replace(",", "."))
        width = float(width_match.group(1).replace(",", "."))
        if 1 <= length <= 100 and 1 <= width <= 100:
            return length, width, True

    return float(default_length), float(default_width), False


def find_unallocated_rectangles(plan, house_length, house_width):
    """Үй контуры ішіндегі бөлмелерге бөлінбеген тікбұрыштарды табады."""
    L, W = float(house_length), float(house_width)
    xs = sorted(set([0.0, L] + [float(v) for v in plan["X"]] +
                    [float(v) for v in (plan["X"] + plan["Ұзындығы"])]))
    ys = sorted(set([0.0, W] + [float(v) for v in plan["Y"]] +
                    [float(v) for v in (plan["Y"] + plan["Ені"])]))
    strips = []
    for yi in range(len(ys) - 1):
        y0, y1 = ys[yi], ys[yi + 1]
        run = None
        for xi in range(len(xs) - 1):
            x0, x1 = xs[xi], xs[xi + 1]
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            occupied = any(
                float(r["X"]) - 1e-8 <= cx <= float(r["X"] + r["Ұзындығы"]) + 1e-8
                and float(r["Y"]) - 1e-8 <= cy <= float(r["Y"] + r["Ені"]) + 1e-8
                for _, r in plan.iterrows()
            )
            if not occupied and run is None:
                run = [x0, x1, y0, y1]
            elif not occupied:
                run[1] = x1
            elif run is not None:
                strips.append(tuple(run)); run = None
        if run is not None:
            strips.append(tuple(run))

    merged = []
    for rect in strips:
        match = next((i for i, old in enumerate(merged)
                      if abs(old[0]-rect[0]) < 1e-7 and
                         abs(old[1]-rect[1]) < 1e-7 and
                         abs(old[3]-rect[2]) < 1e-7), None)
        if match is None:
            merged.append(list(rect))
        else:
            merged[match][3] = rect[3]
    return [tuple(r) for r in merged if (r[1]-r[0])*(r[3]-r[2]) > 0.05]


def get_footprint_polygon(house_length, house_width, footprint="Тікбұрышты", notch_width=0.0, notch_height=0.0):
    """Бір қабатты үйдің сыртқы контуры: тікбұрыш немесе жоғарғы оң жақ ойығы бар L-пішін."""
    L, W = float(house_length), float(house_width)
    if footprint != "L-тәрізді":
        return [(0.0, 0.0), (L, 0.0), (L, W), (0.0, W)]
    nw = min(max(float(notch_width), 0.5), L - 0.5)
    nh = min(max(float(notch_height), 0.5), W - 0.5)
    return [(0.0, 0.0), (L, 0.0), (L, W - nh), (L - nw, W - nh),
            (L - nw, W), (0.0, W)]


def room_fits_footprint(room, polygon):
    """Тікбұрышты бөлменің толықтай ортогональ үй контурының ішінде қалуын тексереді."""
    x, y = float(room["X"]), float(room["Y"])
    a, b = float(room["Ұзындығы"]), float(room["Ені"])
    # L-пішіннің рұқсат етілмеген ойығы жоғарғы оң жақта орналасады.
    if len(polygon) == 4:
        return x >= -1e-6 and y >= -1e-6 and x+a <= polygon[1][0]+1e-6 and y+b <= polygon[2][1]+1e-6
    L, W = polygon[1][0], polygon[4][1]
    notch_x, notch_y = polygon[3][0], polygon[2][1]
    if x < -1e-6 or y < -1e-6 or x+a > L+1e-6 or y+b > W+1e-6:
        return False
    # Бөлме ойықпен аудан бойынша қиылыспауы тиіс.
    ix = min(x+a, L) - max(x, notch_x)
    iy = min(y+b, W) - max(y, notch_y)
    return not (ix > 1e-6 and iy > 1e-6)


def validate_architectural_plan(plan, house_length, house_width, footprint="Тікбұрышты", notch_width=0.0, notch_height=0.0):
    """Негізгі геометриялық және функционалдық тексерістер."""
    plan = clean_rooms(plan)
    polygon = get_footprint_polygon(house_length, house_width, footprint, notch_width, notch_height)
    errors = []
    for _, room in plan.iterrows():
        if not room_fits_footprint(room, polygon):
            errors.append(f"{room['Бөлме']} бөлмесі үйдің сыртқы контурына сыймайды")
    collisions = check_collisions(plan)
    if collisions:
        errors.append("Қабаттасу: " + ", ".join(collisions))
    for _, room in plan.iterrows():
        n = str(room["Бөлме"]).lower(); a=float(room["Ұзындығы"]); b=float(room["Ені"]); area=a*b
        if "дәліз" in n and min(a,b) < 1.1:
            errors.append(f"{room['Бөлме']}: дәліздің таза ені 1.1 м-ден аз")
        if any(k in n for k in ["дәретхана", "туалет", "wc"]) and not any(k in n for k in ["ванна", "жуын", "душ", "санузел"]):
            if min(a,b) < 1.1 or area < 1.8: errors.append(f"{room['Бөлме']}: жеке дәретхана өлшемі тым кішкентай")
        if any(k in n for k in ["санузел", "жуынатын", "ванна", "душ"]):
            if min(a,b) < 1.5 or area < 3.2: errors.append(f"{room['Бөлме']}: жуынатын бөлме өлшемі тым кішкентай")
        if "жатын" in n and (min(a,b) < 2.7 or area < 9.0): errors.append(f"{room['Бөлме']}: жатын бөлме кемінде 9 м² және ені 2.7 м болуы керек")
        if "ас үй" in n or "асүй" in n:
            if min(a,b) < 2.4 or area < 7.2: errors.append(f"{room['Бөлме']}: асүй кемінде шамамен 7.2 м² болуы керек")
    if errors:
        raise ValueError("; ".join(errors))
    return plan



def place_ai_rooms_inside_footprint(rooms_df, house_length, house_width, footprint="Тікбұрышты", notch_width=0.0, notch_height=0.0):
    """Бөлмелерді контурға жинақы, өзара жанасатын және дәлізге қосылатын етіп орналастырады.

    AI бөлме функциялары мен бастапқы өлшемдерді ұсынады. Бұл геометриялық ядро
    координаталарды қайта есептеп, бөлмелерді контурға сыйғызады. Бірінші жарамды
    нұсқаны қайтармайды: шектеулі іздеу ішінде сыртқы қабырғаға/көрші бөлмеге
    жанасуы, орталық дәліздің орны және бос кеңістіктің аз болуы бойынша ең жақсы
    нұсқаны таңдайды.
    """
    df = rooms_df.copy().reset_index(drop=True)
    L, W = float(house_length), float(house_width)
    polygon = get_footprint_polygon(L, W, footprint, notch_width, notch_height)
    if df.empty:
        raise ValueError("Gemini бөлмелер тізімін қайтармады.")

    # Бірдей атауларды ажырату
    seen = {}
    for i, name in enumerate(df["Бөлме"].astype(str)):
        base = name.strip() or "Бөлме"
        seen[base] = seen.get(base, 0) + 1
        if seen[base] > 1:
            df.at[i, "Бөлме"] = f"{base} {seen[base]}"

    def room_minimum(name):
        n = name.lower()
        if "дәліз" in n or "холл" in n:
            return (1.1, 1.21)
        if any(k in n for k in ["жатын", "спальн"]):
            return (2.7, 9.0)
        if "ас үй" in n or "асүй" in n or "кухн" in n:
            return (2.4, 7.2)
        if any(k in n for k in ["жуынатын", "ванна", "душ", "санузел"]):
            return (1.5, 3.2)
        if any(k in n for k in ["дәретхана", "туалет", "wc"]):
            return (1.1, 1.8)
        if any(k in n for k in ["кіреберіс", "тамбур"]):
            return (1.5, 2.25)
        return (1.2, 2.0)

    items = []
    for _, r in df.iterrows():
        name = str(r["Бөлме"])
        a, b = float(r["Ұзындығы"]), float(r["Ені"])
        if not math.isfinite(a) or not math.isfinite(b) or a <= 0 or b <= 0:
            raise ValueError(f"{name}: бөлме өлшемі дұрыс емес.")
        min_side, min_area = room_minimum(name)
        items.append({"name": name, "a": a, "b": b, "area": a*b,
                      "min_side": min_side, "min_area": min_area})

    available = L*W - (float(notch_width)*float(notch_height) if footprint == "L-тәрізді" else 0.0)
    total_area = sum(q["area"] for q in items)
    if available <= 0 or total_area <= 0:
        raise ValueError("Үйдің қолжетімді ауданы немесе бөлмелер ауданы дұрыс емес.")

    # Тек пайдаланушы сұраған бөлмелердің өлшемдерін ортақ коэффициентпен
    # бейімдейміз. Жаңа бөлме қоспаймыз және бөлме атауларын өзгертпейміз.
    # Ортақ масштаб бөлмелердің өзара аудандық пропорциясын сақтайды.
    scale = math.sqrt(available / total_area)
    for q in items:
        q["a"] *= scale
        q["b"] *= scale
        q["area"] = q["a"] * q["b"]
        if min(q["a"], q["b"]) + 1e-6 < q["min_side"] or q["area"] + 1e-6 < q["min_area"]:
            raise ValueError(
                f"{q['name']}: {available:.1f} м² үйге барлық сұралған бөлмені орналастыру үшін "
                "өлшемді кішірейту санитарлық/эргономикалық минимумнан төмен түседі. "
                "Үй габаритін үлкейту немесе бөлме құрамын өзгерту қажет."
            )
    total_area = sum(q["area"] for q in items)

    hall_tokens = ("дәліз", "холл")
    hall_items = [q for q in items if any(t in q["name"].lower() for t in hall_tokens)]
    if not hall_items:
        raise ValueError("Жоспарда дәліз/холл жоқ. Кіреберістен тарайтын дәлізді AI-ға қостырыңыз.")

    def order_items():
        # Дәлізді алдымен орналастырып, қалған бөлмелерді ауданы бойынша үлкеннен кішіге.
        halls = sorted(hall_items, key=lambda q: -q["area"])
        others = sorted([q for q in items if q not in halls], key=lambda q: -q["area"])
        return halls + others

    def exact_touch(a, b, tol=0.025):
        x_overlap = min(a["X"]+a["Ұзындығы"], b["X"]+b["Ұзындығы"]) - max(a["X"], b["X"])
        y_overlap = min(a["Y"]+a["Ені"], b["Y"]+b["Ені"]) - max(a["Y"], b["Y"])
        vertical = (abs(a["X"]+a["Ұзындығы"]-b["X"]) <= tol or abs(b["X"]+b["Ұзындығы"]-a["X"]) <= tol) and y_overlap > 0.15
        horizontal = (abs(a["Y"]+a["Ені"]-b["Y"]) <= tol or abs(b["Y"]+b["Ені"]-a["Y"]) <= tol) and x_overlap > 0.15
        return max(0.0, y_overlap) if vertical else (max(0.0, x_overlap) if horizontal else 0.0)

    def boundary_contact(r):
        x, y = r["X"], r["Y"]
        a, b = r["Ұзындығы"], r["Ені"]
        # Тікбұрышты контурдың сыртқы қабырғалары
        contact = 0.0
        if abs(x) < 0.025: contact += b
        if abs(y) < 0.025: contact += a
        if abs(x+a-L) < 0.025: contact += b
        if footprint != "L-тәрізді":
            if abs(y+b-W) < 0.025: contact += a
        else:
            nx, ny = L-float(notch_width), W-float(notch_height)
            if abs(y+b-W) < 0.025 and x < nx: contact += max(0.0, min(x+a,nx)-x)
            if abs(x+a-nx) < 0.025 and y >= ny-0.025: contact += max(0.0, min(y+b,W)-max(y,ny))
            if abs(y+b-ny) < 0.025 and x >= nx-0.025: contact += max(0.0, min(x+a,L)-max(x,nx))
        return contact

    ordered = order_items()
    best_plan, best_score = None, -1e18
    nodes = 0
    node_limit = 2500
    placed = []

    def candidates_for(item):
        a0, b0 = item["a"], item["b"]
        dims = [(a0,b0)]
        if abs(a0-b0) > 1e-6:
            dims.append((b0,a0))
        candidates = set()
        for a,b in dims:
            xs = {0.0, round(L-a,3)}
            ys = {0.0, round(W-b,3)}
            if footprint == "L-тәрізді":
                xs.add(round(L-float(notch_width)-a,3))
                ys.add(round(W-float(notch_height)-b,3))
            for old in placed:
                xs.update((round(old["X"]+old["Ұзындығы"],3), round(old["X"]-a,3)))
                ys.update((round(old["Y"]+old["Ені"],3), round(old["Y"]-b,3)))
            for x in xs:
                for y in ys:
                    if x < -1e-6 or y < -1e-6 or x+a > L+1e-6 or y+b > W+1e-6:
                        continue
                    r={"Бөлме":item["name"],"Ұзындығы":a,"Ені":b,"X":x,"Y":y}
                    if not room_fits_footprint(r, polygon):
                        continue
                    if any(
                        min(x+a,o["X"]+o["Ұзындығы"]) > max(x,o["X"])+1e-5 and
                        min(y+b,o["Y"]+o["Ені"]) > max(y,o["Y"])+1e-5
                        for o in placed
                    ):
                        continue
                    candidates.add((round(x,3),round(y,3),round(a,3),round(b,3)))
        scored=[]
        for x,y,a,b in candidates:
            r={"Бөлме":item["name"],"Ұзындығы":a,"Ені":b,"X":x,"Y":y}
            shared=sum(exact_touch(r,o) for o in placed)
            wall=boundary_contact(r)
            is_hall=any(t in item["name"].lower() for t in hall_tokens)
            center=abs((x+a/2)-L/2)/max(L,1)+abs((y+b/2)-W/2)/max(W,1)
            # Бөлмелерді бос кеңістікте қалдырмай, контурға және көршілеріне жанастыру.
            score=shared*5.0 + wall*(1.5 if not is_hall else 0.5)
            if is_hall:
                score -= center*2.0
            else:
                # Жатын/қонақ бөлме/асүйдің сыртқы терезе қабырғасына жанасуын қолдау.
                n=item["name"].lower()
                if any(k in n for k in ("жатын","қонақ","ас үй","асүй")):
                    score += wall*1.5
            scored.append((score,r))
        scored.sort(key=lambda z:z[0],reverse=True)
        return [r for _,r in scored[:24]]

    def complete_score():
        # Әр бөлме басқа бөлмемен дәл жанасуы керек; бүкіл бөлме графы байланысқан болсын.
        n=len(placed)
        graph=[set() for _ in range(n)]
        shared_total=0.0
        for i in range(n):
            for j in range(i+1,n):
                c=exact_touch(placed[i],placed[j])
                if c>0:
                    graph[i].add(j); graph[j].add(i); shared_total+=c
        hall_ids=[i for i,r in enumerate(placed) if any(t in r["Бөлме"].lower() for t in hall_tokens)]
        if not hall_ids:
            return None
        reachable=set(hall_ids); stack=list(hall_ids)
        while stack:
            k=stack.pop()
            for j in graph[k]:
                if j not in reachable:
                    reachable.add(j); stack.append(j)
        if len(reachable)!=n:
            return None
        # Кіреберіс болса, дәлізбен тікелей жанасуы міндетті.
        entrances=[i for i,r in enumerate(placed) if any(t in r["Бөлме"].lower() for t in ("кіреберіс","тамбур"))]
        if entrances and not any(graph[i].intersection(set(hall_ids)) for i in entrances):
            return None
        boundary=sum(boundary_contact(r) for r in placed)
        room_area=sum(r["Ұзындығы"]*r["Ені"] for r in placed)
        coverage=room_area/max(available,1.0)
        # Дәлізге тікелей жанасатын бөлмелер санына айқын басымдық береміз.
        # Бұл бөлмелердің бір-бірінен өтіп қана жететін тізбекке айналуын азайтады.
        direct_hall_contacts = 0
        for i,r in enumerate(placed):
            if i in hall_ids or any(t in r["Бөлме"].lower() for t in ("кіреберіс","тамбур")):
                continue
            if any(exact_touch(r, placed[j]) > 0 for j in hall_ids):
                direct_hall_contacts += 1
        # Дәлізді шамадан тыс үлкен қылмай, бірақ барлық бөлмеге жалғасатын өзек болуын қолдау.
        hall_area=sum(r["Ұзындығы"]*r["Ені"] for r in placed if any(t in r["Бөлме"].lower() for t in hall_tokens))
        hall_ratio=hall_area/max(room_area,1.0)
        score=shared_total*8.0 + boundary*1.7 + coverage*12.0 + direct_hall_contacts*5.0 - max(0.0,hall_ratio-0.22)*35.0
        return score

    def dfs(index):
        nonlocal nodes,best_plan,best_score
        if nodes>=node_limit:
            return
        if index>=len(ordered):
            score=complete_score()
            if score is not None and score>best_score:
                best_score=score
                best_plan=clean_rooms(pd.DataFrame(placed))
            return
        nodes+=1
        item=ordered[index]
        for r in candidates_for(item):
            placed.append(r)
            # Қазірдің өзінде орналасқан әр бөлме дәлізбен немесе басқа бөлмемен жанасып тұруы тиіс.
            if index==0 or any(exact_touch(r,o)>0 for o in placed[:-1]):
                dfs(index+1)
            placed.pop()

    dfs(0)
    if best_plan is not None:
        # Қосымша бөлме/холл/резерв жасалмайды: тек AI ұсынған бөлмелер қалады.
        completed = clean_rooms(best_plan)
        validate_architectural_plan(completed,L,W,footprint,notch_width,notch_height)
        polygon_check = get_footprint_polygon(L,W,footprint,notch_width,notch_height)
        for _, rr in completed.iterrows():
            if not room_fits_footprint(rr, polygon_check):
                raise ValueError(f"{rr['Бөлме']} контурдан шығып кетті.")
        if check_collisions(completed):
            raise ValueError("Бөлмелер бір-бірімен қабаттасты.")
        placed_area = float((completed["Ұзындығы"] * completed["Ені"]).sum())
        if abs(placed_area - available) > max(0.02, available * 0.0005):
            raise ValueError(
                f"Сұралған бөлмелер {placed_area:.1f} м² ғана алып тұр, ал контур {available:.1f} м². "
                "Қосымша бөлме қоспай, өлшемдерді қайта оңтайландыру қажет."
            )
        completed.attrs["utilization"] = placed_area / available
        completed.attrs["unallocated_area"] = max(0.0, available - placed_area)
        return completed

    raise ValueError(
        f"Бөлмелер ауданы {total_area:.1f} м², контурдың қолжетімді ауданы {available:.1f} м². "
        "Бөлмелерді қабаттастырмай, өзара жанастырып және дәлізге қосып орналастыру шешімі табылмады. "
        "AI бөлме өлшемдерін үй габаритіне сай қайта ұсынуы немесе контур өлшемдері өзгертілуі керек."
    )


def fill_unallocated_floor_area(plan, house_length, house_width, footprint="Тікбұрышты", notch_width=0.0, notch_height=0.0):
    """Үй контуры ішіндегі жоспарланбаған қалдықты өлшеп, холл/құрылым аймақтарына бөледі.

    Бұл бөлме өлшемдерін созбайды және бар бөлмелерді жылжытпайды. Ортогональ
    контур мен бөлмелердің Y шекаралары бойынша бос аралықтарды тікбұрыштарға
    жіктейді. Кең әрі пайдалануға болатын қалдықтар холл сегменттері болады;
    өте жіңішке қалдықтар құрылымдық/қабырға резерві ретінде белгіленеді.
    """
    base = clean_rooms(plan)
    L, W = float(house_length), float(house_width)
    eps = 1e-5
    y_edges = {0.0, W}
    if footprint == "L-тәрізді":
        y_edges.add(max(0.0, W-float(notch_height)))
    for _, r in base.iterrows():
        y_edges.add(max(0.0, min(W, float(r["Y"]))))
        y_edges.add(max(0.0, min(W, float(r["Y"])+float(r["Ені"]))))
    ys = sorted(y_edges)

    # Әр көлденең белдеудегі бос X аралықтарын табу.
    bands = []
    for y0, y1 in zip(ys[:-1], ys[1:]):
        if y1-y0 <= eps:
            continue
        ym = (y0+y1)/2
        xmax = L
        if footprint == "L-тәрізді" and ym > W-float(notch_height)+eps:
            xmax = L-float(notch_width)
        intervals = [(0.0, xmax)] if xmax > eps else []
        occupied = []
        for _, r in base.iterrows():
            ry0, ry1 = float(r["Y"]), float(r["Y"])+float(r["Ені"])
            if ry0 < ym+eps and ry1 > ym-eps:
                occupied.append((float(r["X"]), float(r["X"])+float(r["Ұзындығы"])))
        occupied.sort()
        for ox0, ox1 in occupied:
            nxt=[]
            for ix0, ix1 in intervals:
                if ox1 <= ix0+eps or ox0 >= ix1-eps:
                    nxt.append((ix0,ix1))
                else:
                    if ox0 > ix0+eps: nxt.append((ix0,min(ox0,ix1)))
                    if ox1 < ix1-eps: nxt.append((max(ox1,ix0),ix1))
            intervals=nxt
        bands.append((y0,y1,[(round(a,4),round(b,4)) for a,b in intervals if b-a>eps]))

    # Бірдей X аралықтарын көршілес белдеулер бойынша тігінен біріктіру.
    active = {}
    rects = []
    for y0,y1,intervals in bands:
        current=set(intervals)
        for key, start_y in list(active.items()):
            if key not in current:
                rects.append((key[0], start_y, key[1]-key[0], y0-start_y))
                del active[key]
        for key in current:
            if key not in active:
                active[key]=y0
    for key,start_y in active.items():
        rects.append((key[0],start_y,key[1]-key[0],W-start_y))

    additions=[]
    idx=1
    for x,y,a,b in rects:
        area=a*b
        if area < 0.04:
            continue
        # Қалдық өтетін жолға жарамды болса — холл сегменті; тар жолақ — құрылымдық резерв.
        if min(a,b) >= 1.05:
            name=f"Қосымша холл {idx}"
        else:
            name=f"Құрылымдық резерв {idx}"
        additions.append({"Бөлме":name,"Ұзындығы":a,"Ені":b,"X":x,"Y":y})
        idx += 1
    if additions:
        result=pd.concat([base,pd.DataFrame(additions)],ignore_index=True)
    else:
        result=base
    result=clean_rooms(result)

    # Есептік жабылу: бөлме + холл + құрылым резерві контур ауданын толық жабуы тиіс.
    target=L*W-(float(notch_width)*float(notch_height) if footprint=="L-тәрізді" else 0.0)
    used=float((result["Ұзындығы"]*result["Ені"]).sum())
    if abs(target-used) > max(0.05,target*0.002):
        raise ValueError(f"Контур толық бөлінбеді: {target-used:.2f} м² есептелмеген қалдық қалды.")
    return result

def generate_ai_rooms(prompt, api_key, house_length, house_width, footprint="Тікбұрышты", notch_width=0.0, notch_height=0.0):
    """Gemini сұранысты түсініп, берілген габаритке сай бөлме жоспарын құрады."""
    model_name = "gemini-3.5-flash-lite"
    try:
        configured_model = st.secrets.get("GEMINI_MODEL")
        if configured_model:
            candidate_model = str(configured_model).strip()
            # Ескі, қолжетімсіз модель атауы конфигурацияда қалып қойса да,
            # жаңа ұсынылған модельді қолданамыз.
            if candidate_model and candidate_model != "gemini-2.5-flash":
                model_name = candidate_model
    except Exception:
        pass

    if not api_key:
        raise ValueError("GEMINI_API_KEY көрсетілмеген.")

    client = genai.Client(api_key=api_key)
    user_request = (prompt or "").strip()
    if not user_request:
        raise ValueError("Алдымен бөлмелер тізімін немесе архитектуралық талаптарыңызды енгізіңіз.")

    instruction = f"""
СЕН — ТҰРҒЫН ҮЙ ЖОСПАРЛАУШЫСЫ ЖӘНЕ ФУНКЦИОНАЛДЫҚ ЗОНАЛАУ МАМАНЫСЫҢ.
Негізгі жұмысты өзің орында: пайдаланушының еркін, күрделі мәтінін талда,
бөлмелер құрамын анықта, олардың өзара байланысын жоспарла және өлшемдерін таңда.
Жай ғана бөлмелер тізімін жасама — өмір сүруге ыңғайлы логикалық жоспар құрастыр.

ҮЙДІҢ СЫРТҚЫ ГАБАРИТІ:
Ұзындығы: {float(house_length):g} м
Ені: {float(house_width):g} м
Жалпы ауданы (сыртқы тікбұрыш): {float(house_length) * float(house_width):.2f} м²
Сыртқы контур: {footprint}. L-тәрізді болса, жоғарғы оң жақ ойығы {notch_width:.2f} × {notch_height:.2f} м.
Бұл габариттер — міндетті шектеу. Ешбір бөлме сыртқа шықпасын және L-контурдың ойығына түспесін.

ПАЙДАЛАНУШЫНЫҢ ТАПСЫРМАСЫ:
{user_request}

МІНДЕТТІ АРХИТЕКТУРАЛЫҚ ТАЛАПТАР:
1. Сұраныстан барлық талаптарды шығар: үй ауданы, жатын бөлмелер саны,
   дәретхана/санузел саны, ас үй, қонақ бөлме, кіреберіс, дәліз, гардероб,
   қойма, гараж және өзге арнайы бөлмелер. Нақты көрсетілген санды сақта.
2. ФУНКЦИОНАЛДЫҚ ЗОНАЛАУ:
   - Кіреберіс (тамбур/холл) үйдің сыртқы кіретін есігі орналасатын аймақ болсын.
   - Кіреберіс міндетті түрде дәлізге тікелей жалғассын.
   - Дәлізді үйдің орталық бөлігіне жақын орналастыр (геометриялық ортасы
     міндетті емес): ол кіреберістен басталатын негізгі тарату/циркуляция
     өзегі болсын. Дәліздің бойынан жеке және қоғамдық аймақтарға қысқа жолмен
     кіру қарастырылсын.
   - Дәлізді бір үлкен тікбұрышты бөлме ретінде ғана емес, қажет болса L/T
     тәрізді байланысатын сегменттер ретінде жоспарла; бірақ әр сегменттің
     атауы қайталанбауы үшін біртұтас «Дәліз» контурын қолдануға тырыс.
   - Жатын бөлмелерді тыныш/жеке аймаққа топтастыр; оларды ас үйдің ішінен
     немесе басқа бөлменің ішінен өту арқылы ғана қолжетімді етпе.
   - Ас үй қонақ бөлмеге жақын немесе ашық жоспарлы түрде онымен тікелей
     байланысқан болсын. Ас үйге жатын бөлме арқылы кіргізбе.
   - Дәретхана/санузел дәлізден қолжетімді болсын; ас үймен тікелей ортақ
     есік жасама. Егер бөлек жуынатын бөлме сұралса, оны да дәлізге жақын қой.
   - Екі дәретхана сұралса, екеуін де жоспарға енгіз; біреуін жоғалтпа.
   - Кіреберіс пен дәлізді кішкентай қалдық кеңістік ретінде емес, нақты
     пайдаланылатын бөлмелер ретінде есепте.
3. АУДАНДЫ БӨЛУ:
   - Пайдаланушы нақты жалпы ауданды атаса, оны нысаналы аудан деп қабылда.
   - Пайдалы бөлмелердің аудандарын үйдің жалпы ауданынан асырма.
   - Қабырға/құрылымға қажет резерв қалдыру; бөлмелердің аудандарын шынайы
     пропорцияда бөл. Қонақ бөлме мен ас үйге жеткілікті орын бөл.
   - Бөлме өлшемдері нақты тұрғын үйге сай болсын. Бағдарлық минимумдар:
     жеке дәретхана 1.2×1.5 м (ауданы кемінде 1.8 м²),
     ванна/душы бар санузел 1.8×2.2 м (шамамен 4.0 м²),
     біріктірілген шағын санузел кемінде 1.6×2.0 м,
     жатын бөлме кемінде 3.0×3.0 м, асүй кемінде 2.4×3.0 м.
   - Дәліздің таза ені кемінде 1.1 м болсын; 1.2–1.5 м тек бастапқы
     бағдар, міндетті жоғарғы шек емес. Дәліздің ұзындығы мен жалпы ауданына
     жасанды максимум қойма: барлық бөлмеге жету үшін қажет болса ұзарт немесе
     L/T-тәрізді тармақталған холл-дәліз жүйесін жоспарла.
     Кіреберіс/тамбур шамамен 1.8×2.0 м немесе одан үлкен болсын.
   - Санузелге есік ашылуы, унитаз алдындағы бос орын және раковина/душ
     орналасуы ескерілсін; 1×1 м сияқты шынайы емес өлшемдерге жол берме.
   - Өлшемдер эргономикалық жобалау бағдарларына сай таңдалсын; Қазақстанның
     міндетті құрылыс нормасының нақты тармағы тексерілмесе, оны заңды норма деп
     көрсетпе. Күмәнді немесе сыймайтын талаптарды notes ішінде ашық түсіндір.
   - Бөлме ауданы пайдаланушы кестесінде көрсетілсе, оны нысаналы аудан ретінде
     сақта; сыймаса, үнсіз өзгертпей, notes ішінде себебін көрсет.
4. ҚОЛЖЕТІМДІЛІК ЖӘНЕ БАЙЛАНЫС:
   - Әр бөлмеге дәлізден немесе ортақ қоғамдық аймақтан кіру мүмкін болсын.
   - Ешбір бөлме тұйықталып қалмасын; бір бөлмеден екіншісіне өтуге мәжбүр
     ететін жоспар жасама (ашық асүй-қонақ бөлме ерекшелік болуы мүмкін).
   - Дәлізді бөлмелердің арасындағы байланыс ретінде арнайы бөлме деп қос.
5. ӨЛШЕМ МЕН СЫЙЫМДЫЛЫҚ:
   - Әр бөлменің функциясына сай ұзындығы мен енін таңда. X/Y координаталарын
     беруге болады, бірақ олар міндетті емес: жүйенің геометриялық ядросы
     бөлмелерді нақты сыртқы контурдың ішіне өзі орналастырады.
   - Ешбір бөлме сыртқы шекарадан шықпасын және бір-бірімен қабаттаспасын. Дәліз басқа бөлмелерге жанасып, есік арқылы байланыссын.
   - Бөлмелерді жай қатарға тізіп, олардың өлшемдерін үйді толтыру үшін
     пропорционалды созба. Әр бөлменің өлшемі оның функциясына сай сақталсын.
   - Бірдей өлшемді барлық бөлмеге беруге қатаң тыйым салынады: әр бөлменің
     ауданы функциясына қарай бөлек есептелсін.
   - Бөлмелер мен дәлізді үй габаритіне логикалық таратып орналастыр.
   - Бөлмелерді контурдың ішінде кездейсоқ қалқып тұрған жеке тікбұрыштар етіп қойма: әр бөлме кемінде бір немесе бірнеше бөлменің қабырғасына дәл жанассын; дәлізден жетуге болатын біртұтас жоспар құр.
   - Үйдің сыртқы периметрін тиімді пайдалан: жатын бөлме, қонақ бөлме және асүй сияқты күндізгі/тұрғын бөлмелерді мүмкіндігінше сыртқы қабырғаға жанастыр; ішкі аймақта дәліз, санитарлық торап, қойма сияқты терезесіз функциялар орналасуы мүмкін.
   - Бөлмелердің арасына жоспарланбаған бос саңылау қалдырма. Қабырға қалыңдығы мен есік ойығы кейін есептеледі; бөлмелердің геометриялық шекаралары бір-біріне түйісуі керек.
   75% сияқты қатаң аудан шегін қолданба: пайдаланушы сұрамаған бөлмені
     ойдан қоспа және бөлме өлшемдерін аудан пайызын толтыру үшін созба.
   - Үйдің оң/сол жақ бөліктерін, ортасын және кіреберіс бағытын пайдаланып,
     жоспарды бүкіл габаритке біркелкі әрі логикалық тарат.
   - Дәліз тек жеке бөлме атауы болып қалмасын: ол кіреберіс пен жатын,
     қоғамдық және санитарлық аймақтарды нақты геометриялық түрде жалғастырсын.
   - Үйдің пайдалы ауданын жоспарлау кестесінде толық есепте: негізгі бөлмелер,
     кіреберіс, дәліз/холл, қойма/гардероб және қажет техникалық аймақтар.
     Пайдаланушы сұрамаған жатын бөлме не санитарлық бөлмені қоспа.
     Қалған ауданға ең алдымен ыңғайлы холл/дәліз және қажет болса қойма ұсын;
     дәлізді тек аудан толтыру үшін шектен тыс кеңейтпе. Геометриялық ядро
     контурдың есептелмеген қалдығын бөлек сегменттерге жіктейді.
   - Егер пайдаланушы сұраған бағдарлама габаритке сыймаса, бөлмелерді
     негізсіз алып тастама. "notes" өрісінде нақты қай талаптар сыймайтынын
     және қандай өзгеріс қажет екенін жаз.
6. ҰСЫНЫЛҒАН БӨЛМЕЛЕРДІҢ РЕТІ:
   - Бөлмелер тізімін кеңістіктік қатарлармен ретте: кіреберіс/дәліз аймағы,
     қоғамдық аймақ (қонақ бөлме + ас үй), жеке аймақ (жатын бөлмелер),
     санитарлық аймақ. Бір қатардағы бөлмелер бір-біріне жанасып орналасуы
     мүмкін болатындай рет бер. Ретті кездейсоқ жасама.
7. ЕСІК ЖӘНЕ БАЙЛАНЫС: әр бөлме үшін "connects_to" массивін қай бөлмелермен есік арқылы жалғасатынын көрсетіп қайтар. "entry_wall" сыртқы есік қай бөлменің қай қабырғасында екенін көрсетсін. Бөлмелердің жай жанасуы есік бар дегенді білдірмейді.
8. Жоспарды торға қатарлап тізбе. Дәліз орталық тарату өзегі болсын; қоғамдық аймақ (қонақ бөлме/асүй) және жеке аймақ (жатын бөлмелер) логикалық бөлек орналассын. Әр бөлме өлшемін функциясына сай сақта.
9. Тек JSON қайтар. JSON-нан тыс түсініктеме қоспа.

МІНДЕТТІ JSON ПІШІМІ:
{{
  "rooms": [
    {{"name": "Кіреберіс", "length": 2.0, "width": 2.0, "x": 0.0, "y": 0.0}},
    {{"name": "Дәліз", "length": 7.0, "width": 1.3, "x": 2.0, "y": 2.5}},
    {{"name": "Қонақ бөлме", "length": 5.0, "width": 4.5, "x": 0.0, "y": 8.0}},
    {{"name": "Ас үй", "length": 3.0, "width": 3.0, "x": 5.0, "y": 8.0}},
    {{"name": "Жатын бөлме 1", "length": 3.5, "width": 3.5, "x": 9.0, "y": 8.0}},
    {{"name": "Жатын бөлме 2", "length": 3.5, "width": 3.2, "x": 9.0, "y": 4.5}},
    {{"name": "Санузел", "length": 2.0, "width": 2.0, "x": 2.0, "y": 0.0}}
  ],
  "notes": "Ескерту немесе бос жол"
}}
"""

    last_error = None

    for attempt in range(1, 4):
        current_instruction = instruction
        if last_error:
            current_instruction += f"""

АЛДЫҢҒЫ ЖОСПАР ҚАБЫЛДАНБАДЫ. ҚАТЕЛЕРДІ ТҮЗЕТІП, ЖАҢА ЖОСПАР ҚҰР:
{last_error}

ҚАЙТА ЖОБАЛАУ ТАЛАПТАРЫ:
- Барлық бөлмелерді үйдің бүкіл аумағына логикалық таратып орналастыр.
- Бөлмелердің өлшемдерін бірдей қылма; функциясына сай нақтыла.
- Бөлмелерді үйдің габаритіне логикалық таратып орналастыр, бірақ аудан пайызын
  толтыру үшін бөлмелерді созба және ойдан қойма/дәліз қоспа.
- Үй контурының ішінде пайдаланылмай қалған ірі бос тікбұрыш қалдырма.
  Әрбір бос аймақты нақты функциямен шеш: негізгі дәліз/холлға қос,
  немесе пайдаланушы сұранысына сай қойма/техникалық бөлме ретінде жоспарла.
  Бөлмені аудан пайызын толтыру үшін үлкейтпе және бөлмелерді қабаттастырма.
- Дәлізді өлшеммен шектеме: ол кіреберістен басталып, әр бөлмеге есік
  орналастыруға болатын үздіксіз ортақ қатынас кеңістігі болсын. Қажет болса
  L/T-тәрізді тармақталсын; тек бір қысқа тікбұрышпен шектелме.
- Координаталарды нақты қайта есепте. Бұрынғы қате координаталарды көшірме.
- Егер бөлмелердің ауданы қолжетімді контур ауданынан аз болса да, пішін/өлшем қатынасы
  салдарынан сыймаса, әр бөлменің функциясына сай ұзындығы мен енін қайта таңда.
- Жатын бөлмені кемінде 9 м², асүйді кемінде 7.2 м², жеке дәретхананы кемінде 1.8 м²,
  жуынатын бөлмені кемінде 3.2 м² және дәліз енін кемінде 1.1 м сақта.
- Алдымен бөлмелерді сыртқы контурға сыйғызатын өлшемдерді таңда; бөлмелердің жалпы
  ауданы үй ауданына тең болуы міндетті емес. Қабырға мен инженерлік аймақтарға резерв қалдыр.
- Дәлізді кіреберіске және барлық негізгі бөлмелерге жанастырып, байланыс графын толықтыр.
"""
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=current_instruction,
                config={"response_mime_type": "application/json"}
            )

            answer = getattr(response, "text", None)
            if not answer:
                raise ValueError("Gemini бос жауап қайтарды.")

            answer = answer.strip()
            answer = re.sub(r"^```(?:json)?\s*", "", answer, flags=re.IGNORECASE)
            answer = re.sub(r"\s*```$", "", answer)
            if not answer.startswith("{"):
                match = re.search(r"\{[\s\S]*\}", answer)
                if not match:
                    raise ValueError("Gemini жауабынан JSON табылмады.")
                answer = match.group(0)

            data = json.loads(answer)
            rooms_data = data.get("rooms") if isinstance(data, dict) else None
            if not isinstance(rooms_data, list) or not rooms_data:
                note = data.get("notes", "") if isinstance(data, dict) else ""
                raise ValueError(note or "Gemini жауабында бөлмелер тізімі жоқ.")

            result = []
            for index, item in enumerate(rooms_data, start=1):
                if not isinstance(item, dict):
                    raise ValueError(f"{index}-бөлменің дерек пішімі қате.")
                name = item.get("name", item.get("Бөлме"))
                length = item.get("length", item.get("Ұзындығы"))
                width = item.get("width", item.get("Ені"))
                if name is None or length is None or width is None:
                    raise ValueError(f"{index}-бөлмеде атауы, ұзындығы немесе ені жоқ.")
                result.append({
                    "Бөлме": str(name).strip(),
                    "Ұзындығы": float(length),
                    "Ені": float(width),
                    "X": 0.0,
                    "Y": 0.0
                })

            # ---------------------------------------------------------
            # ПАЙДАЛАНУШЫ СҰРАНЫСЫНДАҒЫ МІНДЕТТІ БӨЛМЕЛЕРДІ ҚАЛПЫНА КЕЛТІРУ
            # Gemini бөлме түрін шатастырса (мысалы, дәретхананың орнына
            # екінші жуынатын бөлме берсе), нақты талап жоғалмауы керек.
            # ---------------------------------------------------------
            request_l = user_request.lower().replace("ё", "е")

            def has_room(keys):
                return any(any(k in str(r["Бөлме"]).lower() for k in keys) for r in result)

            def add_room(name, length, width):
                result.append({"Бөлме": name, "Ұзындығы": float(length), "Ені": float(width), "X": 0.0, "Y": 0.0})

            # Жатын бөлмелер саны — пайдаланушы көрсеткен санмен бірдей болуы тиіс.
            bedroom_match = re.search(r"(\d+)\s*(?:дана\s*)?жатын\s*бөлме", request_l)
            if bedroom_match:
                expected_bedrooms = int(bedroom_match.group(1))
                current_bedrooms = [r for r in result if any(k in r["Бөлме"].lower() for k in ["жатын", "спальн"])]
                while len(current_bedrooms) < expected_bedrooms:
                    idx = len(current_bedrooms) + 1
                    add_room(f"Жатын бөлме {idx}", 3.6, 3.6)
                    current_bedrooms.append(result[-1])
                if len(current_bedrooms) > expected_bedrooms:
                    keep = 0
                    filtered = []
                    for r in result:
                        if any(k in r["Бөлме"].lower() for k in ["жатын", "спальн"]):
                            keep += 1
                            if keep > expected_bedrooms:
                                continue
                        filtered.append(r)
                    result = filtered
            elif any(k in request_l for k in ["жатын бөлме", "спальн"]) and not has_room(["жатын", "спальн"]):
                add_room("Жатын бөлме 1", 3.6, 3.6)

            # Асүй, жуынатын бөлме және жеке дәретхана — бөлек функциялар.
            if any(k in request_l for k in ["ас үй", "асүй", "кухн"]) and not has_room(["ас үй", "асүй", "кухн"]):
                add_room("Ас үй", 3.0, 3.2)
            if any(k in request_l for k in ["жуынатын бөлме", "ванна", "душ"]) and not has_room(["жуынатын", "ванна", "душ"]):
                add_room("Жуынатын бөлме", 2.0, 2.2)
            if any(k in request_l for k in ["дәретхана", "туалет", "wc"]) and not has_room(["дәретхана", "туалет", "wc"]):
                add_room("Дәретхана", 1.2, 1.5)
            if any(k in request_l for k in ["дәліз", "холл"]) and not has_room(["дәліз", "холл"]):
                add_room("Дәліз", 6.0, 1.5)
            if any(k in request_l for k in ["кіреберіс", "тамбур", "үйге кір"] ) and not has_room(["кіреберіс", "тамбур", "вход"]):
                add_room("Кіреберіс", 2.0, 2.0)

            # Бөлмелердің өлшемін функциясына қарай ықшамдау.
            # ДӘЛІЗГЕ ҰЗЫНДЫҚ/АУДАН ШЕГІ ҚОЙЫЛМАЙДЫ: оның өлшемін AI ұсынады,
            # ал геометриялық тексеріс кіреберіс пен барлық бөлмеге үздіксіз
            # қатынас жасауға жеткілікті екенін тексереді. Дәлізді 1.5 м-ге
            # күштеп кесу немесе ұзындығын 10 м-мен шектеу жасалмайды.
            for r in result:
                name = r["Бөлме"].lower()
                a, b = float(r["Ұзындығы"]), float(r["Ені"])
                if "дәліз" in name or "холл" in name:
                    # Ұзындығы мен ені өзгеріссіз қалады; тек кейінгі
                    # минималды таза ен және байланыс тексерістері қолданылады.
                    pass
                elif "жатын" in name or "спальн" in name:
                    area = a * b
                    if area > 16.0:
                        factor = (16.0 / area) ** 0.5
                        r["Ұзындығы"], r["Ені"] = a * factor, b * factor
                elif "ас үй" in name or "асүй" in name or "кухн" in name:
                    area = a * b
                    if area > 14.0:
                        factor = (14.0 / area) ** 0.5
                        r["Ұзындығы"], r["Ені"] = a * factor, b * factor
                elif any(k in name for k in ["жуынатын", "ванна", "душ", "санузел"]):
                    area = a * b
                    if area > 6.0:
                        factor = (6.0 / area) ** 0.5
                        r["Ұзындығы"], r["Ені"] = a * factor, b * factor
                elif any(k in name for k in ["дәретхана", "туалет", "wc"]):
                    area = a * b
                    if area > 3.0:
                        factor = (3.0 / area) ** 0.5
                        r["Ұзындығы"], r["Ені"] = a * factor, b * factor

            raw_plan = pd.DataFrame(result)
            if raw_plan.empty:
                raise ValueError("Gemini бос бөлме жоспарын жасады.")

            # Маңызды: Gemini берген координаталарға соқыр сенбейміз.
            # Өлшемдер AI-дан, ал нақты орналастыру координаталары геометриялық
            # ядродан алынады. Осылайша бөлменің сыртқы контурдан шығу қатесі түзетіледі.
            plan = place_ai_rooms_inside_footprint(
                raw_plan, house_length, house_width, footprint, notch_width, notch_height
            )
            validate_architectural_plan(plan, house_length, house_width, footprint, notch_width, notch_height)

            # Әр функцияға сай ең төменгі өлшемдер.
            for _, room in plan.iterrows():
                name = str(room["Бөлме"]).lower()
                a, b = float(room["Ұзындығы"]), float(room["Ені"])
                area = a * b
                if "дәліз" in name and min(a, b) < 1.1:
                    raise ValueError("Дәліздің ені кемінде 1.1 м болуы керек.")
                if any(k in name for k in ["дәретхана", "туалет", "wc"]) and not any(
                    k in name for k in ["ванна", "жуын", "душ", "санузел"]
                ):
                    if min(a, b) < 1.1 or area < 1.8:
                        raise ValueError("Жеке дәретхана тым кішкентай; кемінде 1.2×1.5 м шамасын сақта.")
                if any(k in name for k in ["санузел", "жуынатын", "ванна", "душ"]):
                    if min(a, b) < 1.5 or area < 3.2:
                        raise ValueError("Санузел тым кішкентай; кемінде шамамен 1.6×2.0 м жаса.")
                if "жатын" in name and (min(a, b) < 2.7 or area < 9.0):
                    raise ValueError("Жатын бөлме тым кішкентай; кемінде 9 м² және ені 2.7 м болсын.")
                if "ас үй" in name or "асүй" in name:
                    if min(a, b) < 2.4 or area < 7.2:
                        raise ValueError("Асүй тым кішкентай; кемінде шамамен 2.4×3.0 м жаса.")

            # Үй ауданының аз қамтылуы өздігінен қате емес: қабырға,
            # инженерлік/техникалық аймақ және жоспарланбаған резерв болуы мүмкін.
            # Бұрынғы 72% қатаң шегі дұрыс жоспарларды негізсіз қабылдамай тастайтын.
            # Енді бос аумақты өлшеп, тек дәлізге тікелей жалғасатын ірі
            # тікбұрышты бос бөліктерді қосымша холл ретінде белгілейміз.
            house_area = float(house_length) * float(house_width)
            used_area = float((plan["Ұзындығы"] * plan["Ені"]).sum())
            utilization = used_area / house_area if house_area else 0.0
            plan.attrs["utilization"] = utilization
            plan.attrs["unallocated_area"] = max(0.0, house_area - used_area)
            # Қалған аудан автоматты түрде ойдан шығарылған бөлмемен толтырылмайды.
            # Оның орнына нақты бос аймақтар есептеліп, пайдаланушыға диагностикаланады.
            free_rects = find_unallocated_rectangles(plan, house_length, house_width)
            plan.attrs["unallocated_area"] = sum((r[1]-r[0])*(r[3]-r[2]) for r in free_rects)

            # Пайдаланушы нақты сан көрсеткен негізгі бөлмелерді Gemini түсіріп
            # қалдырмағанын тексеру.
            bedroom_request = re.search(
                r"(\d+)\s*(?:дана\s*)?(?:жатын\s*бөлме|спальн)", user_request, re.IGNORECASE
            )
            if bedroom_request:
                expected_bedrooms = int(bedroom_request.group(1))
                actual_bedrooms = sum(
                    "жатын" in str(name).lower() or "спальн" in str(name).lower()
                    for name in plan["Бөлме"]
                )
                if actual_bedrooms != expected_bedrooms:
                    raise ValueError(
                        f"Сұраныста {expected_bedrooms} жатын бөлме бар, "
                        f"ал жоспарда {actual_bedrooms} ғана. Санын дәл сақта."
                    )

            toilet_request = re.search(
                r"(\d+)\s*(?:дана\s*)?(?:дәретхана|туалет|санузел|сан\s*торап)",
                user_request, re.IGNORECASE
            )
            if toilet_request:
                expected_toilets = int(toilet_request.group(1))
                toilet_names = [
                    str(name).lower() for name in plan["Бөлме"]
                    if any(k in str(name).lower() for k in ["дәретхана", "туалет", "санузел"])
                ]
                if len(toilet_names) != expected_toilets:
                    raise ValueError(
                        f"Сұраныста {expected_toilets} санитарлық бөлме сұралды, "
                        f"ал жоспарда {len(toilet_names)} ғана. Санын дәл сақта."
                    )

            # Бөлмелер бір-бірінен алшақ қалмай, ортақ жоспар ретінде байланысуы керек.
            # Қабырға қалыңдығы/есік ойығы үшін 0.25 м жуықтық рұқсат етіледі.
            n = len(plan)
            graph = {i: set() for i in range(n)}
            for i in range(n):
                a = plan.iloc[i]
                for j in range(i + 1, n):
                    b = plan.iloc[j]
                    x_overlap = min(a["X"] + a["Ұзындығы"], b["X"] + b["Ұзындығы"]) - max(a["X"], b["X"])
                    y_overlap = min(a["Y"] + a["Ені"], b["Y"] + b["Ені"]) - max(a["Y"], b["Y"])
                    vertical_near = (
                        abs((a["X"] + a["Ұзындығы"]) - b["X"]) <= 0.25 or
                        abs((b["X"] + b["Ұзындығы"]) - a["X"]) <= 0.25
                    ) and y_overlap >= 0.6
                    horizontal_near = (
                        abs((a["Y"] + a["Ені"]) - b["Y"]) <= 0.25 or
                        abs((b["Y"] + b["Ені"]) - a["Y"]) <= 0.25
                    ) and x_overlap >= 0.6
                    if vertical_near or horizontal_near:
                        graph[i].add(j)
                        graph[j].add(i)

            hall_indices = [
                i for i, name in enumerate(plan["Бөлме"].astype(str).str.lower())
                if "дәліз" in name or "холл" in name
            ]
            if not hall_indices:
                raise ValueError("Жоспарда дәліз/холл жоқ. Кіреберістен тарайтын дәліз қос.")
            # Кіреберіс дәлізге тікелей жанасуы тиіс.
            entrance_indices = [
                i for i, name in enumerate(plan["Бөлме"].astype(str).str.lower())
                if "кіреберіс" in name or "тамбур" in name or "вход" in name
            ]
            if entrance_indices and not any(
                graph[i].intersection(set(hall_indices)) for i in entrance_indices
            ):
                raise ValueError(
                    "Кіреберіс дәлізге тікелей жалғаспаған. Кіреберісті дәлізге жанастыр."
                )

            reachable = set(hall_indices)
            stack = list(hall_indices)
            while stack:
                node = stack.pop()
                for neighbor in graph[node]:
                    if neighbor not in reachable:
                        reachable.add(neighbor)
                        stack.append(neighbor)
            disconnected = [
                str(plan.iloc[i]["Бөлме"])
                for i in range(n) if i not in reachable
            ]
            if disconnected:
                raise ValueError(
                    "Мына бөлмелер дәлізбен геометриялық тұрғыда байланыспаған: "
                    + ", ".join(disconnected)
                    + ". Оларды дәлізге жанастырып қайта орналастыр."
                )

            return plan

        except Exception as error:
            last_error = f"{type(error).__name__}: {error}"

    raise ValueError(
        "Gemini үш рет қайта жоспарлағанымен, жарамды планировка жасай алмады. "
        "Жоспар автоматты түрде қате шаблонмен алмастырылған жоқ. Соңғы қате: "
        + str(last_error)
    )

def generate_plan_with_fallback(prompt, api_key, house_length, house_width, footprint="Тікбұрышты", notch_width=0.0, notch_height=0.0):
    """Gemini қолжетімсіз болса, сол пайдаланушы өлшемімен жергілікті жоспар жасайды."""

    if api_key:
        try:
            ai_plan = generate_ai_rooms(
                prompt, api_key, house_length, house_width, footprint, notch_width, notch_height
            )
            return ai_plan, "Gemini үй жоспарын көрсетілген өлшемдерге сай жасады."
        except Exception as error:
            # Пайдаланушы нақты талап бергенде, оны елемейтін стандартты
            # шаблонды көрсетуге болмайды: қатені ашық хабарлаймыз.
            raise ValueError(
                "Сұранысқа сай архитектуралық жоспар жасалмады. "
                "Бұрынғы жоспар сақталды. Себебі: "
                f"{type(error).__name__}: {error}"
            )

    raise ValueError(
        "GEMINI_API_KEY табылмады. Пайдаланушының жеке сұранысын AI-сіз "
        "дұрыс орындау мүмкін емес. Streamlit Secrets ішіне GEMINI_API_KEY енгізіңіз."
    )


# =====================================================
# 8. ЕСІК ПЕН ТЕРЕЗЕ ДЕРЕКТЕРІ
# =====================================================

WALLS = ["Төменгі", "Жоғарғы", "Сол жақ", "Оң жақ"]


def clean_openings(openings, rooms):
    openings = openings.copy()

    if openings.empty:
        return pd.DataFrame(columns=OPENING_COLUMNS)

    # Бұрынғы жобадан келген есік/терезе жазбаларына жаңа параметрлерді қосу
    if "Ашылуы" not in openings.columns:
        openings["Ашылуы"] = "Ішке"
    if "Ілмек" not in openings.columns:
        openings["Ілмек"] = "Сол жақ"
    for col in OPENING_COLUMNS:
        if col not in openings.columns:
            raise ValueError(f"«{col}» бағаны табылмады.")
    openings["Ашылуы"] = openings["Ашылуы"].fillna("Ішке")
    openings["Ілмек"] = openings["Ілмек"].fillna("Сол жақ")

    for col in ["Қашықтық", "Ені", "Биіктігі"]:
        openings[col] = pd.to_numeric(
            openings[col], errors="coerce"
        )

    if openings[
        ["Қашықтық", "Ені", "Биіктігі"]
    ].isna().any().any():
        raise ValueError("Есік пен терезе өлшемдері сан болуы керек.")

    if not openings["Түрі"].isin(["Есік", "Терезе"]).all():
        raise ValueError("Элемент түрі Есік немесе Терезе болуы керек.")

    if not openings["Қабырға"].isin(WALLS).all():
        raise ValueError("Қабырға атауы дұрыс емес.")

    for _, opening in openings.iterrows():
        room_match = rooms[
            rooms["Бөлме"] == opening["Бөлме"]
        ]

        if room_match.empty:
            raise ValueError(
                f"{opening['Бөлме']} деген бөлме табылмады."
            )

        room = room_match.iloc[0]

        wall_length = (
            float(room["Ұзындығы"])
            if opening["Қабырға"] in ["Төменгі", "Жоғарғы"]
            else float(room["Ені"])
        )

        offset = float(opening["Қашықтық"])
        opening_width = float(opening["Ені"])
        opening_height = float(opening["Биіктігі"])

        if offset < 0 or opening_width <= 0 or opening_height <= 0:
            raise ValueError("Есік пен терезе өлшемдері дұрыс емес.")

        if offset + opening_width > wall_length + 0.001:
            raise ValueError(
                f"{opening['Бөлме']} бөлмесіндегі "
                f"{opening['Түрі']} қабырға шекарасынан шығып тұр."
            )

    return openings.reset_index(drop=True)


def opening_geometry(room, opening):
    x = float(room["X"])
    y = float(room["Y"])
    length = float(room["Ұзындығы"])
    width = float(room["Ені"])

    offset = float(opening["Қашықтық"])
    opening_width = float(opening["Ені"])
    wall = opening["Қабырға"]

    if wall == "Төменгі":
        return (
            (x + offset, y),
            (x + offset + opening_width, y)
        )

    if wall == "Жоғарғы":
        return (
            (x + offset, y + width),
            (x + offset + opening_width, y + width)
        )

    if wall == "Сол жақ":
        return (
            (x, y + offset),
            (x, y + offset + opening_width)
        )

    return (
        (x + length, y + offset),
        (x + length, y + offset + opening_width)
    )


# =====================================================
# 9. 2D ЖОСПАР СЫЗУ
# =====================================================

def create_2d_plot(rooms, openings, house_length=None, house_width=None,
                   external_wall_thickness=0.30, internal_wall_thickness=0.12, footprint="Тікбұрышты", notch_width=0.0, notch_height=0.0):
    room_max_x, room_max_y = get_house_size(rooms)
    max_x = float(house_length) if house_length is not None else room_max_x
    max_y = float(house_width) if house_width is not None else room_max_y

    fig, ax = plt.subplots(figsize=(14, 8))
    # Метрмен берілген қалыңдықты Matplotlib point өлшеміне жуықтап аударамыз.
    # Бұл — 2D көріністегі визуализация; нақты өлшем DXF қабаттарына да беріледі.
    scale_pt = 72.0 * 14.0 / max(max_x, 1.0)
    internal_lw = max(1.2, float(internal_wall_thickness) * scale_pt)
    external_lw = max(2.0, float(external_wall_thickness) * scale_pt)

    # Үйдің сыртқы шекарасы
    if house_length is not None and house_width is not None:
        outer = Polygon(get_footprint_polygon(house_length, house_width, footprint, notch_width, notch_height),
                        closed=True, linewidth=external_lw, edgecolor="#263238",
                        facecolor="none", linestyle="-", zorder=10)
        ax.add_patch(outer)

    for i, room in rooms.iterrows():
        x = float(room["X"])
        y = float(room["Y"])
        length = float(room["Ұзындығы"])
        width = float(room["Ені"])

        rect = patches.Rectangle(
            (x, y),
            length,
            width,
            linewidth=internal_lw,
            edgecolor="#263238",
            facecolor=COLORS[i % len(COLORS)]
        )

        ax.add_patch(rect)

        ax.text(
            x + length / 2,
            y + width / 2,
            f"{room['Бөлме']}\n{length:.1f} × {width:.1f} м",
            ha="center",
            va="center",
            fontsize=8
        )

    if not openings.empty:
        for _, opening in openings.iterrows():
            room_match = rooms[rooms["Бөлме"] == opening["Бөлме"]]
            if room_match.empty:
                continue
            room = room_match.iloc[0]
            p1, p2 = opening_geometry(room, opening)
            color = "#159447" if opening["Түрі"] == "Есік" else "#087CC1"
            ax.plot([p1[0], p2[0]], [p1[1], p2[1]], color="white", linewidth=7, zorder=5)
            ax.plot([p1[0], p2[0]], [p1[1], p2[1]], color=color, linewidth=3.5, zorder=6)
            if opening["Түрі"] == "Терезе":
                # Терезенің екі параллель сызығы
                dx, dy = p2[0]-p1[0], p2[1]-p1[1]
                norm = math.hypot(dx, dy) or 1
                off = 0.10
                nx, ny = -dy/norm*off, dx/norm*off
                ax.plot([p1[0]+nx,p2[0]+nx],[p1[1]+ny,p2[1]+ny],color=color,linewidth=1.4,zorder=7)
                ax.plot([p1[0]-nx,p2[0]-nx],[p1[1]-ny,p2[1]-ny],color=color,linewidth=1.4,zorder=7)
            else:
                # Есіктің ашылу бағыты мен ілмек жағы
                hinge = p1 if str(opening.get("Ілмек", "Сол жақ")) == "Сол жақ" else p2
                leaf_end = p2 if hinge == p1 else p1
                swing_sign = 1 if str(opening.get("Ашылуы", "Ішке")) == "Ішке" else -1
                vx, vy = leaf_end[0]-hinge[0], leaf_end[1]-hinge[1]
                if opening["Қабырға"] in ["Төменгі", "Жоғарғы"]:
                    side = 1 if opening["Қабырға"] == "Төменгі" else -1
                    cy = hinge[1] + side*swing_sign*float(opening["Ені"])
                    cx = hinge[0] if abs(vx) < 1e-9 else hinge[0]
                    ax.plot([hinge[0], hinge[0]+vx],[hinge[1], hinge[1]],color=color,linewidth=1.8,zorder=7)
                    theta1,theta2 = (0,90) if (side*swing_sign)>0 else (270,360)
                    ax.add_patch(Arc((hinge[0],hinge[1]),2*float(opening["Ені"]),2*float(opening["Ені"]),angle=0,theta1=theta1,theta2=theta2,color=color,linewidth=1.2,zorder=7))
                else:
                    side = 1 if opening["Қабырға"] == "Оң жақ" else -1
                    ax.plot([hinge[0],hinge[0]],[hinge[1],hinge[1]+vy],color=color,linewidth=1.8,zorder=7)
                    theta1,theta2 = (0,90) if side*swing_sign>0 else (180,270)
                    ax.add_patch(Arc((hinge[0],hinge[1]),2*float(opening["Ені"]),2*float(opening["Ені"]),angle=0,theta1=theta1,theta2=theta2,color=color,linewidth=1.2,zorder=7))
            ax.text((p1[0]+p2[0])/2,(p1[1]+p2[1])/2, "Е" if opening["Түрі"]=="Есік" else "Т", color=color,fontsize=7,ha="center",va="bottom",zorder=8)

    ax.set_xlim(-0.5, max_x + 0.5)
    ax.set_ylim(-0.5, max_y + 0.5)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("Ұзындығы — метр")
    ax.set_ylabel("Ені — метр")
    ax.set_title("PlanAI — үйдің 2D жоспары (қызыл үзік сызық — сыртқы шекара)")
    ax.grid(True, alpha=0.2)

    return fig


# =====================================================
# 10. 3D ЖОСПАР СЫЗУ
# =====================================================

def create_3d_plot(rooms, house_length=None, house_width=None,
                   external_wall_thickness=0.30, internal_wall_thickness=0.12, footprint="Тікбұрышты", notch_width=0.0, notch_height=0.0):
    fig = go.Figure()
    wall_height = 2.8
    external_line_width = max(3, min(14, round(float(external_wall_thickness) * 24)))
    internal_line_width = max(2, min(10, round(float(internal_wall_thickness) * 30)))

    # Үйдің сыртқы көлемдік шекарасы
    if house_length is not None and house_width is not None:
        poly = get_footprint_polygon(house_length, house_width, footprint, notch_width, notch_height)
        envelope_edges = []
        for i, (x0, y0) in enumerate(poly):
            x1, y1 = poly[(i + 1) % len(poly)]
            envelope_edges.extend([((x0, y0, 0), (x1, y1, 0)),
                                   ((x0, y0, wall_height), (x1, y1, wall_height)),
                                   ((x0, y0, 0), (x0, y0, wall_height))])
        for point_a, point_b in envelope_edges:
            fig.add_trace(go.Scatter3d(
                x=[point_a[0], point_b[0]],
                y=[point_a[1], point_b[1]],
                z=[point_a[2], point_b[2]],
                mode="lines",
                line=dict(color="#263238", width=external_line_width),
                showlegend=False,
                hoverinfo="skip"
            ))

    for _, room in rooms.iterrows():
        x = float(room["X"])
        y = float(room["Y"])
        length = float(room["Ұзындығы"])
        width = float(room["Ені"])

        x2 = x + length
        y2 = y + width

        corners = [
            (x, y, 0),
            (x2, y, 0),
            (x2, y2, 0),
            (x, y2, 0),
            (x, y, wall_height),
            (x2, y, wall_height),
            (x2, y2, wall_height),
            (x, y2, wall_height)
        ]

        edges = [
            (0, 1), (1, 2), (2, 3), (3, 0),
            (4, 5), (5, 6), (6, 7), (7, 4),
            (0, 4), (1, 5), (2, 6), (3, 7)
        ]

        for a, b in edges:
            fig.add_trace(go.Scatter3d(
                x=[corners[a][0], corners[b][0]],
                y=[corners[a][1], corners[b][1]],
                z=[corners[a][2], corners[b][2]],
                mode="lines",
                line=dict(color="#263238", width=internal_line_width),
                showlegend=False,
                hoverinfo="skip"
            ))

        fig.add_trace(go.Scatter3d(
            x=[x + length / 2],
            y=[y + width / 2],
            z=[wall_height + 0.15],
            mode="text",
            text=[room["Бөлме"]],
            showlegend=False
        ))

    fig.update_layout(
        title="PlanAI — 3D үй жоспары",
        scene=dict(
            xaxis_title="Ұзындығы (м)",
            yaxis_title="Ені (м)",
            zaxis_title="Биіктігі (м)",
            aspectmode="data"
        ),
        height=650,
        margin=dict(l=0, r=0, b=0, t=50)
    )

    return fig# =====================================================
# 11. ПАЙДАЛАНУШЫНЫҢ БАСТАПҚЫ ТАПСЫРМАСЫ
# =====================================================

st.divider()
st.subheader("📝 1. Жобаланатын бөлмелерді өзіңіз енгізіңіз")
st.caption(
    "Бастапқы бөлмелер автоматты түрде берілмейді. Төмендегі кестеге өзіңізге қажет "
    "бөлмелерді қосыңыз немесе оң жақтағы мәтін өрісінде еркін сипаттаңыз. "
    "Бөлме өлшемін бос қалдырсаңыз, AI бөлменің қызметіне қарай ұсыныс жасайды."
)

requirements_editor = st.data_editor(
    st.session_state.room_requirements,
    num_rows="dynamic",
    use_container_width=True,
    key="room_requirements_editor",
    column_config={
        "Бөлме атауы": st.column_config.TextColumn("Бөлме атауы", required=True),
        "Саны": st.column_config.NumberColumn("Саны", min_value=1, max_value=20, step=1),
        "Қалаған ауданы (м²)": st.column_config.NumberColumn("Қалаған ауданы (м²)", min_value=0.0, max_value=500.0, step=0.5),
        "Қосымша талап": st.column_config.TextColumn("Қосымша талап")
    }
)

# =====================================================
# 11. SIDEBAR — GEMINI БАПТАУЛАРЫ
# =====================================================

st.sidebar.header("⚙️ Жоба параметрлері")
st.sidebar.subheader("🤖 Gemini AI")

try:
    api_key = st.secrets.get("GEMINI_API_KEY")
    if api_key:
        api_key = str(api_key).strip()
except Exception:
    api_key = None

st.sidebar.subheader("📏 Үйдің сыртқы өлшемдері")

if "house_length" not in st.session_state:
    st.session_state.house_length = 20.0
if "house_width" not in st.session_state:
    st.session_state.house_width = 10.0

dim_col1, dim_col2 = st.sidebar.columns(2)
with dim_col1:
    house_length = st.number_input(
        "Ұзындығы (м)", min_value=1.0, max_value=100.0,
        value=float(st.session_state.house_length), step=0.5,
        key="house_length_input"
    )
with dim_col2:
    house_width = st.number_input(
        "Ені (м)", min_value=1.0, max_value=100.0,
        value=float(st.session_state.house_width), step=0.5,
        key="house_width_input"
    )

st.session_state.house_length = float(house_length)
st.session_state.house_width = float(house_width)

st.sidebar.subheader("📐 Үй контуры")
footprint = st.sidebar.selectbox("Үй пішіні", ["Тікбұрышты", "L-тәрізді"], key="footprint_type")
notch_width, notch_height = 0.0, 0.0
if footprint == "L-тәрізді":
    notch_c1, notch_c2 = st.sidebar.columns(2)
    with notch_c1:
        notch_width = st.number_input("L ойығының ені (м)", min_value=0.5, max_value=max(0.5, float(house_length)-0.5), value=min(3.0, max(0.5, float(house_length)/3)), step=0.5, key="notch_width")
    with notch_c2:
        notch_height = st.number_input("L ойығының тереңдігі (м)", min_value=0.5, max_value=max(0.5, float(house_width)-0.5), value=min(3.0, max(0.5, float(house_width)/3)), step=0.5, key="notch_height")
    st.sidebar.caption("L ойығы сыртқы контурдың жоғарғы оң жақ бұрышынан алынады.")

st.sidebar.subheader("🧱 Қабырға қалыңдығы")
if "external_wall_thickness" not in st.session_state:
    st.session_state.external_wall_thickness = 0.30
if "internal_wall_thickness" not in st.session_state:
    st.session_state.internal_wall_thickness = 0.12

external_wall_thickness = st.sidebar.number_input(
    "Сыртқы қабырға қалыңдығы (м)", min_value=0.10, max_value=0.80,
    value=float(st.session_state.external_wall_thickness), step=0.01,
    format="%.2f", key="external_wall_thickness_input",
    help="Мысалы: 0.30 м = 300 мм"
)
internal_wall_thickness = st.sidebar.number_input(
    "Ішкі қабырға қалыңдығы (м)", min_value=0.08, max_value=0.40,
    value=float(st.session_state.internal_wall_thickness), step=0.01,
    format="%.2f", key="internal_wall_thickness_input",
    help="Мысалы: 0.12 м = 120 мм"
)
st.session_state.external_wall_thickness = float(external_wall_thickness)
st.session_state.internal_wall_thickness = float(internal_wall_thickness)
st.sidebar.caption(
    f"Сыртқы: {external_wall_thickness*1000:.0f} мм · "
    f"Ішкі: {internal_wall_thickness*1000:.0f} мм"
)

ai_prompt = st.sidebar.text_area(
    "🤖 AI-ға архитектуралық тапсырма",
    value="",
    placeholder=(
        "Мысалы: 150 м² бір қабатты үй. 2 жатын бөлме, қонақ бөлме, "
        "ас үй, 2 дәретхана болсын. Кіреберіс орталық дәлізге қосылсын; "
        "дәліз барлық бөлмелерге ыңғайлы жол ашсын. Ас үй қонақ бөлмеге жақын болсын..."
    ),
    height=170,
    help="Бөлмелер саны, үй ішіндегі байланыс, кіреберіс бағыты, жарық, сақтау орны және өзге талаптарды еркін жазыңыз."
)

# Кестедегі бөлме талаптарын AI-ға түсінікті мәтінге айналдыру.
requirement_lines = []
for _, req in requirements_editor.iterrows():
    room_name = str(req.get("Бөлме атауы", "")).strip()
    if not room_name or room_name.lower() == "nan":
        continue
    count = req.get("Саны", 1)
    area = req.get("Қалаған ауданы (м²)", None)
    extra = str(req.get("Қосымша талап", "")).strip()
    line = f"- {room_name}: саны {int(count) if pd.notna(count) else 1}"
    if pd.notna(area) and float(area) > 0:
        line += f", қалаған ауданы {float(area):g} м²"
    if extra and extra.lower() != "nan":
        line += f", қосымша талап: {extra}"
    requirement_lines.append(line)

combined_ai_prompt = ai_prompt.strip()
if requirement_lines:
    combined_ai_prompt += "\n\nПАЙДАЛАНУШЫ ЕНГІЗГЕН БӨЛМЕЛЕР ТІЗІМІ:\n" + "\n".join(requirement_lines)

# Сұраныс мәтінінде нақты габарит болса, ол sidebar өлшемдерінен басым болады.
request_length, request_width, dimensions_from_prompt = extract_house_dimensions(
    combined_ai_prompt, house_length, house_width
)
if dimensions_from_prompt:
    house_length, house_width = request_length, request_width
    st.sidebar.info(
        f"Сұраныстан анықталған үй өлшемі: {house_length:g} × {house_width:g} м. "
        "Бұл өлшемдер сол жақ панельдегі мәндерден басым қолданылады."
    )

if st.sidebar.button(
    "✨ AI арқылы үй жобасын жасау",
    use_container_width=True
):
    with st.spinner("Үй жоспары дайындалып жатыр..."):
        try:
            if not combined_ai_prompt.strip():
                raise ValueError("Алдымен бөлме кестесіне кемінде бір бөлме қосыңыз немесе AI тапсырмасы өрісіне талаптарыңызды жазыңыз.")
            st.session_state.room_requirements = requirements_editor.copy()
            new_plan, message = generate_plan_with_fallback(
                combined_ai_prompt, api_key, house_length, house_width, footprint, notch_width, notch_height
            )
            st.session_state.rooms = new_plan
            st.session_state.openings = pd.DataFrame(
                columns=OPENING_COLUMNS
            )
            st.session_state.ai_message = message
            st.session_state.version += 1
            st.rerun()
        except Exception as error:
            st.sidebar.error(f"Жоспар жасау қатесі: {error}")


if st.session_state.ai_message:
    st.info(st.session_state.ai_message)


# =====================================================
# 12. AI-СІЗ ШАБЛОН ЖОСПАР ЖАСАУ АЛЫП ТАСТАЛДЫ
# =====================================================
# Пайдаланушы нақты тапсырма енгізбесе, жүйе ойдан бөлмелер қоспайды.

# =====================================================
# 13. БӨЛМЕ ӨЛШЕМДЕРІН ӨҢДЕУ
# =====================================================

st.divider()
st.subheader("📐 1. Бөлме өлшемдері мен координаталары")

st.write(
    "AI жоспар жасағаннан кейін бөлмелердің өлшемі мен координаталарын өңдеңіз. "
    "Жоспар әлі жасалмаса, кесте бос тұрады; қажет болса осы жерден қолмен де бөлме қоса аласыз."
)

if st.session_state.rooms.empty:
    st.info("Әзірге бөлмелер енгізілген жоқ. Бөлмелерді жоғарыдағы тапсырма кестесіне қосып, AI арқылы жоспар жасаңыз немесе төмендегі бос кестеге қолмен енгізіңіз.")

edited_rooms = st.data_editor(
    st.session_state.rooms,
    num_rows="dynamic",
    use_container_width=True,
    key=f"rooms_editor_{st.session_state.version}",
    column_config={
        "Бөлме": st.column_config.TextColumn(
            "Бөлме атауы",
            required=True
        ),
        "Ұзындығы": st.column_config.NumberColumn(
            "Ұзындығы (м)",
            min_value=0.1,
            max_value=100.0,
            step=0.1
        ),
        "Ені": st.column_config.NumberColumn(
            "Ені (м)",
            min_value=0.1,
            max_value=100.0,
            step=0.1
        ),
        "X": st.column_config.NumberColumn(
            "X координатасы (м)",
            min_value=0.0,
            step=0.1
        ),
        "Y": st.column_config.NumberColumn(
            "Y координатасы (м)",
            min_value=0.0,
            step=0.1
        )
    }
)

save_col, reset_col = st.columns(2)

with save_col:
    if st.button(
        "💾 Бөлмелерді сақтау",
        use_container_width=True
    ):
        try:
            st.session_state.rooms = clean_rooms(edited_rooms)
            st.session_state.version += 1
            st.success("Бөлме өзгерістері сақталды.")
            st.rerun()
        except Exception as e:
            st.error(f"Сақтау қатесі: {e}")

with reset_col:
    if st.button(
        "🗑️ Бөлмелерді тазарту",
        use_container_width=True
    ):
        st.session_state.rooms = pd.DataFrame(columns=ROOM_COLUMNS)
        st.session_state.room_requirements = pd.DataFrame(columns=ROOM_REQUIREMENT_COLUMNS)
        st.session_state.openings = pd.DataFrame(columns=OPENING_COLUMNS)
        st.session_state.ai_message = ""
        st.session_state.version += 1
        st.rerun()


st.subheader("🖱️ 2D редактор — бөлмені тінтуірмен сүйреп жылжыту")
st.caption("Бөлменің ортасынан ұстап сүйреңіз. Өлшемі мен бағыты өзгермейді. Сақтағанда үй шекарасы және қабаттасу тексеріледі.")

try:
    drag_rooms = clean_rooms(st.session_state.rooms).reset_index(drop=True)
    # Canvas өлшемі ықшам әрі пропорциясы үй өлшеміне сай.
    canvas_w, canvas_h = 950, 600
    pad_x, pad_y = 35, 35
    px_per_m = min(
        (canvas_w - 2 * pad_x) / max(float(house_length), 0.1),
        (canvas_h - 2 * pad_y) / max(float(house_width), 0.1)
    )
    plan_w = float(house_length) * px_per_m
    plan_h = float(house_width) * px_per_m
    offset_x = (canvas_w - plan_w) / 2
    offset_y = (canvas_h - plan_h) / 2
    drag_colors = ["#D8EAF5", "#FCE4D6", "#E2F0D9", "#FFF2CC", "#E4DFEC",
                   "#DDEBF7", "#F4CCCC", "#D9EAD3", "#FCE5CD"]
    drag_objects = []
    room_pixel_sizes = []

    for room_i, room in drag_rooms.iterrows():
        rw = float(room["Ұзындығы"]) * px_per_m
        rh = float(room["Ені"]) * px_per_m
        cx = offset_x + (float(room["X"]) + float(room["Ұзындығы"]) / 2) * px_per_m
        cy = canvas_h - offset_y - (float(room["Y"]) + float(room["Ені"]) / 2) * px_per_m
        room_pixel_sizes.append((rw, rh))
        # Fabric Group координаталары орталыққа негізделген: ішкі объектілер
        # топ ортасына қатысты теріс/оң координаталармен беріледі.
        drag_objects.append({
            "type": "group",
            "left": cx, "top": cy, "width": rw, "height": rh,
            "originX": "center", "originY": "center",
            "scaleX": 1, "scaleY": 1, "angle": 0,
            "hasControls": False, "hasBorders": True,
            "lockScalingX": True, "lockScalingY": True,
            "lockRotation": True, "selectable": True, "evented": True,
            "objects": [
                {
                    "type": "rect", "left": -rw / 2, "top": -rh / 2,
                    "width": rw, "height": rh,
                    "originX": "left", "originY": "top",
                    "fill": drag_colors[room_i % len(drag_colors)],
                    "opacity": 0.92, "stroke": "#263238", "strokeWidth": 2,
                    "strokeUniform": True, "selectable": False, "evented": False
                },
                {
                    "type": "textbox", "left": -rw / 2 + 6,
                    "top": -22, "width": max(30, rw - 12), "height": 44,
                    "text": f"{room['Бөлме']}\n{float(room['Ұзындығы']):.1f} × {float(room['Ені']):.1f} м",
                    "fontSize": 14, "textAlign": "center", "originX": "left",
                    "fill": "#263238", "editable": False,
                    "selectable": False, "evented": False
                }
            ]
        })

    initial_drawing = {"version": "4.4.0", "objects": drag_objects}
    drag_result = st_canvas(
        fill_color="rgba(0,0,0,0)", stroke_width=2,
        stroke_color="#263238", background_color="#FFFFFF",
        height=canvas_h, width=canvas_w,
        drawing_mode="transform", initial_drawing=initial_drawing,
        display_toolbar=False, update_streamlit=True,
        key=f"room_drag_canvas_{st.session_state.version}"
    )
    st.caption("Тек бөлменің орнын ауыстырыңыз. Бөлмені созу және бұру бұғатталған.")

    if st.button("💾 Сүйреп жылжытылған бөлмелерді сақтау", type="primary",
                 use_container_width=True, key=f"save_drag_rooms_{st.session_state.version}"):
        try:
            canvas_data = drag_result.json_data if drag_result else None
            canvas_objs = [o for o in (canvas_data or {}).get("objects", []) if o.get("type") == "group"]
            if len(canvas_objs) != len(drag_rooms):
                raise ValueError("Барлық бөлме табылмады. Редакторды жаңартып, қайта жылжытыңыз.")

            candidate = drag_rooms.copy()
            for obj_i, obj in enumerate(canvas_objs):
                rw, rh = room_pixel_sizes[obj_i]
                cx = float(obj.get("left", 0))
                cy = float(obj.get("top", 0))
                candidate.at[obj_i, "X"] = round((cx - rw / 2 - offset_x) / px_per_m, 3)
                candidate.at[obj_i, "Y"] = round((canvas_h - offset_y - cy - rh / 2) / px_per_m, 3)

            for _, rr in candidate.iterrows():
                if (rr["X"] < -0.001 or rr["Y"] < -0.001 or
                    rr["X"] + rr["Ұзындығы"] > house_length + 0.001 or
                    rr["Y"] + rr["Ені"] > house_width + 0.001):
                    raise ValueError(f"«{rr['Бөлме']}» үйдің сыртқы шекарасынан шығып кетті.")
            overlaps = check_collisions(candidate)
            if overlaps:
                raise ValueError("Бөлмелер қабаттасады: " + "; ".join(overlaps))

            st.session_state.rooms = clean_rooms(candidate)
            st.session_state.version += 1
            st.success("Бөлмелердің жаңа орындары сақталды.")
            st.rerun()
        except Exception as drag_error:
            st.error(f"Жылжыту сақталмады: {drag_error}")
except ImportError:
    st.warning("Тінтуірмен сүйреу модулі орнатылмаған. requirements.txt ішіне streamlit-drawable-canvas==0.9.3 қосыңыз.")

st.subheader("🖱️ Бөлмені қолмен жылжыту")
st.caption("Бөлмені таңда да, X және Y координаталарын өзгерт. Бөлме мен оған бекітілген есік-терезелер бірге жылжиды.")
move_room_names = st.session_state.rooms["Бөлме"].tolist() if not st.session_state.rooms.empty else []
if move_room_names:
    move_room_name = st.selectbox("Жылжытылатын бөлме", move_room_names, key=f"move_room_select_{st.session_state.version}")
    move_room_row = st.session_state.rooms[st.session_state.rooms["Бөлме"] == move_room_name].iloc[0]
    room_c1, room_c2 = st.columns(2)
    with room_c1:
        new_room_x = st.number_input("Жаңа X координатасы (м)", min_value=0.0, max_value=max(0.0, float(house_length) - float(move_room_row["Ұзындығы"])), value=min(float(move_room_row["X"]), max(0.0, float(house_length) - float(move_room_row["Ұзындығы"]))), step=0.1, key=f"move_room_x_{st.session_state.version}_{move_room_name}")
    with room_c2:
        new_room_y = st.number_input("Жаңа Y координатасы (м)", min_value=0.0, max_value=max(0.0, float(house_width) - float(move_room_row["Ені"])), value=min(float(move_room_row["Y"]), max(0.0, float(house_width) - float(move_room_row["Ені"]))), step=0.1, key=f"move_room_y_{st.session_state.version}_{move_room_name}")
    if st.button("↔️ Бөлменің орнын сақтау", key=f"apply_room_move_{st.session_state.version}", type="primary"):
        moved_rooms = st.session_state.rooms.copy()
        room_idx = moved_rooms.index[moved_rooms["Бөлме"] == move_room_name][0]
        moved_rooms.at[room_idx, "X"] = float(new_room_x)
        moved_rooms.at[room_idx, "Y"] = float(new_room_y)
        try:
            st.session_state.rooms = clean_rooms(moved_rooms)
            st.session_state.version += 1
            st.success("Бөлме жаңа координатаға жылжытылды. Оған бекітілген есік пен терезелер қабырғада бірге қалады.")
            st.rerun()
        except Exception as e:
            st.error(f"Бөлмені жылжыту қатесі: {e}")


# =====================================================
# 14. БӨЛМЕЛЕРДІ АВТОМАТТЫ ТҮЙІСТІРУ
# =====================================================

st.subheader("🧲 2. Бөлмелерді автоматты туралау")

st.write(
    "Бұл функция бөлмелерді 10 см торға туралап, "
    "жақын қабырғаларын түйістіруге тырысады. "
    "Өлшемдерін өзгертпейді."
)

if st.button(
    "🧲 Бөлмелерді автоматты түйістіру",
    use_container_width=True
):
    try:
        before_align = clean_rooms(st.session_state.rooms).reset_index(drop=True)
        aligned = snap_rooms(
            before_align,
            grid=0.1,
            tolerance=0.35,
            house_length=house_length,
            house_width=house_width
        )

        # Өзгеріс тек координаталарда болады; бөлме өлшемдері мен атаулары сақталады.
        moved_count = 0
        for i in range(min(len(before_align), len(aligned))):
            if (abs(float(before_align.at[i, "X"]) - float(aligned.at[i, "X"])) > 0.001
                or abs(float(before_align.at[i, "Y"]) - float(aligned.at[i, "Y"])) > 0.001):
                moved_count += 1

        st.session_state.rooms = clean_rooms(aligned)
        st.session_state.version += 1
        st.success(
            f"Туралау аяқталды. {moved_count} бөлменің орны аздап түзетілді. "
            "Бөлме өлшемдері өзгерген жоқ; бастапқы орналасу барынша сақталды."
        )
        st.rerun()

    except Exception as e:
        st.error(f"Туралау қатесі: {e}")


# =====================================================
# 15. ЕСІК ПЕН ТЕРЕЗЕ РЕДАКТОРЫ — ДАЙЫН ҮЛГІ + ҚАСИЕТТЕР
# =====================================================

st.divider()
st.subheader("🚪 3. Интерактивті есік пен терезе редакторы")
st.caption("Дайын үлгіні таңда, бөлмені және қабырғаны көрсет. Орналасуы 2D жоспарда бірден белгіленеді.")

current_rooms = clean_rooms(st.session_state.rooms)
room_names = current_rooms["Бөлме"].tolist()

if not room_names:
    st.warning("Алдымен бөлме қос.")
else:
    with st.container(border=True):
        st.markdown("**1. Элемент кітапханасы**")
        c1, c2 = st.columns(2)
        with c1:
            element_template = st.selectbox(
                "Дайын үлгі",
                ["🚪 Бір қанатты есік — 900 мм", "🚪 Кең есік — 1200 мм", "🚪 Қос қанатты есік — 1600 мм", "🪟 Бір бөлікті терезе — 1200 мм", "🪟 Кең терезе — 1800 мм", "🪟 Үш бөлікті терезе — 2400 мм", "Өз өлшемім"]
            )
        with c2:
            if element_template == "Өз өлшемім":
                opening_type = st.selectbox("Элемент түрі", ["Есік", "Терезе"], key="custom_opening_type")
            else:
                opening_type = "Есік" if "есік" in element_template.lower() else "Терезе"
                st.info("Есік" if opening_type == "Есік" else "Терезе")

        template_widths = {
            "🚪 Бір қанатты есік — 900 мм": 0.9,
            "🚪 Кең есік — 1200 мм": 1.2,
            "🚪 Қос қанатты есік — 1600 мм": 1.6,
            "🪟 Бір бөлікті терезе — 1200 мм": 1.2,
            "🪟 Кең терезе — 1800 мм": 1.8,
            "🪟 Үш бөлікті терезе — 2400 мм": 2.4
        }
        default_width = template_widths.get(element_template, 0.9 if opening_type == "Есік" else 1.2)

        c3, c4, c5 = st.columns(3)
        with c3:
            selected_room = st.selectbox("2. Бөлме", room_names, key="opening_room_select")
        room_data = current_rooms[current_rooms["Бөлме"] == selected_room].iloc[0]
        with c4:
            selected_wall = st.selectbox("3. Қабырға", WALLS, key="opening_wall_select")
        wall_length = float(room_data["Ұзындығы"] if selected_wall in ["Төменгі", "Жоғарғы"] else room_data["Ені"])
        max_width = max(0.1, wall_length)
        with c5:
            opening_width = st.number_input("Ені (м)", min_value=0.1, max_value=max_width, value=min(default_width,max_width), step=0.1, key=f"opening_width_editor_{element_template}")

        c6, c7, c8 = st.columns(3)
        with c6:
            opening_height = st.number_input("Биіктігі (м)", min_value=0.1, max_value=4.0, value=2.1 if opening_type=="Есік" else 1.2, step=0.1, key=f"opening_height_editor_{element_template}")
        with c7:
            max_offset = max(0.0, wall_length-float(opening_width))
            opening_offset = st.number_input("Қабырға басынан қашықтық (м)", min_value=0.0, max_value=max_offset, value=min(0.5,max_offset), step=0.1, key="opening_offset_editor")
        with c8:
            if opening_type == "Есік":
                opening_swing = st.selectbox("Ашылу бағыты", ["Ішке", "Сыртқа"], key="opening_swing_editor")
                hinge_side = st.selectbox("Ілмек жағы", ["Сол жақ", "Оң жақ"], key="opening_hinge_editor")
            else:
                opening_swing = "—"
                hinge_side = "—"
                st.caption("Терезе: екі сызықпен белгіленеді")

        if st.button("➕ Жоспарға орналастыру", type="primary", use_container_width=True):
            new_opening = pd.DataFrame([{
                "Түрі": opening_type, "Бөлме": selected_room, "Қабырға": selected_wall,
                "Қашықтық": opening_offset, "Ені": opening_width, "Биіктігі": opening_height,
                "Ашылуы": opening_swing, "Ілмек": hinge_side
            }])
            try:
                combined = pd.concat([st.session_state.openings, new_opening], ignore_index=True)
                st.session_state.openings = clean_openings(combined, current_rooms)
                st.session_state.version += 1
                st.success(f"{opening_type} жоспарға орналастырылды.")
                st.rerun()
            except Exception as e:
                st.error(f"Орналастыру қатесі: {e}")

# 16. ЕСІК ПЕН ТЕРЕЗЕНІ ҚАБЫРҒА БОЙЫМЕН ҚОЛМЕН ЖЫЛЖЫТУ
# =====================================================

st.subheader("↔️ Есікті қабырға бойымен қолмен жылжыту")
st.caption(
    "Есікті таңда да, сырғытпамен қабырға бойындағы орнын өзгерт. "
    "Есік тек таңдалған қабырғаның бойымен қозғалады; қабырғадан шығып кетпейді."
)

door_rows = st.session_state.openings[
    st.session_state.openings["Түрі"] == "Есік"
] if not st.session_state.openings.empty else pd.DataFrame(columns=OPENING_COLUMNS)

if door_rows.empty:
    st.info("Алдымен есік қос. Содан кейін оны қабырға бойымен жылжыта аласың.")
else:
    door_options = {
        int(idx): (
            f"{row['Бөлме']} — {row['Қабырға']} қабырға, "
            f"есік {float(row['Ені']):.2f} м (№{int(idx)+1})"
        )
        for idx, row in door_rows.iterrows()
    }
    selected_door_idx = st.selectbox(
        "Жылжытылатын есік",
        options=list(door_options.keys()),
        format_func=lambda idx: door_options[idx],
        key=f"move_door_select_{st.session_state.version}"
    )
    selected_door = st.session_state.openings.loc[selected_door_idx]
    selected_room_row = current_rooms[
        current_rooms["Бөлме"] == selected_door["Бөлме"]
    ].iloc[0]
    selected_wall_length = float(
        selected_room_row["Ұзындығы"]
        if selected_door["Қабырға"] in ["Төменгі", "Жоғарғы"]
        else selected_room_row["Ені"]
    )
    max_door_offset = max(
        0.0, selected_wall_length - float(selected_door["Ені"])
    )
    current_door_offset = min(
        max(0.0, float(selected_door["Қашықтық"])), max_door_offset
    )
    moved_offset = st.slider(
        "Қабырға басынан есіктің басталуына дейінгі қашықтық (м)",
        min_value=0.0,
        max_value=float(max_door_offset),
        value=float(current_door_offset),
        step=0.05,
        key=f"move_door_slider_{st.session_state.version}_{selected_door_idx}"
    )
    st.caption(
        f"Қабырға ұзындығы: {selected_wall_length:.2f} м · "
        f"Есіктің ені: {float(selected_door['Ені']):.2f} м · "
        f"Рұқсат етілген жылжу аралығы: 0–{max_door_offset:.2f} м"
    )
    if st.button("↔️ Есіктің орнын сақтау", type="primary", key=f"apply_door_move_{st.session_state.version}"):
        moved_openings = st.session_state.openings.copy()
        moved_openings.at[selected_door_idx, "Қашықтық"] = float(moved_offset)
        try:
            st.session_state.openings = clean_openings(
                moved_openings, current_rooms
            )
            st.session_state.version += 1
            st.success("Есік қабырға бойымен жаңа орынға жылжытылды.")
            st.rerun()
        except Exception as e:
            st.error(f"Есікті жылжыту қатесі: {e}")


# 16B. ТЕРЕЗЕНІ ҚАБЫРҒА БОЙЫМЕН ҚОЛМЕН ЖЫЛЖЫТУ
st.subheader("🪟 Терезені қабырға бойымен қолмен жылжыту")
st.caption("Терезені таңда да, сырғытпамен қабырға бойындағы орнын өзгерт. Терезе қабырғаның шетінен шықпайды.")
window_rows = st.session_state.openings[st.session_state.openings["Түрі"] == "Терезе"] if not st.session_state.openings.empty else pd.DataFrame(columns=OPENING_COLUMNS)
if window_rows.empty:
    st.info("Алдымен терезе қос. Содан кейін оны қабырға бойымен жылжыта аласың.")
else:
    window_options = {int(idx): f"{row['Бөлме']} — {row['Қабырға']} қабырға, терезе {float(row['Ені']):.2f} м (№{int(idx)+1})" for idx, row in window_rows.iterrows()}
    selected_window_idx = st.selectbox("Жылжытылатын терезе", options=list(window_options.keys()), format_func=lambda idx: window_options[idx], key=f"move_window_select_{st.session_state.version}")
    selected_window = st.session_state.openings.loc[selected_window_idx]
    window_room_match = current_rooms[current_rooms["Бөлме"] == selected_window["Бөлме"]]
    if not window_room_match.empty:
        window_room = window_room_match.iloc[0]
        window_wall_length = float(window_room["Ұзындығы"] if selected_window["Қабырға"] in ["Төменгі", "Жоғарғы"] else window_room["Ені"])
        max_window_offset = max(0.0, window_wall_length - float(selected_window["Ені"]))
        current_window_offset = min(max(0.0, float(selected_window["Қашықтық"])), max_window_offset)
        moved_window_offset = st.slider("Қабырға басынан терезенің басталуына дейінгі қашықтық (м)", min_value=0.0, max_value=float(max_window_offset), value=float(current_window_offset), step=0.05, key=f"move_window_slider_{st.session_state.version}_{selected_window_idx}")
        st.caption(f"Қабырға ұзындығы: {window_wall_length:.2f} м · Терезе ені: {float(selected_window['Ені']):.2f} м · Рұқсат етілген аралық: 0–{max_window_offset:.2f} м")
        if st.button("↔️ Терезенің орнын сақтау", type="primary", key=f"apply_window_move_{st.session_state.version}"):
            moved_openings = st.session_state.openings.copy()
            moved_openings.at[selected_window_idx, "Қашықтық"] = float(moved_window_offset)
            try:
                st.session_state.openings = clean_openings(moved_openings, current_rooms)
                st.session_state.version += 1
                st.success("Терезе қабырға бойымен жаңа орынға жылжытылды.")
                st.rerun()
            except Exception as e:
                st.error(f"Терезені жылжыту қатесі: {e}")


# 17. ЕСІК ПЕН ТЕРЕЗЕ КЕСТЕСІ
# =====================================================

st.subheader("📋 Орнатылған есіктер мен терезелер")

if st.session_state.openings.empty:
    st.info("Әзірге есік немесе терезе қосылған жоқ.")
else:
    edited_openings = st.data_editor(
        st.session_state.openings,
        num_rows="dynamic",
        use_container_width=True,
        key=f"openings_editor_{st.session_state.version}",
        column_config={
            "Түрі": st.column_config.SelectboxColumn(
                "Түрі",
                options=["Есік", "Терезе"]
            ),
            "Бөлме": st.column_config.SelectboxColumn(
                "Бөлме",
                options=room_names
            ),
            "Қабырға": st.column_config.SelectboxColumn(
                "Қабырға",
                options=WALLS
            ),
            "Қашықтық": st.column_config.NumberColumn(
                "Қашықтық (м)",
                min_value=0.0,
                step=0.1
            ),
            "Ені": st.column_config.NumberColumn(
                "Ені (м)",
                min_value=0.1,
                step=0.1
            ),
            "Биіктігі": st.column_config.NumberColumn(
                "Биіктігі (м)", min_value=0.1, step=0.1
            ),
            "Ашылуы": st.column_config.SelectboxColumn(
                "Ашылуы", options=["Ішке", "Сыртқа", "—"]
            ),
            "Ілмек": st.column_config.SelectboxColumn(
                "Ілмек", options=["Сол жақ", "Оң жақ", "—"]
            )
        }
    )

    open_col1, open_col2 = st.columns(2)

    with open_col1:
        if st.button(
            "💾 Есік пен терезені сақтау",
            use_container_width=True
        ):
            try:
                st.session_state.openings = clean_openings(
                    edited_openings,
                    current_rooms
                )
                st.session_state.version += 1
                st.success("Өзгерістер сақталды.")
                st.rerun()
            except Exception as e:
                st.error(f"Сақтау қатесі: {e}")

    with open_col2:
        if st.button(
            "🗑️ Барлық есік пен терезені өшіру",
            use_container_width=True
        ):
            st.session_state.openings = pd.DataFrame(
                columns=OPENING_COLUMNS
            )
            st.session_state.version += 1
            st.rerun()


# =====================================================
# 17. ЖОСПАРДЫҢ ДҰРЫСТЫҒЫН ТЕКСЕРУ
# =====================================================

try:
    current_rooms = clean_rooms(st.session_state.rooms)
    current_openings = clean_openings(
        st.session_state.openings,
        current_rooms
    )
except Exception as e:
    st.error(f"Жоспардағы қате: {e}")
    st.stop()

collisions = check_collisions(current_rooms)

outside_rooms = []
for _, room in current_rooms.iterrows():
    if (
        float(room["X"]) < -0.001
        or float(room["Y"]) < -0.001
        or float(room["X"]) + float(room["Ұзындығы"]) > house_length + 0.001
        or float(room["Y"]) + float(room["Ені"]) > house_width + 0.001
    ):
        outside_rooms.append(str(room["Бөлме"]))

# Қате табылса, пайдаланушыдан қолмен түзетуді күтпей автоматты жөндейміз.
if outside_rooms or collisions:
    try:
        repaired_rooms = auto_repair_rooms(current_rooms, house_length, house_width)
        st.session_state.rooms = repaired_rooms
        # Есік/терезелерді бөлме атауы бойынша сақтап, жаңа қабырға өлшеміне сәйкестендіреміз.
        st.session_state.openings = clean_openings(
            st.session_state.openings, repaired_rooms
        )
        st.session_state.version += 1
        current_rooms = repaired_rooms
        current_openings = clean_openings(st.session_state.openings, current_rooms)
        st.success(
            "🤖 Жоспар автоматты түрде түзетілді: бөлмелер үй шекарасының ішіне "
            "қайта орналастырылды, қабаттасу жойылды. Бөлме өлшемдері қажет жерде өзгертілді."
        )
        collisions = check_collisions(current_rooms)
        outside_rooms = []
    except Exception as repair_error:
        st.error(
            "Автоматты түзету аяқталмады: " + str(repair_error) +
            ". Үй өлшемін үлкейтіңіз немесе бөлмелер санын азайтыңыз."
        )

if current_rooms.empty:
    st.warning("Жоспар әлі жасалған жоқ. AI тапсырмасын енгізіп, «AI арқылы үй жобасын жасау» батырмасын басыңыз.")
elif not outside_rooms and not collisions:
    st.success(
        f"Барлық бөлме {house_length:g} × {house_width:g} м үй шекарасының ішінде "
        "және бір-бірімен қабаттаспайды."
    )
# 18. DXF ФАЙЛЫН ДАЙЫНДАУ
# =====================================================

def create_dxf(rooms, openings, house_length=None, house_width=None,
               external_wall_thickness=0.30, internal_wall_thickness=0.12, footprint="Тікбұрышты", notch_width=0.0, notch_height=0.0):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    doc.layers.new("ROOMS", dxfattribs={"color": 7})
    # DXF қабаттарының plot lineweight мәні; нақты метрлік қалыңдық 2D/3D көрініске беріледі.
    doc.layers.new("INTERNAL_WALLS", dxfattribs={
        "color": 7, "lineweight": 50
    })
    doc.layers.new("EXTERNAL_WALLS", dxfattribs={
        "color": 7, "lineweight": 70
    })
    doc.layers.new("TEXT", dxfattribs={"color": 2})
    doc.layers.new("DOORS", dxfattribs={"color": 3})
    doc.layers.new("WINDOWS", dxfattribs={"color": 5})

    # Үйдің сыртқы шекарасы
    if house_length is not None and house_width is not None:
        msp.add_lwpolyline(
            get_footprint_polygon(house_length, house_width, footprint, notch_width, notch_height),
            close=True, dxfattribs={"layer": "EXTERNAL_WALLS"}
        )

    # Бөлмелер
    for _, room in rooms.iterrows():
        x = float(room["X"])
        y = float(room["Y"])
        length = float(room["Ұзындығы"])
        width = float(room["Ені"])

        points = [
            (x, y),
            (x + length, y),
            (x + length, y + width),
            (x, y + width)
        ]

        msp.add_lwpolyline(
            points,
            close=True,
            dxfattribs={"layer": "INTERNAL_WALLS"}
        )

        msp.add_text(
            f"{room['Бөлме']} {length:.1f}x{width:.1f}m",
            dxfattribs={
                "layer": "TEXT",
                "height": 0.25,
                "insert": (x + length / 2, y + width / 2)
            }
        )

    # Есіктер мен терезелер
    for _, opening in openings.iterrows():
        room_match = rooms[
            rooms["Бөлме"] == opening["Бөлме"]
        ]

        if room_match.empty:
            continue

        room = room_match.iloc[0]
        p1, p2 = opening_geometry(room, opening)

        layer = (
            "DOORS" if opening["Түрі"] == "Есік"
            else "WINDOWS"
        )

        msp.add_line(p1, p2, dxfattribs={"layer": layer})
        if opening["Түрі"] == "Терезе":
            dx, dy = p2[0]-p1[0], p2[1]-p1[1]
            norm = math.hypot(dx, dy) or 1
            nx, ny = -dy/norm*0.10, dx/norm*0.10
            msp.add_line((p1[0]+nx,p1[1]+ny),(p2[0]+nx,p2[1]+ny),dxfattribs={"layer":"WINDOWS"})
            msp.add_line((p1[0]-nx,p1[1]-ny),(p2[0]-nx,p2[1]-ny),dxfattribs={"layer":"WINDOWS"})
        else:
            hinge = p1 if str(opening.get("Ілмек", "Сол жақ")) == "Сол жақ" else p2
            leaf_end = p2 if hinge == p1 else p1
            msp.add_line(hinge, leaf_end, dxfattribs={"layer":"DOORS"})
            radius = float(opening["Ені"])
            # DXF доға: ашылу бағытын шартты түрде көрсету
            if opening["Қабырға"] in ["Төменгі", "Жоғарғы"]:
                base = 0 if opening["Қабырға"] == "Төменгі" else 180
            else:
                base = 90 if opening["Қабырға"] == "Оң жақ" else 270
            if str(opening.get("Ашылуы", "Ішке")) == "Сыртқа":
                base = (base + 180) % 360
            msp.add_arc(center=hinge, radius=radius, start_angle=base, end_angle=base+90, dxfattribs={"layer":"DOORS"})

        msp.add_text(
            f"{opening['Түрі']} {float(opening['Ені']):.2f}m",
            dxfattribs={
                "layer": "TEXT",
                "height": 0.15,
                "insert": (
                    (p1[0] + p2[0]) / 2,
                    (p1[1] + p2[1]) / 2
                )
            }
        )

    buffer = io.StringIO()
    doc.write(buffer)

    return buffer.getvalue().encode("utf-8")


# =====================================================
# 19. 2D ЖӘНЕ 3D КӨРІНІСТЕР
# =====================================================

st.divider()
st.subheader("🏗️ 4. Үй жобасының көрінісі")
st.caption(
    f"Қабырға қалыңдығы — сыртқы: {external_wall_thickness:.2f} м "
    f"({external_wall_thickness*1000:.0f} мм), ішкі: "
    f"{internal_wall_thickness:.2f} м ({internal_wall_thickness*1000:.0f} мм)"
)

# Деректерді қайта оқу
current_rooms = clean_rooms(st.session_state.rooms)
current_openings = clean_openings(
    st.session_state.openings,
    current_rooms
)

tab_2d, tab_3d = st.tabs([
    "📐 2D жоспар",
    "🏠 3D көрініс"
])

with tab_2d:
    st.caption(
        "Жасыл сызық — есік. Көк сызық — терезе. Төмендегі басқару арқылы бөлмені 2D жоспарда қолмен жылжытуға болады."
    )

    # ҚОЛМЕН ОРНАЛАСТЫРУ: бөлмені таңдап, X/Y координаталарын өзгерту
    with st.expander("🖱️ Бөлмені 2D жоспарда қолмен жылжыту", expanded=True):
        if not current_rooms.empty:
            room_names = current_rooms["Бөлме"].astype(str).tolist()
            selected_room_name = st.selectbox(
                "Жылжытылатын бөлме",
                room_names,
                key=f"move_room_select_manual_panel_{st.session_state.version}"
            )
            selected_idx = current_rooms.index[
                current_rooms["Бөлме"].astype(str) == selected_room_name
            ][0]
            selected_room = current_rooms.loc[selected_idx]
            move_col1, move_col2, move_col3 = st.columns(3)
            with move_col1:
                new_x = st.number_input(
                    "Жаңа X координатасы (м)",
                    min_value=0.0,
                    max_value=max(0.0, float(house_length) - float(selected_room["Ұзындығы"])),
                    value=min(float(selected_room["X"]), max(0.0, float(house_length) - float(selected_room["Ұзындығы"]))),
                    step=0.1,
                    key=f"move_x_{st.session_state.version}_{selected_room_name}"
                )
            with move_col2:
                new_y = st.number_input(
                    "Жаңа Y координатасы (м)",
                    min_value=0.0,
                    max_value=max(0.0, float(house_width) - float(selected_room["Ені"])),
                    value=min(float(selected_room["Y"]), max(0.0, float(house_width) - float(selected_room["Ені"]))),
                    step=0.1,
                    key=f"move_y_{st.session_state.version}_{selected_room_name}"
                )
            with move_col3:
                st.metric("Бөлме ауданы", f"{float(selected_room['Ұзындығы']) * float(selected_room['Ені']):.2f} м²")

            if st.button("↔️ Таңдалған бөлмені жылжыту", key=f"move_room_btn_{st.session_state.version}", use_container_width=True):
                candidate = current_rooms.copy()
                candidate.loc[selected_idx, "X"] = float(new_x)
                candidate.loc[selected_idx, "Y"] = float(new_y)
                moved = candidate.loc[selected_idx]
                if (float(new_x) + float(moved["Ұзындығы"]) > float(house_length) + 0.001 or
                    float(new_y) + float(moved["Ені"]) > float(house_width) + 0.001):
                    st.error("Бөлме үйдің сыртқы шекарасынан шығып кетеді.")
                else:
                    overlaps = []
                    for other_idx, other in candidate.iterrows():
                        if other_idx == selected_idx:
                            continue
                        overlap_x = (float(new_x) < float(other["X"]) + float(other["Ұзындығы"]) - 0.001 and
                                     float(new_x) + float(moved["Ұзындығы"]) > float(other["X"]) + 0.001)
                        overlap_y = (float(new_y) < float(other["Y"]) + float(other["Ені"]) - 0.001 and
                                     float(new_y) + float(moved["Ені"]) > float(other["Y"]) + 0.001)
                        if overlap_x and overlap_y:
                            overlaps.append(str(other["Бөлме"]))
                    if overlaps:
                        st.error("Бұл орын басқа бөлмемен қабаттасады: " + ", ".join(overlaps))
                    else:
                        st.session_state.rooms = clean_rooms(candidate)
                        st.session_state.version += 1
                        st.success(f"{selected_room_name} бөлмесі жаңа орынға жылжытылды.")
                        st.rerun()
        else:
            st.info("Жылжыту үшін алдымен бөлме қосыңыз.")

    fig_2d = create_2d_plot(
        current_rooms,
        current_openings,
        house_length,
        house_width,
        external_wall_thickness,
        internal_wall_thickness,
        footprint, notch_width, notch_height
    )

    st.pyplot(
        fig_2d,
        use_container_width=True
    )

    plt.close(fig_2d)

with tab_3d:
    st.info(
        "3D көрініс бір қабатты үйдің бөлме көлемдерін көрсетеді. "
        "Есік пен терезелердің толық 3D ашылуы келесі модульде енгізіледі."
    )

    fig_3d = create_3d_plot(
        current_rooms, house_length, house_width,
        external_wall_thickness, internal_wall_thickness,
        footprint, notch_width, notch_height
    )

    st.plotly_chart(
        fig_3d,
        use_container_width=True
    )


# =====================================================
# 20. ЖОБА СТАТИСТИКАСЫ
# =====================================================

st.divider()
st.subheader("📊 5. Жоба статистикасы")

max_x, max_y = house_length, house_width

total_area = (
    current_rooms["Ұзындығы"] * current_rooms["Ені"]
).sum()

c1, c2, c3, c4 = st.columns(4)

c1.metric(
    "Бөлме саны",
    len(current_rooms)
)

c2.metric(
    "Жалпы бөлме ауданы",
    f"{total_area:.2f} м²"
)

c3.metric(
    "Жоспар өлшемі",
    f"{max_x:.1f} × {max_y:.1f} м"
)

c4.metric(
    "Есік / терезе",
    len(current_openings)
)


# =====================================================
# 21. PNG / PDF / DXF ЭКСПОРТ
# =====================================================

st.divider()
st.subheader("📥 6. Жобаны жүктеу")

fig_export = create_2d_plot(
    current_rooms,
    current_openings,
    house_length,
    house_width,
    external_wall_thickness,
    internal_wall_thickness,
    footprint, notch_width, notch_height
)

# PNG
png_buffer = io.BytesIO()

fig_export.savefig(
    png_buffer,
    format="png",
    dpi=200,
    bbox_inches="tight"
)

png_buffer.seek(0)

# PDF
pdf_buffer = io.BytesIO()

fig_export.savefig(
    pdf_buffer,
    format="pdf",
    bbox_inches="tight"
)

pdf_buffer.seek(0)

# DXF
dxf_data = create_dxf(
    current_rooms,
    current_openings,
    house_length,
    house_width,
    external_wall_thickness,
    internal_wall_thickness,
    footprint, notch_width, notch_height
)

d1, d2, d3 = st.columns(3)

with d1:
    st.download_button(
        label="🖼️ PNG жүктеу",
        data=png_buffer,
        file_name="PlanAI_House_Plan.png",
        mime="image/png",
        use_container_width=True
    )

with d2:
    st.download_button(
        label="📄 PDF жүктеу",
        data=pdf_buffer,
        file_name="PlanAI_House_Plan.pdf",
        mime="application/pdf",
        use_container_width=True
    )

with d3:
    st.download_button(
        label="📐 DXF жүктеу",
        data=dxf_data,
        file_name="PlanAI_House_Plan.dxf",
        mime="application/dxf",
        use_container_width=True
    )

plt.close(fig_export)


# =====================================================
# 22. ЖОБА ТУРАЛЫ АҚПАРАТ
# =====================================================

st.divider()

st.markdown(
    """
    **PlanAI — бір қабатты үйдің архитектуралық жоспарлау прототипі.**

    - Үйдің ұзындығы мен ені пайдаланушы тарапынан енгізіледі.
    - Бөлме өлшемдері метрмен беріледі.
    - Бөлмелердің координаталарын кестеден өзгертуге болады.
    - Автоматты туралау жақын қабырғаларды түйістіруге тырысады.
    - Есік пен терезелер 2D жоспарда және DXF файлында белгіленеді.
    - 3D көрініс бөлмелердің қарапайым көлемдік моделін көрсетеді.

    Ескерту: бұл бағдарлама кәсіби құрылыс-жобалау құжаттамасын алмастырмайды.
    Нақты құрылыс алдында жобаны инженер тексеруі керек.
    """
)
