set -e
cd /app
curl -LfsS -o /tmp/authfix.py https://raw.githubusercontent.com/mendystern209-wq/documentation/35bcaf8ffeab20ea0cca03298f4c0db83999ee8f/siblingo-transfer/authfix.py
python3 /tmp/authfix.py
python3 -m py_compile backend/auth.py
git add backend/auth.py
git commit -m 'Secure owner admin access and remove trial wording' || true
git rev-parse HEAD
