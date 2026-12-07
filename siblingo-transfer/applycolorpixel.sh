set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/5db1071c887dbe5d14a849483b2171546db841dc/siblingo-transfer/itemcolorpixelveto.py -o /tmp/icp.py
python3 /tmp/icp.py
python3 -m py_compile backend/item_search.py
git add backend/item_search.py
git commit -m "Keep item color filters focused on primary colors" >/tmp/colorpixelcommit.log 2>&1 || true
cat /tmp/colorpixelcommit.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
pkill -f 'uvicorn server:app' || true
