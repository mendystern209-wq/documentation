"""Fix pass for retag_2026_12_10: recompute departments using category/subtype evidence FIRST.
The first pass trusted merchant_category (e.g. hoodies mislabeled 'Nightgown' by the merchant),
which wrongly tagged boys/girls-neutral pieces as girls-only. Only touches docs the first pass wrote."""
import re, json, pathlib, os
from pymongo import MongoClient

BABY_RE = re.compile(r"^(nb|newborn|[0-9]{1,2}\s*m)$", re.I)
GIRLS_RE = re.compile(r"nightgown|nightie|robe|gown|dress|jumper|blouse|skirt", re.I)
def numeric_size(v):
    m = re.match(r"^(\d{1,2})(?:\s*[/yY].*)?$", str(v).strip())
    return int(m.group(1)) if m else None

client = MongoClient("mongodb://127.0.0.1:27019/?replicaSet=rs_preview")
col = client["test_database"]["casual_catalog_products"]
result = {"rescanned": 0, "corrected": 0, "examples": []}

for doc in col.find({"departments_source": "retag_2026_12_10_merchant_sleepwear_neutral"}):
    result["rescanned"] += 1
    primary = " ".join(str(doc.get(k) or "") for k in ("category", "subtype", "section_world"))
    if GIRLS_RE.search(primary):
        base = ["Girls"]
    else:
        fallback = " ".join(str(doc.get(k) or "") for k in ("merchant_category", "title"))
        base = ["Girls"] if re.search(r"nightgown|nightie|\brobe|morning", fallback, re.I) and not re.search(r"hoodie|sweater|pajama|pj\b", primary, re.I) else ["Boys", "Girls"]
    sizes = set()
    for v in doc.get("variants") or []:
        if isinstance(v, dict):
            sz = str(v.get("size") or v.get("title") or "").strip()
            if sz: sizes.add(sz)
    for sz in doc.get("matching_sizes") or []:
        sizes.add(str(sz).strip())
    depts = list(base)
    if any(BABY_RE.match(s) for s in sizes if s) and "Baby" not in depts: depts.append("Baby")
    if any((numeric_size(s) or 0) >= 14 for s in sizes) and "Teens" not in depts: depts.append("Teens")
    if depts != doc.get("departments"):
        col.update_one({"_id": doc["_id"]}, {"$set": {"departments": depts, "departments_source": "retag_2026_12_10_fix2"}})
        result["corrected"] += 1
        if len(result["examples"]) < 5: result["examples"].append({"handle": doc.get("handle"), "departments": depts})

p = pathlib.Path("/app/backend/lulu_catalog.py"); os.utime(p, None)
pathlib.Path("/app/frontend/public/dep_retag_fix.json").write_text(json.dumps(result))
print(json.dumps(result))
