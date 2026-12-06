set -e
cd /app
for f in LuluCatalog.jsx CreateLook.jsx; do
  curl -LfsS "https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/$f" -o "frontend/src/pages/$f"
done
curl -LfsS "https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/community.py" -o backend/community.py
python3 -m py_compile backend/community.py
cd /app/frontend
yarn build >/tmp/colorbuild.log 2>&1 || { tail -80 /tmp/colorbuild.log; exit 1; }
cd /app
git add frontend/src/pages/LuluCatalog.jsx frontend/src/pages/CreateLook.jsx backend/community.py
git commit -m "Add color coordination and stylist terms" >/tmp/colorcommit.log 2>&1 || true
cat /tmp/colorcommit.log | tail -8
echo "COMMIT $(git rev-parse --short HEAD)"
tail -8 /tmp/colorbuild.log
