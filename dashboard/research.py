"""Research archive. Keeps all attempts and never trains or rewrites frozen results."""
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path, PurePosixPath
import sqlite3
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import numpy as np
import pandas as pd
from core import BASE, FEATURES, LABELS, valid_id, dumps

TZ = timezone(timedelta(hours=7))
PRIMARY_ROLES = {'DEV_CORE', 'DEV_EXPANDED', 'FINAL_V1', 'DEV_V2'}
ROLES = {'DEV_CORE':'Core lịch sử', 'DEV_EXPANDED':'Expanded ngoài Core',
         'FINAL_V1':'Kiểm thử final V1', 'DEV_V2':'Phát triển V2 đã khóa',
         'VALID_REPEAT':'Lượt lặp hợp lệ', 'VALID_PILOT':'Pilot hợp lệ',
         'REVIEW':'Cần rà soát', 'HOLDOUT_CANDIDATE':'S04 chờ chấm độc lập',
         'NEW_MEASUREMENT':'Dữ liệu mới sau khóa'}

def sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    return h.hexdigest()

def load_model(version='v2'):
    path = BASE/'models/v2_frozen/model_v2.json' if version=='v2' else BASE/'models/v2_frozen/frozen_v1_model.json'
    freeze=json.loads((BASE/'models/v2_frozen/FREEZE.json').read_text(encoding='utf-8'))
    if sha(path) != freeze['files_sha256'][path.name]: raise ValueError('Model hash differs: '+path.name)
    return json.loads(path.read_text(encoding='utf-8'))

def predict_batch(model, rows):
    out=['UNKNOWN']*len(rows); good=[]; values=[]
    for i,row in enumerate(rows):
        try: v=[float(row.get(k)) for k in FEATURES]
        except (TypeError,ValueError): continue
        if not all(math.isfinite(x) and x>=0 for x in v) or v[0]>100: continue
        good.append(i);values.append(v)
    refs=np.asarray(model['train_scaled'],dtype=np.float32)
    labels=np.asarray(model['train_y'],dtype=np.int8)
    for off in range(0,len(good),256):
        x=np.asarray(values[off:off+256],dtype=np.float64)
        with np.errstate(over='ignore',invalid='ignore'):
            x=((x-np.asarray(model['mean']))/np.asarray(model['scale'])).astype(np.float32)
            d=refs[None,:,:]-x[:,None,:];sq=d*d
            dist=(sq[:,:,0]+sq[:,:,1])+sq[:,:,2]
        ids=np.argsort(dist,axis=1,kind='stable')[:,:model['k']]
        nearest=labels[ids]
        pred=np.stack([(nearest==j).sum(axis=1) for j in range(3)],axis=1).argmax(axis=1)
        for idx,p,scaled in zip(good[off:off+256],pred,x):
            if np.isfinite(scaled).all(): out[idx]=LABELS[int(p)]
    return out

def normalize_window(w, rid):
    out={k:w.get(k) for k in ['direction','window_start_epoch','window_end_epoch',
         'source_packets','matched_receiver_packets','not_observed_by_deadline',*FEATURES,
         'matched_payload_kbps','grade','clock_basis','policy_id','feature_contract']}
    for k in ['window_start_epoch','window_end_epoch','source_packets','matched_receiver_packets','not_observed_by_deadline',*FEATURES,'matched_payload_kbps']:
        try: v=float(out[k]); out[k]=v if math.isfinite(v) else None
        except (ValueError,TypeError):out[k]=None
    out['run_id']=rid
    out['row_uid']=w.get('row_uid') or f"{rid}__{out['direction']}__{out['window_start_epoch']}"
    out['grade']=out['grade'] if out['grade'] in LABELS else 'UNKNOWN'
    out['feature_valid']=all(out.get(k) is not None and out[k]>=0 for k in FEATURES) and out[FEATURES[0]]<=100
    return out

class Archive:
    def __init__(self,path=None):
        self.path=Path(path or os.getenv('VOIP_DB',str(BASE/'var/voipdesk.sqlite3')))
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:
            c.executescript('CREATE TABLE IF NOT EXISTS research_calls(id TEXT PRIMARY KEY,body TEXT NOT NULL);'
                           'CREATE TABLE IF NOT EXISTS research_sources(id TEXT PRIMARY KEY,body TEXT NOT NULL);')
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=15)
        try:
            with c:yield c
        finally:c.close()
    def seed(self):
        p=BASE/'data/research/corpus.json';key='SEED_'+sha(p)
        with self.db() as c:
            if c.execute('SELECT 1 FROM research_sources WHERE id=?',(key,)).fetchone():return
        self.add(json.loads(p.read_text(encoding='utf-8'))['calls'],key,{'kind':'RELEASE_SEED','sha256':sha(p)})
    def calls(self):
        with self.db() as c: data=[json.loads(x[0]) for x in c.execute('SELECT body FROM research_calls')]
        return sorted(data,key=lambda x:(x.get('date',''),x['run_id']),reverse=True)
    def add(self,calls,source_id,source):
        added=skipped=0
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            fingerprints={}
            existing={rid:json.loads(body) for rid,body in c.execute('SELECT id,body FROM research_calls')}
            for rid,r in existing.items():
                for h in r.get('raw_capture_hashes',{}).values():fingerprints[h]=rid
            for r in calls:
                rid=valid_id(r['run_id'])
                if rid in existing:
                    prev=existing[rid]
                    # Immutable measurement, role and acceptance are never silently changed.
                    if dumps(prev.get('windows',[]))!=dumps(r.get('windows',[])):
                        raise ValueError('Measurement conflict for '+rid+'; retain both source ZIPs for review')
                    skipped+=1; continue
                for h in r.get('raw_capture_hashes',{}).values():
                    if h in fingerprints and fingerprints[h]!=rid:raise ValueError('Capture reused across runs: '+rid+' / '+fingerprints[h])
                keys=[(w['direction'],w['window_start_epoch']) for w in r['windows']]
                if len(keys)!=len(set(keys)):raise ValueError('Duplicate window: '+rid)
                c.execute('INSERT INTO research_calls VALUES(?,?)',(rid,dumps(r)))
                existing[rid]=r
                for h in r.get('raw_capture_hashes',{}).values():fingerprints[h]=rid
                added+=1
            c.execute('INSERT OR IGNORE INTO research_sources VALUES(?,?)',(source_id,dumps(source)))
        return {'added':added,'already_present':skipped,'total':len(existing)}

def frame(calls, valid_only=True):
    rows=[]
    for c in calls:
        if valid_only and not c['valid_for_archive']:continue
        meta={k:c.get(k) for k in ['run_id','call_uid','role','date','session_id','pair','mode','load_kbps','qa_status','source_bundle','in_v2_train']}
        for w in c['windows']:rows.append(dict(meta,**{k:v for k,v in w.items() if k not in meta},incident=bool(c.get('incident_flags'))))
    return pd.DataFrame(rows)

def per_call(df, by_direction=False):
    if df.empty:return pd.DataFrame()
    keys=['run_id','role','date','session_id','pair','mode','load_kbps']+(['direction'] if by_direction else [])
    rows=[]
    for group,g in df.groupby(keys,dropna=False,sort=False):
        r=dict(zip(keys,group));r['windows']=len(g)
        total=g.source_packets.sum(min_count=1);lost=g.not_observed_by_deadline.sum(min_count=1)
        r['loss_pct']=100*lost/total if pd.notna(total) and total>0 else None
        r['jitter_p95_median_ms']=g[FEATURES[1]].median()
        r['tap_delay_p95_median_ms']=g[FEATURES[2]].median()
        r['bad_window_pct']=100*(g.grade=='BAD').sum()/len(g)
        r['unknown_windows']=int((g.grade=='UNKNOWN').sum());r['incident']=bool(g.incident.any())
        rows.append(r)
    return pd.DataFrame(rows)

def from_v2(meta,latest,admission,qa,control,source_bundle,capture_hashes=None):
    rid=valid_id(meta['run_id']);status=admission.get('status','MISSING_ADMISSION')
    okay=(status in ['DEV_REFERENCE_ELIGIBLE','KEEP_VALID_REPEAT'] and meta.get('phase')=='STOPPED'
          and qa.get('status')=='LIVE_PATH_INTEGRATION_READY_FOR_REVIEW' and not qa.get('issues')
          and qa.get('live_offline_parity',{}).get('status')=='PASS'
          and control.get('status')=='CONTROLLED_CHECK_COMPLETE' and not control.get('issues'))
    slot=meta.get('v2_slot',''); date=meta.get('v2_date',meta.get('created_local','')[:10])
    role='REVIEW'
    if okay:
        role='VALID_REPEAT' if status=='KEEP_VALID_REPEAT' else 'NEW_MEASUREMENT'
        if slot.startswith('V2-S04-'):role='HOLDOUT_CANDIDATE'
    raw=capture_hashes or admission.get('capture_hashes',{})
    return dict(run_id=rid,call_uid=rid,role=role,valid_for_archive=okay,
        date=date,session_id=meta.get('collection_session_id',''),pair=meta.get('pair',''),
        mode=meta.get('mode',''),load_kbps=meta.get('kbps',0),slot=slot,
        clock_basis=admission.get('clock_basis','UNKNOWN'),qa_status=status,
        incident_flags=admission.get('incident_flags',[]),retry_of=meta.get('retry_of'),
        issues=admission.get('issues',[]),in_v2_train=False,source_bundle=source_bundle,
        source_ref=f'collector/results/{rid}/',raw_capture_hashes=raw,
        windows=[normalize_window(w,rid) for w in latest.get('windows',[])],
        qa_evidence={'admission':admission,'qa':qa,'control':{k:control.get(k) for k in ['status','issues','incident_flags','load_capture']}})

def read_v2_zip(path):
    """Read evidence data only. Never execute archived Python or extract uploaded files."""
    imported=[]
    with zipfile.ZipFile(path) as z:
        infos=z.infolist();names=[x.filename for x in infos]
        if len(names)>30000 or len(names)!=len(set(names)):raise ValueError('Duplicate names or archive too large')
        if sum(x.file_size for x in infos)>2*1024**3:raise ValueError('Archive exceeds 2 GiB unpacked limit')
        if any('..' in PurePosixPath(n).parts or n.startswith(('/','\\')) or '\\' in n for n in names):raise ValueError('Invalid archive path')
        lookup=set(names)
        def rd(name):
            if name not in lookup:return {}
            if z.getinfo(name).file_size>12*1024**2:raise ValueError('JSON exceeds 12 MiB: '+name)
            return json.loads(z.read(name).decode('utf-8-sig'))
        all_hashes=None
        for name in names:
            if not name.endswith('/v2_admission.json') or '/collector/results/' not in '/'+name:continue
            folder=name.rsplit('/',1)[0];ad=rd(name);meta=rd(folder+'/run.json');latest=rd(folder+'/latest.json')
            qa=rd(folder+'/qa_report.json');control=rd(folder+'/controlled_check.json')
            rid=meta.get('run_id')
            if not rid or any(o.get('run_id')!=rid for o in [ad,latest,qa,control]):
                # Never accept a run that claims an eligible admission with conflicting IDs.
                if ad.get('status') in ('DEV_REFERENCE_ELIGIBLE', 'KEEP_VALID_REPEAT'):
                    raise ValueError('Mixed run identity in QA-eligible run at ' + folder)
                # Preserve a *review-only* audit entry. Do not construct measurement windows
                # or accept data from conflicting files. Raw ZIP stays entirely untouched.
                bad_id = valid_id(folder.rsplit('/', 1)[-1])
                identity = {
                    'folder': bad_id,
                    'run.json': meta.get('run_id'),
                    'v2_admission.json': ad.get('run_id'),
                    'latest.json': latest.get('run_id'),
                    'qa_report.json': qa.get('run_id'),
                    'controlled_check.json': control.get('run_id'),
                }
                meta_safe = meta.get('run_id') == bad_id
                imported.append(dict(
                    run_id=bad_id, call_uid=bad_id, role='REVIEW',
                    valid_for_archive=False,
                    date=meta.get('v2_date', meta.get('created_local', '')[:10]) if meta_safe else '',
                    session_id=meta.get('collection_session_id', '') if meta_safe else '',
                    pair=meta.get('pair', '') if meta_safe else '',
                    mode=meta.get('mode', '') if meta_safe else '',
                    load_kbps=meta.get('kbps', 0) if meta_safe else 0,
                    slot=meta.get('v2_slot', '') if meta_safe else '',
                    clock_basis='UNKNOWN', qa_status='MIXED_RUN_ID_REVIEW',
                    incident_flags=ad.get('incident_flags', []),
                    retry_of=meta.get('retry_of') if meta_safe else None,
                    issues=['MIXED_RUN_ID_REVIEW'], in_v2_train=False,
                    source_bundle=Path(path).name, source_ref=folder + '/',
                    raw_capture_hashes={}, windows=[],
                    qa_evidence={'identity_mismatch': identity, 'admission_status': ad.get('status')},
                ))
                continue
            hashes=ad.get('capture_hashes',{})
            if hashes:
                if all_hashes is None:
                    all_hashes=set()
                    for info in infos:
                        if info.filename.lower().endswith(('.pcap','.pcapng')):
                            h=hashlib.sha256()
                            with z.open(info) as f:
                                for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
                            all_hashes.add(h.hexdigest())
                if not set(hashes.values()).issubset(all_hashes):raise ValueError('Missing or changed raw captures: '+rid)
            obj=from_v2(meta,latest,ad,qa,control,Path(path).name)
            if obj['valid_for_archive']:
                if not hashes or len(obj['windows'])!=ad.get('windows'):raise ValueError('Missing evidence or window count: '+rid)
                if any(w['grade'] not in LABELS or not w['feature_valid'] for w in obj['windows']):raise ValueError('Accepted run has invalid model features: '+rid)
                if any(datetime.fromtimestamp(w['window_start_epoch'],TZ).date().isoformat()!=obj['date'] for w in obj['windows']):raise ValueError('Acquisition date mismatch: '+rid)
            imported.append(obj)
    if not imported:raise ValueError('No V2 admissions found in ZIP')
    return imported

def import_zip(path,db=None):
    archive=Archive(db);archive.seed();calls=read_v2_zip(path)
    return archive.add(calls,'ZIP_'+sha(path),{'file':Path(path).name,'sha256':sha(path),'runs':len(calls)})

if __name__=='__main__':
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('--zip');ap.add_argument('--db');args=ap.parse_args()
    if args.zip:print(json.dumps(import_zip(args.zip,args.db),ensure_ascii=False))
    else:
        a=Archive(args.db);a.seed();calls=a.calls()
        print(json.dumps({'attempts':len(calls),'accepted_archive':sum(x['valid_for_archive'] for x in calls)},ensure_ascii=False))
