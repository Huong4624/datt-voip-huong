"""S04/S05 evaluation and measured QoS comparisons."""

import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core import BASE
from monitor_ui import route_name
from research import sha
from s04_view import EVAL_DATA, render_metrics


QOS_METRICS = {
    'loss_pct': 'Mất gói (%)',
    'jitter_median_p95_ms': 'Trung vị jitter p95 (ms)',
    'tap_delay_median_p95_ms': 'Trung vị trễ tap p95 (ms)',
    'bad_window_pct': 'Cửa sổ nhãn Kém (%)',
}
ROUTE_COLORS = {'HQ_BR1': '#127e8c', 'HQ_BR2': '#705a98', 'BR1_BR2': '#b56b11'}


def read_verified():
    path = EVAL_DATA / 'verification.json'
    if not path.is_file():
        return None
    doc = json.loads(path.read_text(encoding='utf-8-sig'))
    folder = BASE / 'models/v2_frozen'
    if (doc['freeze_sha256'] != sha(folder / 'FREEZE.json')
            or doc['model_sha256'] != sha(folder / 'model_v2.json')):
        raise ValueError('Model đang mở khác model dùng để chấm S04/S05.')
    return doc


def read_session(session, verified):
    if verified is None:
        st.info(f'Chưa có kết quả {session}. Cài gói kết quả 16/11.')
        return None
    path = EVAL_DATA / f'{session}_analysis.json'
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        st.error(f'Chưa đọc được kết quả {session}.')
        return None


def download_file(label, name):
    path = EVAL_DATA / name
    if path.is_file():
        mime = 'application/json' if path.suffix == '.json' else 'text/csv'
        st.download_button(label, path.read_bytes(), name, mime, key='1611_' + name)


def render_gpu(verified):
    if verified is None:
        return
    gpu = verified['gpu_reproduction']
    with st.expander('Đối chiếu GPU và Python/C++'):
        st.write(f"**{gpu['device_from_log']} · CuPy {gpu['cupy']} · {gpu['status']}**")
        rows = [{'Phạm vi': 'DEV', **gpu['reported_cpp']}]
        rows.extend({'Phạm vi': session, **report} for session, report in verified['cpp_by_scope'].items())
        display = pd.DataFrame(rows).rename(columns={
            'real_windows': 'Cửa sổ đo', 'invalid_examples': 'Mẫu lỗi',
            'matched': 'Dự đoán khớp', 'rows_compared': 'Tổng đối chiếu', 'result': 'Trạng thái',
        })
        cols = ['Phạm vi', 'Cửa sổ đo', 'Mẫu lỗi', 'Dự đoán khớp', 'Tổng đối chiếu', 'Trạng thái']
        st.dataframe(display[cols], hide_index=True, width='stretch')
        download_file('Tải hồ sơ đối chiếu', 'verification.json')


def render_qos(report, plot):
    session = report['session']
    left, right = ('C', 'D') if session == 'S04' else ('A', 'B')
    st.write(f"**{report['calls']} cuộc · {report['windows']} cửa sổ · {len(report['pairs'])} cặp so sánh**")
    col1, col2 = st.columns(2)
    load = col1.selectbox('Tải nền', [1300, 0], key=f'{session}_qos_load',
                          format_func=lambda v: 'HIGH · 1.300 kbps/chiều · pha tải' if v else 'OFF · toàn cuộc')
    field = col2.selectbox('Chỉ số', list(QOS_METRICS), key=f'{session}_qos_metric',
                           format_func=QOS_METRICS.__getitem__)
    pairs = [row for row in report['pairs'] if row['load_kbps'] == load]
    fig = go.Figure()
    display = []
    for pair in pairs:
        route = route_name(pair['pair'])
        values = [pair['left_' + field], pair['right_' + field]]
        color = ROUTE_COLORS[pair['pair']]
        fig.add_scatter(x=[left, right], y=values, mode='lines+markers', name=route,
                        marker={'size': 10, 'color': color}, line={'width': 3, 'color': color},
                        hovertemplate='%{x} · %{y:.3f}<extra>%{fullData.name}</extra>')
        display.append({'Tuyến': route, f'{left} · {QOS_METRICS[field]}': values[0],
                        f'{right} · {QOS_METRICS[field]}': values[1],
                        f'Chênh lệch {right} − {left}': pair['delta_' + field],
                        f'Cửa sổ {left} / {right}': f"{pair['left_windows']} / {pair['right_windows']}"})
    fig.update_layout(title=f'{session} · {QOS_METRICS[field]}', xaxis_title='Mode', yaxis_title=QOS_METRICS[field])
    fig.update_yaxes(rangemode='tozero')
    plot(fig, height=340)
    st.dataframe(pd.DataFrame(display).round(3), hide_index=True, width='stretch')

    with st.expander(f'Chi tiết {report["calls"]} cuộc'):
        calls = pd.DataFrame(report['per_call'])
        calls['load_kbps'] = calls['load_kbps'].map({0: 'OFF', 1300: 'HIGH'})
        calls['scope'] = calls['scope'].map({
            'S04_PRIMARY': 'Kiểm thử chính', 'S04_SUPPLEMENT': 'Bổ sung OFF', 'S05_SUPPLEMENT': 'Sau khóa',
        })
        calls['pair'] = calls.pair.map(route_name)
        names = {'slot': 'Slot', 'pair': 'Tuyến', 'mode': 'Mode', 'load_kbps': 'Tải', 'scope': 'Vai trò',
                 'windows': 'Cửa sổ cuộc gọi', 'qos_windows': 'Cửa sổ QoS', 'qos_loss_pct': 'Mất gói (%)',
                 'qos_jitter_median_p95_ms': 'Trung vị jitter p95 (ms)',
                 'qos_tap_delay_median_p95_ms': 'Trung vị trễ tap p95 (ms)',
                 'incident_flags': 'Sự kiện router', 'run_id': 'Run ID'}
        st.dataframe(calls[list(names)].rename(columns=names).round(3), hide_index=True, width='stretch')
        download_file('Tải CSV từng cuộc', f'{session}_qos_by_call.csv')
    download_file(f'Tải CSV {left}/{right}', f'{session}_qos_pairs.csv')


def render_s05(report, verified, kpis, plot):
    model_report = dict(report, evaluation_date=report['date'], model_id=verified['model_id'],
                        k=verified['gpu_reproduction']['k'])
    render_metrics(model_report, kpis, plot, session='S05')
    with st.expander('Kết quả theo cuộc'):
        calls = pd.DataFrame(report['per_call'])
        calls['pair'] = calls.pair.map(route_name)
        names = {'slot': 'Slot', 'pair': 'Tuyến', 'mode': 'Mode', 'windows': 'Cửa sổ',
                 'v1_correct': 'V1 đúng', 'v2_correct': 'V2 đúng', 'run_id': 'Run ID'}
        st.dataframe(calls[list(names)].rename(columns=names), hide_index=True, width='stretch')
        download_file('Tải dự đoán theo cửa sổ', 'S05_predictions.csv')

    with st.expander(f'Kiểm tra dữ liệu · {report["attempts"]} lượt thu'):
        table = pd.DataFrame(report['review'])
        if not table.empty:
            names = {'slot': 'Slot', 'run_id': 'Run ID', 'status': 'Trạng thái',
                     'issues': 'Vấn đề QA', 'selected_run_id': 'Run được chọn'}
            st.dataframe(table[list(names)].rename(columns=names), hide_index=True, width='stretch')
        download_file('Tải danh sách lượt thu', 'S05_attempts.csv')
        download_file('Tải kết quả Python/C++', 'S05_cpp_parity.json')

