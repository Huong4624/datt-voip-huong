import hmac,json,os
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from core import Store,dumps
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,status,obj):
        body=dumps(obj).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(body)
    def do_GET(self):self.reply(200 if self.path=='/health' else 404,{'status':'OK' if self.path=='/health' else 'NOT_FOUND'})
    def do_POST(self):
        if not hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+self.server.token):return self.reply(401,{'error':'unauthorized'})
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=8*1024*1024:raise ValueError('Body size limit')
            self.connection.settimeout(10);obj=json.loads(self.rfile.read(n));s=self.server.store
            if self.path=='/v1/live':result=s.put_live(obj)
            elif self.path=='/v1/run':s.put_run(obj);result='ACK'
            elif self.path=='/v1/report':s.put_report(obj);result='ACK'
            else:return self.reply(404,{'error':'not found'})
            self.reply(200,{'status':result})
        except (ValueError,KeyError,TypeError) as e:self.reply(400,{'error':str(e)})
        except Exception:self.reply(503,{'error':'storage temporarily unavailable'})
def make_server(port=8877,db=None,token=None):
    if not token or len(token)<32:raise ValueError('Token must contain 32+ characters')
    s=ThreadingHTTPServer(('127.0.0.1',port),Handler);s.daemon_threads=True;s.token=token;s.store=Store(db);return s
if __name__=='__main__':
    s=make_server(token=Path(os.getenv('VOIP_TOKEN_FILE','var/ingest.token')).read_text().strip());s.store.seed();print('VoIPDesk ingress ready on loopback',flush=True);s.serve_forever()
