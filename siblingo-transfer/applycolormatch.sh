set -e
cd /app
curl -s -o /tmp/colormatch.py https://raw.githubusercontent.com/mendystern209-wq/documentation/e9fcac8905a9e59826ea8a0407eb608c255e46fa/siblingo-transfer/colormatch.py
python3 /tmp/colormatch.py
python3 -m py_compile backend/server.py
git add backend/server.py
git commit -m 'Enforce selected colors in family matching' || true
git --no-pager log -1 --oneline
