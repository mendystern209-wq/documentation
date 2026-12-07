set -e
cd /app
base=https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer
curl -LfsS "$base/community.py" -o backend/community.py
curl -LfsS "$base/ContributorStudio.jsx" -o frontend/src/pages/ContributorStudio.jsx
curl -LfsS "$base/ContributorProfile.jsx" -o frontend/src/pages/ContributorProfile.jsx
python - <<'PY'
from pathlib import Path
p=Path('frontend/src/components/community/Bits.jsx')
s=p.read_text()
s=s.replace('const base = window.location.origin;','const base = "https://siblingo.co";')
p.write_text(s)
p=Path('frontend/src/components/Seo.jsx')
s=p.read_text()
s=s.replace('`${window.location.origin}${img}`','`${SITE}${img}`')
s=s.replace('setMeta("name", "twitter:image", img);','setMeta("name", "twitter:image", img && !String(img).startsWith("http") ? `${SITE}${img}` : img);')
p.write_text(s)
PY
cd frontend
yarn build >/tmp/brandbuild.log 2>&1 || { tail -100 /tmp/brandbuild.log; exit 1; }
cd /app
git add backend/community.py frontend/src/pages/ContributorStudio.jsx frontend/src/pages/ContributorProfile.jsx frontend/src/components/community/Bits.jsx frontend/src/components/Seo.jsx
git commit -m "Use branded public share links" >/tmp/brandcommit.log 2>&1 || true
cat /tmp/brandcommit.log | tail -7
echo "COMMIT $(git rev-parse --short HEAD)"
grep -R "window.location.origin" -n frontend/src | head -30 || true
tail -4 /tmp/brandbuild.log
