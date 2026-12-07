set -e
cd /app
curl -LfsS -o /tmp/viscolors.py https://raw.githubusercontent.com/mendystern209-wq/documentation/HASH/siblingo-transfer/viscolors.py
python3 /tmp/viscolors.py
cd /app/frontend
npm run build
cd /app
git add frontend/src/components/FamilyFilterPanel.jsx
git commit -m 'Show family color picker openly' || true
git rev-parse HEAD
