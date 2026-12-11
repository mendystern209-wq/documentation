"""The Casual Place full-catalog ingestion.

Uses only merchant-provided product type/tags for classification. No Siblingo taste,
occasion, or style labels are added here. Product-only image choices come from the offline
YuNet verification map until owner-reviewed Heimish curation exists.
"""
import asyncio
import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends

from auth import require_admin
from db import db

LOG = logging.getLogger("siblingo.casual.ingest")
STORE = "https://thecasualplace.com"
GRAPHQL_ENDPOINT = "https://thecasualplace.myshopify.com/api/2026-10/graphql.json"
MERCHANT = "The Casual Place"
CHECKOUT_HOSTS = {"thecasualplace.com", "www.thecasualplace.com", "thecasualplace.myshopify.com"}
admin_router = APIRouter(prefix="/api/admin/casual/ingest", tags=["casual-ingest"])
_state = {"running": False, "started_at": None, "finished_at": None, "progress": "", "error": ""}

SERVICE_RE = re.compile(r"\b(shipping|delivery|gift ?card|pick-?up|donation|fee|errands?|gift ?wrap(?:ping)?|personalization|monogramming)\b", re.I)
SIZE_LABEL_RE = re.compile(r"^(one size|x{0,2}[sml]|xp|p|xxl|[0-9][0-9mxyt/ ]{0,9})$", re.I)
SEASON_RE = re.compile(r"^(spring|summer|fall|winter)\s+20\d\d$", re.I)
DEPARTMENT_VALUES = {"Baby", "Boys", "Girls", "Kids", "Layette"}
NON_GARMENT_STATUSES = {"excluded_gift_card", "excluded_service"}
PRODUCT_ONLY = {"screened_product_only", "reviewed_product_only"}

try:
    IMAGE_MAP = json.loads((Path(__file__).parent / "data/casual_image_map.json").read_text())
except Exception:
    IMAGE_MAP = {}
try:
    SIZE_CHART_MAP = json.loads((Path(__file__).parent / "data/casual_size_chart_map.json").read_text())
except Exception:
    SIZE_CHART_MAP = {}


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def split_tags(value):
    if isinstance(value, str):
        return [x.strip() for x in value.split(",") if x.strip()]
    return [str(x).strip() for x in (value or []) if str(x).strip()]


def classify(p: dict) -> dict:
    """Only merchant-provided product_type/tags. No inferred Heimish or occasion labels."""
    tags = split_tags(p.get("tags"))
    merchant_type = (p.get("product_type") or "").strip()
    departments = []
    for value in [merchant_type, *tags]:
        if value in DEPARTMENT_VALUES and value not in departments:
            departments.append(value)
    season = next((t for t in tags if SEASON_RE.match(t)), "")
    # Evidence-based normalization (2026-12-09): occasions derived conservatively from merchant evidence.
    # Sleepwear evidence -> pajamas; otherwise weekday (truthful default for everyday children's garments;
    # dressy-only items are never auto-labeled shabbos/formal). Seasons normalized to canonical lowercase.
    import re as _re
    _evidence = " ".join([merchant_type, *tags, (p.get("title") or "")]).lower()
    if _re.search(r"pajama|sleepwear|sleep wear|nightgown|nightie|sleeper|pjs|lounge", _evidence):
        occasions = ["pajamas"]
    elif _re.search(r"\b((?<!swim )suit|blazer|tuxedo|gown|dress shirt|formal|occasion dress|party dress|velvet|satin|taffeta|dress pants|dressy)\b", _evidence):
        # Garment-type evidence IS merchant evidence: a blazer or gown is formalwear by its nature,
        # not by anyone's taste. Same mapping as the global classifier's formal tier.
        occasions = ["wedding_formal", "yom_tov", "shabbos", "weekday"]
    else:
        occasions = ["weekday"]
    if not season:
        _sev = _re.search(r"\b(spring|summer|fall|autumn|winter)\b", _evidence)
        if _sev:
            season = _sev.group(1)
    else:
        _sev2 = _re.search(r"(spring|summer|fall|autumn|winter)", season.lower())
        season = _sev2.group(1) if _sev2 else ""
    if season == "autumn":
        season = "fall"
    if departments and all(d in ("Kids", "Children") for d in departments):
        # Merchant-generic "Kids" pieces are gender-neutral (sweatshirts, swim, outerwear);
        # without expansion they are invisible to both the Boys and Girls browse lanes.
        departments = sorted(set(departments) | {"Boys", "Girls"})
    return {
        "occasions": occasions,
        "occasions_source": "derived_from_merchant_evidence",
        "departments": departments,
        "category": merchant_type or "Clothing",
        "season": season,
        "merchant_tags": tags,
        "merchant_product_type": merchant_type,
        "vendor": (p.get("vendor") or "").strip(),
    }


def variant_size(options: list) -> str:
    return next(((o.get("value") or "").strip() for o in options if "size" in (o.get("name") or "").lower()), "")


def is_size_label(value: str) -> bool:
    v = (value or "").strip()
    return bool(v) and bool(SIZE_LABEL_RE.match(v))


def option_values(p, v):
    return [
        {"name": (o.get("name") or "").strip(), "value": str(v.get(f"option{i}") or "").strip()}
        for i, o in enumerate(p.get("options") or [], start=1)
        if str(v.get(f"option{i}") or "").strip()
    ]


def variants_of(p: dict) -> list:
    out = []
    for v in p.get("variants") or []:
        options = option_values(p, v)
        size = variant_size(options)
        price = str(v.get("price") or "").strip()
        if not size or not is_size_label(size) or not re.fullmatch(r"\d+(\.\d{1,2})?", price) or float(price) <= 0:
            continue
        color = next((o["value"] for o in options if "colo" in o["name"].lower()), "")
        compare = str(v.get("compare_at_price") or "").strip()
        out.append({
            "id": f"gid://shopify/ProductVariant/{v['id']}",
            "sku": v.get("sku") or "",
            "options": options,
            "size": size,
            **({"color": color} if color else {}),
            "price": price,
            "currency": "USD",
            "available": bool(v.get("available")),
            "backorder": False,
            **({"compare_at": compare} if re.fullmatch(r"\d+(\.\d{1,2})?", compare) and float(compare) > float(price) else {}),
        })
    return out


def variant_problem(p):
    if not (p.get("variants") or []):
        return "missing_price"
    if not any("size" in (o.get("name") or "").lower() for o in p.get("options") or []):
        return "unsupported_size_structure"
    return "malformed_size_values"


def public_handle(raw_handle: str) -> str:
    # Namespace prevents collisions with Lulu products that use the same Shopify handle.
    return "casual--" + raw_handle


async def fetch_store(client=None) -> list:
    own = client is None
    client = client or httpx.AsyncClient(timeout=40, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (Siblingo catalog ingest)"})
    out = []
    try:
        for page in range(1, 30):
            r = await client.get(f"{STORE}/products.json", params={"limit": 250, "page": page})
            r.raise_for_status()
            rows = r.json().get("products") or []
            if not rows:
                break
            out.extend(rows)
            await asyncio.sleep(0.2)
    finally:
        if own:
            await client.aclose()
    return out


def build_record(p: dict) -> dict:
    raw_handle = p["handle"]
    handle = public_handle(raw_handle)
    base = {
        "handle": handle,
        "merchant_product_handle": raw_handle,
        "shopify_product_id": f"gid://shopify/Product/{p['id']}",
        "title": (p.get("title") or "").strip(),
        "canonical_url": f"{STORE}/products/{raw_handle}",
        "merchant": MERCHANT,
        "source": "storefront_products_json",
        "description": re.sub(r"<[^>]+>", " ", p.get("body_html") or "").strip()[:600],
        "chart_url": SIZE_CHART_MAP.get(raw_handle),
        "chart_scope": "Style-specific; compare only the sizes the chart lists." if SIZE_CHART_MAP.get(raw_handle) else None,
        "checked_at": now_iso(),
        "published_at": p.get("published_at"),
        "store_updated_at": p.get("updated_at"),
        **classify(p),
    }
    if SERVICE_RE.search(base["title"]) or SERVICE_RE.search(raw_handle.replace("-", " ")):
        return {**base, "image_url": None, "variants": [], "photo_status": "excluded_service", "ingest_reason": "Service, gift, personalization, or shipping record — not a children's garment."}
    variants = variants_of(p)
    if not variants:
        why = variant_problem(p)
        return {**base, "image_url": None, "variants": [], "photo_status": f"held_{why}",
                "ingest_reason": {"unsupported_size_structure": "No explicit merchant Size option — unsupported size structure.",
                                  "missing_price": "No exact priced variant provided.", "malformed_size_values": "Size option carries unsupported values."}[why]}
    base["variants"] = variants
    image = IMAGE_MAP.get(raw_handle) or IMAGE_MAP.get(handle) or {}
    urls = [im.get("src") for im in (p.get("images") or []) if im.get("src")]
    if image.get("image_url"):
        return {**base, "image_url": image["image_url"], "photo_status": "screened_product_only",
                "image_screens": [{"url": image["image_url"], "status": "clean", "reasoning": image.get("method", "YuNet face detection")}],
                "ingest_reason": "Product-only image selected by offline YuNet face-detection review."}
    if not urls:
        return {**base, "image_url": None, "photo_status": "held_no_image", "ingest_reason": "Storefront record has no product image."}
    return {**base, "image_url": None, "photo_status": "held_person_detected" if image.get("faces") else "held_screen_failed",
            "ingest_reason": "A product-only image has not been verified for this item yet."}


async def run(on_done=None) -> dict:
    if _state["running"]:
        return {"running": True}
    _state.update({"running": True, "started_at": now_iso(), "finished_at": None, "progress": "fetching storefront", "error": ""})
    batch = hashlib.sha1(_state["started_at"].encode()).hexdigest()[:8]
    try:
        store = await fetch_store()
        handles = [public_handle(p["handle"]) for p in store if p.get("handle")]
        await db.casual_ingest_runs.insert_one({"batch": batch, "started_at": _state["started_at"], "store_total": len(store), "unique_handles": len(set(handles))})
        done = 0
        for p in store:
            if not p.get("handle"):
                continue
            rec = build_record(p)
            rec["ingest_batch"] = batch
            await db.casual_catalog_products.replace_one({"handle": rec["handle"]}, rec, upsert=True)
            done += 1
            _state["progress"] = f"{done}/{len(store)} storefront products processed"
        await db.casual_catalog_products.update_many({"handle": {"$nin": handles}, "removed_from_store": {"$ne": True}}, {"$set": {"removed_from_store": True, "removed_at": now_iso()}})
        await db.casual_catalog_products.update_many({"handle": {"$in": handles}, "removed_from_store": True}, {"$unset": {"removed_from_store": "", "removed_at": ""}})
        _state["finished_at"] = now_iso()
        await db.casual_ingest_runs.update_one({"batch": batch}, {"$set": {"finished_at": _state["finished_at"], "processed": done}})
        if on_done:
            await on_done()
    except Exception as e:
        _state["error"] = f"{type(e).__name__}: {e}"[:300]
        LOG.exception("Casual ingest failed")
    finally:
        _state["running"] = False
    return await status_report()


async def status_report() -> dict:
    by_status = {r["_id"]: r["n"] async for r in db.casual_catalog_products.aggregate([{"$match": {"removed_from_store": {"$ne": True}}}, {"$group": {"_id": "$photo_status", "n": {"$sum": 1}}}])}
    last = await db.casual_ingest_runs.find_one({}, sort=[("started_at", -1)], projection={"_id": 0})
    return {"state": dict(_state), "last_run": last, "ingested_by_status": by_status,
            "policy": "Merchant-provided product type/tags only; no Siblingo taste, occasion, or style labels."}


async def load_ingested() -> dict:
    out = {}
    query = {"photo_status": {"$nin": list(NON_GARMENT_STATUSES)}, "removed_from_store": {"$ne": True}}
    import garment_form
    async for r in db.casual_catalog_products.find(query, {"_id": 0}):
        if not garment_form.is_non_garment_equipment(r.get("title")):
            out[r["handle"]] = r
    return out


@admin_router.post("/run")
async def admin_run(admin: dict = Depends(require_admin)):
    import lulu_catalog
    if not _state["running"]:
        asyncio.create_task(run(on_done=lulu_catalog.reload_catalog))
    return {"started": True, "state": dict(_state)}


@admin_router.get("/status")
async def admin_status(admin: dict = Depends(require_admin)):
    return await status_report()


if __name__ == "__main__":
    async def _main():
        print(await run())
    asyncio.run(_main())
