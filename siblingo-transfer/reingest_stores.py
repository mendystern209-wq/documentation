import json, subprocess, os
os.chdir('/app/backend')
out = {}
for mod, logname in (('casual_ingest','/tmp/ri_casual.log'), ('chambray_ingest','/tmp/ri_chambray.log')):
    r = subprocess.run(['/root/.venv/bin/python', mod + '.py'], capture_output=True, text=True, timeout=600)
    out[mod] = {'rc': r.returncode, 'tail': (r.stdout or '')[-300:] + (r.stderr or '')[-200:]}
# verify labels in mongo
import pymongo
mc = pymongo.MongoClient('mongodb://127.0.0.1:27019/?replicaSet=rs_preview')
dbx = mc['test_database']
for coll in ('casual_catalog_products','chambray_catalog_products'):
    tot = dbx[coll].count_documents({})
    withocc = dbx[coll].count_documents({'occasions.0': {'$exists': True}})
    paj = dbx[coll].count_documents({'occasions': 'pajamas'})
    wkd = dbx[coll].count_documents({'occasions': 'weekday'})
    winter = dbx[coll].count_documents({'season': 'winter'})
    summer = dbx[coll].count_documents({'season': 'summer'})
    noseason = dbx[coll].count_documents({'season': {'$in': ['', None]}})
    out[coll] = {'total': tot, 'with_occasions': withocc, 'pajamas': paj, 'weekday': wkd, 'winter': winter, 'summer': summer, 'no_season': noseason}
os.utime('/app/backend/lulu_catalog.py', None)
open('/app/frontend/public/reingest_result.json','w').write(json.dumps(out, indent=1, default=str))
print('done')
