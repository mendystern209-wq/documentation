set -e
cd /app
curl -LfsS "https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/LuluCatalog.jsx" -o frontend/src/pages/LuluCatalog.jsx
cd frontend
yarn build >/tmp/copybuild.log 2>&1 || { tail -80 /tmp/copybuild.log; exit 1; }
cd /app
git add frontend/src/pages/LuluCatalog.jsx
git commit -m "Add listing copy paste tray" >/tmp/copycommit.log 2>&1 || true
cat /tmp/copycommit.log | tail -6
echo "COMMIT $(git rev-parse --short HEAD)"
tail -5 /tmp/copybuild.log
