set -e
cd /app
curl -s -o /tmp/findsizecopy.py https://raw.githubusercontent.com/mendystern209-wq/documentation/COMMITSHA/siblingo-transfer/findsizecopy.py
python3 /tmp/findsizecopy.py
cd frontend
npm run build
cd /app
git add frontend/src/pages/ItemSizeSearch.jsx
git commit -m 'Clarify exact merchant size labels' || true
git log -1 --oneline
