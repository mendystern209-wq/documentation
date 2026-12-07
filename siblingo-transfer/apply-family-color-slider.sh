set -e
cd /app
curl -LfsS https://raw.githubusercontent.com/mendystern209-wq/documentation/4b95ad3c71f3ebe1a67a35194e8e0c82ba5b5c5f/siblingo-transfer/FamilyFilterPanel.jsx -o frontend/src/components/FamilyFilterPanel.jsx
cd frontend
yarn build >/tmp/familycolorbuild.log 2>&1 || { tail -80 /tmp/familycolorbuild.log; exit 1; }
cd /app
git add frontend/src/components/FamilyFilterPanel.jsx
git commit -m "Add shade slider to family color picker" >/tmp/familycolorcommit.log 2>&1 || true
cat /tmp/familycolorcommit.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
tail -5 /tmp/familycolorbuild.log
