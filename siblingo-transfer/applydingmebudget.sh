set -e
cd /app
curl -LfsS -o /tmp/dingmebudget.py https://raw.githubusercontent.com/mendystern209-wq/documentation/e8c9787b2a8891d8c2db900482aee9d274432bc5/siblingo-transfer/dingmebudget.py
python3 /tmp/dingmebudget.py
python3 -m py_compile backend/server.py
git add backend/server.py
git commit -m 'Fix Ding Me empty budget saves' || true
git rev-parse HEAD
