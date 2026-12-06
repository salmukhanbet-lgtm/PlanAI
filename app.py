import streamlit as st
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.patches as patches
from matplotlib.patches import Arc
import plotly.graph_objects as go
import ezdxf
import io
import inspect
import json
import re
import math

import anthropic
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
st.caption("Үй өлшемін өзіңіз енгізіңіз, AI жоспарын жасаңыз, бөлмелерді өңдеңіз және экспорттаңыз")


# =====================================================
# 2. БАСТАПҚЫ ҮЙ ЖОСПАРЫ: 20 × 10 М
# =====================================================

DEFAULT_ROOMS = [
    # Төменгі қатар (Дәлізге түйіседі)
    {"Бөлме": "Қонақ бөлме", "Ұзындығы": 6.0, "Ені": 4.0, "X": 0.0, "Y": 0.0},
    {"Бөлме": "Ас үй", "Ұзындығы": 4.0, "Ені": 4.0, "X": 6.0, "Y": 0.0},
    {"Бөлме": "Жатын бөлме 1", "Ұзындығы": 5.0, "Ені": 4.0, "X": 10.0, "Y": 0.0},
    {"Бөлме": "Жатын бөлме 2", "Ұзындығы": 5.0, "Ені": 4.0, "X": 15.0, "Y": 0.0},

    # Орталық дәліз — барлық бөлмелерді бір-бірімен байланыстырады
    {"Бөлме": "Дәліз", "Ұзындығы": 20.0, "Ені": 2.0, "X": 0.0, "Y": 4.0},

    # Жоғарғы қатар (Дәлізге түйіседі)
    {"Бөлме": "Жуынатын бөлме", "Ұзындығы": 4.0, "Ені": 4.0, "X": 0.0, "Y": 6.0},
    {"Бөлме": "Жатын бөлме 3", "Ұзындығы": 6.0, "Ені": 4.0, "X": 4.0, "Y": 6.0},
    {"Бөлме": "Қойма", "Ұзындығы": 4.0, "Ені": 4.0, "X": 10.0, "Y": 6.0},
    {"Бөлме": "Кір жуатын бөлме", "Ұзындығы": 6.0, "Ені": 4.0, "X": 14.0, "Y": 6.0},
]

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
    st.session_state.rooms = pd.DataFrame(DEFAULT_ROOMS)

if "openings" not in st.session_state:
    st.session_state.openings = pd.DataFrame(columns=OPENING_COLUMNS)

if "version" not in st.session_state:
    st.session_state.version = 0

if "ai_message" not in st.session_state:
    st.session_state.ai_message = ""

# Сұраныстағы бөлмелер тізімі: бөлме жоспардан өшірілсе де, осы жерде сақталады.
if "requested_rooms" not in st.session_state:
    st.session_state.requested_rooms = [
        {"Бөлме": r["Бөлме"], "Ұзындығы": r["Ұзындығы"], "Ені": r["Ені"],
         "X": r["X"], "Y": r["Y"]}
        for r in DEFAULT_ROOMS
    ]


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
# 5. ДАЙЫН 10 × 20 М ЖОСПАРЫН ҚҰРУ
# =====================================================

def create_default_plan(length=20.0, width=10.0):
    """
    Үйдің сыртқы өлшемі: ұзындығы 20 м, ені 10 м.
    Бөлмелер өлшемдері берілген үй өлшеміне бейімделеді.
    Дәліз үйдің ортасында, бүкіл ұзындық бойымен өтеді және
    жоғарғы мен төменгі қатардағы барлық бөлмемен түйіседі.
    """

    if length <= 0 or width <= 0:
        raise ValueError("Үй өлшемдері нөлден үлкен болуы керек.")

    corridor_h = min(2.0, max(1.2, width * 0.2))
    if corridor_h > width * 0.4:
        corridor_h = width * 0.2
    row_h = (width - corridor_h) / 2

    bottom = [
        ("Қонақ бөлме", 0.30),
        ("Ас үй", 0.20),
        ("Жатын бөлме 1", 0.25),
        ("Жатын бөлме 2", 0.25),
    ]
    top = [
        ("Жуынатын бөлме", 0.20),
        ("Жатын бөлме 3", 0.30),
        ("Қойма", 0.20),
        ("Кір жуатын бөлме", 0.30),
    ]

    rooms = []

    def add_row(items, y, height):
        x = 0.0
        for number, (name, share) in enumerate(items):
            room_length = (
                length - x if number == len(items) - 1
                else length * share
            )
            rooms.append({
                "Бөлме": name,
                "Ұзындығы": room_length,
                "Ені": height,
                "X": x,
                "Y": y
            })
            x += room_length

    add_row(bottom, 0.0, row_h)

    rooms.append({
        "Бөлме": "Дәліз",
        "Ұзындығы": length,
        "Ені": corridor_h,
        "X": 0.0,
        "Y": row_h
    })

    add_row(top, row_h + corridor_h, width - row_h - corridor_h)

    return clean_rooms(pd.DataFrame(rooms))


# =====================================================
# 6. CLAUDE AI АРҚЫЛЫ ЖОСПАР ЖАСАУ
# =====================================================

CORRIDOR_KEYWORDS = ("дәліз", "коридор")


# Сұраныс мәтінінен бөлмелерді жергілікті түрде тану (Claude-сыз да жұмыс істейді).
# (түйін, қалыпты атау, регулярлы өрнек, ұзындығы, ені)
ROOM_CATALOG = [
    ("bedroom", "Жатын бөлме", r"жатын\s*бөлме|жатақ\s*бөлме|спальн\w*", 4.0, 4.0),
    ("living", "Қонақ бөлме", r"қонақ\s*бөлме|гостин\w*", 5.0, 4.5),
    ("kitchen", "Ас үй", r"ас\s*үй|кухн\w*", 4.0, 3.5),
    ("laundry", "Кір жуатын бөлме", r"кір\s*жуатын|прачечн\w*", 3.0, 2.5),
    ("bath", "Жуынатын бөлме", r"жуынатын|ванн\w*|санузе\w*|санузл\w*", 2.5, 2.5),
    ("toilet", "Дәретхана", r"дәретхана|әжетхана|туалет\w*", 1.5, 2.0),
    ("hall", "Дәліз", r"дәліз|коридор\w*", 8.0, 1.5),
    ("entrance", "Кіре беріс", r"кіре\s*беріс|кіреберіс|тамбур\w*|прихож\w*|входн\w*", 2.5, 2.0),
    ("storage", "Қойма", r"қойма|кладов\w*", 2.0, 2.5),
    ("study", "Кабинет", r"кабинет\w*", 3.5, 3.0),
    ("garage", "Гараж", r"гараж\w*", 6.0, 3.5),
    ("terrace", "Терраса", r"терраса\w*|веранд\w*", 5.0, 2.5),
    ("wardrobe", "Гардероб", r"гардероб\w*", 2.0, 2.0),
    ("dining", "Асхана", r"асхана|столов\w*", 4.0, 3.5),
]

NUMBER_WORDS = {
    "бір": 1, "екі": 2, "үш": 3, "төрт": 4, "бес": 5,
    "один": 1, "одна": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5,
}

ENTRANCE_PATTERN = r"кіре\s*беріс|кіреберіс|тамбур|прихож|входн"
TOILET_PATTERN = r"дәретхана|әжетхана|туалет"


def parse_request_rooms(prompt):
    """Мәтіндегі бөлмелер мен олардың санын табады: «3 жатын бөлме, ас үй, дәліз»."""
    text = str(prompt or "").lower()
    found = []
    for key, base, pattern, length, width in ROOM_CATALOG:
        count = 0
        first = None
        for m in re.finditer(rf"(?<!\w)(?:{pattern})", text):
            before = text[max(0, m.start() - 14):m.start()]
            num = re.search(r"(\d+|[^\W\d_]+)\s*(?:-\s*)?(?:ші\s*)?$", before)
            c = 1
            if num:
                token = num.group(1)
                if token.isdigit():
                    c = max(1, min(int(token), 12))
                elif token in NUMBER_WORDS:
                    c = NUMBER_WORDS[token]
            count = max(count, c)
            if first is None:
                first = m.start()
        if count:
            found.append((first, {
                "key": key, "name": base, "pattern": pattern,
                "count": count, "length": length, "width": width
            }))
    return [item for _, item in sorted(found, key=lambda t: t[0])]


def unique_room_name(base, taken, numbered=False):
    """Бөлме атауын қайталамай жасайды (taken — кіші әріптегі бар атаулар жиыны)."""
    candidate = f"{base} 1" if numbered else base
    n = 1
    while candidate.lower() in taken:
        n += 1
        candidate = f"{base} {n}"
    taken.add(candidate.lower())
    return candidate


def build_local_plan_from_request(prompt, house_length, house_width):
    """Claude қолжетімсіз болғанда: сұраныстағы бөлмелерді өзіміз танып орналастырамыз."""
    items = parse_request_rooms(prompt)
    if not items:
        return None
    rooms, taken = [], set()
    for item in items:
        for k in range(item["count"]):
            rooms.append({
                "Бөлме": unique_room_name(item["name"], taken, numbered=item["count"] > 1),
                "Ұзындығы": item["length"], "Ені": item["width"],
                "X": 0.0, "Y": 0.0
            })
    df = clean_rooms(pd.DataFrame(rooms))
    return auto_repair_rooms(df, house_length, house_width)


def find_corridor_index(df):
    """Кестедегі бірінші «Дәліз» бөлмесінің индексін қайтарады (жоқ болса None)."""
    for idx in range(len(df)):
        name = str(df.loc[idx, "Бөлме"]).strip().lower()
        if any(word in name for word in CORRIDOR_KEYWORDS):
            return idx
    return None


def rooms_touching_corridor(df):
    """Дәлізбен ортақ қабырғасы жоқ бөлмелердің атауларын қайтарады."""
    df = clean_rooms(df)
    idx = find_corridor_index(df)
    if idx is None:
        return []
    c = df.loc[idx]
    cx, cy = float(c["X"]), float(c["Y"])
    cl, cw = float(c["Ұзындығы"]), float(c["Ені"])
    isolated = []
    for j in range(len(df)):
        if j == idx:
            continue
        r = df.loc[j]
        rx, ry = float(r["X"]), float(r["Y"])
        rl, rw = float(r["Ұзындығы"]), float(r["Ені"])
        x_overlap = min(cx + cl, rx + rl) - max(cx, rx)
        y_overlap = min(cy + cw, ry + rw) - max(cy, ry)
        touch_h = abs(ry - (cy + cw)) < 0.01 or abs(ry + rw - cy) < 0.01
        touch_v = abs(rx - (cx + cl)) < 0.01 or abs(rx + rl - cx) < 0.01
        if (touch_h and x_overlap > 0.5) or (touch_v and y_overlap > 0.5):
            continue
        isolated.append(str(r["Бөлме"]))
    return isolated


def arrange_rooms_with_corridor(df, corridor_idx, house_length, house_width):
    """Дәлізді үйдің ұзын жағы бойымен орталыққа қойып, қалған бөлмелерді
    оның екі жағына орналастырады. Әр бөлме дәлізбен түйісіп тұрады,
    сондықтан дәліз барлық бөлмені бір-бірімен байланыстырады."""
    L, W = float(house_length), float(house_width)
    transposed = L < W
    if transposed:
        L, W = W, L  # есептеуді «көлденең дәліз» түрінде жүргіземіз

    # «Кіре беріс» дәліздің бір басына, «Дәретхана» дәліздің аяқ жағына қойылады.
    def first_match(pattern, exclude):
        for i in range(len(df)):
            if i in exclude:
                continue
            if re.search(pattern, str(df.loc[i, "Бөлме"]).lower()):
                return i
        return None

    entrance_idx = first_match(ENTRANCE_PATTERN, {corridor_idx})
    toilet_idx = first_match(TOILET_PATTERN, {corridor_idx, entrance_idx})

    req = {}
    for i in range(len(df)):
        a = float(df.loc[i, "Ұзындығы"])
        b = float(df.loc[i, "Ені"])
        run, depth = (b, a) if transposed else (a, b)
        req[i] = (max(run, 0.1), max(depth, 0.1))

    cap_max = min(3.0, L * 0.25)
    cap_w = {}
    for i in (entrance_idx, toilet_idx):
        if i is not None:
            cap_w[i] = min(max(req[i][0], 1.2), max(cap_max, 1.2))
    if L - sum(cap_w.values()) < 2.0:
        cap_w = {}  # дәліз тым қысқа болып қалады: олар қарапайым бөлме болады
    caps = set(cap_w)

    others = [i for i in range(len(df)) if i != corridor_idx and i not in caps]
    if not others:
        return None

    ca = float(df.loc[corridor_idx, "Ұзындығы"])
    cb = float(df.loc[corridor_idx, "Ені"])
    corridor_h = min(2.0, max(1.2, min(ca, cb)))

    # Бөлмелерді реті бұзылмай екі жаққа бөлеміз (ұзындық бойынша тепе-тең).
    n = len(others)
    if n == 1:
        split = 1
    else:
        total = sum(req[i][0] for i in others)
        split, best, acc = 1, None, 0.0
        for k in range(1, n):
            acc += req[others[k - 1]][0]
            diff = abs(acc - total / 2)
            if best is None or diff < best:
                split, best = k, diff
    groups = [g for g in (others[:split], others[split:]) if g]

    available = W - corridor_h
    depths = [max(req[i][1] for i in g) for g in groups]
    heights = [available * d / sum(depths) for d in depths]
    if len(groups) == 2 and any(h < 1.2 for h in heights):
        heights = [available / 2, available / 2]
    if any(h < 1.2 for h in heights):
        raise ValueError(
            "Бөлмелер саны мен өлшемдері берілген үйге саңылаусыз "
            "орналастыруға тым тығыз. Үй өлшемін үлкейтіңіз немесе "
            "бөлмелер санын/талаптарын азайтыңыз."
        )

    # Блоктар төменнен жоғары: төменгі қатар → дәліз → жоғарғы қатар.
    blocks = [("rooms", groups[0], heights[0]), ("corridor", None, corridor_h)]
    if len(groups) == 2:
        blocks.append(("rooms", groups[1], heights[1]))

    frame = {}
    y = 0.0
    for number, (kind, members, height) in enumerate(blocks):
        if number == len(blocks) - 1:
            height = W - y  # сыртқы шекараға дәл жеткіземіз
        if kind == "corridor":
            left_w = cap_w.get(entrance_idx, 0.0)
            right_w = cap_w.get(toilet_idx, 0.0)
            frame[corridor_idx] = (left_w, y, L - left_w - right_w, height)
            if entrance_idx in cap_w:
                frame[entrance_idx] = (0.0, y, left_w, height)
            if toilet_idx in cap_w:
                frame[toilet_idx] = (L - right_w, y, right_w, height)
        else:
            runs = [req[i][0] for i in members]
            scale = L / sum(runs)
            if any(r * scale < 1.2 for r in runs):
                raise ValueError(
                    "Бір қатарға бөлмелер тым көп: олар дәліздің жанына "
                    "сыймайды. Үй ұзындығын үлкейтіңіз немесе бөлме санын азайтыңыз."
                )
            x = 0.0
            for pos, i in enumerate(members):
                room_len = L - x if pos == len(members) - 1 else runs[pos] * scale
                frame[i] = (x, y, room_len, height)
                x += room_len
        y += height

    result = df.copy()
    for col in ["Ұзындығы", "Ені", "X", "Y"]:
        result[col] = result[col].astype(float)
    for i, (fx, fy, flen, fdep) in frame.items():
        if transposed:
            result.loc[i, "X"], result.loc[i, "Y"] = fy, fx
            result.loc[i, "Ұзындығы"], result.loc[i, "Ені"] = fdep, flen
        else:
            result.loc[i, "X"], result.loc[i, "Y"] = fx, fy
            result.loc[i, "Ұзындығы"], result.loc[i, "Ені"] = flen, fdep

    result = clean_rooms(result)
    if check_collisions(result):
        raise ValueError("Автоматты орналастыруда бөлмелер қабаттасып кетті.")
    HL, HW = float(house_length), float(house_width)
    for _, room in result.iterrows():
        if (room["X"] < -0.001 or room["Y"] < -0.001 or
            room["X"] + room["Ұзындығы"] > HL + 0.001 or
            room["Y"] + room["Ені"] > HW + 0.001):
            raise ValueError("Бөлмелердің бірі үйдің сыртқы шекарасынан асып кетті.")
    room_area = float((result["Ұзындығы"] * result["Ені"]).sum())
    if abs(room_area - HL * HW) > max(0.01, HL * HW * 0.0001):
        raise ValueError("Бөлмелер үй аумағын толық жаппай тұр; бос орын қалды.")
    return result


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

    # «Дәліз» болса, оны орталыққа қойып, барлық бөлмені соған түйістіреміз.
    corridor_idx = find_corridor_index(df)
    if corridor_idx is not None and len(df) >= 2:
        arranged = arrange_rooms_with_corridor(
            df, corridor_idx, house_length, house_width
        )
        if arranged is not None:
            return arranged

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


def generate_ai_rooms(prompt, api_key, house_length, house_width):
    """Claude сұранысты түсініп, берілген габаритке сай бөлме жоспарын құрады."""
    model_name = "claude-sonnet-5-5"
    try:
        configured_model = st.secrets.get("CLAUDE_MODEL")
        if configured_model and str(configured_model).strip():
            model_name = str(configured_model).strip()
    except Exception:
        pass

    if not api_key:
        raise ValueError("ANTHROPIC_API_KEY көрсетілмеген.")

    client = anthropic.Anthropic(api_key=api_key)
    user_request = (prompt or "").strip()
    if not user_request:
        user_request = "Ыңғайлы, функционалды бір қабатты тұрғын үй жоспарын жаса."

    instruction = f"""
Сен тәжірибелі сәулетші-жобалаушы және тұрғын үй кеңістігін жоспарлау маманысың.
Пайдаланушының еркін мәтіндегі тапсырмасын мұқият талда. Тек бір ғана дайын үлгіні
қайталама; әр сұранысқа сәйкес бөлмелердің құрамы мен өлшемдерін жеке таңда.

ҮЙДІҢ СЫРТҚЫ ШЕКАРАСЫ (өзгертуге болмайды):
Ұзындығы: {float(house_length):g} м
Ені: {float(house_width):g} м

ПАЙДАЛАНУШЫНЫҢ ТАПСЫРМАСЫ:
{user_request}

ЖОСПАРЛАУ ЕРЕЖЕЛЕРІ:
1. Пайдаланушы атаған бөлмелерді, олардың санын, қабат/гараж/терраса/кабинет/
   гардероб/қойма сияқты арнайы талаптарды мүмкіндігінше толық орында.
2. Пайдаланушы нақты бөлме санын көрсетсе, оны өзгертпе. Көрсетпесе, үй көлеміне
   сай қажетті бөлмелерді өзің таңда; 5–9 бөлмемен шектелме.
3. Пайдаланушы бөлме өлшемдерін көрсетсе, сол өлшемдерді сақта. Көрсетпесе,
   бөлме мақсатына сай шынайы өлшем таңда.
4. Барлық бөлмелердің аудандарының қосындысы үйдің жалпы ауданынан аспасын.
   Бөлмелерді берілген үй габаритіне орналастыруға болатын өлшемдер таңда.
5. Ұзындық пен енді шатастырма: бөлме өлшемдері оң сан болсын. Әр бөлменің
   ұзындығы үй ұзындығынан, ені үй енінен аспасын. Қажет болса бөлмені бұруға
   болатын өлшем бер.
6. Ешбір бөлмені пайдаланушы сұрамағандықтан ғана алып тастама. Сұраныс
   физикалық тұрғыдан сыймаса, JSON ішіндегі "notes" өрісінде нақты себебін жаз.
7. Тек бөлме тізімін қайтар. Координаталарды бағдарлама өзі есептейді.
8. Бөлмелерді бір-біріне қабырғалары тиіп тұратындай етіп, қатар-қатар
   орналастыруға болатын ретпен бер. Бөлмелер арасында бос дәліз/саңылау
   қалдырма; дәліз керек болса, оны жеке «Дәліз» бөлмесі ретінде қос
   (атауы дәл «Дәліз», тек бір рет). Бағдарлама дәлізді үйдің ортасына
   қойып, қалған барлық бөлмені оның екі жағына түйістіреді, сондықтан
   дәліз бөлмелерді бір-бірімен байланыстырады.
9. Үйдің сыртқы шекарасынан ешбір бөлме шықпасын. Бөлмелердің жалпы
   орналасуы үйдің ішкі ауданын толық жапсын; сыртта қалған аймақ болмауы керек.
10. Бөлмелердің өлшемдері ұсыныс ретінде беріледі: бағдарлама шекараны
    саңылаусыз жабу үшін қатарлар мен бөлме өлшемдерін пропорционалды түзетуі мүмкін.

11. "requested" өрісіне пайдаланушы тапсырмада атаған әр бөлменің атауын жаз:
    бір бөлме — бір жол (мысалы, «3 жатын бөлме» болса: «Жатын бөлме 1»,
    «Жатын бөлме 2», «Жатын бөлме 3»). Бұл атаулардың БӘРІ "rooms" тізімінде
    дәл сол жазылуымен болуы МІНДЕТТІ. Пайдаланушы сұраған ешбір бөлмені
    түсіріп қалдырма: орын тар болса, бөлмені кішірейтіп бер, бірақ өшірме.
    Дәліз сұралса, оны да "requested" ішіне «Дәліз» деп қос.

12. «Кіре беріс» пен «Дәретхана» сұралса, оларды дәл осылай атап жеке бөлме
    ретінде бер. Бағдарлама кіре берісті дәліздің бір басына, дәретхананы
    дәліздің аяқ жағына өзі қояды.

МІНДЕТТІ JSON ПІШІМІ (JSON-нан тыс мәтін қоспа):
{{
  "rooms": [
    {{"name": "Қонақ бөлме", "length": 5.0, "width": 4.0}}
  ],
  "requested": ["Қонақ бөлме"],
  "notes": "Қажет болса қысқаша ескерту, әйтпесе бос жол"
}}
"""

    response = client.messages.create(
        model=model_name,
        max_tokens=4096,
        system=(
            "Тек жарамды JSON қайтар: алдында да, соңында да түсіндірме "
            "мәтін немесе Markdown белгілері болмасын."
        ),
        messages=[{"role": "user", "content": instruction}]
    )

    answer = "".join(
        block.text for block in response.content
        if getattr(block, "type", "") == "text"
    )
    if not answer:
        raise ValueError("Claude бос жауап қайтарды. Сұранысты қысқартып қайта көріңіз.")

    answer = answer.strip()
    answer = re.sub(r"^```(?:json)?\s*", "", answer, flags=re.IGNORECASE)
    answer = re.sub(r"\s*```$", "", answer)
    # Кейбір модель жауаптарына JSON-ның алды/соңына түсіндірме қосылып кетсе,
    # бірінші толық объектіні бөліп аламыз.
    if not answer.startswith("{"):
        match = re.search(r"\{[\s\S]*\}", answer)
        if not match:
            raise ValueError("Claude жауабынан JSON табылмады.")
        answer = match.group(0)

    try:
        data = json.loads(answer)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Claude жарамсыз JSON қайтарды: {exc}") from exc

    rooms_data = data.get("rooms") if isinstance(data, dict) else None
    if not isinstance(rooms_data, list) or not rooms_data:
        note = data.get("notes", "") if isinstance(data, dict) else ""
        raise ValueError(note or "Claude жауабында бөлмелер тізімі жоқ.")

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

    # Қайталанған атауларды нөмірлейміз: әйтпесе бөлмелер жоғалып кетер еді.
    seen = {}
    for item in result:
        key = item["Бөлме"].strip().lower()
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            item["Бөлме"] = f"{item['Бөлме']} {seen[key]}"

    # Пайдаланушы сұраған, бірақ Claude тізімге қоспаған бөлмелерді қосамыз.
    present = {item["Бөлме"].strip().lower() for item in result}
    requested = data.get("requested") if isinstance(data, dict) else None
    added_rooms = []
    if isinstance(requested, list):
        for req_name in requested:
            req_name = str(req_name).strip()
            if req_name and req_name.lower() not in present:
                result.append({
                    "Бөлме": req_name, "Ұзындығы": 3.0, "Ені": 3.0,
                    "X": 0.0, "Y": 0.0
                })
                present.add(req_name.lower())
                added_rooms.append(req_name)

    # Сұраныс мәтінінен біз өзіміз тапқан бөлмелер (кіре беріс, дәретхана т.б.)
    # Claude жауабында жетіспесе, оларды да қосамыз.
    taken = {item["Бөлме"].strip().lower() for item in result}
    for wanted in parse_request_rooms(user_request):
        have = sum(
            1 for item in result
            if re.search(wanted["pattern"], item["Бөлме"].lower())
        )
        for k in range(have, wanted["count"]):
            name = unique_room_name(wanted["name"], taken, numbered=wanted["count"] > 1)
            result.append({
                "Бөлме": name, "Ұзындығы": wanted["length"],
                "Ені": wanted["width"], "X": 0.0, "Y": 0.0
            })
            added_rooms.append(name)

    ai_df = clean_rooms(pd.DataFrame(result))
    if ai_df.empty:
        raise ValueError("Claude бос бөлме жоспарын жасады.")

    # auto_repair_rooms барлық бөлмені сақтайды: тар болса, өлшемін кішірейтіп
    # орналастырады, бірақ ешбір бөлмені өшірмейді.
    plan = auto_repair_rooms(ai_df, house_length, house_width)
    collisions = check_collisions(plan)
    if collisions:
        raise ValueError("Жоспарда бөлмелер қабаттасып тұр: " + ", ".join(collisions))
    plan.attrs["added_rooms"] = added_rooms
    return plan

def generate_plan_with_fallback(prompt, api_key, house_length, house_width):
    """Claude қолжетімсіз болса, сұраныстағы бөлмелерді жергілікті түрде орналастырады."""

    def local_plan(reason):
        try:
            plan = build_local_plan_from_request(prompt, house_length, house_width)
        except Exception:
            plan = None
        if plan is not None:
            names = ", ".join(plan["Бөлме"])
            return plan, (
                f"{reason} Сұранысыңыздағы бөлмелер жергілікті түрде танылып, "
                f"{house_length:g} × {house_width:g} м үйге орналастырылды: {names}."
            )
        fallback = create_default_plan(house_length, house_width)
        return fallback, (
            f"{reason} Сұраныстан бөлмелерді тану мүмкін болмады, сондықтан "
            f"{house_length:g} × {house_width:g} м өлшеміне стандартты жоспар жасалды."
        )

    if api_key:
        try:
            ai_plan = generate_ai_rooms(
                prompt, api_key, house_length, house_width
            )
            message = "Claude үй жоспарын көрсетілген өлшемдерге сай жасады."
            added = ai_plan.attrs.get("added_rooms") or []
            if added:
                message += (
                    " Сұраныста аталған, бірақ жауапта жоқ бөлмелер қосылды: "
                    + ", ".join(added) + "."
                )
            return ai_plan, message
        except Exception as error:
            error_text = f"{type(error).__name__}: {error}"
            try:
                return local_plan(
                    f"Claude жоспар жасай алмады (қате: {error_text})."
                )
            except Exception as fallback_error:
                raise ValueError(
                    f"Claude қатесі: {error_text}. "
                    f"Автоматты жоспар да жасалмады: {fallback_error}"
                )

    return local_plan(
        "ANTHROPIC_API_KEY табылмады, Claude қолданылмады."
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
# 7. СҰРАНЫСТАҒЫ БӨЛМЕЛЕРДІ САҚТАУ ЖӘНЕ ҚАЙТАРУ
# =====================================================

def snapshot_requested(df):
    """Жасалған жоспардағы бөлмелердің көшірмесін сұраныс тізімі ретінде сақтайды."""
    df = clean_rooms(df)
    return [
        {"Бөлме": str(r["Бөлме"]), "Ұзындығы": float(r["Ұзындығы"]),
         "Ені": float(r["Ені"]), "X": float(r["X"]), "Y": float(r["Y"])}
        for _, r in df.iterrows()
    ]


def missing_requested_rooms(requested, rooms):
    """Сұраныста бар, бірақ қазіргі жоспарда жоқ бөлмелер."""
    names = {str(n).strip().lower() for n in rooms["Бөлме"]} if not rooms.empty else set()
    return [r for r in requested if str(r["Бөлме"]).strip().lower() not in names]


def restore_rooms(rooms, to_restore, house_length, house_width):
    """Өшірілген бөлмелерді қайтарады. Ескі орны бос болса — сол жерге,
    әйтпесе жоспар қайта орналастырылады. Қайтарылған бөлме 2D/3D-де көрінеді."""
    L, W = float(house_length), float(house_width)
    placed = clean_rooms(rooms)
    relayout = False
    for r in to_restore:
        length, width = float(r["Ұзындығы"]), float(r["Ені"])
        x, y = float(r.get("X", 0.0)), float(r.get("Y", 0.0))
        row = {"Бөлме": str(r["Бөлме"]), "Ұзындығы": length, "Ені": width,
               "X": x, "Y": y}
        if not relayout:
            fits = (x >= 0 and y >= 0 and x + length <= L + 0.001
                    and y + width <= W + 0.001)
            candidate = pd.concat([placed, pd.DataFrame([row])], ignore_index=True)
            if fits and not check_collisions(candidate):
                placed = candidate
                continue
            relayout = True
        row["X"], row["Y"] = 0.0, 0.0
        placed = pd.concat([placed, pd.DataFrame([row])], ignore_index=True)
    if relayout:
        placed = auto_repair_rooms(placed, L, W)
    return clean_rooms(placed), relayout


def safe_openings(openings, rooms):
    """Бөлмелер қайта орналасқанда қабырғаға сыймай қалған есік/терезені ғана алып тастайды."""
    if openings is None or openings.empty:
        return pd.DataFrame(columns=OPENING_COLUMNS)
    keep = []
    for i in range(len(openings)):
        try:
            clean_openings(openings.iloc[[i]], rooms)
            keep.append(i)
        except Exception:
            pass
    if not keep:
        return pd.DataFrame(columns=OPENING_COLUMNS)
    return clean_openings(openings.iloc[keep], rooms)


# =====================================================
# 9. 2D ЖОСПАР СЫЗУ
# =====================================================

def create_2d_plot(rooms, openings, house_length=None, house_width=None):
    room_max_x, room_max_y = get_house_size(rooms)
    max_x = float(house_length) if house_length is not None else room_max_x
    max_y = float(house_width) if house_width is not None else room_max_y

    fig, ax = plt.subplots(figsize=(14, 8))

    # Үйдің сыртқы шекарасы
    if house_length is not None and house_width is not None:
        outer = patches.Rectangle(
            (0, 0), float(house_length), float(house_width),
            linewidth=3, edgecolor="#C62828", facecolor="none",
            linestyle="--", zorder=10
        )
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
            linewidth=2,
            edgecolor="black",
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

def create_3d_plot(rooms, house_length=None, house_width=None):
    fig = go.Figure()
    wall_height = 2.8

    # Үйдің сыртқы көлемдік шекарасы
    if house_length is not None and house_width is not None:
        x0, x1 = 0.0, float(house_length)
        y0, y1 = 0.0, float(house_width)
        envelope_edges = [
            ((x0, y0, 0), (x1, y0, 0)),
            ((x1, y0, 0), (x1, y1, 0)),
            ((x1, y1, 0), (x0, y1, 0)),
            ((x0, y1, 0), (x0, y0, 0)),
            ((x0, y0, wall_height), (x1, y0, wall_height)),
            ((x1, y0, wall_height), (x1, y1, wall_height)),
            ((x1, y1, wall_height), (x0, y1, wall_height)),
            ((x0, y1, wall_height), (x0, y0, wall_height)),
            ((x0, y0, 0), (x0, y0, wall_height)),
            ((x1, y0, 0), (x1, y0, wall_height)),
            ((x1, y1, 0), (x1, y1, wall_height)),
            ((x0, y1, 0), (x0, y1, wall_height)),
        ]
        for point_a, point_b in envelope_edges:
            fig.add_trace(go.Scatter3d(
                x=[point_a[0], point_b[0]],
                y=[point_a[1], point_b[1]],
                z=[point_a[2], point_b[2]],
                mode="lines",
                line=dict(color="#C62828", width=4, dash="dash"),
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
                line=dict(color="#263238", width=5),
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
# 11. SIDEBAR — CLAUDE БАПТАУЛАРЫ
# =====================================================

st.sidebar.header("⚙️ Жоба параметрлері")
st.sidebar.subheader("🤖 Claude AI")

try:
    api_key = st.secrets.get("ANTHROPIC_API_KEY")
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

ai_prompt = st.sidebar.text_area(
    "Үйге қойылатын талаптар",
    value="3 жатын бөлме, қонақ бөлме, ас үй, жуынатын бөлме және дәліз болсын.",
    height=120
)

# Сұраныс мәтінінде нақты габарит болса, ол sidebar өлшемдерінен басым болады.
request_length, request_width, dimensions_from_prompt = extract_house_dimensions(
    ai_prompt, house_length, house_width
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
            new_plan, message = generate_plan_with_fallback(
                ai_prompt, api_key, house_length, house_width
            )
            st.session_state.rooms = new_plan
            st.session_state.requested_rooms = snapshot_requested(new_plan)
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
# 12. CLAUDE-СІЗ АВТОМАТТЫ ЖОСПАР
# =====================================================

st.sidebar.subheader("🏠 Автоматты жоспар")
st.sidebar.write(
    "Claude істемесе де, жоғарыда енгізілген өлшемдермен жоспар жасалады."
)

if st.sidebar.button(
    "🏠 Енгізілген өлшеммен жоспар жасау",
    use_container_width=True
):
    try:
        st.session_state.rooms = create_default_plan(
            house_length, house_width
        )
        st.session_state.requested_rooms = snapshot_requested(
            st.session_state.rooms
        )
        st.session_state.openings = pd.DataFrame(
            columns=OPENING_COLUMNS
        )
        st.session_state.ai_message = (
            f"{house_length:g} × {house_width:g} м өлшеміне автоматты жоспар жасалды."
        )
        st.session_state.version += 1
        st.rerun()
    except Exception as error:
        st.sidebar.error(f"Автоматты жоспар қатесі: {error}")


# =====================================================
# 13. БӨЛМЕ ӨЛШЕМДЕРІН ӨҢДЕУ
# =====================================================

st.divider()
st.subheader("📐 1. Бөлме өлшемдері мен координаталары")

st.write(
    "Кестедегі ұзындық, ен, X және Y мәндерін өзгертіп, "
    "«Бөлмелерді сақтау» батырмасын бас."
)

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
        "↩️ Бастапқы жоспарды қалпына келтіру",
        use_container_width=True
    ):
        st.session_state.rooms = pd.DataFrame(DEFAULT_ROOMS)
        st.session_state.requested_rooms = snapshot_requested(
            st.session_state.rooms
        )
        st.session_state.openings = pd.DataFrame(
            columns=OPENING_COLUMNS
        )
        st.session_state.version += 1
        st.rerun()

# Сұраныстағы, бірақ жоспардан өшірілген бөлмелер жоғалмайды: осында тұрады.
requested_snapshot = st.session_state.get("requested_rooms", [])
missing_requested = missing_requested_rooms(
    requested_snapshot, st.session_state.rooms
)
if requested_snapshot:
    st.caption(
        f"Сұраныс бойынша бөлме саны: {len(requested_snapshot)} · "
        f"жоспарда: {len(requested_snapshot) - len(missing_requested)}"
    )
if missing_requested:
    with st.expander(
        f"📋 Сұраныста бар, бірақ жоспарда жоқ бөлмелер ({len(missing_requested)})",
        expanded=True
    ):
        st.write(
            "Бұл бөлмелер сұраныста сақталған. Қайтарсаңыз, олар 2D және 3D "
            "жоспарда қайта пайда болады. Ескі орны бос болса, сол жерге қойылады; "
            "әйтпесе жоспар қайта орналастырылады."
        )

        def _apply_restore(items):
            try:
                restored, relaid = restore_rooms(
                    st.session_state.rooms, items, house_length, house_width
                )
                st.session_state.openings = safe_openings(
                    st.session_state.openings, restored
                )
                st.session_state.rooms = restored
                st.session_state.version += 1
                return True
            except Exception as restore_error:
                st.error(f"Бөлмені қайтару қатесі: {restore_error}")
                return False

        for miss_i, miss in enumerate(missing_requested):
            m1, m2, m3 = st.columns([3, 1.3, 1.3])
            m1.write(
                f"**{miss['Бөлме']}** — "
                f"{float(miss['Ұзындығы']):.1f} × {float(miss['Ені']):.1f} м"
            )
            if m2.button("↩️ Қайтару", key=f"restore_room_{st.session_state.version}_{miss_i}"):
                if _apply_restore([miss]):
                    st.rerun()
            if m3.button("🗑️ Сұраныстан алу", key=f"forget_room_{st.session_state.version}_{miss_i}"):
                st.session_state.requested_rooms = [
                    r for r in st.session_state.requested_rooms
                    if str(r["Бөлме"]).strip().lower() != str(miss["Бөлме"]).strip().lower()
                ]
                st.session_state.version += 1
                st.rerun()

        if len(missing_requested) > 1 and st.button(
            "↩️ Барлығын қайтару",
            key=f"restore_all_{st.session_state.version}",
            use_container_width=True
        ):
            if _apply_restore(missing_requested):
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
    canvas_kwargs = dict(
        fill_color="rgba(0,0,0,0)", stroke_width=2,
        stroke_color="#263238", background_color="#FFFFFF",
        height=canvas_h, width=canvas_w,
        drawing_mode="transform", initial_drawing=initial_drawing,
        update_streamlit=True,
        key=f"room_drag_canvas_{st.session_state.version}"
    )
    # Жаңа streamlit-drawable-canvas нұсқаларында display_toolbar параметрі жоқ:
    # оны тек қолдау бар болса ғана береміз (ескі және жаңа нұсқамен жұмыс істейді).
    if "display_toolbar" in inspect.signature(st_canvas).parameters:
        canvas_kwargs["display_toolbar"] = False
    drag_result = st_canvas(**canvas_kwargs)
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
except (TypeError, ValueError) as canvas_error:
    # Жаңа streamlit-drawable-canvas нұсқасымен сәйкессіздік болса, бүкіл қолданба құламасын.
    st.warning(
        "Тінтуірмен сүйреу редакторы қосылмады (кітапхана нұсқасы сәйкес емес). "
        "requirements.txt ішінде streamlit-drawable-canvas==0.9.3 деп көрсетіңіз. "
        f"Қате: {canvas_error}. Бөлмені төмендегі X/Y өрістері арқылы жылжытуға болады."
    )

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

if not outside_rooms and not collisions:
    st.success(
        f"Барлық бөлме {house_length:g} × {house_width:g} м үй шекарасының ішінде "
        "және бір-бірімен қабаттаспайды."
    )
# 18. DXF ФАЙЛЫН ДАЙЫНДАУ
# =====================================================

def create_dxf(rooms, openings, house_length=None, house_width=None):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    doc.layers.new("ROOMS", dxfattribs={"color": 7})
    doc.layers.new("TEXT", dxfattribs={"color": 2})
    doc.layers.new("DOORS", dxfattribs={"color": 3})
    doc.layers.new("WINDOWS", dxfattribs={"color": 5})

    # Үйдің сыртқы шекарасы
    if house_length is not None and house_width is not None:
        msp.add_lwpolyline(
            [(0, 0), (house_length, 0), (house_length, house_width),
             (0, house_width)],
            close=True,
            dxfattribs={"layer": "ROOMS"}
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
            dxfattribs={"layer": "ROOMS"}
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
        house_width
    )

    st.pyplot(
        fig_2d,
        use_container_width=True
    )

    plt.close(fig_2d)

with tab_3d:
    st.info(
        "3D көріністе бөлмелердің қабырғалары көрсетіледі. "
        "Есік пен терезелер әзірге 3D модельге енгізілмеген."
    )

    fig_3d = create_3d_plot(current_rooms, house_length, house_width)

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
    house_width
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
    house_width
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
    **PlanAI — үй жобалаудың бастапқы прототипі.**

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
