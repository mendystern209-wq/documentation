set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/14e921345e8e985a6aee1fea65e95b718918479d/siblingo-transfer/server.py -o backend/server.py
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/ccd0e08f3ca7fee9572416d95f60733a972b910e/siblingo-transfer/ItemSizeSearch.jsx -o frontend/src/pages/ItemSizeSearch.jsx
rm -f frontend/public/__server_current.py
cd frontend
yarn build >/tmp/sizefixbuild.log 2>&1 || { tail -80 /tmp/sizefixbuild.log; exit 1; }
cd /app
git add backend/server.py frontend/src/pages/ItemSizeSearch.jsx
git commit -m "Canonicalize searches and clarify exact sizes" >/tmp/sizefixcommit.log 2>&1 || true
pkill -f '[u]vicorn server:app' || true
cat /tmp/sizefixcommit.log | tail -4
echo "COMMIT $(git rev-parse --short HEAD)"
tail -5 /tmp/sizefixbuild.log
