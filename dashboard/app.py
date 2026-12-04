import streamlit as st

from core import BASE
from monitor_ui import render_live
from research_ui import PAGES, render


NAVIGATION = [
    'Tổng quan',
    'Giám sát trực tiếp',
    'Lịch sử cuộc gọi',
    'Phân tích dữ liệu',
    'So sánh QoS',
    'Mô hình KNN',
    'Sơ đồ mạng',
    'Dữ liệu',
]

st.set_page_config(page_title='VoIPDesk', page_icon='◉', layout='wide')
st.markdown((BASE / 'assets/style.html').read_text(encoding='utf-8'), unsafe_allow_html=True)

# Reopening a Streamlit session after updating can retain an old page key.
if st.session_state.get('page') not in NAVIGATION:
    st.session_state.page = NAVIGATION[0]

with st.sidebar:
    st.markdown('<div class="brand"><span>◉</span> VoIPDesk</div>', unsafe_allow_html=True)
    page = st.radio('Điều hướng', NAVIGATION, key='page', label_visibility='collapsed')

if page in PAGES:
    render(page)
elif page == 'Giám sát trực tiếp':
    render_live()
elif page == 'Sơ đồ mạng':
    st.title('Sơ đồ mạng')
    st.image((BASE / 'assets/topology.svg').read_text(encoding='utf-8'), width='stretch')
    with st.expander('Luồng thu và phân loại'):
        st.image((BASE / 'assets/pipeline.svg').read_text(encoding='utf-8'), width='stretch')

