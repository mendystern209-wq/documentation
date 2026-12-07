set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/400e10a148ea70cf35b917e70ab61c99d42f5801/siblingo-transfer/colorshortcutactive.py -o /tmp/csa.py
python3 /tmp/csa.py
cd /app/frontend
yarn build >/tmp/colorshortcutbuild.log 2>&1
cd /app
git add frontend/src/components/FamilyFilterPanel.jsx frontend/src/pages/LuluCatalog.jsx
git commit -m "Clarify active neutral color shortcuts" >/tmp/colorshortcutcommit.log 2>&1 || true
cat /tmp/colorshortcutcommit.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
