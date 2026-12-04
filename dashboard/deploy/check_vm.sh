#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
systemctl is-active voipdesk-ingest voipdesk-web
.venv/bin/python - <<'PY'
import urllib.request
from core import Store
for url in ['http://127.0.0.1:8877/health','http://127.0.0.1:8501/_stcore/health']:print(url,urllib.request.urlopen(url,timeout=5).read().decode())
s=Store();print('History:',len(s.runs()),'Selected:',s.report().get('calls'))
with s.db() as c:print('SQLite:',c.execute('PRAGMA quick_check').fetchone()[0])
PY
