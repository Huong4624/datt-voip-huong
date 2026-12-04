"""Portable reference-label KNN helpers, also used by the Windows evaluator."""

from collections import Counter
from datetime import datetime, timedelta, timezone
import csv
import hashlib
import json
import math
from pathlib import Path
import struct


FEATURES = ['observed_loss_pct', 'jitter_rfc3550_p95_ms', 'tap_delay_p95_ms']
LABELS = ['GOOD', 'MEDIUM', 'BAD']
POLICY_ID = 'QOS_PHONE_PATH_REFERENCE_V0_2'
FEATURE_CONTRACT = 'phone_path_source_capture_5s_grace2_pcmu20_v2'
VIETNAM = timezone(timedelta(hours=7))
FLOAT32 = struct.Struct('<f')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def read_csv(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def write_csv(path, rows):
    if not rows:
        raise ValueError('No rows to write: ' + str(path))
    with Path(path).open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def sha_file(path):
    with Path(path).open('rb') as handle:
        return sha_stream(handle)


def sha_stream(handle):
    digest = hashlib.sha256()
    for block in iter(lambda:handle.read(1024*1024), b''):
        digest.update(block)
    return digest.hexdigest()


def content_hash(value):
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def measurement(row):
    values = [float(row[name]) for name in FEATURES]
    require(all(math.isfinite(x) and x >= 0 for x in values), 'Invalid features in ' + row['row_uid'])
    return values


def grade_rule(values, policy):
    bounds = ('loss_pct', 'jitter_p95_ms', 'tap_delay_p95_ms')
    if all(x <= policy['good'][key] for x, key in zip(values, bounds)):
        return 'GOOD'
    if all(x <= policy['medium'][key] for x, key in zip(values, bounds)):
        return 'MEDIUM'
    return 'BAD'


def verify_windows(rows, policy):
    require(rows and len({row['row_uid'] for row in rows}) == len(rows), 'Empty dataset or duplicate row_uid')
    identities = {}
    for row in rows:
        require(row['feature_contract'] == FEATURE_CONTRACT and row['policy_id'] == POLICY_ID, 'Feature contract or policy differs')
        require(row['reference_model_eligible'].lower() == 'true' and row['final_test_eligible'].lower() == 'false', 'Unexpected eligibility')
        require(int(row['window_end_epoch']) - int(row['window_start_epoch']) == 5, 'Expected a five-second window')
        counts = [int(row[x]) for x in ('source_packets', 'matched_receiver_packets', 'not_observed_by_deadline')]
        require(counts[0] > 0 and min(counts) >= 0 and counts[1] + counts[2] == counts[0], 'Packet counts disagree')
        values = measurement(row)
        require(abs(values[0] - 100*counts[2]/counts[0]) <= 1e-6, 'Loss does not match packet counts')
        require(grade_rule(values, policy) == row['grade'], 'Reference label differs in ' + row['row_uid'])
        day = row['acquisition_date_local']
        require(datetime.fromtimestamp(int(row['window_start_epoch']), VIETNAM).date().isoformat() == day, 'Window date differs from calendar date')
        identity = (row['run_id'], row['session_id'], day)
        require(identities.setdefault(row['call_uid'], identity) == identity, 'Call assigned to multiple groups')


def metrics(truth, predictions):
    require(len(truth) == len(predictions) and truth, 'Prediction count differs or no predictions')
    counts = Counter(zip(truth, predictions))
    matrix = [[counts[a, b] for b in LABELS] for a in LABELS]
    by_class = {}
    for i, label in enumerate(LABELS):
        support = sum(matrix[i])
        predicted = sum(row[i] for row in matrix)
        true = matrix[i][i]
        by_class[label] = {
            'support': support,
            'precision': true/predicted if predicted else 0.0,
            'recall': true/support if support else None,
            'f1': 2*true/(support+predicted) if support+predicted else 0.0,
        }
    return {'windows':len(truth), 'accuracy':sum(matrix[i][i] for i in range(3))/len(truth),
            'macro_f1':sum(x['f1'] for x in by_class.values())/3, 'by_class':by_class,
            'confusion_matrix':matrix, 'order':LABELS}


def f32(value):
    return FLOAT32.unpack(FLOAT32.pack(value))[0]


def distance(a, b):
    delta = [f32(x-y) for x, y in zip(a, b)]
    square = [f32(x*x) for x in delta]
    return f32(f32(square[0] + square[1]) + square[2])


def predict_portable(model, values):
    if len(values) != 3 or any(v is None or not math.isfinite(v) or v < 0 for v in values):
        return 'UNKNOWN'
    try:
        x = [f32((v-m)/s) for v, m, s in zip(values, model['mean'], model['scale'])]
    except OverflowError:
        return 'UNKNOWN'
    if any(not math.isfinite(v) for v in x):
        return 'UNKNOWN'
    train = model['train_scaled']
    order = sorted(range(len(train)), key=lambda i:(distance(train[i], x), i))[:model['k']]
    vote = Counter(model['train_y'][i] for i in order)
    return LABELS[max(range(len(LABELS)), key=lambda i:(vote[i], -i))]


def export_cpp(path, model):
    with Path(path).open('w', encoding='ascii', newline='') as handle:
        writer = csv.writer(handle, lineterminator='\n')
        writer.writerow(model['mean'])
        writer.writerow(model['scale'])
        writer.writerow([model['k']])
        writer.writerows([*x, y] for x,y in zip(model['train_scaled'], model['train_y']))
