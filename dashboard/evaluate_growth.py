"""Compare the frozen V2 and a new candidate on calls captured after its freeze."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import numpy as np
import pandas as pd
from analysis_engine import clustered_intervals, metrics, scored_windows, session_data
from core import BASE, FEATURES, LABELS
from research import Archive, load_model


def read_candidate(folder):
    freeze = json.loads((folder / 'FREEZE_V3.json').read_bytes())
    path = folder / 'model_v3.json'
    if sha256(path.read_bytes()).hexdigest() != freeze['files_sha256'][path.name]:
        raise ValueError('Model differs from FREEZE_V3.json.')
    model = json.loads(path.read_bytes())
    if (model['features'] != FEATURES or model['labels'] != LABELS or model['model_id'] != freeze['model_id']
        or model['policy_id'] != 'QOS_PHONE_PATH_REFERENCE_V0_2'
        or model['feature_contract'] != 'phone_path_source_capture_5s_grace2_pcmu20_v2'):
        raise ValueError('Candidate features, labels or identity differ.')
    frozen = datetime.fromisoformat(freeze['frozen_local'])
    if frozen.tzinfo is None:
        raise ValueError('Freeze time must include its timezone.')
    train = np.asarray(model['train_scaled'])
    if (train.ndim != 2 or train.shape[1] != 3 or len(train) != len(model['train_y'])
        or not 1 <= model['k'] <= len(train) or not np.isfinite(train).all()
        or not np.isfinite(model['mean']).all() or not np.isfinite(model['scale']).all()
        or not (np.asarray(model['scale']) > 0).all()):
        raise ValueError('Invalid candidate model parameters.')
    return model, freeze, frozen


def evaluate(folder, sessions, output):
    candidate, freeze, frozen = read_candidate(folder)
    planned = freeze['proposed_evaluation_sessions']
    if not set(sessions) <= set(planned):
        raise ValueError('Use the evaluation sessions recorded before collection: ' + ', '.join(planned))
    archive = Archive()
    archive.seed()
    calls = [c for c in archive.calls() if c['valid_for_archive'] and c['role'] != 'VALID_REPEAT'
             and c.get('slot', '').rsplit('-', 1)[0] in sessions]
    if not calls:
        raise ValueError('Import the completed evaluation sessions into the dashboard first.')
    if set(c['run_id'] for c in calls) & set(candidate['training_run_ids']):
        raise ValueError('Evaluation includes a training call.')
    data = scored_windows(calls, {'v1': load_model('v1'), 'v2': load_model('v2'), 'v3': candidate})
    for session in sessions:
        session_data(data, session)  # Reject multiple selected attempts in one slot.
    if data.window_start_epoch.isna().any() or (data.window_start_epoch < frozen.timestamp()).any():
        raise ValueError('Calls were captured before the candidate freeze. Use genuinely new evaluation calls.')
    data['scorable'] &= data.KNN_V3.isin(LABELS)
    selected = sorted(data.slot.unique())
    expected = [f'{session}-{i:02d}' for session in sessions for i in range(1, 13)]
    rows = []
    for run_id, group in data.groupby('run_id', sort=False):
        first = group.iloc[0]
        row = {key: first[key] for key in ('slot', 'date', 'pair', 'mode', 'load_kbps')}
        row.update(run_id=run_id, windows=int(group.scorable.sum()))
        for model in ('KNN_V2', 'KNN_V3'):
            score = metrics(group, model)
            row[model + '_correct'] = score['correct']
            row[model + '_accuracy'] = score['accuracy']
        rows.append(row)
    report = dict(schema='VOIP_GROWTH_EVALUATION_V1', scope='captured_after_candidate_freeze',
                  candidate_id=candidate['model_id'], frozen_local=freeze['frozen_local'],
                  sessions=sessions, calls=len(calls), planned_calls=len(expected),
                  missing_slots=sorted(set(expected) - set(selected)),
                  model_sha256=freeze['files_sha256']['model_v3.json'],
                  results={name: metrics(data, name) for name in ('KNN_V2', 'KNN_V3')},
                  intervals={name: clustered_intervals(data, name) for name in ('KNN_V2', 'KNN_V3')},
                  by_session={session: {name: metrics(data[data.session == session], name)
                              for name in ('KNN_V2', 'KNN_V3')} for session in sessions},
                  per_call=json.loads(pd.DataFrame(rows).to_json(orient='records')))
    output.mkdir(parents=True, exist_ok=False)
    data.to_csv(output / 'future_predictions.csv', index=False, encoding='utf-8-sig')
    pd.DataFrame(rows).to_csv(output / 'future_per_call.csv', index=False, encoding='utf-8-sig')
    (output / 'future_metrics.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    print(f'EVALUATED {len(calls)}/{len(expected)} calls | {int(data.scorable.sum())} windows\n{output}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-folder', type=Path, required=True)
    parser.add_argument('--sessions', nargs='+', default=['V2-S08', 'V2-S09'])
    parser.add_argument('--out', type=Path, default=BASE / 'exports' / ('V3_Evaluation_' + datetime.now().strftime('%Y%m%d_%H%M%S')))
    args = parser.parse_args()
    evaluate(args.model_folder, args.sessions, args.out)
