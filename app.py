
import streamlit as st

st.set_page_config(
    page_title="PlanAI",
    page_icon="🏠",
    layout="wide"
)

st.markdown("""
<style>
.stApp {
    background-color: #F4F7FB;
}
.main-title {
    font-size: 48px;
    font-weight: 800;
    color: #173B65;
}
.subtitle {
    color: #64748B;
    font-size: 18px;
}
div.stButton > button {
    background-color: #173B65;
    color: white;
    border-radius: 10px;
    padding: 12px;
}
</style>
""", unsafe_allow_html=True)

st.markdown(
    '<div class="main-title">🏠 PlanAI</div>',
    unsafe_allow_html=True
)

st.markdown(
    '<div class="subtitle">AI негізіндегі тұрғын үйді жоспарлау көмекшісі</div>',
    unsafe_allow_html=True
)

st.divider()
st.header("🏡 Пәтеріңіздің жобасын жасаңыз")

col1, col2 = st.columns(2)

with col1:
    st.subheader("📐 Пәтер туралы ақпарат")
    area = st.number_input(
        "Пәтер ауданы (м²)", 10, 500, 65
    )
    rooms = st.selectbox(
        "Бөлмелер саны", [1, 2, 3, 4, 5]
    )
    budget = st.selectbox(
        "Жөндеу бюджеті",
        ["Эконом", "Орташа", "Премиум"]
    )

with col2:
    st.subheader("🎨 Дизайн талаптары")
    style = st.selectbox(
        "Интерьер стилі",
        ["Modern", "Minimalism", "Scandinavian", "Classic"]
    )
    family = st.selectbox(
        "Отбасы мүшелерінің саны",
        [1, 2, 3, 4, 5, 6]
    )
    wishes = st.text_area("Қосымша тілектер")

st.divider()

if st.button("📊 Ауданды есептеу"):
    st.success(f"Жалпы аудан: {area} м²")

st.header("🤖 PlanAI")

if st.button("✨ Пәтер жоспарын құру"):
    st.write(f"Пәтер ауданы: {area} м²")
    st.write(f"Бөлмелер саны: {rooms}")
    st.write(f"Бюджет: {budget}")
    st.write(f"Стиль: {style}")
    st.write(f"Отбасы мүшелері: {family}")
    st.write(f"Тілектер: {wishes}")
    st.info("Gemini AI келесі кезеңде қосылады.")

st.divider()
st.caption("PlanAI © 2026")
