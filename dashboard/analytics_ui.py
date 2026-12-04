"""Archive-wide and complete-session model evaluation."""
import pandas as pd
import plotly.express as px
import streamlit as st
from analysis_engine import call_scores, clustered_intervals, metrics, scored_windows, session_data
from core import BASE, FEATURES, LABELS, VI
from monitor_ui import route_name
from quality_advice import FEATURE_NAMES
from research import load_model, per_call

MODEL_NAMES = {'KNN_V1': 'KNN V1', 'KNN_V2': 'KNN V2'}
COLORS = {'Tốt': '#0f8874', 'Trung bình': '#bc7b1f', 'Kém': '#c34454', 'Chưa đủ dữ liệu': '#73849a'}


@st.cache_data(show_spinner=False, max_entries=6)
def cached_scores(calls, models):
    return scored_windows(calls, models)


def archive_scores(calls):
    return cached_scores(calls, {version: load_model(version) for version in ('v1', 'v2')})


def percent(value):
    return f'{100 * value:.2f}%' if value is not None else '—'


def scores_table(data):
    rows = []
    for model, label in MODEL_NAMES.items():
        score = metrics(data, model)
        rows.append({'Mô hình': label, 'Đúng': score['correct'], 'Chấm': score['windows'],
                     'Accuracy (%)': 100 * score['accuracy'] if score['windows'] else None,
                     'Macro F1 (%)': 100 * score['macro_f1'] if score['windows'] else None})
    return pd.DataFrame(rows)


def display_calls(table):
    result = table.copy()
    result['pair'] = result.pair.map(route_name)
    result['load_kbps'] = result.load_kbps.map(lambda v: 'OFF' if v == 0 else f'{v:g} kbps')
    for name in MODEL_NAMES:
        result[name + '_accuracy'] = 100 * result[name + '_accuracy']
    names = {'slot': 'Slot', 'date': 'Ngày', 'pair': 'Tuyến', 'mode': 'Mode', 'load_kbps': 'Tải',
             'windows': 'Cửa sổ', 'scored': 'Được chấm', 'KNN_V1_correct': 'V1 đúng',
             'KNN_V1_accuracy': 'Accuracy V1 (%)', 'KNN_V2_correct': 'V2 đúng',
             'KNN_V2_accuracy': 'Accuracy V2 (%)', 'train_v1': 'Train V1', 'train_v2': 'Train V2', 'run_id': 'Run ID'}
    return result[list(names)].rename(columns=names).round(2)


def overview(calls, plot, kpis, csv_button):
    st.title('Tổng quan')
    data = archive_scores(calls)
    if data.empty:
        st.info('Chưa có dữ liệu cuộc gọi.')
        return
    v2 = metrics(data)
    kpis([('Cuộc qua kiểm tra', data.run_id.nunique()), ('Accuracy toàn kho · V2', percent(v2['accuracy'])),
          ('Macro F1 toàn kho · V2', percent(v2['macro_f1'])),
          ('Cửa sổ được chấm', f"{v2['windows']:,} / {len(data):,}")])
    reviews = sum(not call['valid_for_archive'] for call in calls)
    st.write(f"**{data.date.nunique()} ngày đo · {data[data.train_v2].run_id.nunique()} cuộc thuộc train V2 · {reviews} lượt rà soát**")
    st.dataframe(scores_table(data).round(2), hide_index=True, width='stretch')
    table = call_scores(data)
    left, right = st.columns(2)
    with left:
        st.subheader('Tiến độ thu dữ liệu')
        daily = table.groupby('date').size().rename('Cuộc mới').reset_index().sort_values('date')
        daily['Tổng cuộc'] = daily['Cuộc mới'].cumsum()
        plot(px.line(daily, x='date', y='Tổng cuộc', markers=True, labels={'date': 'Ngày đo'}))
    with right:
        st.subheader('Accuracy theo phiên')
        rows = []
        for session, group in data.groupby('session', sort=False):
            for model, label in MODEL_NAMES.items():
                score = metrics(group, model)
                rows.append({'Phiên': session, 'Ngày': group.date.max(), 'Mô hình': label,
                             'Accuracy (%)': 100 * score['accuracy'] if score['windows'] else None,
                             'Cuộc': group.run_id.nunique()})
        grouped = pd.DataFrame(rows).sort_values(['Ngày', 'Phiên'])
        labels = {session: f'P{i:02d}' for i, session in enumerate(grouped['Phiên'].drop_duplicates(), 1)}
        grouped['Phiên ngắn'] = grouped['Phiên'].map(labels)
        plot(px.bar(grouped, x='Phiên ngắn', y='Accuracy (%)', color='Mô hình', barmode='group',
                    hover_data=['Phiên', 'Ngày', 'Cuộc'], labels={'Phiên ngắn': 'Phiên đo'},
                    color_discrete_sequence=['#6f7d97', '#0f8874']))
    left, right = st.columns(2)
    with left:
        st.subheader('Cuộc gọi theo tuyến')
        routes = table.pair.map(route_name).value_counts().rename_axis('Tuyến').reset_index(name='Cuộc gọi')
        plot(px.bar(routes, x='Cuộc gọi', y='Tuyến', orientation='h', text='Cuộc gọi'))
    with right:
        st.subheader('Nhãn tham chiếu')
        classes = data.grade.map(VI).value_counts().rename_axis('Nhãn').reset_index(name='Cửa sổ')
        plot(px.pie(classes, names='Nhãn', values='Cửa sổ', color='Nhãn', color_discrete_map=COLORS, hole=.62))
    with st.expander('Accuracy theo từng cuộc'):
        st.dataframe(display_calls(table), hide_index=True, width='stretch')
        csv_button('Tải accuracy toàn bộ cuộc', table, 'accuracy_per_call.csv')


def render_session(calls, session, plot, kpis, csv_button):
    data = archive_scores(calls)
    if data.empty:
        st.info('Chưa nạp dữ liệu phiên.')
        return
    try:
        selected = session_data(data, session)
    except ValueError as error:
        st.error(str(error))
        return
    if selected.empty:
        st.info(f'Chưa nạp cuộc qua kiểm tra của {session}.')
        return
    score = metrics(selected)
    kpis([('Cuộc được chấm', f"{score['calls']} / 12"), ('Cửa sổ được chấm', score['windows']),
          ('Accuracy KNN V2', percent(score['accuracy'])), ('Macro F1 KNN V2', percent(score['macro_f1']))])
    bars = scores_table(selected).melt(id_vars='Mô hình', value_vars=['Accuracy (%)', 'Macro F1 (%)'],
                                      var_name='Chỉ số', value_name='Điểm (%)')
    fig = px.bar(bars, x='Mô hình', y='Điểm (%)', color='Chỉ số', barmode='group', text_auto='.2f')
    fig.update_yaxes(range=[0, 105])
    plot(fig)
    labels = [VI[label] for label in LABELS]
    for column, model in zip(st.columns(2), MODEL_NAMES):
        with column:
            result = metrics(selected, model)
            plot(px.imshow(result['matrix'], x=labels, y=labels, text_auto=True, title=MODEL_NAMES[model],
                           color_continuous_scale='Teal', labels={'x': 'Dự đoán', 'y': 'Tham chiếu', 'color': 'Cửa sổ'}), 325)
    st.subheader('Accuracy từng cuộc')
    per = call_scores(selected).sort_values('slot')
    bars = per.melt(id_vars=['slot', 'run_id'], value_vars=['KNN_V1_accuracy', 'KNN_V2_accuracy'],
                    var_name='Mô hình', value_name='Accuracy (%)')
    bars['Accuracy (%)'] *= 100
    bars['Mô hình'] = bars['Mô hình'].map({'KNN_V1_accuracy': 'KNN V1', 'KNN_V2_accuracy': 'KNN V2'})
    plot(px.bar(bars, x='slot', y='Accuracy (%)', color='Mô hình', barmode='group',
                hover_data=['run_id'], labels={'slot': 'Slot'}))
    st.dataframe(display_calls(per), hide_index=True, width='stretch')
    csv_button('Tải accuracy ' + session, per, session + '_all_calls_accuracy.csv')
    csv_button('Tải dự đoán ' + session, selected, session + '_all_predictions.csv')
    with st.expander('Theo lớp và khoảng tin cậy'):
        intervals = clustered_intervals(selected)
        details = pd.DataFrame(score['by_class'])
        details['label'] = details.label.map(VI)
        st.dataframe(details.rename(columns={'label': 'Nhãn', 'support': 'Cửa sổ'}).round(4), hide_index=True, width='stretch')
        if intervals:
            st.write('**Khoảng 95% · bootstrap theo cuộc**')
            st.write(f"Accuracy {percent(intervals['accuracy'][0])} – {percent(intervals['accuracy'][1])} · "
                     f"Macro F1 {percent(intervals['macro_f1'][0])} – {percent(intervals['macro_f1'][1])}")
    with st.expander('Cửa sổ dự đoán sai'):
        errors = selected[selected.scorable & (selected.KNN_V2 != selected.grade)]
        st.dataframe(errors[['slot', 'direction', 'window_start_epoch', 'grade', 'KNN_V2', *FEATURES]], hide_index=True, width='stretch')


def analysis(calls, plot, csv_button, archive_filters):
    st.title('Phân tích dữ liệu')
    with st.expander('Bộ lọc', expanded=True):
        selected = archive_filters(calls, 'analysis')
    data = archive_scores(selected)
    if data.empty:
        st.info('Không có dữ liệu trong phạm vi này.')
        return
    good = data[data.scorable].copy()
    if good.empty:
        st.info('Chưa có cửa sổ đủ đầu vào để phân tích.')
        return
    good['Nhãn'] = good.grade.map(VI)
    good['Tuyến'] = good.pair.map(route_name)
    calls_table = call_scores(data)
    stats = per_call(data)
    stats['Tuyến'] = stats.pair.map(route_name)
    cover, features, error = st.tabs(['Phân bố', 'Đặc trưng', 'Sai số mô hình'])
    with cover:
        left, right = st.columns(2)
        with left:
            coverage = calls_table.assign(Tuyến=calls_table.pair.map(route_name),
                                           Điều_kiện=calls_table['mode'] + ' / ' + calls_table.load_kbps.map(str))
            grid = pd.crosstab(coverage.Tuyến, coverage.Điều_kiện)
            plot(px.imshow(grid, text_auto=True, color_continuous_scale='Teal', title='Số cuộc theo điều kiện',
                           labels={'x': 'Mode / kbps', 'y': 'Tuyến', 'color': 'Cuộc gọi'}))
        with right:
            distribution = good.groupby(['mode', 'Nhãn']).size().reset_index(name='Cửa sổ')
            plot(px.bar(distribution, x='mode', y='Cửa sổ', color='Nhãn', color_discrete_map=COLORS,
                        title='Nhãn theo mode', labels={'mode': 'Mode'}))
        plot(px.histogram(calls_table.assign(Accuracy=100*calls_table.KNN_V2_accuracy), x='Accuracy', nbins=20,
                          title='Phân bố accuracy từng cuộc · V2', labels={'Accuracy': 'Accuracy (%)'}))
    with features:
        left, right = st.columns(2)
        x = left.selectbox('Trục X', FEATURES, index=1, format_func=FEATURE_NAMES.__getitem__, key='analysis_x')
        y = right.selectbox('Trục Y', FEATURES, index=2, format_func=FEATURE_NAMES.__getitem__, key='analysis_y')
        plot(px.scatter(good, x=x, y=y, color='Nhãn', symbol='mode', color_discrete_map=COLORS,
                        opacity=.65, hover_data=['run_id', 'direction', 'Tuyến'], labels=FEATURE_NAMES,
                        render_mode='svg', title='Phân bố đặc trưng theo nhãn'), 420)
        left, right = st.columns(2)
        with left:
            plot(px.histogram(good, x=x, color='Nhãn', nbins=40, barmode='overlay', opacity=.65,
                              color_discrete_map=COLORS, labels=FEATURE_NAMES, title='Phân bố giá trị'))
        with right:
            mapping = {FEATURES[0]: 'loss_pct', FEATURES[1]: 'jitter_p95_median_ms', FEATURES[2]: 'tap_delay_p95_median_ms'}
            field = mapping[x]
            plot(px.box(stats, x='mode', y=field, color='Tuyến', points='all', title='Chỉ số theo cuộc',
                        hover_data=['run_id', 'date'], labels={'mode': 'Mode', field: FEATURE_NAMES[x]}))
        fields = ['loss_pct', 'jitter_p95_median_ms', 'tap_delay_p95_median_ms']
        plot(px.imshow(stats[fields].rename(columns=dict(zip(fields, FEATURE_NAMES.values()))).corr(),
                       text_auto='.2f', zmin=-1, zmax=1, color_continuous_scale='RdBu_r', title='Tương quan theo cuộc'), 350)
        csv_button('Tải thống kê đặc trưng', stats, 'feature_analysis_per_call.csv')
    with error:
        model = st.radio('Mô hình', list(MODEL_NAMES), format_func=MODEL_NAMES.__getitem__, horizontal=True)
        result = metrics(data, model)
        left, right = st.columns(2)
        with left:
            labels = [VI[label] for label in LABELS]
            plot(px.imshow(result['matrix'], x=labels, y=labels, text_auto=True, title='Ma trận nhầm lẫn',
                           color_continuous_scale='Teal', labels={'x': 'Dự đoán', 'y': 'Tham chiếu'}))
        with right:
            details = pd.DataFrame(result['by_class']).melt(id_vars=['label', 'support'],
                        value_vars=['precision', 'recall', 'f1'], var_name='Chỉ số', value_name='Điểm')
            details['label'] = details.label.map(VI)
            plot(px.bar(details, x='label', y='Điểm', color='Chỉ số', barmode='group', text_auto='.3f',
                        title='Precision, Recall và F1', labels={'label': 'Nhãn'}))
        errors = good.assign(Sai=good[model] != good.grade).groupby(['Tuyến', 'mode']).agg(
            errors=('Sai', 'sum'), windows=('Sai', 'size')).reset_index()
        errors['Sai (%)'] = 100 * errors.errors / errors.windows
        plot(px.bar(errors, x='Tuyến', y='Sai (%)', color='mode', barmode='group', title='Sai số theo tuyến và mode'))
        mistake = good[good[model] != good.grade]
        st.dataframe(mistake[['slot', 'run_id', 'direction', 'grade', model, *FEATURES]], hide_index=True, width='stretch')
        csv_button('Tải cửa sổ dự đoán sai', mistake, model + '_error_windows.csv')


def k_selection(plot):
    source = BASE / 'evidence/kaggle/DEV_duong_chon_k.csv'
    if source.is_file():
        grid = pd.read_csv(source)
        grid['Macro F1 (%)'] = 100 * grid.mean_date_macro_f1
        plot(px.line(grid, x='k', y='Macro F1 (%)', color='scope', markers=True,
                     title='Lựa chọn k trên dữ liệu phát triển', labels={'scope': 'Tập train'}))


def candidate_results(plot, kpis, csv_button):
    import json
    with st.expander('So sánh ứng viên V3'):
        uploaded = st.file_uploader('Kết quả kiểm thử V3', type='json', key='candidate_result')
        if uploaded is None:
            return
        try:
            report = json.loads(uploaded.getvalue())
            if report.get('schema') != 'VOIP_GROWTH_EVALUATION_V1':
                raise ValueError('Chọn future_metrics.json do evaluate_growth.py tạo.')
            rows = [{'Mô hình': name.replace('_', ' '), 'Accuracy (%)': 100 * value['accuracy'],
                     'Macro F1 (%)': 100 * value['macro_f1']} for name, value in report['results'].items()]
            table = pd.DataFrame(rows)
            result = report['results']['KNN_V3']
            kpis([('Cuộc kiểm thử', f"{report['calls']} / {report['planned_calls']}"),
                  ('Cửa sổ kiểm thử', result['windows']),
                  ('Accuracy V3', percent(result['accuracy'])), ('Macro F1 V3', percent(result['macro_f1']))])
            st.write('**' + report['candidate_id'] + '**')
            if report['missing_slots']:
                st.warning('Còn thiếu: ' + ', '.join(report['missing_slots']))
            plot(px.bar(table.melt(id_vars='Mô hình', var_name='Chỉ số', value_name='Điểm (%)'),
                        x='Mô hình', y='Điểm (%)', color='Chỉ số', barmode='group', text_auto='.2f'))
            labels = [VI[label] for label in LABELS]
            for col, name in zip(st.columns(2), ('KNN_V2', 'KNN_V3')):
                with col:
                    plot(px.imshow(report['results'][name]['matrix'], x=labels, y=labels, text_auto=True,
                                   title=name.replace('_', ' '), color_continuous_scale='Teal',
                                   labels={'x': 'Dự đoán', 'y': 'Tham chiếu', 'color': 'Cửa sổ'}), 325)
            per_call = pd.DataFrame(report['per_call']).sort_values('slot')
            display = per_call[['slot', 'pair', 'windows', 'KNN_V2_accuracy', 'KNN_V3_accuracy']].copy()
            display['pair'] = display.pair.map(route_name)
            for name in ('KNN_V2_accuracy', 'KNN_V3_accuracy'):
                display[name] = 100 * display[name]
            st.dataframe(display.rename(columns={'slot': 'Slot', 'pair': 'Tuyến', 'windows': 'Được chấm',
                'KNN_V2_accuracy': 'Accuracy V2 (%)', 'KNN_V3_accuracy': 'Accuracy V3 (%)'}).round(2),
                hide_index=True, width='stretch')
            csv_button('Tải điểm từng cuộc V3', per_call, 'v3_per_call.csv')
        except (ValueError, TypeError, KeyError) as error:
            st.error(str(error))
