set -e
cd /app
curl -s -o /tmp/merchantname.py https://raw.githubusercontent.com/mendystern209-wq/documentation/dbfaefd93803255c9b16ce99e218db09d7a062a2/siblingo-transfer/merchantname.py
python3 /tmp/merchantname.py
python3 -m py_compile backend/item_search.py
git add backend/item_search.py
git commit -m 'Normalize Lulu merchant naming' || true
git --no-pager log -1 --oneline
