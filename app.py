

        try:
            st.session_state.openings = clean_openings(edited_openings,current_df)
            st.session_state.canvas_version += 1
            st.rerun()
        except Exception as e: st.error(str(e))
else:
    st.info("Әзірге есік немесе терезе қосылмаған.")

# Combined canvas
st.divider()
st.subheader("🖱️ 3. 2D редактор — бөлме, есік және терезені жылжыту")
st.write("Құралдар тақтасындағы өңдеу режимін қос. Бөлмені немесе есік/терезе белгісін сүйреп жылжыт. Соңында «Редактор өзгерістерін қолдану» батырмасын бас. Есік/терезені жылжытқанда ол өз бөлмесінің ең жақын қабырғасына бекітіледі.")
max_x,max_y = get_house_size(current_df)
canvas_width,canvas_height = 1000,650
scale = min(65,900/max(max_x,1),560/max(max_y,1))
objects = []
for i,room in current_df.iterrows():
    l,w,x,y = float(room["Ұзындығы"]),float(room["Ені"]),float(room["X"]),float(room["Y"])
    objects.append({"type":"Rect","version":"7.0.0","left":40+x*scale,"top":canvas_height-40-(y+w)*scale,"width":l*scale,"height":w*scale,"fill":COLORS[i%len(COLORS)],"stroke":"#222222","strokeWidth":2,"scaleX":1,"scaleY":1,"originX":"left","originY":"top","selectable":True,"hasControls":True,"hasBorders":True})
for _,op in current_openings.iterrows():
    room = current_df[current_df["Бөлме"].astype(str)==str(op["Бөлме"])].iloc[0]
    left,top,wpx,hpx = opening_geometry(room,op,scale,canvas_height)
    color = "#B45309" if op["Түрі"]=="Есік" else "#1687D9"
    objects.append({"type":"Rect","version":"7.0.0","left":left,"top":top,"width":wpx,"height":hpx,"fill":color,"stroke":color,"strokeWidth":2,"scaleX":1,"scaleY":1,"originX":"left","originY":"top","selectable":True,"hasControls":True,"hasBorders":True})
canvas_result = st_canvas(fill_color="rgba(100,180,220,0.3)",stroke_width=2,stroke_color="#222222",background_color="#FFFFFF",height=canvas_height,width=canvas_width,drawing_mode="rect",initial_drawing={"version":"7.0.0","objects":objects},update_streamlit=True,key=f"plan_canvas_{st.session_state.canvas_version}")
if st.button("📍 Редактор өзгерістерін қолдану",use_container_width=True):
    try:
        if canvas_result.json_data is None:
            st.error("Редактор деректері дайын емес.")
        else:
            canvas_objects = canvas_result.json_data.get("objects",[])
            room_count,opening_count = len(current_df),len(current_openings)
            if len(canvas_objects) != room_count+opening_count:
                st.error("Редактордағы объектілер саны өзгерген. Бөлме/есік/терезені редактордан өшірмей, кестеден басқар.")
            else:
                updated_rooms = current_df.copy()
                for i,obj in enumerate(canvas_objects[:room_count]):
                    left,top = float(obj.get("left",40)),float(obj.get("top",40))
                    sx,sy = float(obj.get("scaleX",1)),float(obj.get("scaleY",1))
                    wp,hp = float(obj.get("width",1))*sx,float(obj.get("height",1))*sy
                    updated_rooms.loc[i,"X"] = round(max(0,(left-40)/scale),2)
                    updated_rooms.loc[i,"Y"] = round(max(0,(canvas_height-40-top-hp)/scale),2)
                    updated_rooms.loc[i,"Ұзындығы"] = round(wp/scale,2)
                    updated_rooms.loc[i,"Ені"] = round(hp/scale,2)
                updated_rooms = clean_rooms(updated_rooms)
                updated_openings = current_openings.copy()
                for j in range(opening_count):
                    obj = canvas_objects[room_count+j]
                    op_index = updated_openings.index[j]
                    op = updated_openings.loc[op_index]
                    matches = updated_rooms[updated_rooms["Бөлме"].astype(str)==str(op["Бөлме"])]
                    if matches.empty: continue
                    room = matches.iloc[0]
                    left,top = float(obj.get("left",40)),float(obj.get("top",40))
                    wp,hp = float(obj.get("width",1))*float(obj.get("scaleX",1)),float(obj.get("height",1))*float(obj.get("scaleY",1))
                    cx,cy = left+wp/2,top+hp/2
                    wx,wy = (cx-40)/scale,(canvas_height-40-cy)/scale
                    rx,ry = float(room["X"]),float(room["Y"])
                    rl,rw = float(room["Ұзындығы"]),float(room["Ені"])
                    distances = {"Төменгі":abs(wy-ry),"Жоғарғы":abs(wy-(ry+rw)),"Сол":abs(wx-rx),"Оң":abs(wx-(rx+rl))}
                    wall = min(distances,key=distances.get)
                    wall_len = rl if wall in ["Төменгі","Жоғарғы"] else rw
                    op_width = min(float(op["Ені (м)"]),wall_len)
                    along = wx-rx-op_width/2 if wall in ["Төменгі","Жоғарғы"] else wy-ry-op_width/2
                    updated_openings.loc[op_index,"Қабырға"] = wall
                    updated_openings.loc[op_index,"Орны (м)"] = round(min(max(0,along),max(0,wall_len-op_width)),2)
                updated_openings = clean_openings(updated_openings,updated_rooms)
                st.session_state.rooms = updated_rooms
                st.session_state.openings = updated_openings
                st.session_state.canvas_version += 1
                st.success("Бөлме, есік және терезе орындары сақталды.")
                st.rerun()
    except Exception as e:
        st.error(f"Редактор қатесі: {e}")

# Views
st.divider()
st.subheader("🏗️ 4. Үй жоспары")
current_df = clean_rooms(st.session_state.rooms)
current_openings = clean_openings(st.session_state.openings,current_df)
tab2d,tab3d = st.tabs(["📐 2D жоспар","🏠 3D көрініс"])
with tab2d:
    fig2d = create_2d_plot(current_df,current_openings)
    st.pyplot(fig2d,use_container_width=True)
    plt.close(fig2d)
with tab3d:
    st.plotly_chart(create_3d_plot(current_df),use_container_width=True)

# Stats
st.divider()
st.subheader("📊 5. Жоба статистикасы")
max_x,max_y = get_house_size(current_df)
total_area = (current_df["Ұзындығы"]*current_df["Ені"]).sum()
a,b,c = st.columns(3)
a.metric("Бөлме саны",len(current_df))
b.metric("Бөлмелер ауданы",f"{total_area:.2f} м²")
c.metric("Жоспар өлшемі",f"{max_x:.1f} × {max_y:.1f} м")
st.caption(f"Есік саны: {len(current_openings[current_openings['Түрі']=='Есік'])} | Терезе саны: {len(current_openings[current_openings['Түрі']=='Терезе'])}")

# Export
st.divider()
st.subheader("📥 6. Жобаны жүктеу")
fig_export = create_2d_plot(current_df,current_openings)
png_buffer = io.BytesIO()
fig_export.savefig(png_buffer,format="png",dpi=200,bbox_inches="tight")
png_buffer.seek(0)
pdf_buffer = io.BytesIO()
fig_export.savefig(pdf_buffer,format="pdf",bbox_inches="tight")
pdf_buffer.seek(0)
dxf_data = create_dxf(current_df,current_openings)
d1,d2,d3 = st.columns(3)
with d1:
    st.download_button("🖼️ PNG жүктеу",data=png_buffer,file_name="planai_house_plan.png",mime="image/png",use_container_width=True)
with d2:
    st.download_button("📄 PDF жүктеу",data=pdf_buffer,file_name="planai_house_plan.pdf",mime="application/pdf",use_container_width=True)
with d3:
    st.download_button("📐 DXF жүктеу",data=dxf_data,file_name="planai_house_plan.dxf",mime="application/dxf",use_container_width=True)
plt.close(fig_export)

st.divider()
st.caption("PlanAI — үй жоспарын бастапқы жобалау прототипі. DXF-та бөлме контурлары, атаулары және есік/терезе белгілері беріледі. Бұл толық құрылыс-жобалау құжаты емес.")
