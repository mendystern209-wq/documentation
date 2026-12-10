"""One-shot migration: fill empty departments on Casual sleepwear/at-home items.

Evidence rules (2026-12-10):
- The Casual Place navigation presents SLEEPWEAR as a top-level gender-neutral category,
  so ungendered pajamas/lounge pieces belong to both Boys and Girls.
- ROBES on the merchant site live in the girls-robes collection, and nightgowns are girls'
  garments by nature -> Girls.
- Baby month sizes (NB..24M) present -> Baby added; numeric sizes reaching 14+ -> Teens added
  (consistent with existing Lulu tagging: big-size items carry [Girls, Teens]).
Union-adds only; never removes existing departments. Skips docs that already have any.
"""
import re
from pymongo import MongoClient

BABY_RE = re.compile(r"^(nb|newborn|[0-9]{1,2}\s*m)$", re.I)
def numeric_size(v):
    m = re.match(r"^(\d{1,2})(?:\s*[/yY].*)?$", str(v).strip())
    return int(m.group(1)) if m else None

client = MongoClient("mongodb://127.0.0.1:27019/?replicaSet=rs_preview")
db = client["test_database"]
col = db["casual_catalog_products"]

GIRLS_ONLY_RE = re.compile(r"nightgown|nightie|robe|morning", re.I)
result = {"scanned": 0, "updated": 0, "examples": []}

for doc in col.find({"$or": [{"departments": {"$exists": False}}, {"departments": {"$size": 0}}]}):
    result["scanned"] += 1
    evidence = " ".join(str(doc.get(k) or "") for k in ("merchant_category", "category", "subtype", "section_world", "title"))
    base = ["Girls"] if GIRLS_ONLY_RE.search(evidence) else ["Boys", "Girls"]
    sizes = set()
    for v in doc.get("variants") or []:
        if isinstance(v, dict):
            sz = str(v.get("size") or v.get("title") or "").strip()
            if sz: sizes.add(sz)
    for sz in doc.get("matching_sizes") or []:
        sizes.add(str(sz).strip())
    depts = list(base)
    if any(BABY_RE.match(s) for s in sizes if s):
        if "Baby" not in depts: depts.append("Baby")
    if any((numeric_size(s) or 0) >= 14 for s in sizes):
        if "Teens" not in depts: depts.append("Teens")
    col.update_one({"_id": doc["_id"]}, {"$set": {"departments": depts, "departments_source": "retag_2026_12_10_merchant_sleepwear_neutral"}})
    result["updated"] += 1
    if len(result["examples"]) < 5:
        result["examples"].append({"handle": doc.get("handle"), "departments": depts})

# touch the catalog module so uvicorn reloads
import pathlib, os
p = pathlib.Path("/app/backend/lulu_catalog.py")
os.utime(p, None)
import json, datetime
out = pathlib.Path("/app/frontend/public/dep_retag_result.json")
out.write_text(json.dumps(result))
print(json.dumps(result))
