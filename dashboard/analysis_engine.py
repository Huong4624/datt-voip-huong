"""Reproducible scores on archived directional windows."""
import numpy as np
import pandas as pd
from core import LABELS
from research import frame, predict_batch


def scored_windows(calls, models):
    accepted = [call for call in calls if call['valid_for_archive']]
    data = frame(accepted, valid_only=False)
    if data.empty:
        return data
    data['slot'] = data.run_id.map({c['run_id']: c.get('slot', '') for c in accepted}).fillna('')
    data['session'] = data.slot.str.extract(r'^(V2-S\d+)-', expand=False).fillna(data.session_id)
    contract = ((data.policy_id == 'QOS_PHONE_PATH_REFERENCE_V0_2')
                & (data.feature_contract == 'phone_path_source_capture_5s_grace2_pcmu20_v2')
                & data.grade.isin(LABELS) & data.feature_valid)
    for version, model in models.items():
        predicted = np.array(predict_batch(model, data.to_dict('records')), dtype=object)
        predicted[~contract.to_numpy()] = 'UNKNOWN'
        data['KNN_' + version.upper()] = predicted
        data['train_' + version] = data.run_id.isin(model['training_run_ids'])
    data['scorable'] = data.grade.isin(LABELS) & data.KNN_V1.isin(LABELS) & data.KNN_V2.isin(LABELS)
    return data


def metrics(data, model='KNN_V2'):
    valid = data[data.scorable]
    matrix = np.zeros((3, 3), dtype=int)
    positions = {label: i for i, label in enumerate(LABELS)}
    for truth, pred in zip(valid.grade, valid[model]):
        matrix[positions[truth], positions[pred]] += 1
    details = []
    for i, label in enumerate(LABELS):
        true_count, predicted_count = int(matrix[i].sum()), int(matrix[:, i].sum())
        correct = int(matrix[i, i])
        precision = correct / predicted_count if predicted_count else 0.
        recall = correct / true_count if true_count else 0.
        f1 = 2 * correct / (true_count + predicted_count) if true_count + predicted_count else 0.
        details.append({'label': label, 'support': true_count, 'precision': precision, 'recall': recall, 'f1': f1})
    n, correct = len(valid), int(np.trace(matrix))
    return {'calls': int(valid.run_id.nunique()), 'windows': n, 'excluded': len(data) - n,
            'correct': correct, 'accuracy': correct / n if n else None,
            'macro_f1': sum(r['f1'] for r in details) / 3 if n else None,
            'matrix': matrix.tolist(), 'by_class': details}


def call_scores(data):
    rows = []
    if data.empty:
        return pd.DataFrame()
    for run_id, call in data.groupby('run_id', sort=False):
        first = call.iloc[0]
        row = {field: first[field] for field in
               ('slot', 'session', 'date', 'pair', 'mode', 'load_kbps', 'role', 'train_v1', 'train_v2')}
        row.update(run_id=run_id, windows=len(call), scored=int(call.scorable.sum()))
        for name in ('KNN_V1', 'KNN_V2'):
            score = metrics(call, name)
            row[name + '_correct'] = score['correct']
            row[name + '_accuracy'] = score['accuracy']
        rows.append(row)
    return pd.DataFrame(rows)


def session_data(data, session):
    selected = data[(data.session == session) & (data.role != 'VALID_REPEAT')]
    per_slot = selected[['slot', 'run_id']].drop_duplicates().groupby('slot').size()
    if (per_slot > 1).any():
        raise ValueError('Nhiều lượt được chọn trong cùng slot. Kiểm tra danh mục trước khi chấm phiên.')
    return selected


def clustered_intervals(data, model='KNN_V2', repeats=2000):
    valid = data[data.scorable]
    matrices = np.array([metrics(call, model)['matrix'] for _, call in valid.groupby('run_id')])
    if len(matrices) < 2:
        return None
    rng = np.random.default_rng(16112026)
    sampled = matrices[rng.integers(0, len(matrices), size=(repeats, len(matrices)))].sum(axis=1)
    diagonal = sampled.diagonal(axis1=1, axis2=2)
    accuracy = diagonal.sum(axis=1) / sampled.sum(axis=(1, 2))
    denominator = sampled.sum(axis=1) + sampled.sum(axis=2)
    f1 = np.divide(2 * diagonal, denominator, out=np.zeros_like(diagonal, dtype=float), where=denominator != 0).mean(axis=1)
    return {'accuracy': np.quantile(accuracy, [.025, .975]).tolist(),
            'macro_f1': np.quantile(f1, [.025, .975]).tolist(), 'resamples': repeats}
