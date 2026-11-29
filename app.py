
import streamlit as st
import matplotlib.pyplot as plt
import matplotlib.patches as patches
import plotly.graph_objects as go
import ezdxf
import io
import math
import numpy as np

st.set_page_config(
    page_title="PlanAI | Smart Housing",
    page_icon="🏠",
    layout="wide"
)

st.markdown("""
<style>
.stApp {
    background: #F3F6FA;
}
h1, h2, h3 {
    color: #173B65;
}
div.stButton > button {
    background: #173B65;
    color: white;
    border-radius: 9px;
    min-height: 42px;
}
</style>
""", unsafe_allow_html=True)


# ---------------------------------
# 1. БӨЛМЕЛЕРДІ ЖОСПАРЛАУ
# ---------------------------------

def create_rooms(width, depth, bedrooms):

    rooms = [
        "Қонақ бөлме",
        "Асүй"
    ]

    for i in range(bedrooms):
        rooms.append(f"Жатын бөлме {i+1}")

    rooms += [
        "Жуынатын бөлме",
        "Дәліз"
    ]

    columns = 2
    rows = math.ceil(len(rooms) / columns)

    cell_w = width / columns
    cell_h = depth / rows

    result = []

    for i, name in enumerate(rooms):

        col = i % columns
        row = i // columns

        x = col * cell_w
        y = depth - (row + 1) * cell_h

        result.append({
            "name": name,
            "x": x,
            "y": y,
            "w": cell_w,
            "h": cell_h
        })

    return result


# ---------------------------------
# 2. 2D СЫЗБА
# ---------------------------------

def create_2d(width, depth, rooms):

    fig, ax = plt.subplots(figsize=(12, 9))

    ax.set_facecolor("#FFFFFF")

    for room in rooms:

        x = room["x"]
        y = room["y"]
        w = room["w"]
        h = room["h"]

        rect = patches.Rectangle(
            (x, y), w, h,
            linewidth=2,
            edgecolor="#173B65",
            facecolor="#EAF1F8"
        )

        ax.add_patch(rect)

        ax.text(
            x + w/2,
            y + h/2,
            room["name"],
            ha="center",
            va="center",
            fontsize=10,
            fontweight="bold"
        )

        # Есік белгісі
        door_x = x + w * 0.12
        door_y = y

        ax.plot(
            [door_x, door_x],
            [door_y, door_y + 0.85],
            color="#A66B32",
            linewidth=4
        )

        ax.add_patch(
            patches.Arc(
                (door_x, door_y),
                1.7, 1.7,
                theta1=0,
                theta2=90,
                color="#A66B32"
            )
        )

        # Терезе белгісі
        window_y = y + h

        ax.plot(
            [x + w*0.35, x + w*0.70],
            [window_y, window_y],
            color="#1597D4",
            linewidth=5
        )

        # Жиһаздардың шартты белгілері
        furniture_x = x + w * 0.25
        furniture_y = y + h * 0.20

        if "Жатын" in room["name"]:

            bed = patches.Rectangle(
                (furniture_x, furniture_y),
                w*0.48, h*0.30,
                facecolor="#B7CBE0",
                edgecolor="#173B65"
            )

            ax.add_patch(bed)

            ax.text(
                furniture_x + w*0.24,
                furniture_y + h*0.15,
                "Төсек",
                ha="center",
                fontsize=7
            )

        elif "Асүй" in room["name"]:

            kitchen = patches.Rectangle(
                (furniture_x, furniture_y),
                w*0.45, h*0.18,
                facecolor="#D6C4A8",
                edgecolor="#806747"
            )

            ax.add_patch(kitchen)

        elif "Қонақ" in room["name"]:

            sofa = patches.Rectangle(
                (furniture_x, furniture_y),
                w*0.48, h*0.20,
                facecolor="#B6D6C5",
                edgecolor="#34785A"
            )

            ax.add_patch(sofa)

        elif "Жуынатын" in room["name"]:

            bath = patches.Rectangle(
                (furniture_x, furniture_y),
                w*0.35, h*0.25,
                facecolor="#B9E0EB",
                edgecolor="#32849B"
            )

            ax.add_patch(bath)

    # Сыртқы өлшемдер
    ax.annotate(
        "",
        xy=(0, -0.8),
        xytext=(width, -0.8),
        arrowprops=dict(arrowstyle="<->")
    )

    ax.text(
        width/2, -1.2,
        f"{width:.1f} м",
        ha="center"
    )

    ax.annotate(
        "",
        xy=(-0.8, 0),
        xytext=(-0.8, depth),
        arrowprops=dict(arrowstyle="<->")
    )

    ax.text(
        -1.2, depth/2,
        f"{depth:.1f} м",
        rotation=90,
        ha="center"
    )

    ax.set_xlim(-2, width+1)
    ax.set_ylim(-2, depth+1)
    ax.set_aspect("equal")

    ax.set_title(
        "PlanAI — 2D тұрғын үй жоспары",
        fontsize=16,
        fontweight="bold"
    )

    ax.set_xlabel("Өлшем метрмен")
    ax.set_ylabel("Өлшем метрмен")
    ax.grid(alpha=0.15)

    fig.tight_layout()

    return fig


# ---------------------------------
# 3. 3D МОДЕЛЬ
# ---------------------------------

def add_box(fig, x, y, z, dx, dy, dz, color):

    vertices = [
        [x, y, z],
        [x+dx, y, z],
        [x+dx, y+dy, z],
        [x, y+dy, z],
        [x, y, z+dz],
        [x+dx, y, z+dz],
        [x+dx, y+dy, z+dz],
        [x, y+dy, z+dz]
    ]

    faces = [
        [0,1,2], [0,2,3],
        [4,5,6], [4,6,7],
        [0,1,5], [0,5,4],
        [1,2,6], [1,6,5],
        [2,3,7], [2,7,6],
        [3,0,4], [3,4,7]
    ]

    fig.add_trace(go.Mesh3d(
        x=[v[0] for v in vertices],
        y=[v[1] for v in vertices],
        z=[v[2] for v in vertices],
        i=[f[0] for f in faces],
        j=[f[1] for f in faces],
        k=[f[2] for f in faces],
        color=color,
        opacity=0.9,
        flatshading=True,
        showscale=False
    ))


def create_3d(width, depth, rooms):

    fig = go.Figure()

    wall_h = 2.8
    wall_t = 0.12

    # Еден
    add_box(
        fig, 0, 0, 0,
        width, depth, 0.12,
        "#D5DCE5"
    )

    # Бөлме едендері
    for room in rooms:

        add_box(
            fig,
            room["x"] + 0.05,
            room["y"] + 0.05,
            0.12,
            room["w"] - 0.1,
            room["h"] - 0.1,
            0.04,
            "#E8EDF3"
        )

    # Сыртқы қабырғалар
    add_box(
        fig, 0, 0, 0.12,
        width, wall_t, wall_h,
        "#A9B8C9"
    )

    add_box(
        fig, 0, depth-wall_t, 0.12,
        width, wall_t, wall_h,
        "#A9B8C9"
    )

    add_box(
        fig, 0, 0, 0.12,
        wall_t, depth, wall_h,
        "#A9B8C9"
    )

    add_box(
        fig, width-wall_t, 0, 0.12,
        wall_t, depth, wall_h,
        "#A9B8C9"
    )

    # Ішкі қабырғалар
    columns = 2
    rows = math.ceil(len(rooms) / columns)

    add_box(
        fig, width/2-wall_t/2, 0, 0.12,
        wall_t, depth, wall_h,
        "#B5C3D2"
    )

    for i in range(1, rows):

        y = i * depth / rows

        add_box(
            fig, 0, y-wall_t/2, 0.12,
            width/2, wall_t, wall_h,
            "#B5C3D2"
        )

        add_box(
            fig, width/2, y-wall_t/2, 0.12,
            width/2, wall_t, wall_h,
            "#B5C3D2"
        )

    # Терезелердің шартты 3D панельдері
    for room in rooms:

        wx = room["x"] + room["w"] * 0.35
        wy = room["y"] + room["h"] - 0.10

        add_box(
            fig,
            wx,
            wy,
            1.0,
            room["w"]*0.30,
            0.10,
            1.0,
            "#62BCEB"
        )

    # Есіктердің шартты панельдері
    for room in rooms:

        dx = room["x"] + room["w"]*0.12

        add_box(
            fig,
            dx,
            room["y"] + 0.05,
            0.12,
            0.8,
            0.06,
            2.1,
            "#A66B32"
        )

    fig.update_layout(
        title="PlanAI — 3D тұрғын үй моделі",
        scene=dict(
            xaxis_title="Ұзындығы (м)",
            yaxis_title="Ені (м)",
            zaxis_title="Биіктігі (м)",
            aspectmode="data"
        ),
        height=700,
        margin=dict(l=0, r=0, t=50, b=0)
    )

    return fig


# ---------------------------------
# 4. DXF ЭКСПОРТЫ
# ---------------------------------

def create_dxf(width, depth, rooms):

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    doc.layers.new(
        "WALLS",
        dxfattribs={"color": 7}
    )

    doc.layers.new(
        "DOORS",
        dxfattribs={"color": 30}
    )

    doc.layers.new(
        "WINDOWS",
        dxfattribs={"color": 4}
    )

    doc.layers.new(
        "FURNITURE",
        dxfattribs={"color": 3}
    )

    doc.layers.new(
        "TEXT",
        dxfattribs={"color": 2}
    )

    # Сыртқы қабырғалар
    msp.add_lwpolyline(
        [
            (0, 0),
            (width, 0),
            (width, depth),
            (0, depth),
            (0, 0)
        ],
        dxfattribs={"layer": "WALLS"}
    )

    # Бөлмелер
    for room in rooms:

        x = room["x"]
        y = room["y"]
        w = room["w"]
        h = room["h"]

        msp.add_lwpolyline(
            [
                (x, y),
                (x+w, y),
                (x+w, y+h),
                (x, y+h),
                (x, y)
            ],
            dxfattribs={"layer": "WALLS"}
        )

        msp.add_text(
            room["name"],
            dxfattribs={
                "height": 0.3,
                "layer": "TEXT"
            }
        ).set_placement(
            (x+w/2, y+h/2)
        )

        # Есік белгісі
        msp.add_line(
            (x+0.2, y),
            (x+0.2, y+0.85),
            dxfattribs={"layer": "DOORS"}
        )

        # Терезе белгісі
        msp.add_line(
            (x+w*0.35, y+h),
            (x+w*0.70, y+h),
            dxfattribs={"layer": "WINDOWS"}
        )

        # Жиһаздың шартты контуры
        if "Жатын" in room["name"] or "Қонақ" in room["name"]:

            fx = x+w*0.25
            fy = y+h*0.20

            msp.add_lwpolyline(
                [
                    (fx, fy),
                    (fx+w*0.40, fy),
                    (fx+w*0.40, fy+h*0.25),
                    (fx, fy+h*0.25),
                    (fx, fy)
                ],
                dxfattribs={"layer": "FURNITURE"}
            )

    # Жалпы өлшемдер
    msp.add_linear_dim(
        base=(-0.5, -1),
        p1=(0, 0),
        p2=(width, 0),
        dimstyle="Standard"
    ).render()

    msp.add_linear_dim(
        base=(-1, 0),
        p1=(0, 0),
        p2=(0, depth),
        angle=90,
        dimstyle="Standard"
    ).render()

    buffer = io.StringIO()
    doc.write(buffer)

    return buffer.getvalue().encode("utf-8")


# ---------------------------------
# 5. PDF ЭКСПОРТЫ
# ---------------------------------

def create_pdf(fig):

    buffer = io.BytesIO()

    fig.savefig(
        buffer,
        format="pdf",
        bbox_inches="tight"
    )

    buffer.seek(0)

    return buffer.getvalue()


# ---------------------------------
# 6. PLANAI ИНТЕРФЕЙСІ
# ---------------------------------

st.title("🏠 PlanAI")
st.caption(
    "Жасанды интеллект негізіндегі тұрғын үйді жоспарлау көмекшісі"
)

st.divider()

st.header("📐 Үй параметрлері")

col1, col2 = st.columns(2)

with col1:

    width = st.number_input(
        "Үйдің ұзындығы (метр)",
        min_value=6.0,
        max_value=30.0,
        value=12.0,
        step=0.5
    )

    depth = st.number_input(
        "Үйдің ені (метр)",
        min_value=5.0,
        max_value=30.0,
        value=10.0,
        step=0.5
    )

    bedrooms = st.selectbox(
        "Жатын бөлмелер саны",
        [1, 2, 3, 4, 5],
        index=1
    )

with col2:

    family = st.selectbox(
        "Отбасы мүшелерінің саны",
        [1, 2, 3, 4, 5, 6, 7]
    )

    style = st.selectbox(
        "Интерьер стилі",
        [
            "Modern",
            "Minimalism",
            "Scandinavian",
            "Classic"
        ]
    )

    budget = st.selectbox(
        "Бюджет",
        ["Эконом", "Орташа", "Премиум"]
    )

wishes = st.text_area(
    "Қосымша талаптарыңыз",
    placeholder="Мысалы: үлкен асүй, кең қонақ бөлме..."
)

st.info(
    f"Жобаның жалпы ауданы: {width * depth:.1f} м²"
)

st.divider()

if st.button(
    "✨ ҮЙ ЖОБАСЫН ЖАСАУ",
    use_container_width=True
):

    rooms = create_rooms(
        width,
        depth,
        bedrooms
    )

    st.session_state["rooms"] = rooms
    st.session_state["width"] = width
    st.session_state["depth"] = depth
    st.session_state["style"] = style

if "rooms" in st.session_state:

    rooms = st.session_state["rooms"]
    width = st.session_state["width"]
    depth = st.session_state["depth"]

    st.success("Үйдің бастапқы жоспары жасалды!")

    tab1, tab2, tab3 = st.tabs(
        ["📐 2D жоспар", "🏠 3D модель", "📥 Экспорт"]
    )

    with tab1:

        st.subheader("2D архитектуралық жоспар")

        fig2d = create_2d(
            width,
            depth,
            rooms
        )

        st.pyplot(fig2d)

    with tab2:

        st.subheader("3D тұрғын үй моделі")

        fig3d = create_3d(
            width,
            depth,
            rooms
        )

        st.plotly_chart(
            fig3d,
            use_container_width=True
        )

    with tab3:

        st.subheader("Жоба файлдарын жүктеу")

        fig2d = create_2d(
            width,
            depth,
            rooms
        )

        png_buffer = io.BytesIO()

        fig2d.savefig(
            png_buffer,
            format="png",
            dpi=200,
            bbox_inches="tight"
        )

        png_buffer.seek(0)

        st.download_button(
            "🖼️ PNG жүктеу",
            data=png_buffer,
            file_name="PlanAI_2D.png",
            mime="image/png",
            use_container_width=True
        )

        st.download_button(
            "📄 PDF жүктеу",
            data=create_pdf(fig2d),
            file_name="PlanAI_Project.pdf",
            mime="application/pdf",
            use_container_width=True
        )

        dxf_data = create_dxf(
            width,
            depth,
            rooms
        )

        st.download_button(
            "📐 DXF жүктеу (AutoCAD)",
            data=dxf_data,
            file_name="PlanAI_Project.dxf",
            mime="application/dxf",
            use_container_width=True
        )

        plt.close(fig2d)

    st.divider()

    st.subheader("📋 Жоба сипаттамасы")

    st.write(f"Үй ауданы: {width*depth:.1f} м²")
    st.write(f"Үй ұзындығы: {width} м")
    st.write(f"Үй ені: {depth} м")
    st.write(f"Жатын бөлмелер: {bedrooms}")
    st.write(f"Интерьер стилі: {st.session_state['style']}")

    st.write("### Бөлмелер тізімі")

    for room in rooms:

        st.write(
            f"- {room['name']}: "
            f"{room['w']:.1f} × {room['h']:.1f} м"
        )

else:

    st.info(
        "Үй параметрлерін енгізіп, "
        "«ҮЙ ЖОБАСЫН ЖАСАУ» батырмасын басыңыз."
    )

st.divider()

st.caption(
    "PlanAI © 2026 | Smart Housing Assistant"
)

