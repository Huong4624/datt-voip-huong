"""Views for the call archive, QoS experiments, and model evaluation."""

import json
from pathlib import Path
import tempfile

import pandas as pd
import plotly.express as px
import streamlit as st

from core import BASE, FEATURES, LABELS, MODES, VI, finite
from analysis_engine import metrics
from analytics_ui import analysis, candidate_results, k_selection, overview as archive_overview, render_session
from monitor_ui import classify_windows, clock, direction_name, load_name, render_findings, route_name
from post_freeze_view import read_session, read_verified, render_gpu, render_qos
from quality_advice import FEATURE_NAMES
from research import Archive, ROLES, frame, import_zip, load_model, per_call, predict_batch
from s04_view import render_s04


PAGES = ['Tổng quan', 'Lịch sử cuộc gọi', 'Phân tích dữ liệu', 'So sánh QoS', 'Mô hình KNN', 'Dữ liệu']
COLORS = {'GOOD': '#0f8874', 'MEDIUM': '#bc7b1f', 'BAD': '#c34454', 'UNKNOWN': '#73849a'}
ROLE_NAMES = {**ROLES, 'HOLDOUT_CANDIDATE': 'S04 · đánh giá và QoS'}
CALL_METRICS = {
    'loss_pct': 'Mất gói (%)',
    'jitter_p95_median_ms': 'Trung vị jitter p95 (ms)',
    'tap_delay_p95_median_ms': 'Trung vị trễ tap p95 (ms)',
    'bad_window_pct': 'Nhãn Kém (%)',
}


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def plot(figure, height=355):
    figure.update_layout(
        height=height, margin=dict(l=12, r=18, t=38, b=16),
        font=dict(family='Inter, Segoe UI, Arial', color='#243d55', size=13),
        paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
        colorway=['#147c87', '#7459a0', '#c08031', '#c34454'],
    )
    figure.update_yaxes(gridcolor='#e5edf1')
    st.plotly_chart(figure, config={'displaylogo': False, 'scrollZoom': False})


def kpis(items):
    for col, (label, value) in zip(st.columns(len(items)), items):
        col.metric(label, value)


def csv_button(label, df, filename):
    st.download_button(label, df.to_csv(index=False).encode('utf-8-sig'), filename, 'text/csv')


def call_catalog(calls):
    return pd.DataFrame([
        {
            'Ngày': call.get('date'), 'Slot': call.get('slot') or '—',
            'Tuyến': route_name(call.get('pair')), 'Mode': call.get('mode'),
            'Tải nền': load_name(call.get('load_kbps')), 'Cửa sổ': len(call['windows']),
            'Vai trò': ROLE_NAMES.get(call['role'], call['role']),
            'Kiểm tra': 'Đạt' if call['valid_for_archive'] else 'Rà soát',
            'Run ID': call['run_id'],
        }
        for call in calls
    ])


def archive_filters(calls, key, show_review=False):
    base = calls if show_review else [call for call in calls if call['valid_for_archive']]
    specs = [('Vai trò', 'role', lambda r: ROLE_NAMES.get(r, r)),
             ('Tuyến', 'pair', route_name), ('Mode', 'mode', str), ('Tải nền', 'load_kbps', load_name)]
    for col, (label, field, formatter) in zip(st.columns(4), specs):
        options = sorted({call[field] for call in base if call.get(field) not in (None, '')}, key=str)
        selected = col.selectbox(label, [None, *options], key=f'{key}_{field}',
                                 format_func=lambda v, f=formatter: 'Tất cả' if v is None else f(v))
        if selected is not None:
            base = [call for call in base if call[field] == selected]
    dates = sorted({call['date'] for call in base if call.get('date')}, reverse=True)
    chosen = st.multiselect('Ngày đo', dates, key=f'{key}_dates', placeholder='Tất cả')
    return [call for call in base if not chosen or call.get('date') in chosen]


def call_record(call):
    metadata = {name: value for name, value in call.items() if name != 'windows'}
    with st.expander('Hồ sơ cuộc gọi'):
        st.json(metadata, expanded=False)
        st.download_button('Tải hồ sơ JSON', json.dumps(metadata, ensure_ascii=False, indent=2),
                           call['run_id'] + '.json', 'application/json')


def history(calls):
    st.title('Lịch sử cuộc gọi')
    keyword = st.text_input('Tìm theo slot hoặc Run ID', key='history_search').strip().lower()
    with st.expander('Bộ lọc'):
        show_review = st.checkbox('Hiện lượt cần rà soát')
        items = archive_filters(calls, 'history', show_review)
    if keyword:
        items = [call for call in items
                 if keyword in f"{call['run_id']} {call.get('slot') or ''}".lower()]
    if not items:
        st.info('Không có cuộc gọi phù hợp.')
        return
    options = {call['run_id']: call for call in items}

    def name(run_id):
        call = options[run_id]
        return (f"{call.get('slot') or run_id} · {route_name(call.get('pair'))} · "
                f"{call.get('date') or '—'} · {call.get('mode') or '—'} / {load_name(call.get('load_kbps'))}")

    run_id = st.selectbox('Cuộc gọi', list(options), format_func=name)
    call = options[run_id]
    df = frame([call], valid_only=False)
    if df.empty:
        st.info('Chưa có cửa sổ thoại trong hồ sơ này.')
        call_record(call)
        return
    rows = df.to_dict('records')
    trusted = call['valid_for_archive']
    for version in ('v1', 'v2'):
        df[f'KNN_{version.upper()}'] = classify_windows(rows, version, trusted)
    df['scorable'] = df.grade.isin(LABELS) & df.KNN_V1.isin(LABELS) & df.KNN_V2.isin(LABELS)
    v1, v2 = metrics(df, 'KNN_V1'), metrics(df)
    display_score = lambda score: f"{100 * score:.2f}%" if score is not None else '—'
    kpis([('Accuracy V1', display_score(v1['accuracy'])), ('Accuracy V2', display_score(v2['accuracy'])),
          ('Cửa sổ chấm', f"{v2['windows']} / {len(df)}"), ('V2 đúng', v2['correct'])])
    views = df.KNN_V2.value_counts()
    kpis([(VI[label], int(views.get(label, 0))) for label in (*LABELS, 'UNKNOWN')])
    st.write(f"**KNN V2 · {len(df)} cửa sổ**")
    render_findings(
        [dict(row, prediction=pred) for row, pred in zip(rows, df.KNN_V2)],
        call.get('mode'), call.get('load_kbps'), call.get('incident_flags') or [], trusted,
    )

    st.subheader('Diễn biến cuộc gọi')
    a, b, c = st.columns([1.15, 1, 1])
    metric = a.selectbox('Chỉ số', FEATURES, format_func=FEATURE_NAMES.__getitem__, key='history_feature')
    dirs = sorted(v for v in df.direction.unique() if isinstance(v, str))
    direction = b.selectbox('Chiều thoại', [None, *dirs],
                            format_func=lambda v: 'Tất cả' if v is None else direction_name(v))
    quality = c.selectbox('Nhãn trong bảng', [None, *LABELS, 'UNKNOWN'],
                          format_func=lambda v: 'Tất cả' if v is None else VI[v], key='history_quality')
    view = df if direction is None else df[df.direction == direction]
    visible = view if quality is None else view[view.KNN_V2 == quality]
    if not view.empty:
        timeline = view.assign(Chiều=view.direction.map(direction_name),
                               Giây=view.window_start_epoch - df.window_start_epoch.min()).sort_values('Giây')
        plot(px.line(timeline, x='Giây', y=metric, color='Chiều', markers=True,
                     labels={'Giây': 'Giây từ cửa sổ đầu', metric: FEATURE_NAMES[metric]}))
    cols = {'window_start_epoch': 'Bắt đầu', 'direction': 'Chiều thoại', 'grade': 'Tham chiếu',
            'KNN_V2': 'KNN V2', **FEATURE_NAMES, 'source_packets': 'Gói nguồn',
            'matched_receiver_packets': 'Gói đối chiếu'}
    table = visible[list(cols)].copy()
    table['window_start_epoch'] = table.window_start_epoch.map(clock)
    table['direction'] = table.direction.map(direction_name)
    table['grade'] = table.grade.map(VI)
    table['KNN_V2'] = table.KNN_V2.map(VI)
    if table.empty:
        st.info('Không có cửa sổ khớp bộ lọc.')
    else:
        st.dataframe(table.rename(columns=cols).round(2), hide_index=True, width='stretch')
    csv_button('Tải CSV cuộc gọi', df, run_id + '.csv')
    if call['in_v2_train']:
        st.write('Thuộc tập huấn luyện V2')
    call_record(call)


def paired_archive(calls):
    with st.expander('Bộ lọc', expanded=True):
        items = archive_filters(calls, 'qos')
    df = frame(items)
    if df.empty:
        st.info('Không có dữ liệu phù hợp.')
        return
    cols = st.columns(2)
    direction = cols[0].selectbox('Chiều thoại', [None, *sorted(df.direction.dropna().unique())],
                                 format_func=lambda v: 'Tất cả' if v is None else direction_name(v))
    scope = cols[1].selectbox('Phạm vi đo', ['Toàn cuộc gọi', 'Pha hai nguồn tải cùng hoạt động'])
    if direction is not None:
        df = df[df.direction == direction]
    if scope != 'Toàn cuộc gọi':
        intervals = {}
        for call in items:
            control = call.get('qa_evidence', {}).get('control', {})
            segments = list((control.get('load_capture') or {}).values())
            if len(segments) == 2 and all(finite(s.get('first_epoch')) and finite(s.get('last_epoch')) for s in segments):
                intervals[call['run_id']] = (max(s['first_epoch'] for s in segments), min(s['last_epoch'] for s in segments))
        df = df.loc[[row.run_id in intervals and row.window_start_epoch >= intervals[row.run_id][0]
                     and row.window_end_epoch <= intervals[row.run_id][1] for row in df.itertuples()]]
    summary = per_call(df)
    if summary.empty:
        st.info('Chưa có cửa sổ trong phạm vi đã chọn.')
        return

    cols = st.columns(2)
    change = cols[0].selectbox('Cặp mode', ['B − A', 'D − C'])
    metric = cols[1].selectbox('Chỉ số', list(CALL_METRICS), format_func=CALL_METRICS.__getitem__)
    after, before = change.split(' − ')
    block = ['date', 'session_id', 'pair', 'load_kbps']
    grouped = summary.groupby(block + ['mode'])[metric].median().unstack('mode')
    names = {'date': 'Ngày', 'session_id': 'Phiên', 'pair': 'Tuyến', 'load_kbps': 'Tải (kbps)'}
    if {before, after} <= set(grouped):
        matched = grouped[[before, after]].dropna().copy()
        matched[change] = matched[after] - matched[before]
        table = matched.reset_index()
        table['pair'] = table.pair.map(route_name)
        st.subheader(f'{len(matched)} nhóm ghép · {CALL_METRICS[metric]}')
        st.dataframe(table.rename(columns=names).round(3), hide_index=True, width='stretch')
        csv_button('Tải CSV nhóm ghép', matched.reset_index(), 'qos_paired_blocks.csv')
    else:
        st.info('Chưa có nhóm cùng tuyến, tải và phiên cho cả hai mode.')
    with st.expander('Phân bố và dữ liệu từng cuộc'):
        plot(px.box(summary, x='mode', y=metric, color='mode', points='all',
                    labels={'mode': 'Mode', **CALL_METRICS}, hover_data=['run_id', 'date', 'pair']))
        csv_button('Tải CSV từng cuộc', summary, 'qos_all_calls.csv')


def frozen_results():
    try:
        return read_verified()
    except (OSError, ValueError, TypeError, KeyError) as error:
        st.warning(str(error))
        return None


def qos(calls):
    st.title('So sánh QoS')
    verified = frozen_results()
    modes = pd.DataFrame([{'Mode': mode, 'Cấu hình': desc} for mode, desc in MODES.items()])
    with st.expander('Cấu hình A–D'):
        st.dataframe(modes, hide_index=True, width='stretch')
    x, y, z = st.tabs(['S04 · C/D', 'S05 · A/B', 'Toàn kho'])
    for tab, session in ((x, 'S04'), (y, 'S05')):
        with tab:
            report = read_session(session, verified)
            if report:
                render_qos(report, plot)
    with z:
        paired_archive(calls)


def confusion(matrix):
    labels = [VI[label] for label in LABELS]
    plot(px.imshow(matrix, x=labels, y=labels, text_auto=True, color_continuous_scale='Teal',
                   labels={'x': 'Dự đoán', 'y': 'Tham chiếu', 'color': 'Cửa sổ'}), 320)


def models(calls):
    st.title('Mô hình KNN')
    verified = frozen_results()
    s04, s05, newer, dev, prior, trial = st.tabs(
        ['S04 · đủ 12 cuộc', 'S05 · đủ 12 cuộc', 'Phiên mới', 'Phát triển V2', 'Kiểm thử V1', 'Thử phân loại']
    )
    with s04:
        render_session(calls, 'V2-S04', plot, kpis, csv_button)
        with st.expander('Đối chiếu mốc 8 slot ban đầu'):
            render_s04(calls, kpis, plot)
    with s05:
        render_session(calls, 'V2-S05', plot, kpis, csv_button)
    with newer:
        sessions = sorted({c['slot'].rsplit('-', 1)[0] for c in calls
                           if c['valid_for_archive'] and c.get('slot', '').startswith('V2-S')
                           and c['slot'].rsplit('-', 1)[0] not in ('V2-S01', 'V2-S02', 'V2-S03', 'V2-S04', 'V2-S05')})
        if sessions:
            selected = st.selectbox('Phiên', sessions, key='new_eval_session')
            render_session(calls, selected, plot, kpis, csv_button)
        else:
            st.info('Nạp ZIP sau mỗi phiên mới để xem điểm và từng cuộc.')
        candidate_results(plot, kpis, csv_button)
    with dev:
        dev_path = BASE / 'evidence/kaggle/DEV_metrics.json'
        report = read_json(dev_path)
        model = next(r for r in report['results'] if r['method'] == 'Core_plus_V2')
        scope, train = report['validation'], report['training_scopes']['Core_plus_V2']
        m = model['by_label']
        kpis([('Accuracy DEV', f"{m['accuracy']*100:.2f}%"), ('Macro F1 DEV', f"{m['macro_f1']*100:.2f}%"),
              ('Cửa sổ xác thực DEV', scope['windows']), ('Cuộc huấn luyện V2', train['calls'])])
        st.write(f"**KNN V2 · k = {model['k']} · {train['windows']} cửa sổ huấn luyện**")
        confusion(m['confusion_matrix'])
        with st.expander('Các cấu hình phát triển'):
            table = pd.DataFrame([
                {'Nhánh': r['method'], 'k': r['k'], 'Accuracy (%)': 100*r['by_label']['accuracy'],
                 'Macro F1 (%)': 100*r['by_label']['macro_f1'], 'F1 theo ngày (%)': 100*r['mean_date_macro_f1']}
                for r in report['results']
            ])
            st.dataframe(table.round(2), hide_index=True, width='stretch')
            st.download_button('Tải báo cáo DEV', dev_path.read_bytes(), dev_path.name, 'application/json')
        k_selection(plot)
        render_gpu(verified)
    with prior:
        report = read_json(BASE / 'data/research/final_v1_evaluation.json')
        m = report['primary_metrics']
        kpis([('Cuộc kiểm thử V1', report['calls']), ('Cửa sổ chấm', '526 / 528'),
              ('Accuracy', f"{m['accuracy']*100:.2f}%"), ('Macro F1', f"{m['macro_f1']*100:.2f}%")])
        confusion(m['confusion_matrix'])
        with st.expander('Khoảng tin cậy'):
            st.json(report['bootstrap_call_cluster_95pct'])
    with trial, st.form('knn_trial'):
        cols = st.columns(3)
        a = cols[0].number_input('Mất gói (%)', 0., 100., 1.)
        b = cols[1].number_input('Jitter p95 (ms)', min_value=0., value=25.)
        c = cols[2].number_input('Trễ tap p95 (ms)', min_value=0., value=140.)
        if st.form_submit_button('Phân loại'):
            values = [dict(zip(FEATURES, (a, b, c)))]
            st.write('**Kết quả thử** · ' + ' · '.join(
                f'{version.upper()} {VI[predict_batch(load_model(version), values)[0]]}' for version in ('v1', 'v2')
            ))


def data(calls):
    st.title('Dữ liệu')
    summary, add = st.tabs(['Kiểm tra dữ liệu', 'Nạp ZIP'])
    with summary:
        limit = st.radio('Trạng thái', ['Tất cả', 'Đạt', 'Rà soát'], horizontal=True, key='qa_filter')
        catalog = call_catalog(calls)
        shown = catalog if limit == 'Tất cả' else catalog[catalog['Kiểm tra'] == limit]
        st.dataframe(shown, hide_index=True, width='stretch')
        csv_button('Tải danh mục CSV', catalog, 'all_calls_catalog.csv')
    with add:
        uploaded = st.file_uploader('Gói V2_Evidence', type='zip')
        if uploaded and st.button('Kiểm tra và nạp', type='primary'):
            try:
                with tempfile.TemporaryDirectory() as temp:
                    path = Path(temp) / Path(uploaded.name).name
                    path.write_bytes(uploaded.getvalue())
                    result = import_zip(path)
                st.success(f"Thêm {result['added']} lượt · Đã có {result['already_present']} · Tổng {result['total']}")
            except (OSError, ValueError, KeyError, TypeError) as error:
                st.error(f'Chưa nạp được gói. {error}')


def render(page):
    archive = Archive()
    archive.seed()
    calls = archive.calls()
    views = {'Tổng quan': lambda items: archive_overview(items, plot, kpis, csv_button),
             'Phân tích dữ liệu': lambda items: analysis(items, plot, csv_button, archive_filters),
             'Lịch sử cuộc gọi': history, 'So sánh QoS': qos, 'Mô hình KNN': models, 'Dữ liệu': data}
    views[page](calls)

