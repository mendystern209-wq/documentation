set -e
cd /app
curl -s -o /tmp/freelegal.py https://raw.githubusercontent.com/mendystern209-wq/documentation/f4245ca89f8184ce991694e06d8266edb8a40dcc/siblingo-transfer/freelegal.py
python3 /tmp/freelegal.py
cd frontend && yarn build
cd /app
git add frontend/src/pages/StaticPages.jsx
git commit -m 'Align legal copy with free service' || true
git --no-pager log -1 --oneline
