"""Read-only adapter; no import or modification of frozen lab modules."""
import json,sqlite3,time
from pathlib import Path
from core import valid_id
META=['run_id','created_local','finished_local','mode','kbps','caller','callee','pair','phase','retry_of','retry_reason','day28_purpose','day28_slot','day29_slot','collection_session_id']
def read(p):
    try:return json.loads(Path(p).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:return {}
def folder(root,rid):return Path(root)/'collector/results'/valid_id(rid)
def outbox(root,rid):
    p=Path(root)/'state/outbox.sqlite3'
    if not p.exists():return []
    c=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True,timeout=3)
    try:return [json.loads(x[0]) for x in c.execute("SELECT body FROM events WHERE ns='LIVE' AND stream=?",(rid,))]
    finally:c.close()
def collect_run(root,rid):
    d=folder(root,rid);m=read(d/'run.json')
    if m.get('run_id')!=rid:raise ValueError('Missing/mixed run metadata')
    mon=read(d/'mon_knn_export.json');arc=mon.get('archive') or read(d/'knn_local_archive.json')
    return {'run_id':rid,'meta':{k:v for k,v in m.items() if k in META},'windows':read(d/'latest.json').get('windows',[]),
      'events':arc.get('events',[]) or outbox(root,rid),'qa':read(d/'qa_report.json'),'control':read(d/'controlled_check.json'),
      'eligibility':read(d/'eligibility29.json') or read(d/'eligibility28.json'),'mon':{k:v for k,v in mon.items() if k in ['status','count','digest']}}
def collect_live(root):
    root=Path(root);rid=read(root/'collector/evidence/current_run.json').get('run_id')
    if not rid:return None
    d=folder(root,rid);s=read(d/'knn_latest.json');raw=read(d/'latest.json')
    if not s or not raw:return {'run_id':rid,'state':{'run_id':rid,'status':'WAITING_SOURCE','updated_epoch':time.time()},'source':{'run_id':rid,'is_live':False},'meta':{}}
    if s.get('run_id')!=rid or raw.get('run_id')!=rid:raise ValueError('Mixed run')
    return {'run_id':rid,'state':s,'source':{k:v for k,v in raw.items() if k in ['run_id','phase','source','is_live','updated_epoch','source_stale','capture_faults','error']},'meta':{k:v for k,v in read(d/'run.json').items() if k in META}}
