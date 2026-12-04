"""Read and visualize S04 evaluation output from the frozen evaluator."""

import csv
import io
import json
from math import isclose
import re

import pandas as pd
import plotly.express as px
import streamlit as st

from core import BASE, LABELS, VI, finite
from research import frame, per_call, sha


EVAL_DATA = BASE / 'data/research/eval_20261116'
METHODS = {
    'KNN_V1': 'KNN V1',
    'KNN_V2': 'KNN V2',
    'Majority': 'Lớp đa số',
    'Reference_rule': 'Quy tắc tạo nhãn',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def count(value):
    return type(value) is int and value >= 0


def score(value):
    return finite(value) and 0 <= value <= 1


def slot_of(run_id):
    match = re.fullmatch(r'D26_V2_S04_(\d{2})_\d{8}_\d{6}_\d{6}', run_id)
    require(match is not None, 'Run ID không thuộc S04.')
    return 'V2-S04-' + match[1]


def read_report(data, plan, freeze):
    report = json.loads(data.decode('utf-8-sig'))
    require(isinstance(report, dict), 'Báo cáo phải là một đối tượng JSON.')
    require(report.get('status') in ('S04_EVALUATED', 'NO_ELIGIBLE_S04'),
            'Chọn S04_metrics.json do evaluate_s04.py xuất.')
    require(report['model_id'] == freeze['model_id'] and report['k'] == freeze['k'],
            'Model ID hoặc k khác bản V2 đang dùng trên dashboard.')
    require(all(count(report[key]) for key in ('planned_calls', 'attempts', 'calls', 'windows')),
            'Số cuộc, lượt thử hoặc cửa sổ không hợp lệ.')
    n, windows = report['calls'], report['windows']
    require(n <= report['attempts'] and n <= report['planned_calls'] == len(plan),
            'Số cuộc hoặc số slot không khớp kế hoạch S04.')
    facts, metrics, classes = (report[key] for key in ('capture_facts', 'metrics', 'classes'))
    require(all(isinstance(v, dict) for v in (facts, metrics, classes)), 'Thiếu dữ liệu thống kê S04.')
    slots = {slot_of(run_id) for run_id in facts}
    require(len(facts) == len(slots) == n and slots.issubset(plan), 'Run được chấm không khớp slot S04.')
    require(all(isinstance(value, dict) and isinstance(value.get('incident_flags', []), list)
                for value in facts.values()), 'Chi tiết run S04 không hợp lệ.')
    if report['status'] == 'NO_ELIGIBLE_S04':
        require(n == windows == 0 and not metrics and not classes, 'Trạng thái chấm và số liệu mâu thuẫn.')
        return report

    require(n > 0 and windows > 0 and set(METHODS).issubset(metrics), 'Thiếu điểm của các phương pháp S04.')
    require(set(classes).issubset(LABELS) and all(count(v) for v in classes.values())
            and sum(classes.values()) == windows, 'Số cửa sổ theo nhãn không khớp.')
    for method in METHODS:
        item = metrics[method]
        order = item['order']
        matrix = item['confusion_matrix']
        require(isinstance(order, list) and len(order) == 3 and set(order) == set(LABELS)
                and isinstance(matrix, list) and len(matrix) == 3
                and all(isinstance(row, list) and len(row) == 3 and all(count(v) for v in row)
                        for row in matrix), 'Ma trận nhầm lẫn sai cấu trúc: ' + method)
        require(item['windows'] == windows and [sum(row) for row in matrix] == [classes.get(k, 0) for k in order],
                'Ma trận và số cửa sổ không khớp: ' + method)
        correct = sum(matrix[i][i] for i in range(3))
        require(score(item['accuracy']) and isclose(item['accuracy'], correct / windows),
                'Accuracy không khớp ma trận: ' + method)
        details = item['by_class']
        for label in order:
            row = details[label]
            require(row['support'] == classes.get(label, 0)
                    and score(row['precision']) and score(row['f1'])
                    and (score(row['recall']) if row['support'] else row['recall'] is None),
                    'Thống kê theo lớp không hợp lệ: ' + method)
        macro = sum(details[label]['f1'] for label in order) / 3
        require(score(item['macro_f1']) and isclose(item['macro_f1'], macro),
                'Macro F1 không khớp bảng theo lớp: ' + method)
    return report


def read_call_scores(data, report):
    rows = list(csv.DictReader(io.StringIO(data.decode('utf-8-sig'), newline='')))
    runs = {row['accepted_run']: row for row in rows}
    require(len(rows) == len(runs) == report['calls'] and runs.keys() == report['capture_facts'].keys(),
            'Run ID trong CSV khác S04_metrics.json.')
    sizes = {run_id: int(row['accepted_windows']) for run_id, row in runs.items()}
    require(all(row['slot'] == slot_of(run_id) and sizes[run_id] > 0 for run_id, row in runs.items())
            and sum(sizes.values()) == report['windows'], 'Slot hoặc số cửa sổ trong CSV không khớp.')
    for method in METHODS:
        values = {run_id: float(row[method + '_accuracy']) for run_id, row in runs.items()}
        require(all(score(value) for value in values.values()), 'Accuracy từng cuộc phải nằm trong [0, 1].')
        weighted = sum(sizes[run_id] * value for run_id, value in values.items()) / report['windows']
        require(isclose(weighted, report['metrics'][method]['accuracy'], abs_tol=1e-9),
                'Accuracy gộp của CSV không khớp báo cáo: ' + method)
    return runs


def percent(value):
    return f'{100 * value:.2f}%' if value is not None else '—'


def render_metrics(report, kpis, plot, session='S04'):
    metrics = report['metrics']
    v2 = metrics['KNN_V2']
    kpis([
        ('Cuộc được chấm', f"{report['calls']} / {report['planned_calls']}"),
        ('Cửa sổ được chấm', report['windows']),
        ('Accuracy KNN V2', percent(v2['accuracy'])),
        ('Macro F1 KNN V2', percent(v2['macro_f1'])),
    ])

    st.subheader(f'So sánh trên cùng các cửa sổ {session}')
    comparison = pd.DataFrame([
        {'Phương pháp': label, 'Accuracy (%)': 100 * metrics[key]['accuracy'],
         'Macro F1 (%)': 100 * metrics[key]['macro_f1']}
        for key, label in METHODS.items()
    ])
    bars = comparison.iloc[:3].melt(id_vars='Phương pháp', var_name='Chỉ số', value_name='Điểm (%)')
    fig = px.bar(bars, x='Phương pháp', y='Điểm (%)', color='Chỉ số', barmode='group', title=session,
                 text_auto='.2f', color_discrete_sequence=['#186078', '#0c9b86'])
    fig.update_yaxes(range=[0, 108], tickvals=[0, 25, 50, 75, 100])
    plot(fig, height=325)
    with st.expander('Bảng điểm và thông tin mô hình'):
        st.dataframe(comparison.round(2), hide_index=True, width='stretch')
        st.write(f"{report['evaluation_date']} · {report['model_id']} · k = {report['k']}")

    st.subheader('Ma trận nhầm lẫn và điểm từng lớp')
    choice = st.radio('Phương pháp hiển thị', ['KNN_V2', 'KNN_V1', 'Majority'],
                      format_func=METHODS.__getitem__, horizontal=True, key=f'{session}_matrix_method')
    result = metrics[choice]
    labels = [VI[label] for label in result['order']]
    left, right = st.columns([1, 1.15])
    with left:
        fig = px.imshow(result['confusion_matrix'], x=labels, y=labels, text_auto=True, title=f'{session} · {METHODS[choice]}',
                        color_continuous_scale='Teal',
                        labels={'x': 'Dự đoán', 'y': 'Tham chiếu', 'color': 'Cửa sổ'})
        plot(fig, height=315)
    with right:
        details = result['by_class']
        st.dataframe(pd.DataFrame([
            {'Lớp': VI[label], 'Cửa sổ': details[label]['support'],
             'Precision': percent(details[label]['precision']), 'Recall': percent(details[label]['recall']),
             'F1': percent(details[label]['f1'])}
            for label in result['order']
        ]), hide_index=True, width='stretch')
        matrix = result['confusion_matrix']
        errors = sum(value for i, row in enumerate(matrix) for j, value in enumerate(row) if i != j)
        st.metric('Cửa sổ dự đoán sai', errors)


def render_calls(report, plan, archived, bundled_csv=None, upload=None):
    scores = {}
    if upload is not None or bundled_csv is not None:
        try:
            scores = read_call_scores(upload.getvalue() if upload is not None else bundled_csv, report)
        except (ValueError, TypeError, KeyError, csv.Error) as error:
            st.warning(f'Chưa ghép được CSV từng cuộc. {error}')

    facts = report['capture_facts']
    by_slot = {slot_of(run_id): run_id for run_id in facts}
    linked = {call['run_id']: call for call in archived
              if call['run_id'] in facts and call.get('raw_capture_hashes')
              and call['raw_capture_hashes'] == facts[call['run_id']].get('capture_sha256')}
    table = []
    for slot, condition in plan.items():
        run_id = by_slot.get(slot, '')
        row = scores.get(run_id, {})
        local = linked.get(run_id)
        entry = {'Slot': slot, 'Tuyến': condition['pair'].replace('_', '–'), 'Mode': condition['mode'],
                 'Tải': condition['load'], 'Trạng thái': 'Đã chấm' if run_id else 'Chưa được chấm',
                 'Cửa sổ': int(row['accepted_windows']) if row else len(local['windows']) if local else None,
                 'Run ID': run_id, 'Sự kiện ghi nhận': ', '.join(map(str, facts.get(run_id, {}).get('incident_flags', [])))}
        if scores:
            entry.update({METHODS[key] + ' (%)': round(100 * float(row[key + '_accuracy']), 2) if row else None
                          for key in ('KNN_V1', 'KNN_V2')})
        table.append(entry)
    st.dataframe(pd.DataFrame(table), hide_index=True, width='stretch')

    if len(linked) == report['calls'] and linked:
        windows = frame(list(linked.values()))
        if len(windows) == report['windows']:
            with st.expander('Đặc trưng các cuộc đã chấm từ dữ liệu đã nạp'):
                summary = per_call(windows).assign(slot=lambda df: df.run_id.map(slot_of)).sort_values('slot')
                names = {'slot': 'Slot', 'loss_pct': 'Mất gói (%)', 'jitter_p95_median_ms': 'Jitter p95 (ms)',
                         'tap_delay_p95_median_ms': 'Trễ tap p95 (ms)', 'bad_window_pct': 'Cửa sổ nhãn Kém (%)'}
                st.dataframe(summary[list(names)].rename(columns=names).round(2), hide_index=True, width='stretch')


def render_s04(calls, kpis, plot):
    archived = [call for call in calls if call['role'] == 'HOLDOUT_CANDIDATE']
    bundled = EVAL_DATA / 'S04_metrics.json'
    with st.expander('Mở kết quả S04 khác'):
        upload = st.file_uploader('S04_metrics.json', type='json', key='s04_report')
        upload_csv = st.file_uploader('S04_per_call.csv', type='csv', key='s04_calls_csv')
    if upload is None and not bundled.is_file():
        st.info('Chọn S04_metrics.json do evaluate_s04.py xuất để mở biểu đồ và bảng điểm.')
        return

    freeze_path = BASE / 'models/v2_frozen/FREEZE.json'
    freeze = json.loads(freeze_path.read_text(encoding='utf-8'))
    source_plan = json.loads((BASE / 'KE_HOACH_BO_SUNG_20_CUOC.json').read_text(encoding='utf-8'))
    plan = {row['slot']: row for row in source_plan['slots'] if row['purpose'] == 'LOCKED_S04_PRIMARY_8'}
    try:
        report = read_report(upload.getvalue() if upload is not None else bundled.read_bytes(), plan, freeze)
    except (OSError, ValueError, TypeError, KeyError) as error:
        st.error(f'Chưa đọc được báo cáo S04. {error}')
        return

    if report.get('freeze_sha256') != sha(freeze_path):
        st.warning('Hash FREEZE.json trong báo cáo khác bản của dashboard. Kiểm tra lại gói đã dùng để chấm.')
    if report['status'] == 'S04_EVALUATED':
        render_metrics(report, kpis, plot)
        csv_path = EVAL_DATA / 'S04_per_call.csv'
        bundled_csv = csv_path.read_bytes() if upload is None and csv_path.is_file() else None
        with st.expander('Kết quả theo cuộc'):
            render_calls(report, plan, archived, bundled_csv, upload_csv)
        if upload is None:
            st.download_button('Tải S04_metrics.json', bundled.read_bytes(), bundled.name, 'application/json')
    else:
        st.info(f"Báo cáo có 0/{report['planned_calls']} slot đủ điều kiện. Xem S04_coverage.csv để kiểm tra từng slot.")

    with st.expander('Nguồn báo cáo và JSON gốc'):
        st.text(f"ZIP: {report.get('source_zip', '')}\n"
                f"SHA-256 của ZIP: {report.get('source_zip_sha256', '')}\n"
                f"SHA-256 FREEZE.json: {report.get('freeze_sha256', '')}")
        st.json(report, expanded=False)
