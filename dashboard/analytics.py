import json,statistics
import numpy as np
from core import BASE,finite,window_rows
def summary(run,scope='Toàn cuộc gọi'):
    rows=window_rows(run)
    if scope=='Khi có tải':
        cs=list(run.get('control',{}).get('load_capture',{}).values())
        if len(cs)!=2 or not all(finite(c.get('first_epoch')) and finite(c.get('last_epoch')) for c in cs):return None
        start=max(c['first_epoch'] for c in cs);end=min(c['last_epoch'] for c in cs)
        rows=[r for r in rows if r['window_start_epoch']>=start and r['window_end_epoch']<=end]
    if not rows:return None
    total=sum(r.get('source_packets',0) for r in rows);lost=sum(r.get('not_observed_by_deadline',0) for r in rows);m=run['meta']
    out={'run_id':run['run_id'],'mode':m.get('mode'),'load':m.get('kbps'),'date':m.get('created_local','')[:10],'windows':len(rows),'loss':100*lost/total if total else None}
    for key,name in [('jitter_rfc3550_p95_ms','jitter'),('tap_delay_p95_ms','delay'),('matched_payload_kbps','payload')]:
        vals=[r[key] for r in rows if finite(r.get(key))];out[name]=(statistics.mean(vals) if name=='payload' else statistics.median(vals)) if vals else None
    return out
def predict(values):
    if len(values)!=3 or not all(finite(v) and v>=0 for v in values):return 'UNKNOWN'
    m=json.loads((BASE/'data/knn_model.json').read_text())
    x=((np.array(values,dtype=np.float64)-m['mean'])/m['scale']).astype(np.float32)
    if not np.isfinite(x).all():return 'UNKNOWN'
    train=np.array(m['train_scaled'],dtype=np.float32);dist=np.sum((train-x)**2,axis=1,dtype=np.float32)
    ix=np.lexsort((np.arange(len(dist)),dist))[:m['k']];votes=np.bincount(np.array(m['train_y'])[ix],minlength=3)
    return m['labels'][int(np.argmax(votes))]
