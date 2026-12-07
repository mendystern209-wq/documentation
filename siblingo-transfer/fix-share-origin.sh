set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/community.py -o backend/community.py
git add backend/community.py
git commit -m "Never expose preview host in share links" >/tmp/sharefix.log 2>&1 || true
cat /tmp/sharefix.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
pkill -f 'uvicorn server:app' || true
