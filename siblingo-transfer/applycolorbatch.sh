set -e
cd /app
base=https://raw.githubusercontent.com/mendystern209-wq/documentation/a22a6debe629ad3de688c44eeff6df0a2211c054/siblingo-transfer
curl -LfsS $base/colorvisual.py -o /tmp/cv.py
curl -LfsS $base/itemcolor.py -o /tmp/ic.py
curl -LfsS $base/itemcolorbackend.py -o /tmp/icb.py
python3 /tmp/cv.py
python3 /tmp/ic.py
python3 /tmp/icb.py
python3 -m py_compile backend/item_search.py
cd /app/frontend
yarn build >/tmp/colorbuild.log 2>&1
cd /app
git add backend/item_search.py frontend/src/components/FamilyFilterPanel.jsx frontend/src/pages/ItemSizeSearch.jsx frontend/src/pages/LuluCatalog.jsx
git commit -m "Blend neutral colors and add Find Me color filter" >/tmp/colorcommit.log 2>&1 || true
cat /tmp/colorcommit.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
pkill -f 'uvicorn server:app' || true
