"""One-shot migration: apply garment-evidence formalwear occasions to existing catalog docs.
Same rule as the patched ingest classifiers; future re-ingests stay consistent."""
import re, json, pymongo
rx = re.compile(r"\b((?<!swim )suit|blazer|tuxedo|gown|dress shirt|formal|occasion dress|party dress|velvet|satin|taffeta|dress pants|dressy)\b")
FORMAL = ["wedding_formal", "yom_tov", "shabbos", "weekday"]
mc = pymongo.MongoClient('mongodb://127.0.0.1:27019/?replicaSet=rs_preview')
dbx = mc['test_database']
out = {}
for coll in ('lulu_catalog_products', 'casual_catalog_products', 'chambray_catalog_products'):
    n = 0
    for doc in dbx[coll].find({'removed_from_store': {'$ne': True}}):
        ev = " ".join([str(doc.get('title') or ''), str(doc.get('category') or ''), str(doc.get('merchant_product_type') or ''), " ".join(doc.get('merchant_tags') or doc.get('tags') or [])]).lower()
        if not rx.search(ev):
            continue
        occs = list(doc.get('occasions') or [])
        if 'pajamas' in occs and len(occs) == 1:
            continue
        changed = False
        for o in FORMAL:
            if o not in occs:
                occs.append(o); changed = True
        if changed:
            dbx[coll].update_one({'_id': doc['_id']}, {'$set': {'occasions': occs}})
            n += 1
    out[coll] = n
import os
os.utime('/app/backend/lulu_catalog.py', None)
open('/app/frontend/public/retag_result.json', 'w').write(json.dumps(out))
print('RETAG', json.dumps(out))
