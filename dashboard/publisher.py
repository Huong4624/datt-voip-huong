"""Stdlib-only Windows publisher. Source files/SQLite are only read."""
import argparse,json,sqlite3,time,urllib.error,urllib.request
from pathlib import Path
from core import digest
from adapter import collect_live,collect_run,read
def send(url,token,path,body):
    req=urllib.request.Request(url+path,data=json.dumps(body,ensure_ascii=False,allow_nan=False).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=8) as r:reply=json.load(r)
    if reply.get('status') not in ['ACK','OLDER_IGNORED','CLOSED_IGNORED']:raise ValueError('Unexpected ACK')
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--root',required=True);ap.add_argument('--token-file',required=True);ap.add_argument('--url',default='http://127.0.0.1:8877');ap.add_argument('--once',action='store_true');a=ap.parse_args()
    root=Path(a.root)
    if not (root/'collector/results').is_dir():ap.error('Day28 collector/results not found')
    if not a.url.startswith(('http://127.0.0.1:','http://localhost:','https://')):ap.error('Use SSH loopback or HTTPS')
    token=Path(a.token_file).read_text().strip()
    if len(token)<32:ap.error('Invalid token')
    sent={};scan=0;previous=None
    while True:
        try:
            live=collect_live(root)
            if live:send(a.url,token,'/v1/live',live)
            if time.monotonic()-scan>20 or a.once:
                for p in sorted((root/'collector/results').glob('*/run.json')):
                    try:
                        obj=collect_run(root,p.parent.name);h=digest(obj)
                        if sent.get(p.parent.name)!=h:send(a.url,token,'/v1/run',obj);sent[p.parent.name]=h
                    except (json.JSONDecodeError,sqlite3.Error,ValueError) as e:print('Source pending:',p.parent.name,type(e).__name__,flush=True)
                    except urllib.error.HTTPError as e:
                        if e.code!=400:raise
                        print('Archive rejected; retained at source:',p.parent.name,flush=True)
                report=read(root/'continuation29/data/evaluation/report.json')
                if report and sent.get('report')!=digest(report):send(a.url,token,'/v1/report',report);sent['report']=digest(report)
                scan=time.monotonic()
            if previous!='CONNECTED':print('CONNECTED | archives acknowledged:',len(sent),flush=True)
            previous='CONNECTED'
            if a.once:return 0
            time.sleep(1)
        except KeyboardInterrupt:return 0
        except Exception as e:
            if previous!='RETRY':print('RETRY |',type(e).__name__,str(e)[:160],flush=True)
            previous='RETRY'
            if a.once:return 1
            time.sleep(3)
if __name__=='__main__':raise SystemExit(main())
