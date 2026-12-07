set -e
cd /app
curl -s -o /tmp/notifyprefs.py https://raw.githubusercontent.com/mendystern209-wq/documentation/COMMITSHA/siblingo-transfer/notifyprefs.py
python3 /tmp/notifyprefs.py
python3 -m py_compile backend/server.py
git add backend/server.py
git commit -m 'Validate notification contact preferences' || true
git --no-pager log -1 --oneline
