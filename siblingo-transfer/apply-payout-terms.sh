set -e
cd /app
base=https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer
curl -LfsS "$base/community.py" -o backend/community.py
curl -LfsS "$base/ContributorStudio.jsx" -o frontend/src/pages/ContributorStudio.jsx
cd frontend
yarn build >/tmp/payoutbuild.log 2>&1 || { tail -80 /tmp/payoutbuild.log; exit 1; }
cd /app
git add backend/community.py frontend/src/pages/ContributorStudio.jsx
git commit -m "Add secure stylist payout setup" >/tmp/payoutcommit.log 2>&1 || true
cat /tmp/payoutcommit.log | tail -6
echo "COMMIT $(git rev-parse --short HEAD)"
tail -4 /tmp/payoutbuild.log
