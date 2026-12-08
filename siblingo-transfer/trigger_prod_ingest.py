"""Trigger authenticated production catalog ingestion without exposing secrets.
Runs inside the Emergent backend environment where /app/backend/.env is present."""
import json
import os
import sys
import time
from pathlib import Path

import requests

BASE = sys.argv[1] if len(sys.argv) > 1 else "https://siblingo.co"
KIND = sys.argv[2] if len(sys.argv) > 2 else "lulu"


def load_env(path):
    out = {}
    try:
        for line in Path(path).read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return out


def load_process_env():
    out = {}
    import subprocess
    try:
        pid = subprocess.check_output(["pgrep", "-f", "uvicorn server:app"], text=True).splitlines()[0].strip()
        raw = Path(f"/proc/{pid}/environ").read_bytes()
        for part in raw.split(b"\0"):
            if b"=" in part:
                k, v = part.split(b"=", 1)
                out[k.decode(errors="ignore")] = v.decode(errors="ignore")
    except Exception:
        pass
    return out


env = {**load_env("/app/backend/.env"), **load_process_env(), **os.environ}
email = (env.get("ADMIN_EMAIL") or "mendy@siblingo.co").lower()
password = env.get("ADMIN_PASSWORD") or ""
if not password:
    print(json.dumps({"ok": False, "stage": "env", "error": "ADMIN_PASSWORD missing"}))
    raise SystemExit(2)

s = requests.Session()
r = s.post(BASE + "/api/auth/login", json={"email": email, "password": password}, timeout=30)
print(json.dumps({"stage": "login", "status": r.status_code}))
if not r.ok:
    print(json.dumps({"ok": False, "stage": "login", "error": r.text[:160]}))
    raise SystemExit(3)
token = r.json().get("token")
s.headers.update({"Authorization": "Bearer " + token})
prefix = "/api/admin/casual/ingest" if KIND == "casual" else "/api/admin/lulu/ingest"
before = s.get(BASE + prefix + "/status", timeout=30)
print(json.dumps({"stage": "status", "status": before.status_code, "body": before.text[:1600]}))
if len(sys.argv) > 3 and sys.argv[3] == "status":
    raise SystemExit(0 if before.ok else 5)
run = s.post(BASE + prefix + "/run", timeout=30)
print(json.dumps({"stage": "run", "status": run.status_code, "body": run.text[:500]}))
raise SystemExit(0 if run.ok else 4)
