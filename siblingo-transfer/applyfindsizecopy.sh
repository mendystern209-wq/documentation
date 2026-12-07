set -e
cd /app
curl -s -o /tmp/findsizecopy.py https://raw.githubusercontent.com/mendystern209-wq/documentation/32aed3ddf8b4d1371913e545cfb02b9c3d6fcd38/siblingo-transfer/findsizecopy.py
python3 /tmp/findsizecopy.py
cd frontend
npm run build
cd /app
git add frontend/src/pages/ItemSizeSearch.jsx
git commit -m 'Clarify exact merchant size labels' || true
git log -1 --oneline
