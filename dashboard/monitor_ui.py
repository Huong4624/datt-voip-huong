"""Live view and shared quality presentation for VoIPDesk."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import time

import streamlit as st

from core import FEATURES, LABELS, MODES, Store, VI, finite, live_view, valid_id
from quality_advice import FEATURE_NAMES, RECHECK, SIGNALS, diagnose
from research import load_model, predict_batch


VIETNAM = timezone(timedelta(hours=7))
COLLECTOR_ROOT = str(Path(__file__).resolve().parent / 'local-collector')
SOURCES = {'collector': 'Bộ thu GNS3 · KNN V2', 'publisher': 'Publisher · KNN V1'}
STATUS = {'STOPPED': 'Đã kết thúc cuộc gọi', 'WAITING': 'Chờ cuộc gọi',
          'STALE': 'Mất cập nhật', 'ERROR': 'Lỗi nguồn đo'}
QUALITY_COLORS = {'GOOD': '#137e69', 'MEDIUM': '#9b5b00', 'BAD': '#b43642', 'UNKNOWN': '#56677d'}
ROUTE_NAMES = {'HQ_BR1': 'HQ–BR1', 'HQ_BR2': 'HQ–BR2', 'BR1_BR2': 'BR1–BR2'}


def direction_name(value):
    return value.replace('_to_', ' → ') if isinstance(value, str) else '—'


def route_name(value):
    return ROUTE_NAMES.get(value, value or '—')


def load_name(value):
    return f'{value:g} kbps' if finite(value) and value else 'Tắt' if value == 0 else '—'


def clock(value):
    return datetime.fromtimestamp(value, VIETNAM).strftime('%H:%M:%S') if finite(value) else '—'


def format_value(value, unit=''):
    return f'{value:.2f}{unit}' if finite(value) else '—'


def classify_windows(rows, version='v2', trusted=True):
    if not trusted:
        return ['UNKNOWN'] * len(rows)
    policy, contract = 'QOS_PHONE_PATH_REFERENCE_V0_2', 'phone_path_source_capture_5s_grace2_pcmu20_v2'
    predictions = predict_batch(load_model(version), rows)
    # Historical exports predate the per-window mapping flag. Their recorded QA is checked by the caller.
    return [pred if row.get('grade') in LABELS and row.get('mapping_verified') is not False
            and row.get('policy_id') == policy and row.get('feature_contract') == contract
            else 'UNKNOWN' for row, pred in zip(rows, predictions)]


def render_findings(rows, mode=None, load=None, incidents=(), trusted=True):
    st.subheader('Đề xuất xử lý')
    findings = diagnose(rows, mode, load, incidents, trusted)
    if not findings:
        if any(r.get('prediction') == 'MEDIUM' for r in rows):
            st.write('Theo dõi các cửa sổ Trung bình.')
        else:
            st.write('Các cửa sổ đang xem đều ở mức Tốt.')
        return
    for finding in findings:
        with st.container(border=True):
            st.markdown(f"**{finding['title']}**")
            st.write(finding['evidence'])
            st.write(finding['action'])
    if any(f['title'] in {title for title, _ in SIGNALS.values()} for f in findings):
        st.write(RECHECK)


def read_live(root, now=None):
    """Return V2 measurements only from the latest synchronized pair of a live run."""
    now = time.time() if now is None else now
    root = Path(root)
    pointer = root / 'collector/evidence/current_run.json'
    if not pointer.is_file():
        return {'status': 'WAITING', 'note': 'Chưa có lượt thu.'}
    run_id = valid_id(json.loads(pointer.read_text(encoding='utf-8-sig'))['run_id'])
    folder = root / 'collector/results' / run_id
    meta = json.loads((folder / 'run.json').read_text(encoding='utf-8-sig'))
    raw = json.loads((folder / 'latest.json').read_text(encoding='utf-8-sig'))
    if meta.get('run_id') != run_id or raw.get('run_id') != run_id:
        raise ValueError('Mã lượt thu giữa các tệp không khớp.')
    case = {'run_id': run_id, 'meta': meta, 'updated_epoch': raw.get('updated_epoch')}
    if meta.get('phase') == 'STOPPED' or raw.get('phase') == 'STOPPED':
        return dict(case, status='STOPPED')
    if raw.get('error') or raw.get('capture_faults'):
        return dict(case, status='ERROR', note='Kiểm tra báo cáo của bộ thu.')
    if raw.get('source_stale'):
        return dict(case, status='STALE')
    if (not raw.get('is_live') or raw.get('phase') not in ('CAPTURING', 'RUNNING')
            or raw.get('source') != 'LIVE_GNS3_API'):
        return dict(case, status='WAITING')
    if not finite(case['updated_epoch']) or not -5 <= now - case['updated_epoch'] <= 12:
        return dict(case, status='STALE')
    windows = raw.get('windows', [])
    if not windows:
        return dict(case, status='WAITING', note='Chờ cửa sổ thoại đầu tiên.')
    if not all(finite(row.get('window_start_epoch')) for row in windows):
        return dict(case, status='ERROR', note='Mốc thời gian bắt gói không hợp lệ.')
    latest = max(row['window_start_epoch'] for row in windows)
    if not -5 <= now - latest <= 25:
        return dict(case, status='STALE')
    last = [row for row in windows if row['window_start_epoch'] == latest]
    directions = [direction_name(row.get('direction')).split(' → ') for row in last]
    ends = [row.get('window_end_epoch') for row in last]
    if (len(last) != 2 or any(len(direction) != 2 or not all(direction) for direction in directions)
            or directions[0][0] == directions[0][1] or directions[0] != directions[1][::-1]
            or not all(finite(end) and end - latest == 5 for end in ends)):
        return dict(case, status='WAITING', note='Chờ đủ hai chiều cùng cửa sổ.')
    predictions = classify_windows(last)
    predictions = [value if row.get('mapping_verified') is True else 'UNKNOWN'
                   for row, value in zip(last, predictions)]
    return dict(case, status='LIVE', windows=last, predictions=predictions)


def read_publisher():
    obj = Store().live()
    result = live_view(obj)
    rows = result['predictions']
    return {'status': result['status'], 'run_id': obj.get('run_id'),
            'meta': obj.get('meta', {}), 'updated_epoch': obj.get('state', {}).get('updated_epoch'),
            'windows': rows, 'predictions': [row['label'] for row in rows]}


def live_details(result):
    with st.expander('Phiên đo'):
        st.json({'run_id': result.get('run_id'), 'cập_nhật': clock(result.get('updated_epoch')),
                 'trạng_thái': result['status']}, expanded=False)


def render_live():
    st.title('Giám sát trực tiếp')
    path = os.getenv('VOIP_V2_ROOT', COLLECTOR_ROOT)
    default = 0 if os.name == 'nt' or os.getenv('VOIP_V2_ROOT') else 1
    with st.expander('Nguồn giám sát'):
        source = st.selectbox('Nguồn', list(SOURCES), index=default, format_func=SOURCES.__getitem__,
                              key='live_source')
        if source == 'collector':
            path = st.text_input('Thư mục bộ thu', path, key='collector_root_live').strip()
    st.write(f'**{SOURCES[source]}**')

    @st.fragment(run_every=2)
    def live_panel():
        try:
            result = read_live(path) if source == 'collector' else read_publisher()
        except FileNotFoundError:
            st.info('Chờ bộ thu ghi cửa sổ đầu tiên.')
            return
        except (OSError, ValueError, TypeError, KeyError) as error:
            st.error('Chưa đọc được phép đo.')
            with st.expander('Chi tiết kết nối'):
                st.text(str(error))
            return
        state = result['status']
        if state != 'LIVE':
            text = STATUS[state]
            if result.get('note'):
                text += f" · {result['note']}"
            show = st.warning if state in ('STALE', 'ERROR') else st.info
            show(text)
            if result.get('run_id'):
                live_details(result)
            return

        meta = result['meta']
        mode, load = meta.get('mode'), meta.get('kbps')
        rows = [dict(row, prediction=label) for row, label in zip(result['windows'], result['predictions'])]
        labels = [row['prediction'] for row in rows]
        overall = max(labels, key=LABELS.index) if all(label in LABELS for label in labels) else 'UNKNOWN'
        a, b, c, d = st.columns(4)
        a.metric('Chất lượng hiện tại', VI[overall])
        b.metric('Cấu hình', mode or '—', help=MODES.get(mode))
        c.metric('Tải nền', load_name(load))
        d.metric('Cập nhật', clock(result.get('updated_epoch')))
        for col, row in zip(st.columns(2), rows):
            with col, st.container(border=True):
                st.subheader(direction_name(row['direction']))
                label = row['prediction']
                st.markdown(f"<strong style='color:{QUALITY_COLORS[label]}'>{VI[label]}</strong>",
                            unsafe_allow_html=True)
                for k, unit, box in zip(FEATURES, ('%', ' ms', ' ms'), st.columns(3)):
                    box.metric(FEATURE_NAMES[k].split(' (')[0], format_value(row.get(k), unit))
        render_findings(rows, mode, load)
        live_details(result)

    live_panel()

