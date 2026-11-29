
import streamlit as st
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import plotly.graph_objects as go
import ezdxf
import io
import json
import re
import math

from google import genai
from streamlit_drawable_canvas import st_canvas


# =========================================================
# 1. БЕТ БАПТАУЛАРЫ
# =========================================================

st.set_page_config(
    page_title="PlanAI — Үй жобалау",
    page_icon="🏠",
    layout="wide"
)

st.title("🏠 PlanAI")
st.caption("AI көмегімен үй жоспарын жасау және өңдеу платформасы")


# =========================================================
# 2. БАСТАПҚЫ БӨЛМЕЛЕР
# =========================================================

DEFAULT_ROOMS = [
    {"Бөлме": "Қонақ бөлме", "Ұзындығы": 5.0, "Ені": 4.0, "X": 0.0, "Y": 0.0},
    {"Бөлме": "Ас үй", "Ұзындығы": 3.5, "Ені": 3.0, "X": 5.0, "Y": 0.0},
    {"Бөлме": "Жатын бөлме 1", "Ұзындығы": 4.0, "Ені": 3.5, "X": 0.0, "Y": 4.0},
    {"Бөлме": "Жатын бөлме 2", "Ұзындығы": 3.5, "Ені": 3.0, "X": 4.0, "Y": 4.0},
    {"Бөлме": "Жуынатын бөлме", "Ұзындығы": 2.5, "Ені": 2.0, "X": 7.5, "Y": 3.0},
    {"Бөлме": "Дәліз", "Ұзындығы": 3.0, "Ені": 1.8, "X": 0.0, "Y": 7.5},
]

COLORS = [
    "#D8EAF5",
    "#FCE4D6",
    "#E2F0D9",
    "#FFF2CC",
    "#E4DFEC",
    "#DDEBF7",
    "#F4CCCC",
    "#D9EAD3",
    "#EADCF8",
]


if "rooms" not in st.session_state:
    st.session_state.rooms = pd.DataFrame(DEFAULT_ROOMS)

if "canvas_version" not in st.session_state:
    st.session_state.canvas_version = 0

if "last_canvas_signature" not in st.session_state:
    st.session_state.last_canvas_signature = None


# =========================================================
# 3. КӨМЕКШІ ФУНКЦИЯЛАР
# =========================================================

def clean_rooms(df):
    """Кестедегі деректерді тексеру және санға айналдыру."""
    df = df.copy()

    required = ["Бөлме", "Ұзындығы", "Ені", "X", "Y"]

    for col in required:
        if col not in df.columns:
            raise ValueError(f"Кестеде '{col}' бағаны жоқ.")

    df["Бөлме"] = df["Бөлме"].fillna("Бөлме").astype(str)

    for col in ["Ұзындығы", "Ені", "X", "Y"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    if df[["Ұзындығы", "Ені", "X", "Y"]].isna().any().any():
        raise ValueError("Өлшемдер мен координаттар тек сан болуы керек.")

    if (df["Ұзындығы"] <= 0).any() or (df["Ені"] <= 0).any():
        raise ValueError("Бөлме ұзындығы мен ені 0-ден үлкен болуы керек.")

    if (df["Ұзындығы"] > 30).any() or (df["Ені"] > 30).any():
        raise ValueError("Бөлме өлшемі 30 метрден аспауы керек.")

    if (df["X"] < 0).any() or (df["Y"] < 0).any():
        raise ValueError("X және Y координаттары теріс болмауы керек.")

    return df


def arrange_rooms(df, max_width=12):
    """Бөлмелерді бастапқыда қатарларға орналастыру."""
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


def check_collisions(df):
    """Бөлмелердің бір-бірімен қабаттасуын тексеру."""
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


def get_house_size(df):
    max_x = (df["X"] + df["Ұзындығы"]).max()
    max_y = (df["Y"] + df["Ені"]).max()
    return float(max_x), float(max_y)


# =========================================================
# 4. GEMINI AI
# =========================================================

def generate_ai_rooms(prompt, api_key):
    client = genai.Client(api_key=api_key)

    instruction = f"""
Сен кәсіби үй жобалаушы көмекшісің.

Пайдаланушының сұранысы:
{prompt}

5-8 бөлмеден тұратын үй жоспарын ұсын.

Тек JSON форматында жауап бер.
Markdown қолданба.

JSON құрылымы:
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
- Нақты және өмірде қолдануға болатын өлшемдерді ұсын.
- X және Y координаттарын қоспа.
"""

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=instruction
    )

    text = response.text.strip()
    text = re.sub(r"^```json\s*", "", text)
    text = re.sub(r"^```\s*", "", text)
    text = re.sub(r"\s*```$", "", text)

    data = json.loads(text)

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
        raise ValueError("AI 1-12 бөлме аралығында ұсынуы керек.")

    df = pd.DataFrame(rooms)
    df = clean_rooms(df)
    df = arrange_rooms(df)

    return df


# =========================================================
# 5. 2D ЖОСПАР
# =========================================================

def create_2d_plot(df):
    max_x, max_y = get_house_size(df)

    fig, ax = plt.subplots(figsize=(12, 8))

    for i, (_, room) in enumerate(df.iterrows()):
        x = room["X"]
        y = room["Y"]
        length = room["Ұзындығы"]
        width = room["Ені"]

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

    ax.set_xlim(-0.5, max_x + 0.5)
    ax.set_ylim(-0.5, max_y + 0.5)
    ax.set_aspect("equal")
    ax.set_xlabel("X — метр")
    ax.set_ylabel("Y — метр")
    ax.set_title("PlanAI — 2D үй жоспары")
    ax.grid(True, alpha=0.2)

    return fig


# =========================================================
# 6. 3D ЖОСПАР
# =========================================================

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
            (x, y, 0),
            (x2, y, 0),
            (x2, y2, 0),
            (x, y2, 0),
            (x, y, wall_height),
            (x2, y, wall_height),
            (x2, y2, wall_height),
            (x, y2, wall_height),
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
            textposition="top center",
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


# =========================================================
# 7. DXF ЭКСПОРТЫ
# =========================================================

def create_dxf(df):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    if "ROOMS" not in doc.layers:
        doc.layers.new("ROOMS", dxfattribs={"color": 7})

    if "TEXT" not in doc.layers:
        doc.layers.new("TEXT", dxfattribs={"color": 2})

    for _, room in df.iterrows():
        x = float(room["X"])
        y = float(room["Y"])
        length = float(room["Ұзындығы"])
        width = float(room["Ені"])

        points = [
            (x, y),
            (x + length, y),
            (x + length, y + width),
            (x, y + width),
            (x, y)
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

    buffer = io.StringIO()
    doc.write(buffer)
    return buffer.getvalue().encode("utf-8")


# =========================================================
# 8. БАСҚАРУ ПАНЕЛІ
# =========================================================

st.sidebar.header("⚙️ Жоба параметрлері")

st.sidebar.info(
    "AI бөлме өлшемдерін ұсынады. "
    "Кейін өлшемдерді кестеден, ал бөлме орнын 2D редактордан өзгертуге болады."
)

api_key = None

try:
    api_key = st.secrets.get("GEMINI_API_KEY")
except Exception:
    api_key = None

st.sidebar.subheader("🤖 AI арқылы жоспар құру")

ai_prompt = st.sidebar.text_area(
    "Қандай үй қажет?",
    value="120 шаршы метрлік, 3 жатын бөлмесі бар заманауи үй жобасын жаса."
)

if st.sidebar.button("✨ AI жоспар ұсынсын", use_container_width=True):
    if not api_key:
        st.sidebar.error(
            "GEMINI_API_KEY табылмады. "
            "Streamlit Cloud → Settings → Secrets бөлімін тексер."
        )
    else:
        try:
            with st.spinner("AI үй жоспарын дайындап жатыр..."):
                new_df = generate_ai_rooms(ai_prompt, api_key)

            st.session_state.rooms = new_df
            st.session_state.canvas_version += 1
            st.session_state.last_canvas_signature = None
            st.sidebar.success("AI жаңа жоспар дайындады!")
            st.rerun()

        except Exception as e:
            st.sidebar.error(f"AI қатесі: {e}")


# =========================================================
# 9. БӨЛМЕЛЕР КЕСТЕСІ
# =========================================================

st.subheader("📐 1. Бөлме өлшемдерін өзгерту")

st.write(
    "Ұзындық пен енді, сондай-ақ X және Y координаттарын "
    "осы кестеден өзгерте аласың."
)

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
        ),
    }
)

col_save, col_reset = st.columns(2)

with col_save:
    if st.button("💾 Кестедегі өзгерістерді сақтау", use_container_width=True):
        try:
            st.session_state.rooms = clean_rooms(edited_df)
            st.session_state.canvas_version += 1
            st.session_state.last_canvas_signature = None
            st.success("Өзгерістер сақталды.")
            st.rerun()
        except Exception as e:
            st.error(str(e))

with col_reset:
    if st.button("↩️ Бастапқы жоспарға қайту", use_container_width=True):
        st.session_state.rooms = pd.DataFrame(DEFAULT_ROOMS)
        st.session_state.canvas_version += 1
        st.session_state.last_canvas_signature = None
        st.rerun()


# =========================================================
# 10. ҚАБАТТАСУДЫ ТЕКСЕРУ
# =========================================================

try:
    current_df = clean_rooms(st.session_state.rooms)
except Exception as e:
    st.error(f"Жоспар деректерінде қате: {e}")
    st.stop()

collisions = check_collisions(current_df)

if collisions:
    st.warning(
        "Бөлмелер бір-бірімен қабаттасып тұр: "
        + "; ".join(collisions)
    )
else:
    st.success("Бөлмелердің координаттары бойынша қабаттасу анықталған жоқ.")


# =========================================================
# 11. 2D DRAG & DROP РЕДАКТОРЫ
# =========================================================

st.divider()
st.subheader("🖱️ 2. Бөлмелерді 2D жоспарда жылжыту")

st.write(
    "Төмендегі редакторда бөлме тіктөртбұрыштарын таңда. "
    "Редактордың құралдар тақтасындағы өңдеу режимін қосып, "
    "бөлмені сүйреп жылжыт немесе бұрышынан тартып өлшемін өзгерт. "
    "Өзгерістерді кестеге енгізу үшін төмендегі батырманы бас."
)

current_df = clean_rooms(st.session_state.rooms)
max_x, max_y = get_house_size(current_df)

canvas_width = 1000
canvas_height = 650

scale = min(
    65,
    900 / max(max_x, 1),
    560 / max(max_y, 1)
)

objects = []

for i, (_, room) in enumerate(current_df.iterrows()):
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

st.caption(
    "Ескерту: бөлмелердің реті өзгертілмеген жағдайда редактордағы "
    "тіктөртбұрыштар бастапқы кестедегі бөлмелерге сәйкес келеді."
)

if st.button("📍 2D редактордағы орындарды кестеге қолдану"):
    try:
        if canvas_result.json_data is None:
            st.error("Редактор деректері әлі дайын емес. Қайта байқап көр.")
        else:
            canvas_objects = canvas_result.json_data.get("objects", [])

            if len(canvas_objects) != len(current_df):
                st.error(
                    "Редактордағы бөлмелер саны кестедегі бөлмелер санымен "
                    "сәйкес емес. Бөлмелерді қосу немесе жоюды кестеден жаса."
                )
            else:
                updated = current_df.copy()

                for i, obj in enumerate(canvas_objects):
                    left = float(obj.get("left", 40))
                    top = float(obj.get("top", 40))
                    width_px = float(obj.get("width", 1)) * float(
                        obj.get("scaleX", 1)
                    )
                    height_px = float(obj.get("height", 1)) * float(
                        obj.get("scaleY", 1)
                    )

                    new_x = max(0, (left - 40) / scale)
                    new_y = max(
                        0,
                        (canvas_height - 40 - top - height_px) / scale
                    )

                    new_length = width_px / scale
                    new_width = height_px / scale

                    updated.loc[updated.index[i], "X"] = round(new_x, 2)
                    updated.loc[updated.index[i], "Y"] = round(new_y, 2)
                    updated.loc[updated.index[i], "Ұзындығы"] = round(
                        new_length, 2
                    )
                    updated.loc[updated.index[i], "Ені"] = round(
                        new_width, 2
                    )

                st.session_state.rooms = clean_rooms(updated)
                st.session_state.canvas_version += 1
                st.session_state.last_canvas_signature = None
                st.success("2D редактордағы өзгерістер кестеге енгізілді.")
                st.rerun()

    except Exception as e:
        st.error(f"Редактор өзгерістерін қолдану қатесі: {e}")


# =========================================================
# 12. 2D ЖӘНЕ 3D КӨРІНІС
# =========================================================

st.divider()
st.subheader("🏗️ 3. Үй жоспарының көрінісі")

current_df = clean_rooms(st.session_state.rooms)

tab2d, tab3d = st.tabs(["📐 2D жоспар", "🏠 3D көрініс"])

with tab2d:
    fig2d = create_2d_plot(current_df)
    st.pyplot(fig2d, use_container_width=True)

with tab3d:
    fig3d = create_3d_plot(current_df)
    st.plotly_chart(fig3d, use_container_width=True)


# =========================================================
# 13. ЖОБА АҚПАРАТЫ
# =========================================================

st.divider()
st.subheader("📊 4. Жоба туралы ақпарат")

current_df = clean_rooms(st.session_state.rooms)
max_x, max_y = get_house_size(current_df)
total_area = (
    current_df["Ұзындығы"] * current_df["Ені"]
).sum()

c1, c2, c3 = st.columns(3)

c1.metric("Бөлме саны", len(current_df))
c2.metric("Бөлмелер ауданы", f"{total_area:.2f} м²")
c3.metric("Жоспардың сыртқы өлшемі", f"{max_x:.1f} × {max_y:.1f} м")


# =========================================================
# 14. ЭКСПОРТ
# =========================================================

st.divider()
st.subheader("📥 5. Жобаны жүктеу")

current_df = clean_rooms(st.session_state.rooms)

fig_export = create_2d_plot(current_df)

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

dxf_data = create_dxf(current_df)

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

st.divider()
st.caption(
    "PlanAI — үй жоспарын бастапқы жобалау прототипі. "
    "Бұл нұсқада бөлме контурлары көрсетіледі; "
    "есік-терезе ойықтары, қабырға қалыңдығы және құрылымдық "
    "есептер кәсіби құрылыс жобасының орнына жүрмейді."
)

