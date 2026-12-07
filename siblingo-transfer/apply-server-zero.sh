set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/3218dc203629094bc4683ccc65620fdd01e8bc5b/siblingo-transfer/server.py -o backend/server.py
python3 -m py_compile backend/server.py
git add backend/server.py
git commit -m "Explain missing exact sizes in zero results" >/tmp/serverzero.log 2>&1 || true
pkill -f '[u]vicorn server:app' || true
cat /tmp/serverzero.log | tail -4
echo "COMMIT $(git rev-parse --short HEAD)"
