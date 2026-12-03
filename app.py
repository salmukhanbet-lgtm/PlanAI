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


def snap_rooms(df, grid=0.1, tolerance=0.25):
    """
    Бөлмелерді 0.1 м торға және жақын бөлме шекараларына туралайды.
    Бөлме өлшемдерін өзгертпейді және мүмкіндігінше қабаттасуды болдырмайды.
    """
    result = df.copy().reset_index(drop=True)

    def overlaps(x1, y1, length1, width1, other):
        eps = 1e-6
        return (
            x1 < float(other["X"]) + float(other["Ұзындығы"]) - eps
            and x1 + length1 > float(other["X"]) + eps
            and y1 < float(other["Y"]) + float(other["Ені"]) - eps
            and y1 + width1 > float(other["Y"]) + eps
        )

    for i in range(len(result)):
        room = result.iloc[i]
        raw_x = float(room["X"])
        raw_y = float(room["Y"])
        length = float(room["Ұзындығы"])
        width = float(room["Ені"])

        grid_x = round(raw_x / grid) * grid
        grid_y = round(raw_y / grid) * grid

        x_candidates = {grid_x}
        y_candidates = {grid_y}

        for j in range(len(result)):
            if i == j:
                continue

            other = result.iloc[j]
            ox = float(other["X"])
            oy = float(other["Y"])
            olen = float(other["Ұзындығы"])
            owid = float(other["Ені"])

            possible_x = [
                ox,
                ox + olen,
                ox - length,
                ox + olen - length
            ]

            possible_y = [
                oy,
                oy + owid,
                oy - width,
                oy + owid - width
            ]

            for value in possible_x:
                if abs(value - raw_x) <= tolerance:
                    x_candidates.add(max(0.0, value))

            for value in possible_y:
                if abs(value - raw_y) <= tolerance:
                    y_candidates.add(max(0.0, value))

        valid_options = []

        for candidate_x in x_candidates:
            for candidate_y in y_candidates:
                has_overlap = False

                for j in range(len(result)):
                    if i == j:
                        continue

                    if overlaps(
                        candidate_x,
                        candidate_y,
                        length,
                        width,
                        result.iloc[j]
                    ):
                        has_overlap = True
                        break

                if not has_overlap:
                    distance = (
                        (candidate_x - raw_x) ** 2
                        + (candidate_y - raw_y) ** 2
                    )

                    makes_shared_wall = False

                    for j in range(len(result)):
                        if i == j:
                            continue

                        other = result.iloc[j]

                        ox = float(other["X"])
                        oy = float(other["Y"])
                        olen = float(other["Ұзындығы"])
                        owid = float(other["Ені"])

                        vertical_overlap = (
                            candidate_y < oy + owid - 1e-6
                            and candidate_y + width > oy + 1e-6
                        )

                        horizontal_overlap = (
                            candidate_x < ox + olen - 1e-6
                            and candidate_x + length > ox + 1e-6
                        )

                        touches_x = (
                            abs(candidate_x - (ox + olen)) < 1e-6
                            or abs(candidate_x + length - ox) < 1e-6
                        )

                        touches_y = (
                            abs(candidate_y - (oy + owid)) < 1e-6
                            or abs(candidate_y + width - oy) < 1e-6
                        )

                        if (
                            (touches_x and vertical_overlap)
                            or (touches_y and horizontal_overlap)
                        ):
                            makes_shared_wall = True
                            break

                    priority = 0 if makes_shared_wall else 1

                    valid_options.append(
                        (priority, distance, candidate_x, candidate_y)
                    )

        if valid_options:
            _, _, best_x, best_y = min(
                valid_options,
                key=lambda item: (item[0], item[1])
            )

            result.at[i, "X"] = round(best_x, 2)
            result.at[i, "Y"] = round(best_y, 2)

        else:
            result.at[i, "X"] = round(max(0.0, grid_x), 2)
            result.at[i, "Y"] = round(max(0.0, grid_y), 2)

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

    return arrange_rooms(clean_rooms(pd.DataFrame(rooms)))


# =====================================================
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

            color = (
                "#168B45"
                if opening["Түрі"] == "Есік"
                else "#1683C4"
            )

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
