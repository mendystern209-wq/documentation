set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/063a761b9a16c72aedd70cdfbd1b88bbfe343914/siblingo-transfer/itemcolormerchantpriority.py -o /tmp/icmp.py
python3 /tmp/icmp.py
python3 -m py_compile backend/item_search.py
git add backend/item_search.py
git commit -m "Prioritize merchant color evidence in item search" >/tmp/colormerchantcommit.log 2>&1 || true
cat /tmp/colormerchantcommit.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
pkill -f 'uvicorn server:app' || true
