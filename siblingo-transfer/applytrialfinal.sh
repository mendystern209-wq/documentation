set -e
cd /app
curl -s -o /tmp/trialfinal.py https://raw.githubusercontent.com/mendystern209-wq/documentation/cfe3f5e39c78d7ab34ceb1266f4a149ab793b03c/siblingo-transfer/trialfinal.py
python3 /tmp/trialfinal.py
python3 -m py_compile backend/auth.py
git add backend/auth.py
git commit -m 'Remove trial timestamps while free for all' || true
git log -1 --oneline
