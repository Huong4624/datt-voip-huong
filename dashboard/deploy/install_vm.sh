#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
app_dir="$(pwd)"
if [[ "$app_dir" == *' '* ]]; then echo 'Extract to ~/VoIPDesk (no spaces)'; exit 1; fi
if [[ "$EUID" == 0 ]]; then echo 'Run as your normal Ubuntu user; sudo will be requested.'; exit 1; fi
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip openssh-server g++
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
mkdir -p var
chmod 700 var
.venv/bin/python - <<'PY'
import secrets,os
from pathlib import Path
p=Path('var/ingest.token')
if not p.exists():p.write_text(secrets.token_urlsafe(48))
os.chmod(p,0o600)
from core import Store
Store().seed()
PY
g++ -std=c++17 -O2 -ffp-contract=off cpp/knn.cpp -o cpp/knn
sudo tee /etc/systemd/system/voipdesk-ingest.service >/dev/null <<EOF
[Unit]
Description=VoIPDesk ingest
After=network.target
[Service]
User=$USER
WorkingDirectory=$app_dir
ExecStart=$app_dir/.venv/bin/python $app_dir/server.py
Restart=on-failure
RestartSec=3
UMask=0077
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=$app_dir/var
PrivateTmp=true
[Install]
WantedBy=multi-user.target
EOF
sudo tee /etc/systemd/system/voipdesk-web.service >/dev/null <<EOF
[Unit]
Description=VoIPDesk Streamlit
After=network.target
[Service]
User=$USER
WorkingDirectory=$app_dir
ExecStart=$app_dir/.venv/bin/python -m streamlit run $app_dir/app.py --server.address=127.0.0.1 --server.port=8501 --server.headless=true --browser.gatherUsageStats=false
Restart=on-failure
RestartSec=3
UMask=0077
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=$app_dir/var
PrivateTmp=true
[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now ssh voipdesk-ingest voipdesk-web
sudo systemctl --no-pager --full status voipdesk-ingest voipdesk-web
echo 'READY. Connect from Windows using SSH forwarding.'
