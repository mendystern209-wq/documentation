set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/daf9df4e6832768ce246e62d26ae371d4296ee08/siblingo-transfer/perfcache.py -o /tmp/pc.py
python3 /tmp/pc.py
python3 -m py_compile backend/server.py
git add backend/server.py
git commit -m "Cache guest family collection responses" >/tmp/pccommit.log 2>&1 || true
cat /tmp/pccommit.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
pkill -f 'uvicorn server:app' || true
