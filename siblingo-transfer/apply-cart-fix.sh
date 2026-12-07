set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/be7c5f657a610a0b6b674eb09880520cd3c3691c/siblingo-transfer/LuluCatalog.jsx -o frontend/src/pages/LuluCatalog.jsx
cd frontend
yarn build >/tmp/cartfixbuild.log 2>&1 || { tail -80 /tmp/cartfixbuild.log; exit 1; }
cd /app
git add frontend/src/pages/LuluCatalog.jsx
git commit -m "Make family cart easy to close" >/tmp/cartfixcommit.log 2>&1 || true
cat /tmp/cartfixcommit.log | tail -4
echo "COMMIT $(git rev-parse --short HEAD)"
tail -4 /tmp/cartfixbuild.log
