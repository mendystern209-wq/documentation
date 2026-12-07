set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/authlockfix.py -o /tmp/al.py
python3 /tmp/al.py
python3 -m py_compile backend/auth.py
git add backend/auth.py
git commit -m "Keep legacy test admin locked" >/tmp/alcommit.log 2>&1 || true
cat /tmp/alcommit.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
pkill -f 'uvicorn server:app' || true
