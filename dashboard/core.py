"""Durable dashboard storage, independent of the frozen lab implementation."""
import hashlib,json,math,os,re,sqlite3,time
from contextlib import contextmanager
from pathlib import Path
BASE=Path(__file__).resolve().parent
FEATURES=['observed_loss_pct','jitter_rfc3550_p95_ms','tap_delay_p95_ms']
LABELS=['GOOD','MEDIUM','BAD']
VI={'GOOD':'Tốt','MEDIUM':'Trung bình','BAD':'Kém','UNKNOWN':'Chưa đủ dữ liệu'}
MODES={'A':'Không IPsec · Không LLQ','B':'Không IPsec · Có LLQ','C':'Có IPsec · Không LLQ','D':'Có IPsec · Có LLQ'}
def dumps(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))
def digest(x):return hashlib.sha256(dumps(x).encode()).hexdigest()
def finite(x):return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x)
def valid_id(x):
    if not isinstance(x,str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,160}',x):raise ValueError('Invalid run id')
    return x

class Store:
    def __init__(self,path=None):
        self.path=Path(path or os.getenv('VOIP_DB',str(BASE/'var/voipdesk.sqlite3')))
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.db() as c:c.executescript('''
          CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,body TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,run TEXT,body TEXT NOT NULL,hash TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS event_run ON events(run);
          CREATE TABLE IF NOT EXISTS docs(id TEXT PRIMARY KEY,body TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS live(id INTEGER PRIMARY KEY CHECK(id=1),version REAL,received REAL,body TEXT NOT NULL);
        ''')
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=15);c.execute('PRAGMA journal_mode=WAL')
        try:
            with c:yield c
        finally:c.close()
    def _run(self,c,obj):
        rid=valid_id(obj['run_id'])
        if obj.get('meta',{}).get('run_id')!=rid:raise ValueError('Mixed run metadata')
        es=obj.get('events',[])
        if not isinstance(es,list) or len(es)>20000:raise ValueError('Event limit')
        for e in es:
            if e.get('stream_id')!=rid or e.get('namespace')!='LIVE':raise ValueError('Event scope mismatch')
            eid=e.get('event_id')
            if not isinstance(eid,str) or len(eid)>128:raise ValueError('Event id missing')
            h=digest(e);old=c.execute('SELECT hash FROM events WHERE id=?',(eid,)).fetchone()
            if old and old[0]!=h:raise ValueError('Immutable event conflict')
            c.execute('INSERT OR IGNORE INTO events VALUES(?,?,?,?)',(eid,rid,dumps(e),h))
        clean={k:v for k,v in obj.items() if k!='events'}
        old=c.execute('SELECT body FROM runs WHERE id=?',(rid,)).fetchone()
        if old:
            prev=json.loads(old[0])
            if prev['meta'].get('phase')=='STOPPED' and clean['meta'].get('phase')!='STOPPED':raise ValueError('Closed run')
            for k in ['qa','control','eligibility','mon','windows']:
                if not clean.get(k):clean[k]=prev.get(k,{})
        c.execute('INSERT OR REPLACE INTO runs VALUES(?,?)',(rid,dumps(clean)))
    def put_run(self,obj):
        with self.db() as c:self._run(c,obj)
    def seed(self):
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute("SELECT 1 FROM docs WHERE id='seed'").fetchone():return
            seed=json.loads((BASE/'data/history.json').read_text(encoding='utf-8'))
            for r in seed['runs']:self._run(c,r)
            c.execute('INSERT OR IGNORE INTO docs VALUES(?,?)',('evaluation',dumps(seed['evaluation'])))
            c.execute('INSERT INTO docs VALUES(?,?)',('seed',dumps(seed['version'])))
    def report(self):
        with self.db() as c:r=c.execute("SELECT body FROM docs WHERE id='evaluation'").fetchone()
        return json.loads(r[0]) if r else {}
    def put_report(self,obj):
        rows=obj.get('per_call',[])
        if obj.get('status')!='AMENDED_SCHEDULE_RULE_REFERENCE_TEST_COMPLETED' or obj.get('calls')!=len(rows) or len({r['run_id'] for r in rows})!=len(rows):raise ValueError('Evaluation schema mismatch')
        with self.db() as c:c.execute('INSERT OR REPLACE INTO docs VALUES(?,?)',('evaluation',dumps(obj)))
    def runs(self):
        with self.db() as c:rows=c.execute('SELECT body FROM runs').fetchall()
        return sorted([json.loads(x[0]) for x in rows],key=lambda r:r['meta'].get('created_local',''),reverse=True)
    def run(self,rid):
        with self.db() as c:
            row=c.execute('SELECT body FROM runs WHERE id=?',(rid,)).fetchone()
            es=c.execute('SELECT body FROM events WHERE run=?',(rid,)).fetchall()
        if not row:return {}
        obj=json.loads(row[0]);obj['events']=sorted([json.loads(e[0]) for e in es],key=lambda e:e.get('created_epoch',0));return obj
    def put_live(self,obj,now=None):
        rid=valid_id(obj['run_id']);s=obj.get('state',{});raw=obj.get('source',{});now=time.time() if now is None else now
        if s.get('run_id')!=rid or raw.get('run_id')!=rid:raise ValueError('Mixed live run')
        v=s.get('updated_epoch')
        if not finite(v) or v>now+5:raise ValueError('Invalid source clock')
        body=dumps(obj)
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE');old=c.execute('SELECT version,body FROM live WHERE id=1').fetchone()
            if old and v<old[0]:return 'OLDER_IGNORED'
            if old:
                prev=json.loads(old[1])
                if prev['run_id']==rid and prev['state'].get('status')=='STOPPED' and s.get('status')!='STOPPED':return 'CLOSED_IGNORED'
            c.execute('INSERT OR REPLACE INTO live VALUES(1,?,?,?)',(v,now,body))
        return 'ACK'
    def live(self):
        with self.db() as c:r=c.execute('SELECT received,body FROM live WHERE id=1').fetchone()
        if not r:return {}
        obj=json.loads(r[1]);obj['received_epoch']=r[0];return obj

def live_view(obj,now=None):
    now=time.time() if now is None else now
    out={'status':'WAITING','title':'Chờ nguồn dữ liệu','label':'UNKNOWN','predictions':[]}
    def end(status,title):return dict(out,status=status,title=title)
    if not obj:return out
    s=obj.get('state',{});raw=obj.get('source',{})
    if s.get('status')=='STOPPED' or raw.get('phase')=='STOPPED':return end('STOPPED','Đã kết thúc')
    age=now-s.get('updated_epoch',0)
    if age < -5:return end('ERROR','Lệch đồng hồ')
    if age>20 or now-obj.get('received_epoch',0)>15:return end('STALE','Mất cập nhật')
    if s.get('status')!='LIVE' or not raw.get('is_live') or raw.get('source_stale') or raw.get('capture_faults') or raw.get('error'):return end('WAITING','Chờ phép đo hợp lệ')
    if raw.get('source')!='LIVE_GNS3_API' or raw.get('phase') not in ['CAPTURING','RUNNING']:return end('WAITING','Chờ nguồn live')
    if not -5<=now-raw.get('updated_epoch',0)<=12:return end('STALE','Collector mất cập nhật')
    preds=s.get('predictions',[])
    if not preds:return end('WAITING','Chờ cửa sổ đầu tiên')
    ts=max(p.get('window_start_epoch',0) for p in preds)
    if now-(ts+5)>20 or ts>now+5:return end('STALE','Phép đo đã cũ')
    last=[p for p in preds if p.get('window_start_epoch')==ts]
    if len(last)!=2 or last[0].get('direction','').split('_to_')!=list(reversed(last[1].get('direction','').split('_to_'))) or last[0].get('window_end_epoch')!=last[1].get('window_end_epoch'):return end('WAITING','Chờ khớp hai chiều')
    last=[dict(p) for p in last]
    for p in last:
        if p.get('label') not in LABELS or not all(finite(p.get(k)) and p[k]>=0 for k in FEATURES):
            p['label']='UNKNOWN'
    labels=[p['label'] for p in last]
    label=max(labels,key=LABELS.index) if all(x in LABELS for x in labels) else 'UNKNOWN'
    return dict(out,status='LIVE',title='Đang giám sát',label=label,predictions=last)

def window_rows(run):
    preds={(e['data'].get('direction'),e['data'].get('window_start_epoch')):e['data'] for e in run.get('events',[]) if e.get('kind')=='PREDICTION'}
    rows=[dict(w,label=preds.get((w.get('direction'),w.get('window_start_epoch')),{}).get('label','UNKNOWN'),rule_label=w.get('grade','UNKNOWN')) for w in run.get('windows',[])]
    return sorted(rows,key=lambda w:(w.get('window_start_epoch',0),w.get('direction','')))

def recommendations(rows,control=None):
    control=control or {};out=[]
    def add(title,evidence,action,verify,priority='P1'):out.append(dict(title=title,evidence=evidence,action=action,verify=verify,priority=priority))
    if not rows:add('Khôi phục nguồn đo','Chưa có cửa sổ hợp lệ.','Kiểm tra collector, observer và kết nối đến dashboard.','Có hai chiều dữ liệu mới.');return out
    checks=[(FEATURES[0],3,'Giảm mất gói','Đối chiếu queue drops, tải vào và RTCP; thử LLQ trong lượt demo riêng cùng tải.','Mất gói và voice queue drops giảm.'),(FEATURES[1],50,'Ổn định jitter','Kiểm tra CPU host, pacing và hàng đợi WAN; đối chiếu lớp thoại DSCP EF.','Jitter p95 giảm qua các lượt lặp.'),(FEATURES[2],300,'Giảm trễ','Kiểm tra shaping, backlog, đường qua PBX và đồng hồ đo.','Trễ tap p95 giảm ở cùng điều kiện.')]
    for k,t,title,act,verify in checks:
        vals=[r[k] for r in rows if finite(r.get(k))]
        if vals and max(vals)>t:add(title,f'{sum(v>t for v in vals)}/{len(vals)} cửa sổ vượt {t}; cao nhất {max(vals):.2f}.',act,verify)
    if any(not all(finite(r.get(k)) for k in FEATURES) for r in rows):add('Bổ sung đặc trưng thiếu','Có cửa sổ thiếu dữ liệu.','Xem gói ghép cặp, SSRC/RTCP và QA.','Giữ UNKNOWN; không điền 0.')
    if control.get('issues'):add('Kiểm tra điều kiện thu',', '.join(control['issues']),'Sửa tải/thời điểm phát theo QA; tạo retry có liên kết.','Lượt mới qua QA, giữ nguyên lượt cũ.')
    if control.get('incident_flags'):add('Đối chiếu sự cố router',', '.join(control['incident_flags']),'Đối chiếu syslog, OSPF và IPsec cùng thời điểm.','Báo cáo riêng tác động sự cố.',priority='P2')
    if not out:add('Theo dõi tính ổn định','Chưa có chỉ số vượt ngưỡng Kém.','Giữ cấu hình, theo dõi nhiều lượt cùng điều kiện.','Duy trì chất lượng và đủ hai chiều.',priority='P3')
    return out
