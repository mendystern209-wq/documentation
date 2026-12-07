cd /app
echo PROCS
ps -ef | grep -E 'uvicorn|server.py' | grep -v grep || echo no_uvicorn
echo PORTS
(ss -ltnp 2>/dev/null || netstat -ltnp 2>/dev/null) | grep -E '8000|8001|8877' || true
echo CURL8001
curl -sS -m 3 -o - -w '\nHTTP%{http_code}\n' http://127.0.0.1:8001/api/lulu/catalog?limit=1 2>&1 | head -3
echo CURL8877
curl -sS -m 3 -o - -w '\nHTTP%{http_code}\n' http://127.0.0.1:8877/api/lulu/catalog?limit=1 2>&1 | head -3
echo LOGS
ls -lt /tmp/*log backend/*.log 2>/dev/null | head
echo ENV
cat backend/.env 2>/dev/null | sed 's/=.*/=hidden/' | head
