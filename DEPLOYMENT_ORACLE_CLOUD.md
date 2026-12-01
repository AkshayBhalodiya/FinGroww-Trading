# FinGroww Autonomous Multi-Agent Platform — Oracle Cloud Deployment Guide

## 1. Prerequisites (Oracle Cloud Compute — Ubuntu 22.04/24.04)
- Python 3.12+, `git`, `nginx`, `certbot`
- MongoDB Atlas M0/M10+ cluster with Oracle Cloud public IP whitelisted
- Open ingress ports `80` and `443` in Oracle VCN Security List & `ufw`

## 2. Environment Configuration (`.env`)
```env
ENVIRONMENT=production
PORT=8787
MONGODB_URI=mongodb+srv://<user>:<pass>@cluster.mongodb.net/fingroww_db?retryWrites=true&w=majority
MONGODB_DB_NAME=fingroww_db
JWT_SECRET_KEY=<64-char-random-secret>
SECRET_ENCRYPTION_KEY=<32-char-random-secret>
FRONTEND_URL=https://fingroww.tech
```

## 3. Application Startup (FastAPI ASGI + Flask WSGI Bridge)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.app:app --host 127.0.0.1 --port 8787 --workers 2
```

## 4. Systemd Service (`/etc/systemd/system/fingroww.service`)
```ini
[Unit]
Description=FinGroww Autonomous Multi-Agent Platform
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/opt/fingroww
EnvironmentFile=/opt/fingroww/.env
ExecStart=/opt/fingroww/.venv/bin/uvicorn backend.app:app --host 127.0.0.1 --port 8787 --workers 2
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

## 5. Emergency Kill Switch Runbook
- **UI:** Open `/ai-agents.html` -> Click **Kill Switch: OFF** to toggle to **ACTIVE (HALTED)**.
- **API:** `POST /api/v2/risk/kill-switch` with `{"active": true, "scope": "GLOBAL", "reason": "Emergency halt"}`.
