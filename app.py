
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

from streamlit_drawable_canvas import st_canvas

# ==========================================
# PLANAI
# ==========================================

st.set_page_config(
    page_title="PlanAI",
    page_icon="🏠",
    layout="wide"
)

st.title("🏠 PlanAI — AI House Planner")
st.write("AI арқылы үй жоспарын құрып, бөлмелерді интерактивті өзгертіңіз.")

# ==========================================
# DEFAULT DATA
# ==========================================

DEFAULT_ROOMS = [
    {"Бөлме": "Қонақ бөлме", "Ұзындығы (м)": 5.0, "Ені (м)": 4.0, "X (м)": 0.0, "Y (м)": 0.0},
    {"Бөлме": "Ас үй", "Ұзындығы (м)": 3.5, "Ені (м)": 3.0, "X (м)": 5.0, "Y (м)": 0.0},
    {"Бөлме": "Жатын бөлме 1", "Ұзындығы (м)": 4.0, "Ені (м)": 3.5, "X (м)": 0.0, "Y (м)": 4.0},
    {"Бөлме": "Жатын бөлме 2", "Ұзындығы (м)": 3.5, "Ені (м)": 3.0, "X (м)": 4.0, "Y (м)": 4.0},
    {"Бөлме": "Жуынатын бөлме", "Ұзындығы (м)": 2.5, "Ені (м)": 2.0, "X (м)": 7.5, "Y (м)": 3.0},
    {"Бөлме": "Дәліз", "Ұзындығы (м)": 3.0, "Ені (м)": 1.8, "X (м)": 0.0, "Y (м)": 7.5},
]

if "rooms_df" not in st.session_state:
    st.session_state.rooms_df = pd.DataFrame(DEFAULT_ROOMS)

if "canvas_version" not in st.session_state:
    st.session_state.canvas_version = 0

# ==========================================
# SIDEBAR
# ==========================================

st.sidebar.header("⚙️ Үй параметрлері")

house_type = st.sidebar.selectbox(
    "Үй түрі",
    ["Бір қабатты үй", "Екі қабатты үй", "Шағын коттедж"]
)

target_area = st.sidebar.number_input(
    "Жоспарланған аудан (м²)",
    min_value=30.0,
    max_value=500.0,
    value=100.0,
    step=5.0
)

wall_height = st.sidebar.number_input(
    "Қабырға биіктігі (м)",
    min_value=2.2,
    max_value=5.0,
    value=3.0,
    step=0.1
)

# ==========================================
# AUTOMATIC PLACEMENT
# ==========================================

def arrange_rooms(df, max_width=10.0):
    df = df.copy()

    x = 0.0
    y = 0.0
    row_height = 0.0

    for i in range(len(df)):
        length = float(df.iloc[i]["Ұзындығы (м)"])
        width = float(df.iloc[i]["Ені (м)"])

        if x > 0 and x + length > max_width:
            x = 0.0
            y += row_height
            row_height = 0.0

        df.loc[df.index[i], "X (м)"] = x
        df.loc[df.index[i], "Y (м)"] = y

        x += length
        row_height = max(row_height, width)

    return df

# ==========================================
# GEMINI AI
# ==========================================

def generate_ai_dimensions(area, house, api_key):

    if not api_key:
        return None, "GEMINI_API_KEY табылмады."

    try:
        from google import genai

        client = genai.Client(api_key=api_key)

        prompt = f"""
        Сен үй жобалау бойынша AI көмекшісісің.

        Үй түрі: {house}
        Жоспарланған аудан: {area} м2.

        5-8 бөлме ұсын.
        Бөлме ұзындығы мен енін метрмен көрсет.
        Өлшемдер 1-20 метр арасында болсын.

        Тек JSON қайтар:
        {{
          "rooms": [
            {{
              "name": "Қонақ бөлме",
              "length": 5.0,
              "width": 4.0
            }}
          ]
        }}
        """

        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt
        )

        result = re.sub(
            r"```json|```",
            "",
            response.text.strip()
        ).strip()

        data = json.loads(result)

        if not isinstance(data.get("rooms"), list):
            return None, "AI жауабы дұрыс емес."

        result_rooms = []

        for room in data["rooms"]:
            try:
                name = str(room["name"]).strip()[:50]
                length = float(room["length"])
                width = float(room["width"])

                if (
                    name
                    and math.isfinite(length)
                    and math.isfinite(width)
                    and 1 <= length <= 20
                    and 1 <= width <= 20
                ):
                    result_rooms.append({
                        "Бөлме": name,
                        "Ұзындығы (м)": length,
                        "Ені (м)": width,
                        "X (м)": 0.0,
                        "Y (м)": 0.0
                    })

            except (ValueError, TypeError, KeyError):
                continue

        if not result_rooms:
            return None, "AI жарамды бөлме өлшемдерін ұсынбады."

        return pd.DataFrame(result_rooms), None

    except Exception as e:
        return None, str(e)

# ==========================================
# AI GENERATION
# ==========================================

st.subheader("🤖 AI бөлме өлшемдерін ұсынсын")

if st.button("✨ AI арқылы үй жоспарын жасау", type="primary"):

    try:
        api_key = st.secrets["GEMINI_API_KEY"]
    except Exception:
        api_key = ""

    with st.spinner("Gemini жұмыс істеп жатыр..."):

        ai_df, error = generate_ai_dimensions(
            target_area,
            house_type,
            api_key
        )

    if ai_df is not None:

        st.session_state.rooms_df = arrange_rooms(ai_df)
        st.session_state.canvas_version += 1

        st.success("AI бөлме өлшемдерін ұсынды!")
        st.rerun()

    else:
        st.error(f"AI қатесі: {error}")

# ==========================================
# AUTOMATIC ARRANGEMENT AND RESET
# ==========================================

col1, col2 = st.columns(2)

with col1:
    if st.button("🔄 Автоматты орналастыру"):
        st.session_state.rooms_df = arrange_rooms(
            st.session_state.rooms_df
        )
        st.session_state.canvas_version += 1
        st.rerun()

with col2:
    if st.button("↩️ Бастапқы жоспар"):
        st.session_state.rooms_df = pd.DataFrame(DEFAULT_ROOMS)
        st.session_state.canvas_version += 1
        st.rerun()

# ==========================================
# EDITABLE TABLE
# ==========================================

st.subheader("📐 Бөлме өлшемдері")

edited_df = st.data_editor(
    st.session_state.rooms_df,
    num_rows="dynamic",
    use_container_width=True,
    column_config={
        "Бөлме": st.column_config.TextColumn(
            "Бөлме атауы",
            required=True
        ),
        "Ұзындығы (м)": st.column_config.NumberColumn(
            "Ұзындығы (м)",
            min_value=1.0,
            max_value=20.0,
            step=0.1
        ),
        "Ені (м)": st.column_config.NumberColumn(
            "Ені (м)",
            min_value=1.0,
            max_value=20.0,
            step=0.1
        ),
        "X (м)": st.column_config.NumberColumn(
            "X координатасы",
            min_value=0.0,
            max_value=100.0,
            step=0.1
        ),
        "Y (м)": st.column_config.NumberColumn(
            "Y координатасы",
            min_value=0.0,
            max_value=100.0,
            step=0.1
        )
    },
    key="room_editor"
)

# Сақталған кестені жаңарту
if not edited_df.equals(st.session_state.rooms_df):
    st.session_state.rooms_df = edited_df.copy()
    st.session_state.canvas_version += 1
    st.rerun()

# ==========================================
# VALIDATION
# ==========================================

positions = []

for _, row in edited_df.iterrows():
    try:
        name = str(row["Бөлме"]).strip()
        length = float(row["Ұзындығы (м)"])
        width = float(row["Ені (м)"])
        x = float(row["X (м)"])
        y = float(row["Y (м)"])

        if (
            name
            and all(math.isfinite(v) for v in [length, width, x, y])
            and 0 < length <= 20
            and 0 < width <= 20
            and 0 <= x <= 100
            and 0 <= y <= 100
        ):
            positions.append({
                "name": name,
                "length": length,
                "width": width,
                "area": length * width,
                "x": x,
                "y": y
            })

    except (ValueError, TypeError, KeyError):
        continue

if not positions:
    st.warning("Жарамды бөлмелер енгізіңіз.")
    st.stop()

# ==========================================
# DRAG AND DROP ROOM EDITOR
# ==========================================

st.divider()
st.subheader("🖱️ Интерактивті жоспар редакторы")

st.write(
    "Бөлмені тышқанмен басып, сүйреп жылжытыңыз. "
    "Бөлменің шетін сүйреп, өлшемін өзгертуге болады."
)

max_x = max(r["x"] + r["length"] for r in positions)
max_y = max(r["y"] + r["width"] for r in positions)

# Canvas масштабы
scale = min(
    60,
    900 / max(max_x, 1),
    580 / max(max_y, 1)
)

canvas_width = 1000
canvas_height = 650

# Бөлме түстері
colors = [
    "#A8D8EA",
    "#AAE3B5",
    "#F7D794",
    "#D6A2E8",
    "#F5A9A9",
    "#B8C0FF",
    "#FFD6A5",
    "#CDEAC0"
]

# Canvas объектілерін дайындау
objects = []

for i, room in enumerate(positions):

    left = room["x"] * scale
    top = canvas_height - (room["y"] + room["width"]) * scale

    objects.append({
        "type": "rect",
        "version": "4.4.0",
        "left": left,
        "top": top,
        "width": room["length"] * scale,
        "height": room["width"] * scale,
        "fill": colors[i % len(colors)],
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
    "version": "4.4.0",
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
    display_toolbar=True,
    key=f"plan_canvas_{st.session_state.canvas_version}"
)

# ==========================================
# READ MOVED ROOMS
# ==========================================

if canvas_result.json_data is not None:

    canvas_objects = canvas_result.json_data.get("objects", [])

    if len(canvas_objects) == len(positions):

        updated_rooms = []

        for i, obj in enumerate(canvas_objects):

            try:
                new_x = float(obj["left"]) / scale

                new_width = (
                    float(obj["width"]) *
                    float(obj.get("scaleX", 1))
                ) / scale

                new_height = (
                    float(obj["height"]) *
                    float(obj.get("scaleY", 1))
                ) / scale

                new_y = (
                    canvas_height -
                    float(obj["top"]) -
                    float(obj["height"]) * float(obj.get("scaleY", 1))
                ) / scale

                updated_rooms.append({
                    "Бөлме": positions[i]["name"],
                    "Ұзындығы (м)": round(max(1, new_width), 2),
                    "Ені (м)": round(max(1, new_height), 2),
                    "X (м)": round(max(0, new_x), 2),
                    "Y (м)": round(max(0, new_y), 2)
                })

            except (ValueError, TypeError, KeyError):
                updated_rooms = []
                break

        if updated_rooms:

            new_df = pd.DataFrame(updated_rooms)

            if not new_df.equals(st.session_state.rooms_df.reset_index(drop=True)):
                st.session_state.rooms_df = new_df
                st.session_state.canvas_version += 1
                st.rerun()

# ==========================================
# RECALCULATE POSITIONS
# ==========================================

positions = []

for _, row in st.session_state.rooms_df.iterrows():
    try:
        name = str(row["Бөлме"])
        length = float(row["Ұзындығы (м)"])
        width = float(row["Ені (м)"])
        x = float(row["X (м)"])
        y = float(row["Y (м)"])

        if (
            name.strip()
            and all(math.isfinite(v) for v in [length, width, x, y])
            and length > 0
            and width > 0
            and x >= 0
            and y >= 0
        ):
            positions.append({
                "name": name,
                "length": length,
                "width": width,
                "area": length * width,
                "x": x,
                "y": y
            })

    except (ValueError, TypeError, KeyError):
        continue

if not positions:
    st.warning("Бөлме өлшемдері дұрыс емес.")
    st.stop()

house_width = max(r["x"] + r["length"] for r in positions)
house_depth = max(r["y"] + r["width"] for r in positions)
total_area = sum(r["area"] for r in positions)

# ==========================================
# OVERLAP CHECK
# ==========================================

overlaps = []

for i in range(len(positions)):
    for j in range(i + 1, len(positions)):

        a = positions[i]
        b = positions[j]

        overlap_x = (
            a["x"] < b["x"] + b["length"] - 0.0001
            and a["x"] + a["length"] > b["x"] + 0.0001
        )

        overlap_y = (
            a["y"] < b["y"] + b["width"] - 0.0001
            and a["y"] + a["width"] > b["y"] + 0.0001
        )

        if overlap_x and overlap_y:
            overlaps.append(
                f'{a["name"]} және {b["name"]}'
            )

# ==========================================
# STATISTICS
# ==========================================

st.subheader("📊 Жоба көрсеткіштері")

c1, c2, c3, c4 = st.columns(4)

c1.metric("Бөлмелер саны", len(positions))
c2.metric("Жалпы аудан", f"{total_area:.1f} м²")
c3.metric("Ені", f"{house_width:.1f} м")
c4.metric("Ұзындығы", f"{house_depth:.1f} м")

if overlaps:
    st.error("⚠️ Бөлмелер қабаттасып тұр!")
    for item in overlaps:
        st.write("• " + item)
else:
    st.success("✅ Бөлмелер қабаттаспайды.")

# ==========================================
# 2D DRAWING
# ==========================================

def draw_2d(rooms, width, depth):

    fig, ax = plt.subplots(figsize=(12, 9))

    ax.add_patch(
        patches.Rectangle(
            (0, 0),
            width,
            depth,
            fill=False,
            linewidth=3,
            edgecolor="black"
        )
    )

    for i, room in enumerate(rooms):

        x = room["x"]
        y = room["y"]
        length = room["length"]
        w = room["width"]

        rect = patches.Rectangle(
            (x, y),
            length,
            w,
            facecolor=colors[i % len(colors)],
            edgecolor="black",
            linewidth=2
        )

        ax.add_patch(rect)

        ax.text(
            x + length / 2,
            y + w / 2,
            f'{room["name"]}\n{length:.1f} × {w:.1f} м\n{room["area"]:.1f} м²',
            ha="center",
            va="center",
            fontsize=8
        )

    ax.set_xlim(-0.5, width + 0.5)
    ax.set_ylim(-0.5, depth + 0.5)
    ax.set_aspect("equal")
    ax.set_xlabel("X (м)")
    ax.set_ylabel("Y (м)")
    ax.set_title("PlanAI — 2D Floor Plan")
    ax.grid(True, alpha=0.3)

    return fig

st.subheader("🏠 2D үй жоспары")

fig = draw_2d(positions, house_width, house_depth)
st.pyplot(fig)

# ==========================================
# 3D MODEL
# ==========================================

def create_3d(rooms, height):

    fig = go.Figure()

    for room in rooms:

        x = room["x"]
        y = room["y"]
        l = room["length"]
        w = room["width"]

        corners = [
            (x, y),
            (x + l, y),
            (x + l, y + w),
            (x, y + w)
        ]

        for i in range(4):

            x1, y1 = corners[i]
            x2, y2 = corners[(i + 1) % 4]

            fig.add_trace(
                go.Scatter3d(
                    x=[x1, x2, x2, x1, x1],
                    y=[y1, y2, y2, y1, y1],
                    z=[0, 0, height, height, 0],
                    mode="lines",
                    line=dict(color="black", width=5),
                    showlegend=False
                )
            )

    fig.update_layout(
        title="PlanAI — 3D House Model",
        scene=dict(
            xaxis_title="X (м)",
            yaxis_title="Y (м)",
            zaxis_title="Биіктік (м)",
            aspectmode="data"
        ),
        height=650
    )

    return fig

st.subheader("🏢 3D үй моделі")

fig3d = create_3d(positions, wall_height)
st.plotly_chart(fig3d, use_container_width=True)

# ==========================================
# PNG EXPORT
# ==========================================

st.subheader("📥 Экспорт")

png_buffer = io.BytesIO()

fig.savefig(
    png_buffer,
    format="png",
    dpi=300,
    bbox_inches="tight"
)

png_buffer.seek(0)

st.download_button(
    "🖼️ PNG жүктеу",
    data=png_buffer,
    file_name="planai.png",
    mime="image/png"
)

# ==========================================
# PDF EXPORT
# ==========================================

pdf_buffer = io.BytesIO()

fig.savefig(
    pdf_buffer,
    format="pdf",
    bbox_inches="tight"
)

pdf_buffer.seek(0)

st.download_button(
    "📄 PDF жүктеу",
    data=pdf_buffer,
    file_name="planai.pdf",
    mime="application/pdf"
)

# ==========================================
# DXF EXPORT
# ==========================================

def create_dxf(rooms):

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    for room in rooms:

        x = room["x"]
        y = room["y"]
        l = room["length"]
        w = room["width"]

        msp.add_lwpolyline(
            [
                (x, y),
                (x + l, y),
                (x + l, y + w),
                (x, y + w),
                (x, y)
            ],
            close=True,
            dxfattribs={"layer": "ROOMS"}
        )

        msp.add_text(
            room["name"],
            dxfattribs={
                "height": 0.25,
                "insert": (x + 0.2, y + 0.2),
                "layer": "ROOM_LABELS"
            }
        )

    buffer = io.StringIO()
    doc.write(buffer)

    return buffer.getvalue().encode("utf-8")

dxf_data = create_dxf(positions)

st.download_button(
    "📐 DXF жүктеу (AutoCAD)",
    data=dxf_data,
    file_name="planai.dxf",
    mime="application/dxf"
)

# ==========================================
# FOOTER
# ==========================================

st.divider()
st.caption("PlanAI © 2026 | AI House Planning Prototype")
