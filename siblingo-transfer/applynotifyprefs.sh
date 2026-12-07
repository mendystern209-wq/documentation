set -e
cd /app
curl -s -o /tmp/notifyprefs.py https://raw.githubusercontent.com/mendystern209-wq/documentation/deb7bce9608014e3c1cdd7cacd26f0951a10a41d/siblingo-transfer/notifyprefs.py
python3 /tmp/notifyprefs.py
python3 -m py_compile backend/server.py
git add backend/server.py
git commit -m 'Validate notification contact preferences' || true
git --no-pager log -1 --oneline
