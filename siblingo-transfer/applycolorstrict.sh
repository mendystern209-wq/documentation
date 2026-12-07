set -e
cd /app
base=https://raw.githubusercontent.com/mendystern209-wq/documentation/08bf63dcbf8bd7c981c35d0e0caa69a3011e3e56/siblingo-transfer
curl -LfsS $base/itemcolorstrict.py -o /tmp/ics.py
python3 /tmp/ics.py
python3 -m py_compile backend/item_search.py
cd /app/frontend
yarn build >/tmp/colorstrictbuild.log 2>&1
cd /app
git add backend/item_search.py frontend/src/components/FamilyFilterPanel.jsx frontend/src/pages/ItemSizeSearch.jsx
git commit -m "Use main color evidence in Find Me filters" >/tmp/colorstrictcommit.log 2>&1 || true
cat /tmp/colorstrictcommit.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
pkill -f 'uvicorn server:app' || true
