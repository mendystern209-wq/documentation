set -e
cd /app
BASE=https://raw.githubusercontent.com/mendystern209-wq/documentation/60c5c47185921d5b40a8ec18e6b936eefacba01e/siblingo-transfer
curl -LfsS "$BASE/FamilyFilterPanel.jsx" -o frontend/src/components/FamilyFilterPanel.jsx
curl -LfsS "$BASE/FamilyDeals.jsx" -o frontend/src/pages/FamilyDeals.jsx
curl -LfsS "$BASE/Footer.jsx" -o frontend/src/components/Footer.jsx
cd frontend
yarn build >/tmp/overnightuxbuild.log 2>&1 || { tail -100 /tmp/overnightuxbuild.log; exit 1; }
cd /app
git add frontend/src/components/FamilyFilterPanel.jsx frontend/src/pages/FamilyDeals.jsx frontend/src/components/Footer.jsx
git commit -m "Clarify family UX and contact actions" >/tmp/overnightuxcommit.log 2>&1 || true
cat /tmp/overnightuxcommit.log | tail -6
echo "COMMIT $(git rev-parse --short HEAD)"
tail -6 /tmp/overnightuxbuild.log
