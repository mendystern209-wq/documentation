set -e
cd /app
for f in ContributorStudio.jsx ContributorProfile.jsx; do curl -LfsS "https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/$f" -o "frontend/src/pages/$f"; done
rm -f frontend/public/__ContributorProfile.txt frontend/public/__ContributorStudio.txt frontend/public/__LookPage.txt
cd frontend
yarn build >/tmp/sharebuild.log 2>&1 || { tail -70 /tmp/sharebuild.log; exit 1; }
cd /app
git add frontend/src/pages/ContributorStudio.jsx frontend/src/pages/ContributorProfile.jsx
git commit -m "Add boutique social sharing" >/tmp/sharecommit.log 2>&1 || true
cat /tmp/sharecommit.log | tail -5
echo "COMMIT $(git rev-parse --short HEAD)"
tail -4 /tmp/sharebuild.log
