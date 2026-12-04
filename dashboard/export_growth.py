"""Export selected development calls for the next KNN experiment."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import zipfile
from core import BASE
from research import Archive, sha


def create_bundle(output, sessions, evaluation_sessions=('V2-S08', 'V2-S09')):
    if set(sessions) & set(evaluation_sessions):
        raise ValueError('Development and future evaluation sessions must be separate.')
    planned = {f'V2-S{i:02d}' for i in range(6, 17)}
    if not (set(sessions) | set(evaluation_sessions)) <= planned:
        raise ValueError('Use S06–S16 slots from the existing plan.')
    archive = Archive()
    archive.seed()
    accepted = [c for c in archive.calls() if c['valid_for_archive']]
    chosen = [c for c in accepted if c['role'] in ('DEV_CORE', 'DEV_EXPANDED', 'DEV_V2')
              or (c['role'] == 'NEW_MEASUREMENT' and c.get('slot', '').rsplit('-', 1)[0] in sessions)]
    selected_slots = {c.get('slot') for c in chosen}
    missing = [f'{session}-{i:02d}' for session in sessions for i in range(1, 13)
               if f'{session}-{i:02d}' not in selected_slots]
    rows = []
    for call in chosen:
        for measurement in call['windows']:
            rows.append(dict(measurement, call_uid=call['call_uid'], session_id=call['session_id'],
                             acquisition_date_local=call['date'], pair=call['pair'], mode=call['mode'],
                             load_kbps=call['load_kbps'], reference_model_eligible='True', final_test_eligible='False'))
    rows.sort(key=lambda row: row['row_uid'])
    metadata = {'purpose': 'Next KNN development', 'sessions_requested': sessions,
                'calls': len(chosen), 'windows': len(rows), 'missing_planned_slots': missing,
                'dates': sorted({c['date'] for c in chosen}),
                'proposed_future_evaluation_sessions': list(evaluation_sessions),
                'calls_provenance': [{key: c.get(key) for key in ('run_id', 'date', 'slot', 'session_id',
                                     'pair', 'mode', 'load_kbps', 'role', 'raw_capture_hashes')} for c in chosen],
                'baseline_v2_sha256': sha(BASE / 'models/v2_frozen/model_v2.json')}
    docs = {'development_windows.json': rows, 'metadata.json': metadata}
    content = {name: json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2).encode('utf-8')
               for name, value in docs.items()}
    for source, destination in [('model_v2.json', 'frozen_v2_model.json'), ('quality_policy.json', 'quality_policy.json')]:
        content[destination] = (BASE / 'models/v2_frozen' / source).read_bytes()
    manifest = {name: sha256(value).hexdigest() for name, value in content.items()}
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', zipfile.ZIP_DEFLATED) as bundle:
        for name, value in content.items():
            bundle.writestr(name, value)
        bundle.writestr('SHA256.json', json.dumps(manifest, indent=2))
    print(f'EXPORTED {output}\nDEVELOPMENT {len(chosen)} calls | {len(rows)} windows')
    if missing:
        print('PENDING_SLOTS ' + ', '.join(missing))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sessions', nargs='+', default=['V2-S06', 'V2-S07'])
    parser.add_argument('--evaluation-sessions', nargs='+', default=['V2-S08', 'V2-S09'])
    parser.add_argument('--out', type=Path, default=BASE / 'exports' / ('KNN_Growth_Input_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.zip'))
    args = parser.parse_args()
    create_bundle(args.out, args.sessions, args.evaluation_sessions)
