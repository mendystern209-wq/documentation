set -e
cd /app
curl -LfsS -o /tmp/childvalid.py https://raw.githubusercontent.com/mendystern209-wq/documentation/1046415aba4e3151eb07a073f7c8a4cf9c552c74/siblingo-transfer/childvalid.py
python3 /tmp/childvalid.py
python3 -m py_compile backend/server.py
git add backend/server.py
git commit -m 'Validate child profiles at save time' || true
git rev-parse HEAD
