set -e
cd /app
base=https://raw.githubusercontent.com/mendystern209-wq/documentation/55e9d8a6ad12b80fbd664cb302cb6dfc5f9318d2/siblingo-transfer
curl -s -o /tmp/productmodal.py "$base/productmodal.py"
curl -s -o /tmp/notifyprefs.py "$base/notifyprefs.py"
curl -s -o /tmp/merchantname.py "$base/merchantname.py"
python3 /tmp/productmodal.py
python3 /tmp/notifyprefs.py
python3 /tmp/merchantname.py
python3 -m py_compile backend/server.py backend/item_search.py
cd frontend && yarn build
cd /app
git add frontend/src/pages/LuluCatalog.jsx backend/server.py backend/item_search.py
git commit -m 'Fix mobile product details and validation gaps' || true
git --no-pager log -1 --oneline
