import streamlit as st
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import plotly.graph_objects as go
import ezdxf
import io
import json
import re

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

st.title("🏠 PlanAI")
st.caption("AI көмегімен үй жоспарын жобалау платформасы")


# =====================================================
# 2. БАСТАПҚЫ ДЕРЕКТЕР
# =====================================================

DEFAULT_ROOMS = [
    {"Бөлме": "Қонақ бөлме", "Ұзындығы": 5.0, "Ені": 4.0, "X": 0.0, "Y": 0.0},
    {"Бөлме": "Ас үй", "Ұзындығы": 3.5, "Ені": 3.0, "X": 5.0, "Y": 0.0},
    {"Бөлме": "Жатын бөлме 1", "Ұзындығы": 4.0, "Ені": 3.5, "X": 0.0, "Y": 4.0},
    {"Бөлме": "Жатын бөлме 2", "Ұзындығы": 3.5, "Ені": 3.0, "X": 4.0, "Y": 4.0},
    {"Бөлме": "Жуынатын бөлме", "Ұзындығы": 2.5, "Ені": 2.0, "X": 7.5, "Y": 3.0},
    {"Бөлме": "Дәліз", "Ұзындығы": 3.0, "Ені": 1.8, "X": 0.0, "Y": 7.5},
]

COLORS = [
    "#D8EAF5", "#FCE4D6", "#E2F0D9", "#FFF2CC",
    "#E4DFEC", "#DDEBF7", "#F4CCCC", "#D9EAD3"
]

if "rooms" not in st.session_state:
    st.session_state.rooms = pd.DataFrame(DEFAULT_ROOMS)

if "openings" not in st.session_state:
    st.session_state.openings = pd.DataFrame(columns=[
        "Түрі", "Бөлме", "Қабырға", "Қашықтық", "Ені", "Биіктігі"
    ])

if "canvas_version" not in st.session_state:
    st.session_state.canvas_version = 0


# =====================================================
# 3. БӨЛМЕЛЕРДІ ТЕКСЕРУ
# =====================================================

def clean_rooms(df):
    df = df.copy()

    required = ["Бөлме", "Ұзындығы", "Ені", "X", "Y"]

    for col in required:
        if col not in df.columns:
            raise ValueError(f"{col} бағаны табылмады.")

    df["Бөлме"] = df["Бөлме"].fillna("Бөлме").astype(str)

    for col in ["Ұзындығы", "Ені", "X", "Y"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    if df[["Ұзындығы", "Ені", "X", "Y"]].isna().any().any():
        raise ValueError("Өлшемдер мен координаттар сан болуы керек.")

    if (df["Ұзындығы"] <= 0).any() or (df["Ені"] <= 0).any():
        raise ValueError("Бөлме өлшемдері нөлден үлкен болуы керек.")

    if (df["Ұзындығы"] > 30).any() or (df["Ені"] > 30).any():
        raise ValueError("Бөлме өлшемі 30 метрден аспауы керек.")

    if (df["X"] < 0).any() or (df["Y"] < 0).any():
        raise ValueError("X және Y теріс болмауы керек.")

    return df.reset_index(drop=True)


def arrange_rooms(df, max_width=12):
    df = df.copy()

    x = 0.0
    y = 0.0
    row_height = 0.0

    for i in df.index:
        length = float(df.loc[i, "Ұзындығы"])
        width = float(df.loc[i, "Ені"])

        if x > 0 and x + length > max_width:
            x = 0.0
            y += row_height
            row_height = 0.0

        df.loc[i, "X"] = x
        df.loc[i, "Y"] = y

        x += length
        row_height = max(row_height, width)

    return df


def get_house_size(df):
    return (
        float((df["X"] + df["Ұзындығы"]).max()),
        float((df["Y"] + df["Ені"]).max())
    )


def check_collisions(df):
    collisions = []

    for i in range(len(df)):
        for j in range(i + 1, len(df)):
            a = df.iloc[i]
            b = df.iloc[j]

            overlap_x = (
                a["X"] < b["X"] + b["Ұзындығы"]
                and a["X"] + a["Ұзындығы"] > b["X"]
            )

            overlap_y = (
                a["Y"] < b["Y"] + b["Ені"]
                and a["Y"] + a["Ені"] > b["Y"]
            )

            if overlap_x and overlap_y:
                collisions.append(
                    f"{a['Бөлме']} және {b['Бөлме']}"
                )

    return collisions


def snap_rooms(df, grid=0.1, tolerance=0.30, passes=3):
    """Бөлмелерді 10 см торға және жақын бөлме қабырғаларына түйістіреді.

    Бөлме өлшемдерін өзгертпейді. Қабаттасатын орынға жылжытпайды.
    Егер жақын қабырға табылмаса, бастапқы координатаны сақтайды.
    """
    result = df.copy().reset_index(drop=True)
    eps = 1e-6

    def has_overlap(x, y, length, width, other):
        ox = float(other["X"])
        oy = float(other["Y"])
        olen = float(other["Ұзындығы"])
        owid = float(other["Ені"])
        return (
            x < ox + olen - eps
            and x + length > ox + eps
            and y < oy + owid - eps
            and y + width > oy + eps
        )

    def shares_wall(x, y, length, width, other):
        ox = float(other["X"])
        oy = float(other["Y"])
        olen = float(other["Ұзындығы"])
        owid = float(other["Ені"])
        vertical_overlap = min(y + width, oy + owid) - max(y, oy) > eps
        horizontal_overlap = min(x + length, ox + olen) - max(x, ox) > eps
        touch_vertical = abs(x - (ox + olen)) < eps or abs(x + length - ox) < eps
        touch_horizontal = abs(y - (oy + owid)) < eps or abs(y + width - oy) < eps
        return (touch_vertical and vertical_overlap) or (touch_horizontal and horizontal_overlap)

    for _ in range(max(1, passes)):
        changed = False

        for i in range(len(result)):
            room = result.iloc[i]
            raw_x = float(room["X"])
            raw_y = float(room["Y"])
            length = float(room["Ұзындығы"])
            width = float(room["Ені"])

            x_candidates = {raw_x, round(raw_x / grid) * grid}
            y_candidates = {raw_y, round(raw_y / grid) * grid}

            for j in range(len(result)):
                if i == j:
                    continue

                other = result.iloc[j]
                ox = float(other["X"])
                oy = float(other["Y"])
                olen = float(other["Ұзындығы"])
                owid = float(other["Ені"])

                for candidate_x in (ox + olen, ox - length):
                    if abs(candidate_x - raw_x) <= tolerance:
                        x_candidates.add(max(0.0, candidate_x))

                for candidate_y in (oy + owid, oy - width):
                    if abs(candidate_y - raw_y) <= tolerance:
                        y_candidates.add(max(0.0, candidate_y))

            valid = []

            for candidate_x in x_candidates:
                for candidate_y in y_candidates:
                    if candidate_x < 0 or candidate_y < 0:
                        continue

                    if abs(candidate_x - raw_x) > tolerance + eps:
                        continue

                    if abs(candidate_y - raw_y) > tolerance + eps:
                        continue

                    others = [
                        result.iloc[j]
                        for j in range(len(result))
                        if j != i
                    ]

                    if any(
                        has_overlap(
                            candidate_x,
                            candidate_y,
                            length,
                            width,
                            other
                        )
                        for other in others
                    ):
                        continue

                    joined = any(
                        shares_wall(
                            candidate_x,
                            candidate_y,
                            length,
                            width,
                            other
                        )
                        for other in others
                    )

                    movement = (
                        (candidate_x - raw_x) ** 2
                        + (candidate_y - raw_y) ** 2
                    )

                    valid.append((
                        0 if joined else 1,
                        movement,
                        candidate_x,
                        candidate_y
                    ))

            if valid:
                _, _, best_x, best_y = min(
                    valid,
                    key=lambda item: (item[0], item[1])
                )

                if abs(best_x - raw_x) > eps or abs(best_y - raw_y) > eps:
                    changed = True

                result.at[i, "X"] = round(best_x, 3)
                result.at[i, "Y"] = round(best_y, 3)

        if not changed:
            break

    return result


# =====================================================
# 4. ЕСІК ПЕН ТЕРЕЗЕНІ ТЕКСЕРУ
# =====================================================

WALLS = ["Төменгі", "Жоғарғы", "Сол жақ", "Оң жақ"]


def clean_openings(openings, rooms):
    openings = openings.copy()

    columns = [
        "Түрі", "Бөлме", "Қабырға",
        "Қашықтық", "Ені", "Биіктігі"
    ]

    if openings.empty:
        return pd.DataFrame(columns=columns)

    for col in columns:
        if col not in openings.columns:
            raise ValueError(f"{col} бағаны табылмады.")

    for col in ["Қашықтық", "Ені", "Биіктігі"]:
        openings[col] = pd.to_numeric(
            openings[col], errors="coerce"
        )

    if openings[["Қашықтық", "Ені", "Биіктігі"]].isna().any().any():
        raise ValueError("Есік пен терезе өлшемдері сан болуы керек.")

    if not openings["Түрі"].isin(["Есік", "Терезе"]).all():
        raise ValueError("Түрі Есік немесе Терезе болуы керек.")

    if not openings["Қабырға"].isin(WALLS).all():
        raise ValueError("Қабырға атауы дұрыс емес.")

    if (openings["Ені"] <= 0).any():
        raise ValueError("Ені нөлден үлкен болуы керек.")

    if (openings["Биіктігі"] <= 0).any():
        raise ValueError("Биіктігі нөлден үлкен болуы керек.")

    for _, opening in openings.iterrows():
        matching = rooms[rooms["Бөлме"] == opening["Бөлме"]]

        if matching.empty:
            raise ValueError(
                f"{opening['Бөлме']} бөлмесі табылмады."
            )

        room = matching.iloc[0]

        horizontal = opening["Қабырға"] in ["Төменгі", "Жоғарғы"]
        wall_length = (
            room["Ұзындығы"] if horizontal else room["Ені"]
        )

        if opening["Қашықтық"] < 0:
            raise ValueError("Қашықтық теріс болмауы керек.")

        if opening["Қашықтық"] + opening["Ені"] > wall_length:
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
# 5. GEMINI AI
# =====================================================

def generate_ai_rooms(prompt, api_key):
    client = genai.Client(api_key=api_key)

    instruction = f"""
Сен үй жобалаушы көмекшісің.

Пайдаланушы сұранысы:
{prompt}

5-8 бөлмеден тұратын үй жоспарын ұсын.

Тек JSON форматында жауап бер:
{{
  "rooms": [
    {{
      "name": "Қонақ бөлме",
      "length": 5.0,
      "width": 4.0
    }}
  ]
}}

Талаптар:
- Өлшемдер метрмен беріледі.
- Ұзындығы мен ені 1.5 пен 12 метр аралығында болсын.
- Бөлме атаулары қазақ тілінде болсын.
- Өмірде қолдануға болатын өлшемдерді ұсын.
"""

    response = client.models.generate_content(
        model="gemini-3.8-flash",
        contents=instruction
    )

    if not response.text:
        raise ValueError("AI бос жауап қайтарды.")

    answer = response.text.strip()
    answer = re.sub(r"^```json\s*", "", answer)
    answer = re.sub(r"^```\s*", "", answer)
    answer = re.sub(r"\s*```$", "", answer)

    data = json.loads(answer)

    if "rooms" not in data:
        raise ValueError("AI жауабында rooms тізімі жоқ.")

    rooms = []

    for item in data["rooms"]:
        rooms.append({
            "Бөлме": str(item["name"]),
            "Ұзындығы": float(item["length"]),
            "Ені": float(item["width"]),
            "X": 0.0,
            "Y": 0.0
        })

    if not 1 <= len(rooms) <= 12:
        raise ValueError("Бөлмелер саны 1 мен 12 аралығында болуы керек.")

    return arrange_rooms(clean_rooms(pd.DataFrame(rooms)))# =====================================================
# 6. 2D ЖОСПАР
# =====================================================

def create_2d_plot(rooms, openings):
    max_x, max_y = get_house_size(rooms)

    fig, ax = plt.subplots(figsize=(12, 8))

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
            fontsize=9
        )

    if not openings.empty:
        for _, opening in openings.iterrows():
            room_match = rooms[
                rooms["Бөлме"] == opening["Бөлме"]
            ]

            if room_match.empty:
                continue

            room = room_match.iloc[0]
            p1, p2 = opening_geometry(room, opening)

            color = "#168B45" if opening["Түрі"] == "Есік" else "#1683C4"

            ax.plot(
                [p1[0], p2[0]],
                [p1[1], p2[1]],
                color=color,
                linewidth=5,
                solid_capstyle="butt",
                zorder=5
            )

            ax.text(
                (p1[0] + p2[0]) / 2,
                (p1[1] + p2[1]) / 2,
                "Е" if opening["Түрі"] == "Есік" else "Т",
                color=color,
                fontsize=8,
                ha="center",
                va="bottom"
            )

    ax.set_xlim(-0.5, max_x + 0.5)
    ax.set_ylim(-0.5, max_y + 0.5)
    ax.set_aspect("equal")
    ax.set_xlabel("X — метр")
    ax.set_ylabel("Y — метр")
    ax.set_title("PlanAI — 2D үй жоспары")
    ax.grid(True, alpha=0.2)

    return fig


# =====================================================
# 7. 3D ЖОСПАР
# =====================================================

def create_3d_plot(df):
    fig = go.Figure()
    wall_height = 2.8

    for _, room in df.iterrows():
        x = float(room["X"])
        y = float(room["Y"])
        length = float(room["Ұзындығы"])
        width = float(room["Ені"])

        x2 = x + length
        y2 = y + width

        corners = [
            (x, y, 0), (x2, y, 0),
            (x2, y2, 0), (x, y2, 0),
            (x, y, wall_height), (x2, y, wall_height),
            (x2, y2, wall_height), (x, y2, wall_height)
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
            xaxis_title="X (м)",
            yaxis_title="Y (м)",
            zaxis_title="Биіктік (м)",
            aspectmode="data"
        ),
        height=650,
        margin=dict(l=0, r=0, b=0, t=50)
    )

    return fig


# =====================================================
# 8. DXF ЭКСПОРТЫ
# =====================================================

def create_dxf(rooms, openings):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    doc.layers.new("ROOMS", dxfattribs={"color": 7})
    doc.layers.new("TEXT", dxfattribs={"color": 2})
    doc.layers.new("DOORS", dxfattribs={"color": 3})
    doc.layers.new("WINDOWS", dxfattribs={"color": 5})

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

        msp.add_line(
            p1,
            p2,
            dxfattribs={"layer": layer}
        )

        middle = (
            (p1[0] + p2[0]) / 2,
            (p1[1] + p2[1]) / 2
        )

        msp.add_text(
            f"{opening['Түрі']} {opening['Ені']:.2f}m",
            dxfattribs={
                "layer": "TEXT",
                "height": 0.15,
                "insert": middle
            }
        )

    buffer = io.StringIO()
    doc.write(buffer)

    return buffer.getvalue().encode("utf-8")


# =====================================================
# 9. SIDEBAR — AI БАСҚАРУ
# =====================================================

st.sidebar.header("⚙️ Жоба параметрлері")

st.sidebar.info(
    "AI бөлме өлшемдерін ұсынады. "
    "Бөлмелерді өзгертіп, есік пен терезе қоса аласың."
)

try:
    api_key = st.secrets.get("GEMINI_API_KEY")
    if api_key:
        api_key = str(api_key).strip()
except Exception:
    api_key = None

st.sidebar.subheader("🤖 AI арқылы жоспар жасау")

ai_prompt = st.sidebar.text_area(
    "Қандай үй қажет?",
    value="120 шаршы метрлік, 3 жатын бөлмесі бар заманауи үй жобасын жаса."
)

if st.sidebar.button("✨ AI жоспар ұсынсын", use_container_width=True):
    if not api_key:
        st.sidebar.error("GEMINI_API_KEY табылмады. Secrets бөлімін тексер.")
    else:
        try:
            with st.spinner("AI үй жоспарын дайындап жатыр..."):
                new_df = generate_ai_rooms(ai_prompt, api_key)

            st.session_state.rooms = new_df
            st.session_state.openings = pd.DataFrame(columns=[
                "Түрі", "Бөлме", "Қабырға",
                "Қашықтық", "Ені", "Биіктігі"
            ])
            st.session_state.canvas_version += 1
            st.rerun()

        except Exception as e:
            st.sidebar.error(
                f"Gemini қатесі ({type(e).__name__}): {e}"
            )
            st.sidebar.caption(
                "Қате мәтінін толық қарап шық. API кілтін чатқа жіберме."
            )


# =====================================================
# 10. БӨЛМЕ ӨЛШЕМДЕРІ
# =====================================================

st.subheader("📐 1. Бөлме өлшемдерін өзгерту")

edited_df = st.data_editor(
    st.session_state.rooms,
    num_rows="dynamic",
    use_container_width=True,
    key=f"room_editor_{st.session_state.canvas_version}",
    column_config={
        "Бөлме": st.column_config.TextColumn("Бөлме атауы"),
        "Ұзындығы": st.column_config.NumberColumn(
            "Ұзындығы (м)", min_value=0.1, max_value=30.0, step=0.1
        ),
        "Ені": st.column_config.NumberColumn(
            "Ені (м)", min_value=0.1, max_value=30.0, step=0.1
        ),
        "X": st.column_config.NumberColumn(
            "X координатасы (м)", min_value=0.0, step=0.1
        ),
        "Y": st.column_config.NumberColumn(
            "Y координатасы (м)", min_value=0.0, step=0.1
        )
    }
)

c1, c2 = st.columns(2)

with c1:
    if st.button("💾 Бөлмелерді сақтау", use_container_width=True):
        try:
            st.session_state.rooms = clean_rooms(edited_df)
            st.session_state.canvas_version += 1
            st.rerun()
        except Exception as e:
            st.error(str(e))

with c2:
    if st.button("↩️ Бастапқы жоспарға қайту", use_container_width=True):
        st.session_state.rooms = pd.DataFrame(DEFAULT_ROOMS)
        st.session_state.openings = pd.DataFrame(columns=[
            "Түрі", "Бөлме", "Қабырға",
            "Қашықтық", "Ені", "Биіктігі"
        ])
        st.session_state.canvas_version += 1
        st.rerun()


# =====================================================
# 11. ЕСІК ПЕН ТЕРЕЗЕ ҚОСУ
# =====================================================

st.divider()
st.subheader("🚪 2. Есік пен терезе орналастыру")

rooms = clean_rooms(st.session_state.rooms)
room_names = rooms["Бөлме"].tolist()

with st.container(border=True):
    col1, col2, col3 = st.columns(3)

    with col1:
        opening_type = st.selectbox(
            "Элемент түрі",
            ["Есік", "Терезе"]
        )

    with col2:
        selected_room = st.selectbox(
            "Қай бөлмеге?",
            room_names
        )

    with col3:
        selected_wall = st.selectbox(
            "Қай қабырғаға?",
            WALLS
        )

    room_data = rooms[
        rooms["Бөлме"] == selected_room
    ].iloc[0]

    wall_length = (
        float(room_data["Ұзындығы"])
        if selected_wall in ["Төменгі", "Жоғарғы"]
        else float(room_data["Ені"])
    )

    col4, col5, col6 = st.columns(3)

    with col4:
        opening_width = st.number_input(
            "Ені (м)",
            min_value=0.3,
            max_value=5.0,
            value=0.9 if opening_type == "Есік" else 1.2,
            step=0.1
        )

    with col5:
        opening_height = st.number_input(
            "Биіктігі (м)",
            min_value=0.3,
            max_value=4.0,
            value=2.1 if opening_type == "Есік" else 1.2,
            step=0.1
        )

    with col6:
        max_offset = max(0.0, wall_length - opening_width)

        opening_offset = st.number_input(
            "Қабырға басынан қашықтық (м)",
            min_value=0.0,
            max_value=float(max_offset),
            value=0.0,
            step=0.1
        )

    if st.button("➕ Есік / терезе қосу", use_container_width=True):
        if opening_width > wall_length:
            st.error("Элемент қабырға ұзындығынан үлкен.")
        else:
            new_opening = pd.DataFrame([{
                "Түрі": opening_type,
                "Бөлме": selected_room,
                "Қабырға": selected_wall,
                "Қашықтық": opening_offset,
                "Ені": opening_width,
                "Биіктігі": opening_height
            }])

            st.session_state.openings = pd.concat(
                [st.session_state.openings, new_opening],
                ignore_index=True
            )

            st.session_state.canvas_version += 1
            st.success(f"{opening_type} қосылды.")
            st.rerun()


# =====================================================
# 12. ЕСІК ПЕН ТЕРЕЗЕ КЕСТЕСІ
# =====================================================

st.subheader("📋 Орнатылған есіктер мен терезелер")

if st.session_state.openings.empty:
    st.info("Әзірге есік немесе терезе қосылған жоқ.")
else:
    edited_openings = st.data_editor(
        st.session_state.openings,
        num_rows="dynamic",
        use_container_width=True,
        key=f"opening_editor_{st.session_state.canvas_version}",
        column_config={
            "Түрі": st.column_config.SelectboxColumn(
                "Түрі", options=["Есік", "Терезе"]
            ),
            "Бөлме": st.column_config.SelectboxColumn(
                "Бөлме", options=room_names
            ),
            "Қабырға": st.column_config.SelectboxColumn(
                "Қабырға", options=WALLS
            ),
            "Қашықтық": st.column_config.NumberColumn(
                "Қашықтық (м)", min_value=0.0, step=0.1
            ),
            "Ені": st.column_config.NumberColumn(
                "Ені (м)", min_value=0.1, step=0.1
            ),
            "Биіктігі": st.column_config.NumberColumn(
                "Биіктігі (м)", min_value=0.1, step=0.1
            )
        }
    )

    if st.button("💾 Есік пен терезе өзгерістерін сақтау"):
        try:
            st.session_state.openings = clean_openings(
                edited_openings, rooms
            )
            st.session_state.canvas_version += 1
            st.success("Өзгерістер сақталды.")
            st.rerun()
        except Exception as e:
            st.error(str(e))


# =====================================================
# 13. ЖОСПАРДЫ ТЕКСЕРУ
# =====================================================

try:
    current_df = clean_rooms(st.session_state.rooms)
    current_openings = clean_openings(
        st.session_state.openings, current_df
    )
except Exception as e:
    st.error(f"Жоспар қатесі: {e}")
    st.stop()

collisions = check_collisions(current_df)

if collisions:
    st.warning("Бөлмелер қабаттасып тұр: " + "; ".join(collisions))
else:
    st.success("Бөлмелер бір-бірімен қабаттаспаған.")# =====================================================
# 14. ТЫШҚАНМЕН БӨЛМЕ, ЕСІК, ТЕРЕЗЕ ЖЫЛЖЫТУ
# =====================================================

st.divider()
st.subheader("🖱️ 3. 2D редактор — элементтерді жылжыту")

st.write(
    "Алдымен Canvas құралдар тақтасынан Edit режимін қос. "
    "Содан кейін бөлмені таңдап, тышқанмен сүйреп жылжыт немесе "
    "бұрыштарынан өлшемін өзгерт. Соңында «2D редактордағы өзгерістерді "
    "қолдану» батырмасын бас. Бөлмелер 10 см торға және 30 см-ге дейінгі "
    "жақын қабырғаға автоматты түрде түйістіріледі."
)

max_x, max_y = get_house_size(current_df)

canvas_width = 1000
canvas_height = 650

scale = min(
    65,
    900 / max(max_x, 1),
    560 / max(max_y, 1)
)

objects = []

# Алдымен бөлмелер
for i, room in current_df.iterrows():
    length = float(room["Ұзындығы"])
    width = float(room["Ені"])
    x = float(room["X"])
    y = float(room["Y"])

    left = 40 + x * scale
    top = canvas_height - 40 - (y + width) * scale

    objects.append({
        "type": "Rect",
        "version": "7.0.0",
        "left": left,
        "top": top,
        "width": length * scale,
        "height": width * scale,
        "fill": COLORS[i % len(COLORS)],
        "stroke": "#222222",
        "strokeWidth": 2,
        "scaleX": 1,
        "scaleY": 1,
        "originX": "left",
        "originY": "top",
        "selectable": True,
        "hasControls": True,
        "hasBorders": True
    })


# Одан кейін есіктер мен терезелер
for _, opening in current_openings.iterrows():
    room_match = current_df[
        current_df["Бөлме"] == opening["Бөлме"]
    ]

    if room_match.empty:
        continue

    room = room_match.iloc[0]
    p1, p2 = opening_geometry(room, opening)

    x1, y1 = p1
    x2, y2 = p2

    thickness = 10

    left = 40 + min(x1, x2) * scale
    top = canvas_height - 40 - max(y1, y2) * scale

    width_px = max(abs(x2 - x1) * scale, thickness)
    height_px = max(abs(y2 - y1) * scale, thickness)

    color = (
        "#20A050" if opening["Түрі"] == "Есік"
        else "#1683C4"
    )

    objects.append({
        "type": "Rect",
        "version": "7.0.0",
        "left": left,
        "top": top,
        "width": width_px,
        "height": height_px,
        "fill": color,
        "stroke": "#111111",
        "strokeWidth": 1,
        "scaleX": 1,
        "scaleY": 1,
        "originX": "left",
        "originY": "top",
        "selectable": True,
        "hasControls": True,
        "hasBorders": True
    })


initial_drawing = {
    "version": "7.0.0",
    "objects": objects
}

canvas_result = st_canvas(
    fill_color="rgba(100, 180, 220, 0.3)",
    stroke_width=2,
    stroke_color="#222222",
    background_color="#FFFFFF",
    height=canvas_height,
    width=canvas_width,
    drawing_mode="rect",
    initial_drawing=initial_drawing,
    update_streamlit=True,
    key=f"plan_canvas_{st.session_state.canvas_version}"
)


if st.button("📍 2D редактордағы өзгерістерді қолдану"):
    try:
        if canvas_result.json_data is None:
            st.error("Редактор деректері дайын емес.")
        else:
            canvas_objects = canvas_result.json_data.get("objects", [])

            expected_count = len(current_df) + len(current_openings)

            if len(canvas_objects) != expected_count:
                st.error(
                    "Редактордағы элементтер саны өзгерген. "
                    "Бөлме, есік және терезені тек жылжытып немесе "
                    "өлшемін өзгертіп көр."
                )
            else:
                updated_rooms = current_df.copy()
                updated_openings = current_openings.copy()

                # Бөлмелердің координаттарын сақтау
                for i in range(len(current_df)):
                    obj = canvas_objects[i]

                    left = float(obj.get("left", 40))
                    top = float(obj.get("top", 40))

                    width_px = (
                        float(obj.get("width", 1))
                        * float(obj.get("scaleX", 1))
                    )

                    height_px = (
                        float(obj.get("height", 1))
                        * float(obj.get("scaleY", 1))
                    )

                    new_x = max(0, (left - 40) / scale)

                    new_y = max(
                        0,
                        (canvas_height - 40 - top - height_px) / scale
                    )

                    updated_rooms.loc[i, "X"] = round(new_x, 2)
                    updated_rooms.loc[i, "Y"] = round(new_y, 2)
                    updated_rooms.loc[i, "Ұзындығы"] = round(
                        width_px / scale, 2
                    )
                    updated_rooms.loc[i, "Ені"] = round(
                        height_px / scale, 2
                    )

                updated_rooms = clean_rooms(updated_rooms)

                # Бөлмелерді жақын қабырға шеттеріне және 10 см торға туралау
                updated_rooms = snap_rooms(
                    updated_rooms,
                    grid=0.1,
                    tolerance=0.30
                )

                updated_rooms = clean_rooms(updated_rooms)

                # Есік пен терезелерді ең жақын қабырғаға бекіту
                for j in range(len(current_openings)):
                    obj = canvas_objects[len(current_df) + j]

                    left = float(obj.get("left", 40))
                    top = float(obj.get("top", 40))

                    width_px = (
                        float(obj.get("width", 1))
                        * float(obj.get("scaleX", 1))
                    )

                    height_px = (
                        float(obj.get("height", 1))
                        * float(obj.get("scaleY", 1))
                    )

                    center_x = (left + width_px / 2 - 40) / scale

                    center_y = (
                        canvas_height - 40 - top - height_px / 2
                    ) / scale

                    opening = updated_openings.iloc[j]

                    room_match = updated_rooms[
                        updated_rooms["Бөлме"] == opening["Бөлме"]
                    ]

                    if room_match.empty:
                        continue

                    room = room_match.iloc[0]

                    x = float(room["X"])
                    y = float(room["Y"])
                    length = float(room["Ұзындығы"])
                    width = float(room["Ені"])

                    distances = {
                        "Төменгі": abs(center_y - y),
                        "Жоғарғы": abs(center_y - (y + width)),
                        "Сол жақ": abs(center_x - x),
                        "Оң жақ": abs(center_x - (x + length))
                    }

                    wall = min(distances, key=distances.get)

                    if wall in ["Төменгі", "Жоғарғы"]:
                        opening_size = width_px / scale
                        offset = center_x - x - opening_size / 2
                        wall_length = length
                    else:
                        opening_size = height_px / scale
                        offset = center_y - y - opening_size / 2
                        wall_length = width

                    opening_size = max(0.3, opening_size)
                    opening_size = min(opening_size, wall_length)

                    offset = max(
                        0,
                        min(offset, wall_length - opening_size)
                    )

                    updated_openings.loc[j, "Қабырға"] = wall
                    updated_openings.loc[j, "Қашықтық"] = round(
                        offset, 2
                    )
                    updated_openings.loc[j, "Ені"] = round(
                        opening_size, 2
                    )

                st.session_state.rooms = updated_rooms
                st.session_state.openings = clean_openings(
                    updated_openings,
                    updated_rooms
                )

                st.session_state.canvas_version += 1
                st.success("Бөлмелер мен элементтер жаңартылды.")
                st.rerun()

    except Exception as e:
        st.error(f"Редактор қатесі: {type(e).__name__}: {e}")
        st.caption(
            "Егер бөлме жылжымаса, Canvas үстіндегі құралдар тақтасынан "
            "Edit режимін қосып көр."
        )


if st.button("🧲 Бөлмелерді автоматты туралау", use_container_width=True):
    try:
        aligned_rooms = snap_rooms(
            clean_rooms(st.session_state.rooms),
            grid=0.1,
            tolerance=0.30
        )

        st.session_state.rooms = clean_rooms(aligned_rooms)
        st.session_state.canvas_version += 1

        st.success(
            "Бөлмелер 10 см торға және 30 см шегіндегі "
            "жақын қабырғаларға түйістірілді."
        )

        st.rerun()

    except Exception as e:
        st.error(f"Автоматты туралау қатесі: {type(e).__name__}: {e}")


# =====================================================
# 15. 2D ЖӘНЕ 3D КӨРІНІС
# =====================================================

st.divider()
st.subheader("🏗️ 4. Үй жоспары")

current_df = clean_rooms(st.session_state.rooms)
current_openings = clean_openings(
    st.session_state.openings,
    current_df
)

tab2d, tab3d = st.tabs(["📐 2D жоспар", "🏠 3D көрініс"])

with tab2d:
    st.caption("Жасыл — есік. Көк — терезе.")
    fig2d = create_2d_plot(current_df, current_openings)
    st.pyplot(fig2d, use_container_width=True)
    plt.close(fig2d)

with tab3d:
    st.info(
        "3D көріністе әзірге бөлмелер көрсетіледі. "
        "Есік пен терезенің 3D моделі кейін қосылады."
    )

    fig3d = create_3d_plot(current_df)
    st.plotly_chart(fig3d, use_container_width=True)


# =====================================================
# 16. ЖОБА СТАТИСТИКАСЫ
# =====================================================

st.divider()
st.subheader("📊 5. Жоба статистикасы")

max_x, max_y = get_house_size(current_df)

total_area = (
    current_df["Ұзындығы"] * current_df["Ені"]
).sum()

c1, c2, c3, c4 = st.columns(4)

c1.metric("Бөлме саны", len(current_df))
c2.metric("Бөлмелер ауданы", f"{total_area:.2f} м²")
c3.metric("Жоспар өлшемі", f"{max_x:.1f} × {max_y:.1f} м")
c4.metric("Есік / терезе", len(current_openings))


# =====================================================
# 17. PNG / PDF / DXF ЭКСПОРТ
# =====================================================

st.divider()
st.subheader("📥 6. Жобаны жүктеу")

fig_export = create_2d_plot(current_df, current_openings)

png_buffer = io.BytesIO()

fig_export.savefig(
    png_buffer,
    format="png",
    dpi=200,
    bbox_inches="tight"
)

png_buffer.seek(0)

pdf_buffer = io.BytesIO()

fig_export.savefig(
    pdf_buffer,
    format="pdf",
    bbox_inches="tight"
)

pdf_buffer.seek(0)

dxf_data = create_dxf(current_df, current_openings)

d1, d2, d3 = st.columns(3)

with d1:
    st.download_button(
        "🖼️ PNG жүктеу",
        data=png_buffer,
        file_name="planai_house_plan.png",
        mime="image/png",
        use_container_width=True
    )

with d2:
    st.download_button(
        "📄 PDF жүктеу",
        data=pdf_buffer,
        file_name="planai_house_plan.pdf",
        mime="application/pdf",
        use_container_width=True
    )

with d3:
    st.download_button(
        "📐 DXF жүктеу",
        data=dxf_data,
        file_name="planai_house_plan.dxf",
        mime="application/dxf",
        use_container_width=True
    )

plt.close(fig_export)


# =====================================================
# 18. ТӨМЕНГІ АҚПАРАТ
# =====================================================

st.divider()

st.caption(
    "PlanAI — үй жоспарын бастапқы жобалау прототипі. "
    "DXF файлында бөлме контурлары, атаулар, есік және "
    "терезе белгілері бар. Бұл толық құрылыс-жобалау құжаты емес."
)
