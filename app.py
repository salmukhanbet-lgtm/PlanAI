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
# 1. Р‘Р•Рў Р‘РђРџРўРђРЈР›РђР Р«
# =====================================================

st.set_page_config(
    page_title="PlanAI вЂ” Т®Р№ Р¶РѕР±Р°Р»Р°Сѓ",
    page_icon="рџЏ ",
    layout="wide"
)

st.title("рџЏ  PlanAI")
st.caption("AI РєУ©РјРµРіС–РјРµРЅ ТЇР№ Р¶РѕСЃРїР°СЂС‹РЅ Р¶РѕР±Р°Р»Р°Сѓ РїР»Р°С‚С„РѕСЂРјР°СЃС‹")


# =====================================================
# 2. Р‘РђРЎРўРђРџТљР« Р”Р•Р Р•РљРўР•Р 
# =====================================================

DEFAULT_ROOMS = [
    {"Р‘У©Р»РјРµ": "ТљРѕРЅР°Т› Р±У©Р»РјРµ", "Т°Р·С‹РЅРґС‹Т“С‹": 5.0, "Р•РЅС–": 4.0, "X": 0.0, "Y": 0.0},
    {"Р‘У©Р»РјРµ": "РђСЃ ТЇР№", "Т°Р·С‹РЅРґС‹Т“С‹": 3.5, "Р•РЅС–": 3.0, "X": 5.0, "Y": 0.0},
    {"Р‘У©Р»РјРµ": "Р–Р°С‚С‹РЅ Р±У©Р»РјРµ 1", "Т°Р·С‹РЅРґС‹Т“С‹": 4.0, "Р•РЅС–": 3.5, "X": 0.0, "Y": 4.0},
    {"Р‘У©Р»РјРµ": "Р–Р°С‚С‹РЅ Р±У©Р»РјРµ 2", "Т°Р·С‹РЅРґС‹Т“С‹": 3.5, "Р•РЅС–": 3.0, "X": 4.0, "Y": 4.0},
    {"Р‘У©Р»РјРµ": "Р–СѓС‹РЅР°С‚С‹РЅ Р±У©Р»РјРµ", "Т°Р·С‹РЅРґС‹Т“С‹": 2.5, "Р•РЅС–": 2.0, "X": 7.5, "Y": 3.0},
    {"Р‘У©Р»РјРµ": "Р”У™Р»С–Р·", "Т°Р·С‹РЅРґС‹Т“С‹": 3.0, "Р•РЅС–": 1.8, "X": 0.0, "Y": 7.5},
]

COLORS = [
    "#D8EAF5", "#FCE4D6", "#E2F0D9", "#FFF2CC",
    "#E4DFEC", "#DDEBF7", "#F4CCCC", "#D9EAD3"
]

if "rooms" not in st.session_state:
    st.session_state.rooms = pd.DataFrame(DEFAULT_ROOMS)

if "openings" not in st.session_state:
    st.session_state.openings = pd.DataFrame(columns=[
        "РўТЇСЂС–", "Р‘У©Р»РјРµ", "ТљР°Р±С‹СЂТ“Р°", "ТљР°С€С‹Т›С‚С‹Т›", "Р•РЅС–", "Р‘РёС–РєС‚С–РіС–"
    ])

if "canvas_version" not in st.session_state:
    st.session_state.canvas_version = 0


# =====================================================
# 3. Р‘УЁР›РњР•Р›Р•Р Р”Р† РўР•РљРЎР•Р РЈ
# =====================================================

def clean_rooms(df):
    df = df.copy()

    required = ["Р‘У©Р»РјРµ", "Т°Р·С‹РЅРґС‹Т“С‹", "Р•РЅС–", "X", "Y"]

    for col in required:
        if col not in df.columns:
            raise ValueError(f"{col} Р±Р°Т“Р°РЅС‹ С‚Р°Р±С‹Р»РјР°РґС‹.")

    df["Р‘У©Р»РјРµ"] = df["Р‘У©Р»РјРµ"].fillna("Р‘У©Р»РјРµ").astype(str)

    for col in ["Т°Р·С‹РЅРґС‹Т“С‹", "Р•РЅС–", "X", "Y"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    if df[["Т°Р·С‹РЅРґС‹Т“С‹", "Р•РЅС–", "X", "Y"]].isna().any().any():
        raise ValueError("УЁР»С€РµРјРґРµСЂ РјРµРЅ РєРѕРѕСЂРґРёРЅР°С‚С‚Р°СЂ СЃР°РЅ Р±РѕР»СѓС‹ РєРµСЂРµРє.")

    if (df["Т°Р·С‹РЅРґС‹Т“С‹"] <= 0).any() or (df["Р•РЅС–"] <= 0).any():
        raise ValueError("Р‘У©Р»РјРµ У©Р»С€РµРјРґРµСЂС– РЅУ©Р»РґРµРЅ ТЇР»РєРµРЅ Р±РѕР»СѓС‹ РєРµСЂРµРє.")

    if (df["Т°Р·С‹РЅРґС‹Т“С‹"] > 30).any() or (df["Р•РЅС–"] > 30).any():
        raise ValueError("Р‘У©Р»РјРµ У©Р»С€РµРјС– 30 РјРµС‚СЂРґРµРЅ Р°СЃРїР°СѓС‹ РєРµСЂРµРє.")

    if (df["X"] < 0).any() or (df["Y"] < 0).any():
        raise ValueError("X Р¶У™РЅРµ Y С‚РµСЂС–СЃ Р±РѕР»РјР°СѓС‹ РєРµСЂРµРє.")

    return df.reset_index(drop=True)


def arrange_rooms(df, max_width=12):
    df = df.copy()

    x = 0.0
    y = 0.0
    row_height = 0.0

    for i in df.index:
        length = float(df.loc[i, "Т°Р·С‹РЅРґС‹Т“С‹"])
        width = float(df.loc[i, "Р•РЅС–"])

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
        float((df["X"] + df["Т°Р·С‹РЅРґС‹Т“С‹"]).max()),
        float((df["Y"] + df["Р•РЅС–"]).max())
    )


def check_collisions(df):
    collisions = []

    for i in range(len(df)):
        for j in range(i + 1, len(df)):
            a = df.iloc[i]
            b = df.iloc[j]

            overlap_x = (
                a["X"] < b["X"] + b["Т°Р·С‹РЅРґС‹Т“С‹"]
                and a["X"] + a["Т°Р·С‹РЅРґС‹Т“С‹"] > b["X"]
            )

            overlap_y = (
                a["Y"] < b["Y"] + b["Р•РЅС–"]
                and a["Y"] + a["Р•РЅС–"] > b["Y"]
            )

            if overlap_x and overlap_y:
                collisions.append(
                    f"{a['Р‘У©Р»РјРµ']} Р¶У™РЅРµ {b['Р‘У©Р»РјРµ']}"
                )

    return collisions


def snap_rooms(df, grid=0.1, tolerance=0.25):
    """
    Р‘У©Р»РјРµР»РµСЂРґС– 0.1 Рј С‚РѕСЂТ“Р° Р¶У™РЅРµ Р¶Р°Т›С‹РЅ Р±У©Р»РјРµ С€РµРєР°СЂР°Р»Р°СЂС‹РЅР° С‚СѓСЂР°Р»Р°Р№РґС‹.
    Р‘У©Р»РјРµ У©Р»С€РµРјРґРµСЂС–РЅ У©Р·РіРµСЂС‚РїРµР№РґС– Р¶У™РЅРµ РјТЇРјРєС–РЅРґС–РіС–РЅС€Рµ Т›Р°Р±Р°С‚С‚Р°СЃСѓРґС‹ Р±РѕР»РґС‹СЂРјР°Р№РґС‹.
    """
    result = df.copy().reset_index(drop=True)

    def overlaps(x1, y1, length1, width1, other):
        eps = 1e-6
        return (
            x1 < float(other["X"]) + float(other["Т°Р·С‹РЅРґС‹Т“С‹"]) - eps
            and x1 + length1 > float(other["X"]) + eps
            and y1 < float(other["Y"]) + float(other["Р•РЅС–"]) - eps
            and y1 + width1 > float(other["Y"]) + eps
        )

    for i in range(len(result)):
        room = result.iloc[i]
        raw_x = float(room["X"])
        raw_y = float(room["Y"])
        length = float(room["Т°Р·С‹РЅРґС‹Т“С‹"])
        width = float(room["Р•РЅС–"])

        # УРґРµРїРєС– РЅТ±СЃТ›Р° вЂ” 10 СЃРј С‚РѕСЂТ“Р° РґУ©ТЈРіРµР»РµРєС‚РµСѓ.
        grid_x = round(raw_x / grid) * grid
        grid_y = round(raw_y / grid) * grid

        x_candidates = {grid_x}
        y_candidates = {grid_y}
        adjacent_x = set()
        adjacent_y = set()

        # Р–Р°Т›С‹РЅ Р±У©Р»РјРµР»РµСЂРґС–ТЈ С€РµРєР°СЂР°Р»Р°СЂС‹РЅР° РґУ™Р» РєРµР»РµС‚С–РЅ РєРѕРѕСЂРґРёРЅР°С‚Р°Р»Р°СЂРґС‹ С–Р·РґРµСѓ.
        for j in range(len(result)):
            if i == j:
                continue

            other = result.iloc[j]
            ox = float(other["X"])
            oy = float(other["Y"])
            olen = float(other["Т°Р·С‹РЅРґС‹Т“С‹"])
            owid = float(other["Р•РЅС–"])

            possible_x = [
                ox,                  # СЃРѕР» Р¶Р°Т› С€РµС‚С‚РµСЂС– Р±С–СЂ СЃС‹Р·С‹Т›С‚Р°
                ox + olen,           # РѕСЃС‹ Р±У©Р»РјРµРЅС–ТЈ СЃРѕР» Р¶Р°Т“С‹ РєУ©СЂС€С– Р±У©Р»РјРµРЅС–ТЈ РѕТЈ Р¶Р°Т“С‹РЅР°
                ox - length,         # РѕСЃС‹ Р±У©Р»РјРµРЅС–ТЈ РѕТЈ Р¶Р°Т“С‹ РєУ©СЂС€С–РЅС–ТЈ СЃРѕР» Р¶Р°Т“С‹РЅР°
                ox + olen - length   # РѕТЈ Р¶Р°Т› С€РµС‚С‚РµСЂС– Р±С–СЂ СЃС‹Р·С‹Т›С‚Р°
            ]
            possible_y = [
                oy,
                oy + owid,
                oy - width,
                oy + owid - width
            ]

            # РђР»Т“Р°С€Т›С‹ РµРєС–/ТЇС€С–РЅС€С– РјУ™РЅРґРµСЂ вЂ” Т›Р°Р±С‹СЂТ“Р°Р»Р°СЂРґС‹ С‚ТЇР№С–СЃС‚С–СЂСѓ РЅТ±СЃТ›Р°Р»Р°СЂС‹.
            for value in [ox + olen, ox - length]:
                if abs(value - raw_x) <= tolerance:
                    adjacent_x.add(max(0.0, value))
            for value in [oy + owid, oy - width]:
                if abs(value - raw_y) <= tolerance:
                    adjacent_y.add(max(0.0, value))

            for value in possible_x:
                if abs(value - raw_x) <= tolerance:
                    x_candidates.add(max(0.0, value))
            for value in possible_y:
                if abs(value - raw_y) <= tolerance:
                    y_candidates.add(max(0.0, value))

        # Р•ТЈ Р¶Р°Т›С‹РЅ X/Y Р¶Т±Р±С‹РЅ С‚Р°ТЈРґР°Р№РјС‹Р·; Р±Р°СЃТ›Р° Р±У©Р»РјРµР»РµСЂРјРµРЅ Т›Р°Р±Р°С‚С‚Р°СЃРїР°СѓС‹ РєРµСЂРµРє.
        valid_options = []
        for candidate_x in x_candidates:
            for candidate_y in y_candidates:
                has_overlap = False
                for j in range(len(result)):
                    if i == j:
                        continue
                    if overlaps(
                        candidate_x, candidate_y, length, width, result.iloc[j]
                    ):
                        has_overlap = True
                        break

                if not has_overlap:
                    distance = (
                        (candidate_x - raw_x) ** 2
                        + (candidate_y - raw_y) ** 2
                    )

                    # ТљР°Р±С‹СЂТ“Р°Р»Р°СЂРґС‹ РЅР°Т›С‚С‹ С‚ТЇР№С–СЃС‚С–СЂСѓРґС– Р¶Р°Р№ С‚РѕСЂТ“Р° РґУ©ТЈРіРµР»РµРєС‚РµСѓРґРµРЅ Р¶РѕТ“Р°СЂС‹ Т›РѕСЏРјС‹Р·.
                    makes_shared_wall = False
                    for j in range(len(result)):
                        if i == j:
                            continue
                        other = result.iloc[j]
                        ox = float(other["X"])
                        oy = float(other["Y"])
                        olen = float(other["Т°Р·С‹РЅРґС‹Т“С‹"])
                        owid = float(other["Р•РЅС–"])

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

                        if (touches_x and vertical_overlap) or (
                            touches_y and horizontal_overlap
                        ):
                            makes_shared_wall = True
                            break

                    priority = 0 if makes_shared_wall else 1
                    valid_options.append(
                        (priority, distance, candidate_x, candidate_y)
                    )

        if valid_options:
            _, _, best_x, best_y = min(
                valid_options, key=lambda item: (item[0], item[1])
            )
            result.at[i, "X"] = round(best_x, 2)
            result.at[i, "Y"] = round(best_y, 2)
        else:
            # Р•РіРµСЂ Т›Р°Р±Р°С‚С‚Р°СЃСѓСЃС‹Р· С‚СѓСЂР°Р»Р°Сѓ РјТЇРјРєС–РЅ Р±РѕР»РјР°СЃР°, С‚РµРє С‚РѕСЂТ“Р° РєРµР»С‚С–СЂРµРјС–Р·.
            result.at[i, "X"] = round(max(0.0, grid_x), 2)
            result.at[i, "Y"] = round(max(0.0, grid_y), 2)

    return result


# =====================================================
# 4. Р•РЎР†Рљ РџР•Рќ РўР•Р Р•Р—Р•РќР† РўР•РљРЎР•Р РЈ
# =====================================================

WALLS = ["РўУ©РјРµРЅРіС–", "Р–РѕТ“Р°СЂТ“С‹", "РЎРѕР» Р¶Р°Т›", "РћТЈ Р¶Р°Т›"]


def clean_openings(openings, rooms):
    openings = openings.copy()

    columns = [
        "РўТЇСЂС–", "Р‘У©Р»РјРµ", "ТљР°Р±С‹СЂТ“Р°",
        "ТљР°С€С‹Т›С‚С‹Т›", "Р•РЅС–", "Р‘РёС–РєС‚С–РіС–"
    ]

    if openings.empty:
        return pd.DataFrame(columns=columns)

    for col in columns:
        if col not in openings.columns:
            raise ValueError(f"{col} Р±Р°Т“Р°РЅС‹ С‚Р°Р±С‹Р»РјР°РґС‹.")

    for col in ["ТљР°С€С‹Т›С‚С‹Т›", "Р•РЅС–", "Р‘РёС–РєС‚С–РіС–"]:
        openings[col] = pd.to_numeric(
            openings[col], errors="coerce"
        )

    if openings[["ТљР°С€С‹Т›С‚С‹Т›", "Р•РЅС–", "Р‘РёС–РєС‚С–РіС–"]].isna().any().any():
        raise ValueError("Р•СЃС–Рє РїРµРЅ С‚РµСЂРµР·Рµ У©Р»С€РµРјРґРµСЂС– СЃР°РЅ Р±РѕР»СѓС‹ РєРµСЂРµРє.")

    if not openings["РўТЇСЂС–"].isin(["Р•СЃС–Рє", "РўРµСЂРµР·Рµ"]).all():
        raise ValueError("РўТЇСЂС– Р•СЃС–Рє РЅРµРјРµСЃРµ РўРµСЂРµР·Рµ Р±РѕР»СѓС‹ РєРµСЂРµРє.")

    if not openings["ТљР°Р±С‹СЂТ“Р°"].isin(WALLS).all():
        raise ValueError("ТљР°Р±С‹СЂТ“Р° Р°С‚Р°СѓС‹ РґТ±СЂС‹СЃ РµРјРµСЃ.")

    if (openings["Р•РЅС–"] <= 0).any():
        raise ValueError("Р•РЅС– РЅУ©Р»РґРµРЅ ТЇР»РєРµРЅ Р±РѕР»СѓС‹ РєРµСЂРµРє.")

    if (openings["Р‘РёС–РєС‚С–РіС–"] <= 0).any():
        raise ValueError("Р‘РёС–РєС‚С–РіС– РЅУ©Р»РґРµРЅ ТЇР»РєРµРЅ Р±РѕР»СѓС‹ РєРµСЂРµРє.")

    for _, opening in openings.iterrows():
        matching = rooms[rooms["Р‘У©Р»РјРµ"] == opening["Р‘У©Р»РјРµ"]]

        if matching.empty:
            raise ValueError(
                f"{opening['Р‘У©Р»РјРµ']} Р±У©Р»РјРµСЃС– С‚Р°Р±С‹Р»РјР°РґС‹."
            )

        room = matching.iloc[0]

        horizontal = opening["ТљР°Р±С‹СЂТ“Р°"] in ["РўУ©РјРµРЅРіС–", "Р–РѕТ“Р°СЂТ“С‹"]
        wall_length = (
            room["Т°Р·С‹РЅРґС‹Т“С‹"] if horizontal else room["Р•РЅС–"]
        )

        if opening["ТљР°С€С‹Т›С‚С‹Т›"] < 0:
            raise ValueError("ТљР°С€С‹Т›С‚С‹Т› С‚РµСЂС–СЃ Р±РѕР»РјР°СѓС‹ РєРµСЂРµРє.")

        if opening["ТљР°С€С‹Т›С‚С‹Т›"] + opening["Р•РЅС–"] > wall_length:
            raise ValueError(
                f"{opening['Р‘У©Р»РјРµ']} Р±У©Р»РјРµСЃС–РЅРґРµРіС– "
                f"{opening['РўТЇСЂС–']} Т›Р°Р±С‹СЂТ“Р° С€РµРєР°СЂР°СЃС‹РЅР°РЅ С€С‹Т“С‹Рї С‚Т±СЂ."
            )

    return openings.reset_index(drop=True)


def opening_geometry(room, opening):
    x = float(room["X"])
    y = float(room["Y"])
    length = float(room["Т°Р·С‹РЅРґС‹Т“С‹"])
    width = float(room["Р•РЅС–"])

    offset = float(opening["ТљР°С€С‹Т›С‚С‹Т›"])
    opening_width = float(opening["Р•РЅС–"])
    wall = opening["ТљР°Р±С‹СЂТ“Р°"]

    if wall == "РўУ©РјРµРЅРіС–":
        return (
            (x + offset, y),
            (x + offset + opening_width, y)
        )

    if wall == "Р–РѕТ“Р°СЂТ“С‹":
        return (
            (x + offset, y + width),
            (x + offset + opening_width, y + width)
        )

    if wall == "РЎРѕР» Р¶Р°Т›":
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
РЎРµРЅ ТЇР№ Р¶РѕР±Р°Р»Р°СѓС€С‹ РєУ©РјРµРєС€С–СЃС–ТЈ.

РџР°Р№РґР°Р»Р°РЅСѓС€С‹ СЃТ±СЂР°РЅС‹СЃС‹:
{prompt}

5-8 Р±У©Р»РјРµРґРµРЅ С‚Т±СЂР°С‚С‹РЅ ТЇР№ Р¶РѕСЃРїР°СЂС‹РЅ Т±СЃС‹РЅ.

РўРµРє JSON С„РѕСЂРјР°С‚С‹РЅРґР° Р¶Р°СѓР°Рї Р±РµСЂ:
{{
  "rooms": [
    {{
      "name": "ТљРѕРЅР°Т› Р±У©Р»РјРµ",
      "length": 5.0,
      "width": 4.0
    }}
  ]
}}

РўР°Р»Р°РїС‚Р°СЂ:
- УЁР»С€РµРјРґРµСЂ РјРµС‚СЂРјРµРЅ Р±РµСЂС–Р»РµРґС–.
- Т°Р·С‹РЅРґС‹Т“С‹ РјРµРЅ РµРЅС– 1.5 РїРµРЅ 12 РјРµС‚СЂ Р°СЂР°Р»С‹Т“С‹РЅРґР° Р±РѕР»СЃС‹РЅ.
- Р‘У©Р»РјРµ Р°С‚Р°СѓР»Р°СЂС‹ Т›Р°Р·Р°Т› С‚С–Р»С–РЅРґРµ Р±РѕР»СЃС‹РЅ.
- УЁРјС–СЂРґРµ Т›РѕР»РґР°РЅСѓТ“Р° Р±РѕР»Р°С‚С‹РЅ У©Р»С€РµРјРґРµСЂРґС– Т±СЃС‹РЅ.
"""

    response = client.models.generate_content(
        model="gemini-3.8-flash",
        contents=instruction
    )

    if not response.text:
        raise ValueError("AI Р±РѕСЃ Р¶Р°СѓР°Рї Т›Р°Р№С‚Р°СЂРґС‹.")

    answer = response.text.strip()
    answer = re.sub(r"^```json\s*", "", answer)
    answer = re.sub(r"^```\s*", "", answer)
    answer = re.sub(r"\s*```$", "", answer)

    data = json.loads(answer)

    if "rooms" not in data:
        raise ValueError("AI Р¶Р°СѓР°Р±С‹РЅРґР° rooms С‚С–Р·С–РјС– Р¶РѕТ›.")

    rooms = []

    for item in data["rooms"]:
        rooms.append({
            "Р‘У©Р»РјРµ": str(item["name"]),
            "Т°Р·С‹РЅРґС‹Т“С‹": float(item["length"]),
            "Р•РЅС–": float(item["width"]),
            "X": 0.0,
            "Y": 0.0
        })

    if not 1 <= len(rooms) <= 12:
        raise ValueError("Р‘У©Р»РјРµР»РµСЂ СЃР°РЅС‹ 1 РјРµРЅ 12 Р°СЂР°Р»С‹Т“С‹РЅРґР° Р±РѕР»СѓС‹ РєРµСЂРµРє.")

    return arrange_rooms(clean_rooms(pd.DataFrame(rooms)))


# =====================================================
# 6. 2D Р–РћРЎРџРђР 
# =====================================================

def create_2d_plot(rooms, openings):
    max_x, max_y = get_house_size(rooms)

    fig, ax = plt.subplots(figsize=(12, 8))

    for i, room in rooms.iterrows():
        x = float(room["X"])
        y = float(room["Y"])
        length = float(room["Т°Р·С‹РЅРґС‹Т“С‹"])
        width = float(room["Р•РЅС–"])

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
            f"{room['Р‘У©Р»РјРµ']}\n{length:.1f} Г— {width:.1f} Рј",
            ha="center",
            va="center",
            fontsize=9
        )

    if not openings.empty:
        for _, opening in openings.iterrows():
            room_match = rooms[
                rooms["Р‘У©Р»РјРµ"] == opening["Р‘У©Р»РјРµ"]
            ]

            if room_match.empty:
                continue

            room = room_match.iloc[0]
            p1, p2 = opening_geometry(room, opening)

            color = "#168B45" if opening["РўТЇСЂС–"] == "Р•СЃС–Рє" else "#1683C4"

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
                "Р•" if opening["РўТЇСЂС–"] == "Р•СЃС–Рє" else "Рў",
                color=color,
                fontsize=8,
                ha="center",
                va="bottom"
            )

    ax.set_xlim(-0.5, max_x + 0.5)
    ax.set_ylim(-0.5, max_y + 0.5)
    ax.set_aspect("equal")
    ax.set_xlabel("X вЂ” РјРµС‚СЂ")
    ax.set_ylabel("Y вЂ” РјРµС‚СЂ")
    ax.set_title("PlanAI вЂ” 2D ТЇР№ Р¶РѕСЃРїР°СЂС‹")
    ax.grid(True, alpha=0.2)

    return fig


# =====================================================
# 7. 3D Р–РћРЎРџРђР 
# =====================================================

def create_3d_plot(df):
    fig = go.Figure()
    wall_height = 2.8

    for _, room in df.iterrows():
        x = float(room["X"])
        y = float(room["Y"])
        length = float(room["Т°Р·С‹РЅРґС‹Т“С‹"])
        width = float(room["Р•РЅС–"])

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
            text=[room["Р‘У©Р»РјРµ"]],
            showlegend=False
        ))

    fig.update_layout(
        title="PlanAI вЂ” 3D ТЇР№ Р¶РѕСЃРїР°СЂС‹",
        scene=dict(
            xaxis_title="X (Рј)",
            yaxis_title="Y (Рј)",
            zaxis_title="Р‘РёС–РєС‚С–Рє (Рј)",
            aspectmode="data"
        ),
        height=650,
        margin=dict(l=0, r=0, b=0, t=50)
    )

    return fig


# =====================================================
# 8. DXF Р­РљРЎРџРћР РўР«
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
        length = float(room["Т°Р·С‹РЅРґС‹Т“С‹"])
        width = float(room["Р•РЅС–"])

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
            f"{room['Р‘У©Р»РјРµ']} {length:.1f}x{width:.1f}m",
            dxfattribs={
                "layer": "TEXT",
                "height": 0.25,
                "insert": (x + length / 2, y + width / 2)
            }
        )

    for _, opening in openings.iterrows():
        room_match = rooms[
            rooms["Р‘У©Р»РјРµ"] == opening["Р‘У©Р»РјРµ"]
        ]

        if room_match.empty:
            continue

        room = room_match.iloc[0]
        p1, p2 = opening_geometry(room, opening)

        layer = (
            "DOORS" if opening["РўТЇСЂС–"] == "Р•СЃС–Рє"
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
            f"{opening['РўТЇСЂС–']} {opening['Р•РЅС–']:.2f}m",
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
# 9. SIDEBAR вЂ” AI Р‘РђРЎТљРђР РЈ
# =====================================================

st.sidebar.header("вљ™пёЏ Р–РѕР±Р° РїР°СЂР°РјРµС‚СЂР»РµСЂС–")

st.sidebar.info(
    "AI Р±У©Р»РјРµ У©Р»С€РµРјРґРµСЂС–РЅ Т±СЃС‹РЅР°РґС‹. "
    "Р‘У©Р»РјРµР»РµСЂРґС– У©Р·РіРµСЂС‚С–Рї, РµСЃС–Рє РїРµРЅ С‚РµСЂРµР·Рµ Т›РѕСЃР° Р°Р»Р°СЃС‹ТЈ."
)

try:
    api_key = st.secrets.get("GEMINI_API_KEY")
    if api_key:
        api_key = str(api_key).strip()
except Exception:
    api_key = None

st.sidebar.subheader("рџ¤– AI Р°СЂТ›С‹Р»С‹ Р¶РѕСЃРїР°СЂ Р¶Р°СЃР°Сѓ")

ai_prompt = st.sidebar.text_area(
    "ТљР°РЅРґР°Р№ ТЇР№ Т›Р°Р¶РµС‚?",
    value="120 С€Р°СЂС€С‹ РјРµС‚СЂР»С–Рє, 3 Р¶Р°С‚С‹РЅ Р±У©Р»РјРµСЃС– Р±Р°СЂ Р·Р°РјР°РЅР°СѓРё ТЇР№ Р¶РѕР±Р°СЃС‹РЅ Р¶Р°СЃР°."
)

if st.sidebar.button("вњЁ AI Р¶РѕСЃРїР°СЂ Т±СЃС‹РЅСЃС‹РЅ", use_container_width=True):
    if not api_key:
        st.sidebar.error("GEMINI_API_KEY С‚Р°Р±С‹Р»РјР°РґС‹. Secrets Р±У©Р»С–РјС–РЅ С‚РµРєСЃРµСЂ.")
    else:
        try:
            with st.spinner("AI ТЇР№ Р¶РѕСЃРїР°СЂС‹РЅ РґР°Р№С‹РЅРґР°Рї Р¶Р°С‚С‹СЂ..."):
                new_df = generate_ai_rooms(ai_prompt, api_key)

            st.session_state.rooms = new_df
            st.session_state.openings = pd.DataFrame(columns=[
                "РўТЇСЂС–", "Р‘У©Р»РјРµ", "ТљР°Р±С‹СЂТ“Р°",
                "ТљР°С€С‹Т›С‚С‹Т›", "Р•РЅС–", "Р‘РёС–РєС‚С–РіС–"
            ])
            st.session_state.canvas_version += 1
            st.rerun()

        except Exception as e:
            st.sidebar.error(
                f"Gemini Т›Р°С‚РµСЃС– ({type(e).__name__}): {e}"
            )
            st.sidebar.caption(
                "ТљР°С‚Рµ РјУ™С‚С–РЅС–РЅ С‚РѕР»С‹Т› Т›Р°СЂР°Рї С€С‹Т›. API РєС–Р»С‚С–РЅ С‡Р°С‚Т›Р° Р¶С–Р±РµСЂРјРµ."
            )


# =====================================================
# 10. Р‘УЁР›РњР• УЁР›РЁР•РњР”Р•Р Р†
# =====================================================

st.subheader("рџ“ђ 1. Р‘У©Р»РјРµ У©Р»С€РµРјРґРµСЂС–РЅ У©Р·РіРµСЂС‚Сѓ")

edited_df = st.data_editor(
    st.session_state.rooms,
    num_rows="dynamic",
    use_container_width=True,
    key=f"room_editor_{st.session_state.canvas_version}",
    column_config={
        "Р‘У©Р»РјРµ": st.column_config.TextColumn("Р‘У©Р»РјРµ Р°С‚Р°СѓС‹"),
        "Т°Р·С‹РЅРґС‹Т“С‹": st.column_config.NumberColumn(
            "Т°Р·С‹РЅРґС‹Т“С‹ (Рј)", min_value=0.1, max_value=30.0, step=0.1
        ),
        "Р•РЅС–": st.column_config.NumberColumn(
            "Р•РЅС– (Рј)", min_value=0.1, max_value=30.0, step=0.1
        ),
        "X": st.column_config.NumberColumn(
            "X РєРѕРѕСЂРґРёРЅР°С‚Р°СЃС‹ (Рј)", min_value=0.0, step=0.1
        ),
        "Y": st.column_config.NumberColumn(
            "Y РєРѕРѕСЂРґРёРЅР°С‚Р°СЃС‹ (Рј)", min_value=0.0, step=0.1
        )
    }
)

c1, c2 = st.columns(2)

with c1:
    if st.button("рџ’ѕ Р‘У©Р»РјРµР»РµСЂРґС– СЃР°Т›С‚Р°Сѓ", use_container_width=True):
        try:
            st.session_state.rooms = clean_rooms(edited_df)
            st.session_state.canvas_version += 1
            st.rerun()
        except Exception as e:
            st.error(str(e))

with c2:
    if st.button("в†©пёЏ Р‘Р°СЃС‚Р°РїТ›С‹ Р¶РѕСЃРїР°СЂТ“Р° Т›Р°Р№С‚Сѓ", use_container_width=True):
        st.session_state.rooms = pd.DataFrame(DEFAULT_ROOMS)
        st.session_state.openings = pd.DataFrame(columns=[
            "РўТЇСЂС–", "Р‘У©Р»РјРµ", "ТљР°Р±С‹СЂТ“Р°",
            "ТљР°С€С‹Т›С‚С‹Т›", "Р•РЅС–", "Р‘РёС–РєС‚С–РіС–"
        ])
        st.session_state.canvas_version += 1
        st.rerun()


# =====================================================
# 11. Р•РЎР†Рљ РџР•Рќ РўР•Р Р•Р—Р• ТљРћРЎРЈ
# =====================================================

st.divider()
st.subheader("рџљЄ 2. Р•СЃС–Рє РїРµРЅ С‚РµСЂРµР·Рµ РѕСЂРЅР°Р»Р°СЃС‚С‹СЂСѓ")

rooms = clean_rooms(st.session_state.rooms)
room_names = rooms["Р‘У©Р»РјРµ"].tolist()

with st.container(border=True):
    col1, col2, col3 = st.columns(3)

    with col1:
        opening_type = st.selectbox(
            "Р­Р»РµРјРµРЅС‚ С‚ТЇСЂС–",
            ["Р•СЃС–Рє", "РўРµСЂРµР·Рµ"]
        )

    with col2:
        selected_room = st.selectbox(
            "ТљР°Р№ Р±У©Р»РјРµРіРµ?",
            room_names
        )

    with col3:
        selected_wall = st.selectbox(
            "ТљР°Р№ Т›Р°Р±С‹СЂТ“Р°Т“Р°?",
            WALLS
        )

    room_data = rooms[
        rooms["Р‘У©Р»РјРµ"] == selected_room
    ].iloc[0]

    wall_length = (
        float(room_data["Т°Р·С‹РЅРґС‹Т“С‹"])
        if selected_wall in ["РўУ©РјРµРЅРіС–", "Р–РѕТ“Р°СЂТ“С‹"]
        else float(room_data["Р•РЅС–"])
    )

    col4, col5, col6 = st.columns(3)

    with col4:
        opening_width = st.number_input(
            "Р•РЅС– (Рј)",
            min_value=0.3,
            max_value=5.0,
            value=0.9 if opening_type == "Р•СЃС–Рє" else 1.2,
            step=0.1
        )

    with col5:
        opening_height = st.number_input(
            "Р‘РёС–РєС‚С–РіС– (Рј)",
            min_value=0.3,
            max_value=4.0,
            value=2.1 if opening_type == "Р•СЃС–Рє" else 1.2,
            step=0.1
        )

    with col6:
        max_offset = max(0.0, wall_length - opening_width)

        opening_offset = st.number_input(
            "ТљР°Р±С‹СЂТ“Р° Р±Р°СЃС‹РЅР°РЅ Т›Р°С€С‹Т›С‚С‹Т› (Рј)",
            min_value=0.0,
            max_value=float(max_offset),
            value=0.0,
            step=0.1
        )

    if st.button("вћ• Р•СЃС–Рє / С‚РµСЂРµР·Рµ Т›РѕСЃСѓ", use_container_width=True):
        if opening_width > wall_length:
            st.error("Р­Р»РµРјРµРЅС‚ Т›Р°Р±С‹СЂТ“Р° Т±Р·С‹РЅРґС‹Т“С‹РЅР°РЅ ТЇР»РєРµРЅ.")
        else:
            new_opening = pd.DataFrame([{
                "РўТЇСЂС–": opening_type,
                "Р‘У©Р»РјРµ": selected_room,
                "ТљР°Р±С‹СЂТ“Р°": selected_wall,
                "ТљР°С€С‹Т›С‚С‹Т›": opening_offset,
                "Р•РЅС–": opening_width,
                "Р‘РёС–РєС‚С–РіС–": opening_height
            }])

            st.session_state.openings = pd.concat(
                [st.session_state.openings, new_opening],
                ignore_index=True
            )

            st.session_state.canvas_version += 1
            st.success(f"{opening_type} Т›РѕСЃС‹Р»РґС‹.")
            st.rerun()


# =====================================================
# 12. Р•РЎР†Рљ РџР•Рќ РўР•Р Р•Р—Р• РљР•РЎРўР•РЎР†
# =====================================================

st.subheader("рџ“‹ РћСЂРЅР°С‚С‹Р»Т“Р°РЅ РµСЃС–РєС‚РµСЂ РјРµРЅ С‚РµСЂРµР·РµР»РµСЂ")

if st.session_state.openings.empty:
    st.info("УР·С–СЂРіРµ РµСЃС–Рє РЅРµРјРµСЃРµ С‚РµСЂРµР·Рµ Т›РѕСЃС‹Р»Т“Р°РЅ Р¶РѕТ›.")
else:
    edited_openings = st.data_editor(
        st.session_state.openings,
        num_rows="dynamic",
        use_container_width=True,
        key=f"opening_editor_{st.session_state.canvas_version}",
        column_config={
            "РўТЇСЂС–": st.column_config.SelectboxColumn(
                "РўТЇСЂС–", options=["Р•СЃС–Рє", "РўРµСЂРµР·Рµ"]
            ),
            "Р‘У©Р»РјРµ": st.column_config.SelectboxColumn(
                "Р‘У©Р»РјРµ", options=room_names
            ),
            "ТљР°Р±С‹СЂТ“Р°": st.column_config.SelectboxColumn(
                "ТљР°Р±С‹СЂТ“Р°", options=WALLS
            ),
            "ТљР°С€С‹Т›С‚С‹Т›": st.column_config.NumberColumn(
                "ТљР°С€С‹Т›С‚С‹Т› (Рј)", min_value=0.0, step=0.1
            ),
            "Р•РЅС–": st.column_config.NumberColumn(
                "Р•РЅС– (Рј)", min_value=0.1, step=0.1
            ),
            "Р‘РёС–РєС‚С–РіС–": st.column_config.NumberColumn(
                "Р‘РёС–РєС‚С–РіС– (Рј)", min_value=0.1, step=0.1
            )
        }
    )

    if st.button("рџ’ѕ Р•СЃС–Рє РїРµРЅ С‚РµСЂРµР·Рµ У©Р·РіРµСЂС–СЃС‚РµСЂС–РЅ СЃР°Т›С‚Р°Сѓ"):
        try:
            st.session_state.openings = clean_openings(
                edited_openings, rooms
            )
            st.session_state.canvas_version += 1
            st.success("УЁР·РіРµСЂС–СЃС‚РµСЂ СЃР°Т›С‚Р°Р»РґС‹.")
            st.rerun()
        except Exception as e:
            st.error(str(e))


# =====================================================
# 13. Р–РћРЎРџРђР Р”Р« РўР•РљРЎР•Р РЈ
# =====================================================

try:
    current_df = clean_rooms(st.session_state.rooms)
    current_openings = clean_openings(
        st.session_state.openings, current_df
    )
except Exception as e:
    st.error(f"Р–РѕСЃРїР°СЂ Т›Р°С‚РµСЃС–: {e}")
    st.stop()

collisions = check_collisions(current_df)

if collisions:
    st.warning("Р‘У©Р»РјРµР»РµСЂ Т›Р°Р±Р°С‚С‚Р°СЃС‹Рї С‚Т±СЂ: " + "; ".join(collisions))
else:
    st.success("Р‘У©Р»РјРµР»РµСЂ Р±С–СЂ-Р±С–СЂС–РјРµРЅ Т›Р°Р±Р°С‚С‚Р°СЃРїР°Т“Р°РЅ.")


# =====================================================
# 14. РўР«РЁТљРђРќРњР•Рќ Р‘УЁР›РњР•, Р•РЎР†Рљ, РўР•Р Р•Р—Р• Р–Р«Р›Р–Р«РўРЈ
# =====================================================

st.divider()
st.subheader("рџ–±пёЏ 3. 2D СЂРµРґР°РєС‚РѕСЂ вЂ” СЌР»РµРјРµРЅС‚С‚РµСЂРґС– Р¶С‹Р»Р¶С‹С‚Сѓ")

st.write(
    "Р‘У©Р»РјРµРЅС– С‚Р°ТЈРґР°Рї, С‚С‹С€Т›Р°РЅРјРµРЅ СЃТЇР№СЂРµРї Р¶С‹Р»Р¶С‹С‚. "
    "УЁР»С€РµРјС–РЅ Р±Т±СЂС‹С€С‚Р°СЂС‹РЅР°РЅ У©Р·РіРµСЂС‚СѓРіРµ Р±РѕР»Р°РґС‹. "
    "В«УЁР·РіРµСЂС–СЃС‚РµСЂРґС– Т›РѕР»РґР°РЅСѓВ» Р±Р°С‚С‹СЂРјР°СЃС‹РЅ Р±Р°СЃТ›Р°РЅРґР° Р±У©Р»РјРµР»РµСЂ "
    "10 СЃРј С‚РѕСЂТ“Р° Р¶У™РЅРµ Р¶Р°Т›С‹РЅ Р±У©Р»РјРµ С€РµРєР°СЂР°Р»Р°СЂС‹РЅР° Р°РІС‚РѕРјР°С‚С‚С‹ С‚СѓСЂР°Р»Р°РЅР°РґС‹."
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

# РђР»РґС‹РјРµРЅ Р±У©Р»РјРµР»РµСЂ
for i, room in current_df.iterrows():
    length = float(room["Т°Р·С‹РЅРґС‹Т“С‹"])
    width = float(room["Р•РЅС–"])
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


# РћРґР°РЅ РєРµР№С–РЅ РµСЃС–РєС‚РµСЂ РјРµРЅ С‚РµСЂРµР·РµР»РµСЂ
for _, opening in current_openings.iterrows():
    room_match = current_df[
        current_df["Р‘У©Р»РјРµ"] == opening["Р‘У©Р»РјРµ"]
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
        "#20A050" if opening["РўТЇСЂС–"] == "Р•СЃС–Рє"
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
    drawing_mode="transform",
    initial_drawing=initial_drawing,
    update_streamlit=True,
    key=f"plan_canvas_{st.session_state.canvas_version}"
)


if st.button("рџ“Ќ 2D СЂРµРґР°РєС‚РѕСЂРґР°Т“С‹ У©Р·РіРµСЂС–СЃС‚РµСЂРґС– Т›РѕР»РґР°РЅСѓ"):
    try:
        if canvas_result.json_data is None:
            st.error("Р РµРґР°РєС‚РѕСЂ РґРµСЂРµРєС‚РµСЂС– РґР°Р№С‹РЅ РµРјРµСЃ.")
        else:
            canvas_objects = canvas_result.json_data.get("objects", [])

            expected_count = len(current_df) + len(current_openings)

            if len(canvas_objects) != expected_count:
                st.error(
                    "Р РµРґР°РєС‚РѕСЂРґР°Т“С‹ СЌР»РµРјРµРЅС‚С‚РµСЂ СЃР°РЅС‹ У©Р·РіРµСЂРіРµРЅ. "
                    "Р‘У©Р»РјРµ, РµСЃС–Рє Р¶У™РЅРµ С‚РµСЂРµР·РµРЅС– С‚РµРє Р¶С‹Р»Р¶С‹С‚С‹Рї РЅРµРјРµСЃРµ "
                    "У©Р»С€РµРјС–РЅ У©Р·РіРµСЂС‚С–Рї РєУ©СЂ."
                )
            else:
                updated_rooms = current_df.copy()
                updated_openings = current_openings.copy()

                # Р‘У©Р»РјРµР»РµСЂРґС–ТЈ РєРѕРѕСЂРґРёРЅР°С‚С‚Р°СЂС‹РЅ СЃР°Т›С‚Р°Сѓ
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
                    updated_rooms.loc[i, "Т°Р·С‹РЅРґС‹Т“С‹"] = round(
                        width_px / scale, 2
                    )
                    updated_rooms.loc[i, "Р•РЅС–"] = round(
                        height_px / scale, 2
                    )

                updated_rooms = clean_rooms(updated_rooms)

                # Р‘У©Р»РјРµР»РµСЂРґС– Р¶Р°Т›С‹РЅ Т›Р°Р±С‹СЂТ“Р° С€РµС‚С‚РµСЂС–РЅРµ Р¶У™РЅРµ 10 СЃРј С‚РѕСЂТ“Р° Р°РІС‚РѕРјР°С‚С‚С‹ С‚СѓСЂР°Р»Р°Сѓ.
                updated_rooms = snap_rooms(
                    updated_rooms, grid=0.1, tolerance=0.25
                )
                updated_rooms = clean_rooms(updated_rooms)

                # Р•СЃС–Рє РїРµРЅ С‚РµСЂРµР·РµР»РµСЂРґС– РµТЈ Р¶Р°Т›С‹РЅ Т›Р°Р±С‹СЂТ“Р°Т“Р° Р±РµРєС–С‚Сѓ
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
                        updated_rooms["Р‘У©Р»РјРµ"] == opening["Р‘У©Р»РјРµ"]
                    ]

                    if room_match.empty:
                        continue

                    room = room_match.iloc[0]

                    x = float(room["X"])
                    y = float(room["Y"])
                    length = float(room["Т°Р·С‹РЅРґС‹Т“С‹"])
                    width = float(room["Р•РЅС–"])

                    distances = {
                        "РўУ©РјРµРЅРіС–": abs(center_y - y),
                        "Р–РѕТ“Р°СЂТ“С‹": abs(center_y - (y + width)),
                        "РЎРѕР» Р¶Р°Т›": abs(center_x - x),
                        "РћТЈ Р¶Р°Т›": abs(center_x - (x + length))
                    }

                    wall = min(distances, key=distances.get)

                    if wall in ["РўУ©РјРµРЅРіС–", "Р–РѕТ“Р°СЂТ“С‹"]:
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

                    updated_openings.loc[j, "ТљР°Р±С‹СЂТ“Р°"] = wall
                    updated_openings.loc[j, "ТљР°С€С‹Т›С‚С‹Т›"] = round(
                        offset, 2
                    )
                    updated_openings.loc[j, "Р•РЅС–"] = round(
                        opening_size, 2
                    )

                st.session_state.rooms = updated_rooms
                st.session_state.openings = clean_openings(
                    updated_openings, updated_rooms
                )

                st.session_state.canvas_version += 1
                st.success("Р‘У©Р»РјРµР»РµСЂ РјРµРЅ СЌР»РµРјРµРЅС‚С‚РµСЂ Р¶Р°ТЈР°СЂС‚С‹Р»РґС‹.")
                st.rerun()

    except Exception as e:
        st.error(f"Р РµРґР°РєС‚РѕСЂ Т›Р°С‚РµСЃС–: {type(e).__name__}: {e}")


if st.button("рџ§І Р‘У©Р»РјРµР»РµСЂРґС– Р°РІС‚РѕРјР°С‚С‚С‹ С‚СѓСЂР°Р»Р°Сѓ", use_container_width=True):
    try:
        aligned_rooms = snap_rooms(
            clean_rooms(st.session_state.rooms),
            grid=0.1,
            tolerance=0.25
        )
        st.session_state.rooms = clean_rooms(aligned_rooms)
        st.session_state.canvas_version += 1
        st.success("Р‘У©Р»РјРµР»РµСЂ 10 СЃРј С‚РѕСЂТ“Р° Р¶У™РЅРµ Р¶Р°Т›С‹РЅ С€РµРєР°СЂР°Р»Р°СЂТ“Р° С‚СѓСЂР°Р»Р°РЅРґС‹.")
        st.rerun()
    except Exception as e:
        st.error(f"РђРІС‚РѕРјР°С‚С‚С‹ С‚СѓСЂР°Р»Р°Сѓ Т›Р°С‚РµСЃС–: {type(e).__name__}: {e}")


# =====================================================
# 15. 2D Р–УРќР• 3D РљУЁР Р†РќР†РЎ
# =====================================================

st.divider()
st.subheader("рџЏ—пёЏ 4. Т®Р№ Р¶РѕСЃРїР°СЂС‹")

current_df = clean_rooms(st.session_state.rooms)
current_openings = clean_openings(
    st.session_state.openings, current_df
)

tab2d, tab3d = st.tabs(["рџ“ђ 2D Р¶РѕСЃРїР°СЂ", "рџЏ  3D РєУ©СЂС–РЅС–СЃ"])

with tab2d:
    st.caption("Р–Р°СЃС‹Р» вЂ” РµСЃС–Рє. РљУ©Рє вЂ” С‚РµСЂРµР·Рµ.")
    fig2d = create_2d_plot(current_df, current_openings)
    st.pyplot(fig2d, use_container_width=True)
    plt.close(fig2d)

with tab3d:
    st.info(
        "3D РєУ©СЂС–РЅС–СЃС‚Рµ У™Р·С–СЂРіРµ Р±У©Р»РјРµР»РµСЂ РєУ©СЂСЃРµС‚С–Р»РµРґС–. "
        "Р•СЃС–Рє РїРµРЅ С‚РµСЂРµР·РµРЅС–ТЈ 3D РјРѕРґРµР»С– РєРµР№С–РЅ Т›РѕСЃС‹Р»Р°РґС‹."
    )
    fig3d = create_3d_plot(current_df)
    st.plotly_chart(fig3d, use_container_width=True)


# =====================================================
# 16. Р–РћР‘Рђ РЎРўРђРўРРЎРўРРљРђРЎР«
# =====================================================

st.divider()
st.subheader("рџ“Љ 5. Р–РѕР±Р° СЃС‚Р°С‚РёСЃС‚РёРєР°СЃС‹")

max_x, max_y = get_house_size(current_df)

total_area = (
    current_df["Т°Р·С‹РЅРґС‹Т“С‹"] * current_df["Р•РЅС–"]
).sum()

c1, c2, c3, c4 = st.columns(4)

c1.metric("Р‘У©Р»РјРµ СЃР°РЅС‹", len(current_df))
c2.metric("Р‘У©Р»РјРµР»РµСЂ Р°СѓРґР°РЅС‹", f"{total_area:.2f} РјВІ")
c3.metric("Р–РѕСЃРїР°СЂ У©Р»С€РµРјС–", f"{max_x:.1f} Г— {max_y:.1f} Рј")
c4.metric("Р•СЃС–Рє / С‚РµСЂРµР·Рµ", len(current_openings))


# =====================================================
# 17. PNG / PDF / DXF Р­РљРЎРџРћР Рў
# =====================================================

st.divider()
st.subheader("рџ“Ґ 6. Р–РѕР±Р°РЅС‹ Р¶ТЇРєС‚РµСѓ")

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
        "рџ–јпёЏ PNG Р¶ТЇРєС‚РµСѓ",
        data=png_buffer,
        file_name="planai_house_plan.png",
        mime="image/png",
        use_container_width=True
    )

with d2:
    st.download_button(
        "рџ“„ PDF Р¶ТЇРєС‚РµСѓ",
        data=pdf_buffer,
        file_name="planai_house_plan.pdf",
        mime="application/pdf",
        use_container_width=True
    )

with d3:
    st.download_button(
        "рџ“ђ DXF Р¶ТЇРєС‚РµСѓ",
        data=dxf_data,
        file_name="planai_house_plan.dxf",
        mime="application/dxf",
        use_container_width=True
    )

plt.close(fig_export)


# =====================================================
# 18. РўУЁРњР•РќР“Р† РђТљРџРђР РђРў
# =====================================================

st.divider()

st.caption(
    "PlanAI вЂ” ТЇР№ Р¶РѕСЃРїР°СЂС‹РЅ Р±Р°СЃС‚Р°РїТ›С‹ Р¶РѕР±Р°Р»Р°Сѓ РїСЂРѕС‚РѕС‚РёРїС–. "
    "DXF С„Р°Р№Р»С‹РЅРґР° Р±У©Р»РјРµ РєРѕРЅС‚СѓСЂР»Р°СЂС‹, Р°С‚Р°СѓР»Р°СЂ, РµСЃС–Рє Р¶У™РЅРµ "
    "С‚РµСЂРµР·Рµ Р±РµР»РіС–Р»РµСЂС– Р±Р°СЂ. Р‘Т±Р» С‚РѕР»С‹Т› Т›Т±СЂС‹Р»С‹СЃ-Р¶РѕР±Р°Р»Р°Сѓ Т›Т±Р¶Р°С‚С‹ РµРјРµСЃ."
)

