set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/socialpolish.py -o /tmp/sp.py
python3 /tmp/sp.py
git add backend/community.py
git commit -m "Polish boutique sharing and payout errors" >/tmp/spcommit.log 2>&1 || true
cat /tmp/spcommit.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
pkill -f 'uvicorn server:app' || true
