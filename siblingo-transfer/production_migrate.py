"""Production post-publish migration bundle (2026-12-10).

Runs on the PRODUCTION server after republish. Reads MONGO_URL/DB_NAME from /app/backend/.env
so it works in any environment. Steps:
1. department retag (Casual sleepwear/at-home) — rules ported from department_retag.py + fix
2. formalwear occasion retag — same evidence rules as casual_ingest classify()
3. Kids/Children-only department expansion to include Boys+Girls
4. stylist_family.sync() against production catalogs (builds wedding_formal collections)

Idempotent: union-adds only, never removes tags.
"""
import os, re, json, sys
from pathlib import Path

env = {}
for line in Path("/app/backend/.env").read_text().splitlines():
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")

MONGO_URL = env.get("MONGO_URL", "mongodb://127.0.0.1:27019/?replicaSet=rs_preview")
DB_NAME = env.get("DB_NAME", "test_database")

from pymongo import MongoClient
c = MongoClient(MONGO_URL)[DB_NAME]

report = {}

GIRLS_RE = re.compile(r"nightgown|nightie|robe|gown|dress|jumper|blouse|skirt", re.I)
BABY_RE = re.compile(r"^(nb|newborn|[0-9]{1,2}\s*m)$", re.I)
FORMAL_RE = re.compile(r"\b((?<!swim )suit|blazer|tuxedo|gown|dress shirt|formal|occasion dress|party dress|velvet|satin|taffeta|dress pants|dressy)\b", re.I)
CATALOGS = ("casual_catalog_products", "lulu_catalog_products", "chambray_catalog_products")

# --- steps 1+2+3 in one pass over catalog docs ---
for coll in CATALOGS:
    stats = {"dept_filled": 0, "formal_tagged": 0, "kids_expanded": 0}
    for p in c[coll].find({"removed_from_store": {"$ne": True}}):
        upd = {}
        ds = list(p.get("departments") or [])
        # step 3: Kids/Children expansion
        if ds and all(d in ("Kids", "Children") for d in ds):
            ds = sorted(set(ds) | {"Boys", "Girls"})
            upd["departments"] = ds
            stats["kids_expanded"] += 1
        # step 1: empty departments evidence fill (Casual-style rules)
        if not ds:
            primary = " ".join(str(p.get(k) or "") for k in ("category", "merchant_product_type", "title"))
            base = ["Girls"] if GIRLS_RE.search(primary) else ["Boys", "Girls"]
            sizes = [str(v.get("size") or "") for v in (p.get("variants") or [])]
            if any(BABY_RE.match(s.strip()) for s in sizes):
                base.append("Baby")
            if any(s.strip().isdigit() and int(s.strip()) >= 14 for s in sizes if s.strip().isdigit()):
                base.append("Teens")
            upd["departments"] = sorted(set(base))
            stats["dept_filled"] += 1
        # step 2: formalwear occasion tagging
        occs = list(p.get("occasions") or [])
        if "wedding_formal" not in occs:
            evidence = " ".join([str(p.get("merchant_product_type") or ""), " ".join(str(t) for t in (p.get("merchant_tags") or [])), str(p.get("title") or "")])
            if FORMAL_RE.search(evidence):
                occs = sorted(set(occs) | {"wedding_formal", "yom_tov", "shabbos", "weekday"})
                upd["occasions"] = occs
                stats["formal_tagged"] += 1
        if upd:
            upd["migration"] = "production_migrate_2026_12_10"
            c[coll].update_one({"_id": p["_id"]}, {"$set": upd})
    report[coll] = stats

# --- step 4: stylist sync ---
sys.path.insert(0, "/app/backend")
os.environ["MONGO_URL"] = MONGO_URL
os.environ.setdefault("DB_NAME", DB_NAME)
shoppable = {}
for coll in CATALOGS:
    for p in c[coll].find({"removed_from_store": {"$ne": True}}):
        if p.get("handle"):
            shoppable[p["handle"]] = dict(p)

import asyncio
import stylist_family as sf
from db import db

async def main():
    rep = await sf.sync(shoppable)
    wf = await db.collections.count_documents({"occasions": "wedding_formal", "hidden": {"$ne": True}})
    report["stylist_sync"] = rep
    report["wf_collections_after"] = wf
    open("/app/frontend/public/production_migrate_report.json", "w").write(json.dumps(report, default=str))
    print("MIGRATION DONE", json.dumps(report, default=str)[:400])

asyncio.run(main())
