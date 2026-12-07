set -e
cd /app
curl -LfsS -o /tmp/authfix.py https://raw.githubusercontent.com/mendystern209-wq/documentation/COMMITSHA/siblingo-transfer/authfix.py
python3 /tmp/authfix.py
python3 -m py_compile backend/auth.py
git add backend/auth.py
git commit -m 'Secure owner admin access and remove trial wording' || true
git rev-parse HEAD
