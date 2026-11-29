import streamlit as st
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import plotly.graph_objects as go
import ezdxf
import io
import json
import re
import math
import pandas as pd

# ==========================================
# PLANAI — AI ROOM DIMENSION PLANNER
# ==========================================

st.set_page_config(
    page_title="PlanAI",
    page_icon="🏠",
    layout="wide"
)

st.title("🏠 PlanAI — AI House Planner")
st.write("AI көмегімен үй жоспарын жасаңыз және бөлме өлшемдерін өзіңіз өзгертіңіз.")

# ==========================================
# 1. DEFAULT ROOMS
# ==========================================

DEFAULT_ROOMS = [
    {"Бөлме": "Қонақ бөлме", "Ұзындығы (м)": 5.0, "Ені (м)": 4.0},
    {"Бөлме": "Ас үй", "Ұзындығы (м)": 3.5, "Ені (м)": 3.0},
    {"Бөлме": "Жатын бөлме 1", "Ұзындығы (м)": 4.0, "Ені (м)": 3.5},
    {"Бөлме": "Жатын бөлме 2", "Ұзындығы (м)": 3.5, "Ені (м)": 3.0},
    {"Бөлме": "Жуынатын бөлме", "Ұзындығы (м)": 2.5, "Ені (м)": 2.0},
    {"Бөлме": "Дәліз", "Ұзындығы (м)": 3.0, "Ені (м)": 1.8},
]

if "rooms_df" not in st.session_state:
    st.session_state.rooms_df = pd.DataFrame(DEFAULT_ROOMS)

# ==========================================
# 2. SIDEBAR SETTINGS
# ==========================================

st.sidebar.header("⚙️ Үй параметрлері")

house_type = st.sidebar.selectbox(
    "Үй түрі",
    ["Бір қабатты үй", "Екі қабатты үй", "Шағын коттедж"]
)

target_area = st.sidebar.number_input(
    "Үйдің жоспарланған ауданы (м²)",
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
# 3. GEMINI AI ROOM SUGGESTIONS
# ==========================================

def generate_ai_dimensions(area, house, api_key):
    """
    Gemini бөлмелердің атауы мен өлшемдерін ұсынады.
    API істемесе, төмендегі әдепкі жоспар қолданылады.
    """

    if not api_key:
        return None, "Gemini API кілті табылмады."

    try:
        from google import genai

        client = genai.Client(api_key=api_key)

        prompt = f"""
        Сен кәсіби үй жоспарлаушы көмекшісісің.

        Үй түрі: {house}
        Жоспарланған жалпы аудан: шамамен {area} шаршы метр.

        5-8 бөлмеден тұратын үй жоспарын ұсын.
        Әр бөлменің ұзындығы мен енін метрмен көрсет.
        Бөлмелердің өлшемдері оң сан болуы керек.
        Барлық бөлмелердің аудандарының қосындысы жоспарланған ауданға
        мүмкіндігінше жақын болсын.

        Тек төмендегі JSON форматында жауап бер:
        {{
            "rooms": [
                {{
                    "name": "Қонақ бөлме",
                    "length": 5.0,
                    "width": 4.0
                }}
            ]
        }}

        JSON-нан басқа мәтін жазба.
        """

        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt
        )

        result_text = response.text.strip()

        # JSON ішіндегі артық Markdown белгілерін алып тастау
        result_text = re.sub(r"```json|```", "", result_text).strip()

        data = json.loads(result_text)

        if "rooms" not in data or not isinstance(data["rooms"], list):
            return None, "Gemini жауабының форматы дұрыс емес."

        cleaned_rooms = []

        for room in data["rooms"]:
            name = str(room.get("name", "Бөлме"))[:50]
            length = float(room.get("length", 0))
            width = float(room.get("width", 0))

            if (
                math.isfinite(length)
                and math.isfinite(width)
                and 1.0 <= length <= 20.0
                and 1.0 <= width <= 20.0
            ):
                cleaned_rooms.append({
                    "Бөлме": name,
                    "Ұзындығы (м)": round(length, 2),
                    "Ені (м)": round(width, 2)
                })

        if not cleaned_rooms:
            return None, "AI жарамды бөлме өлшемдерін ұсынбады."

        return pd.DataFrame(cleaned_rooms), None

    except Exception as e:
        return None, f"Gemini қатесі: {str(e)}"


# ==========================================
# 4. AI BUTTON
# ==========================================

st.subheader("🤖 AI бөлме өлшемдерін ұсынсын")

st.write(
    "Gemini үйдің жалпы ауданы мен түріне қарап бөлмелердің "
    "ұзындығы мен енін ұсынады. Ұсынылған өлшемдерді кейін өзгерте аласыз."
)

if st.button("✨ AI арқылы бөлме өлшемдерін ұсыну", type="primary"):

    try:
        api_key = st.secrets["GEMINI_API_KEY"]
    except Exception:
        api_key = ""

    with st.spinner("Gemini бөлме өлшемдерін есептеп жатыр..."):
        ai_df, error = generate_ai_dimensions(
            target_area,
            house_type,
            api_key
        )

    if ai_df is not None:
        st.session_state.rooms_df = ai_df
        st.success("AI бөлме өлшемдерін ұсынды! Енді оларды өзгерте аласыз.")
        st.rerun()
    else:
        st.error(error)

        st.info(
            "AI ұсынысы алынбады. Төмендегі бөлме өлшемдерін қолмен өзгерте аласыз."
        )

# ==========================================
# 5. USER EDITABLE ROOM TABLE
# ==========================================

st.subheader("📐 Бөлме өлшемдерін өзгерту")

st.caption(
    "Кестедегі бөлме атауын, ұзындығын және енін өзгертіңіз. "
    "Жаңа бөлме қосуға немесе қажет емес бөлмені өшіруге болады."
)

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
            step=0.1,
            format="%.2f"
        ),
        "Ені (м)": st.column_config.NumberColumn(
            "Ені (м)",
            min_value=1.0,
            max_value=20.0,
            step=0.1,
            format="%.2f"
        )
    },
    key="room_editor"
)

st.session_state.rooms_df = edited_df

# ==========================================
# 6. VALIDATE DIMENSIONS
# ==========================================

rooms = []

for _, row in edited_df.iterrows():
    try:
        name = str(row["Бөлме"]).strip()
        length = float(row["Ұзындығы (м)"])
        width = float(row["Ені (м)"])

        if (
            name
            and math.isfinite(length)
            and math.isfinite(width)
            and length > 0
            and width > 0
        ):
            rooms.append({
                "name": name,
                "length": length,
                "width": width,
                "area": length * width
            })
    except Exception:
        continue

if not rooms:
    st.warning("Жоспар жасау үшін кемінде бір бөлме енгізіңіз.")
    st.stop()

# ==========================================
# 7. CALCULATE ROOM POSITIONS
# ==========================================

def calculate_layout(room_list):
    """
    Бөлмелерді екі бағанға орналастырады.
    Әр бөлменің нақты ұзындығы мен ені сақталады.
    """

    columns = [[], []]

    for i, room in enumerate(room_list):
        columns[i % 2].append(room)

    col_widths = []

    for column in columns:
        if column:
            col_widths.append(max(r["length"] for r in column))
        else:
            col_widths.append(0)

    positions = []
    x_offsets = [0, col_widths[0]]

    for col_index, column in enumerate(columns):
        y = 0

        for room in column:
            positions.append({
                **room,
                "x": x_offsets[col_index],
                "y": y
            })

            y += room["width"]

    total_width = sum(col_widths)

    column_heights = [
        sum(r["width"] for r in column)
        for column in columns
    ]

    total_height = max(column_heights) if column_heights else 0

    return positions, total_width, total_height


positions, house_width, house_depth = calculate_layout(rooms)

# ==========================================
# 8. AREA INFORMATION
# ==========================================

total_room_area = sum(room["area"] for room in rooms)
layout_area = house_width * house_depth

st.subheader("📊 Жоба көрсеткіштері")

c1, c2, c3, c4 = st.columns(4)

c1.metric("Бөлмелер саны", len(rooms))
c2.metric("Бөлмелер ауданы", f"{total_room_area:.1f} м²")
c3.metric("Жоспар ені", f"{house_width:.1f} м")
c4.metric("Жоспар ұзындығы", f"{house_depth:.1f} м")

st.caption(
    f"Бөлмелер аудандарының қосындысы: {total_room_area:.1f} м². "
    f"Сыртқы жоспар шекарасының ауданы: {layout_area:.1f} м²."
)

if total_room_area > target_area:
    st.warning(
        "Бөлмелер аудандары жоспарланған үй ауданынан үлкен. "
        "Өлшемдерді азайтуды қарастырыңыз."
    )

# ==========================================
# 9. 2D FLOOR PLAN
# ==========================================

def draw_2d_plan(positions, width, depth):
    fig, ax = plt.subplots(figsize=(11, 8))

    # Сыртқы шекара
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

    for room in positions:
        x = room["x"]
        y = room["y"]
        length = room["length"]
        room_width = room["width"]

        rectangle = patches.Rectangle(
            (x, y),
            length,
            room_width,
            linewidth=2,
            edgecolor="black",
            facecolor="#E8F1FA"
        )

        ax.add_patch(rectangle)

        label = (
            f'{room["name"]}\n'
            f'{length:.1f} × {room_width:.1f} м\n'
            f'{room["area"]:.1f} м²'
        )

        ax.text(
            x + length / 2,
            y + room_width / 2,
            label,
            ha="center",
            va="center",
            fontsize=8
        )

    ax.set_xlim(-0.5, width + 0.5)
    ax.set_ylim(-0.5, depth + 0.5)
    ax.set_aspect("equal")
    ax.set_xlabel("Метр")
    ax.set_ylabel("Метр")
    ax.set_title("PlanAI — 2D үй жоспары")
    ax.grid(True, linestyle="--", alpha=0.3)

    return fig


st.subheader("🏠 2D үй жоспары")

fig = draw_2d_plan(positions, house_width, house_depth)
st.pyplot(fig)

# ==========================================
# 10. 3D HOUSE MODEL
# ==========================================

def create_3d_model(positions, width, depth, height):
    fig = go.Figure()

    def add_wall(x1, y1, x2, y2):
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

    # Әр бөлменің қабырғалары
    for room in positions:
        x = room["x"]
        y = room["y"]
        l = room["length"]
        w = room["width"]

        add_wall(x, y, x + l, y)
        add_wall(x + l, y, x + l, y + w)
        add_wall(x + l, y + w, x, y + w)
        add_wall(x, y + w, x, y)

    # Еден
    fig.add_trace(
        go.Mesh3d(
            x=[0, width, width, 0],
            y=[0, 0, depth, depth],
            z=[0, 0, 0, 0],
            i=[0, 0],
            j=[1, 2],
            k=[2, 3],
            color="lightblue",
            opacity=0.25,
            showlegend=False
        )
    )

    fig.update_layout(
        title="PlanAI — 3D үй моделі",
        scene=dict(
            xaxis_title="Ұзындығы (м)",
            yaxis_title="Ені (м)",
            zaxis_title="Биіктігі (м)",
            aspectmode="data"
        ),
        height=650
    )

    return fig


st.subheader("🏢 3D үй моделі")

fig3d = create_3d_model(
    positions,
    house_width,
    house_depth,
    wall_height
)

st.plotly_chart(fig3d, use_container_width=True)

# ==========================================
# 11. EXPORT PNG
# ==========================================

st.subheader("📥 Жобаны экспорттау")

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
    file_name="planai_house_plan.png",
    mime="image/png"
)

# ==========================================
# 12. EXPORT PDF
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
    file_name="planai_house_plan.pdf",
    mime="application/pdf"
)

# ==========================================
# 13. EXPORT DXF
# ==========================================

def create_dxf(positions, width, depth):
    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    # Сыртқы қабырға
    msp.add_lwpolyline(
        [
            (0, 0),
            (width, 0),
            (width, depth),
            (0, depth),
            (0, 0)
        ],
        close=True,
        dxfattribs={"layer": "OUTER_WALLS"}
    )

    # Бөлме шекаралары
    for room in positions:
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
            f'{room["name"]} {room["area"]:.1f} m2',
            dxfattribs={
                "height": 0.2,
                "insert": (x + 0.2, y + 0.2),
                "layer": "ROOM_LABELS"
            }
        )

    buffer = io.StringIO()
    doc.write(buffer)
    return buffer.getvalue().encode("utf-8")


dxf_data = create_dxf(
    positions,
    house_width,
    house_depth
)

st.download_button(
    "📐 DXF жүктеу (AutoCAD)",
    data=dxf_data,
    file_name="planai_house_plan.dxf",
    mime="application/dxf"
)

# ==========================================
# 14. FOOTER
# ==========================================

st.divider()

st.caption(
    "PlanAI © 2026 | AI House Planning Prototype"
)
