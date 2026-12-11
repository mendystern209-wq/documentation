"""Trusted-Heimish (Lulu) broad ingestion. Lulu is a trusted local store, so its listings are NOT put through the
global-brand item-by-item human modesty review. Only factual technical gates apply: exact storefront product + canonical
URL, numeric USD prices per exact variant, size variants, and a screened product-only image (no person visible).
Every excluded/held product is counted with its reason; nothing is silently dropped."""
import asyncio
import hashlib
import logging
import os
import re
from datetime import datetime, timezone

import httpx
from fastapi import APIRouter, Depends

import ai as ai_mod
from auth import require_admin
from db import db

LOG = logging.getLogger("siblingo.lulu.ingest")
STORE = "https://www.lulukidsclothing.com"
MERCHANT = "Lulu Kids Clothing"
admin_router = APIRouter(prefix="/api/admin/lulu/ingest", tags=["lulu-ingest"])
_state = {"running": False, "started_at": None, "finished_at": None, "progress": "", "error": ""}

TIER_OCCASIONS = {"week": ["weekday", "school"], "better": ["shabbos", "yom_tov"], "robe": ["at_home"], "robes": ["at_home"],
                  "lounge": ["at_home"], "loungewear": ["at_home"]}  # "basics" is a merchandising tier, not an occasion
TAG_RE = re.compile(r"^([ws])(20\d\d)(week|better|robes?|loungewear|lounge|basics?|swimwear)?(.*)$", re.I)
DEPT_WORDS = (("baby", "Baby"), ("teen", "Teens"), ("girl", "Girls"), ("boy", "Boys"))
CATEGORY_WORDS = (("robe", "At home"), ("nightgown", "At home"), ("pajama", "At home"), ("lounge", "At home"), ("swim", "Swimwear"),
                  ("blazer", "Blazers"), ("jacket", "Outerwear"), ("coat", "Outerwear"), ("cardigan", "Cardigans"), ("sweater", "Sweaters"),
                  ("vest", "Vests"), ("dress", "Dresses"), ("jumper", "Jumpers"), ("skirt", "Skirts"), ("overall", "One pieces"),
                  ("romper", "One pieces"), ("bodysuit", "One pieces"), ("onesie", "One pieces"), ("legging", "Pants"), ("pants", "Pants"),
                  ("short", "Pants"), ("dicky", "Tops"), ("turtleneck", "Tops"), ("set", "Sets"), ("polo", "Tops"), ("shirt", "Tops"), ("tee", "Tops"), ("top", "Tops"), ("blouse", "Tops"))
OUT_OF_SCOPE_CATEGORIES = set()  # swimwear is clothing; only non-garment service/gift records are excluded
SERVICE_RE = re.compile(r"\b(shipping|delivery|gift ?card|pick-?up|donation|fee|errands?)\b", re.I)
# Exact merchant size labels only: numeric/age/month combos (9/10, 3/3X, 24m/2, 6m/9m) or the alpha ladder (XXS…XXL, P/XP, One Size).
SIZE_LABEL_RE = re.compile(r"^(one size|x{0,2}[sml]|xp|p|xxl|[0-9][0-9mxt/ ]{0,9})$", re.I)


# Merchant typos in month-range labels, corrected only where the intended label is unambiguous from the merchant's own
# size ladder (6M/9M · 12M/18M · 24M/2 · 3/3X …). The raw label is kept on the variant as merchant_size_label.
SIZE_LABEL_CORRECTIONS = {"12m/8m": "12M/18M"}  # 12M/8M sits between 6M/9M and 24M/2 on the storefront ladder; an upper bound below the lower is impossible
_MONTHS_SPLIT_M = re.compile(r"^(\d+)m(\d+)/m$", re.I)   # 6M9/M → 6M/9M
_MONTHS_NO_UNIT = re.compile(r"^(\d+)m/(\d+)$", re.I)    # 12M/18 → 12M/18M (upper bound larger than lower; '24M/2' = 24 months / size 2 stays)


def display_size(value: str) -> str:
    v = (value or "").strip()
    key = v.casefold()
    if key in SIZE_LABEL_CORRECTIONS:
        return SIZE_LABEL_CORRECTIONS[key]
    if m := _MONTHS_SPLIT_M.match(v):
        return f"{m.group(1)}M/{m.group(2)}M"
    if (m := _MONTHS_NO_UNIT.match(v)) and int(m.group(2)) > int(m.group(1)):
        return f"{m.group(1)}M/{m.group(2)}M"
    return v.upper() if re.fullmatch(r"[0-9][0-9mxt/ ]{0,9}", v, re.I) else v  # casing only (12m/18m → 12M/18M); letters/One Size untouched


def is_size_label(value: str) -> bool:
    v = (value or "").strip()
    return bool(v) and bool(SIZE_LABEL_RE.match(v)) and any(ch.isdigit() for ch in v) or bool(v) and v.casefold() in {"one size", "xxs", "xs", "s", "m", "l", "xl", "xxl", "p", "xp"}


def size_option_index(p: dict):
    """Index of the merchant's explicit Size option ('Size', 'Dress Size', 'Pants Size', 'Size Tops'); None when the product has no size structure."""
    return next((i for i, o in enumerate(p.get("options") or []) if "size" in (o.get("name") or "").lower()), None)


def variant_size(options: list) -> str:
    """Exact Size option value only — other options (colour…) are never concatenated into the size."""
    return next(((o.get("value") or "").strip() for o in options if "size" in (o.get("name") or "").lower()), "")
PRODUCT_ONLY = {"reviewed_product_only", "screened_product_only"}
NON_GARMENT_STATUSES = {"excluded_gift_card", "excluded_service"}


def now_iso():
    return datetime.now(timezone.utc).isoformat()


async def fetch_store(client=None) -> list:
    """Every published storefront product (public products.json, 250 per page until an empty page)."""
    own = client is None
    client = client or httpx.AsyncClient(timeout=40, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (Siblingo catalog ingest)"})
    out = []
    try:
        for page in range(1, 60):
            r = await client.get(f"{STORE}/products.json", params={"limit": 250, "page": page})
            r.raise_for_status()
            rows = r.json().get("products") or []
            if not rows:
                break
            out.extend(rows)
    finally:
        if own:
            await client.aclose()
    return out


def classify(p: dict) -> dict:
    """Departments / occasions / category / season from the merchant's own tags and title — curation, never a sizing claim."""
    depts, occs, seasons, facets = set(), [], set(), []
    for t in p.get("tags") or []:
        m = TAG_RE.match(t.strip())
        if not m:
            continue
        letter, year, tier, rest = m.group(1).lower(), m.group(2), (m.group(3) or "").lower(), (m.group(4) or "").lower()
        seasons.add((year, "winter" if letter == "w" else "summer"))
        for o in TIER_OCCASIONS.get(tier, []):
            if o not in occs:
                occs.append(o)
        if tier == "swimwear":
            facets.append("swim")
        for word, dept in DEPT_WORDS:
            if word in rest:
                depts.add(dept)
        if rest:
            facets.append(rest)
    title = (p.get("title") or "").lower()
    category = next((c for w, c in CATEGORY_WORDS if w in title), "") or next((c for w, c in CATEGORY_WORDS if any(w in f for f in facets)), "Other")
    import re as _re
    if _re.search(r"\b((?<!swim )suit|blazer|tuxedo|gown|dress shirt|formal|occasion dress|party dress|velvet|satin|taffeta|dress pants|dressy)\b", " ".join([title, *facets])):
        # Garment-type evidence IS merchant evidence: a blazer or gown is formalwear by its nature.
        for _o in ("wedding_formal", "yom_tov", "shabbos", "weekday"):
            if _o not in occs:
                occs.append(_o)
    if not occs:
        occs = ["layering"] if category in ("Outerwear", "Cardigans", "Vests", "Blazers") else ["weekday"]
    if category == "At home" and occs == ["weekday"]:
        occs = ["at_home"]
    latest = max(seasons, default=None)
    depts_out = sorted(depts) or ["Children"]
    if all(d in ("Kids", "Children") for d in depts_out):
        # Merchant-generic pieces are gender-neutral; without expansion they vanish from both gender lanes.
        depts_out = sorted(set(depts_out) | {"Boys", "Girls"})
    return {"departments": depts_out, "occasions": occs, "category": category,
            "season": latest[1] if latest else "", "season_year": latest[0] if latest else "",
            "occasion_basis": "Siblingo curation from merchant season/week/better/robe tags and garment type; not a sizing claim."}


def variants_of(p: dict) -> list:
    """Exact variants: size = the merchant's Size option only; colour kept separately. Empty when the product has no
    size structure or any price/size value is not usable (the caller records the reason)."""
    if size_option_index(p) is None:
        return []
    out = []
    for v in p.get("variants") or []:
        price = str(v.get("price") or "")
        if not re.fullmatch(r"\d+(\.\d{1,2})?", price) or float(price) <= 0:
            return []  # price must be an exact positive decimal amount; zero is missing evidence, never free clothing
        options = [{"name": o["name"], "value": v.get(f"option{i + 1}") or ""} for i, o in enumerate(p.get("options") or [])]
        size = variant_size(options)
        if not is_size_label(size):
            return []  # store-location / service / malformed values are never sizes
        color = next(((o["value"] or "").strip() for o in options if "colo" in (o["name"] or "").lower()), "")
        out.append({"id": f"gid://shopify/ProductVariant/{v['id']}", "sku": v.get("sku") or "", "options": options, "size": size, **({"color": color} if color else {}),
                    "price": price, "compare_at_price": v.get("compare_at_price"), "currency": "USD",
                    "available": bool(v.get("available")), "backorder": False})
    return out


def variant_problem(p: dict) -> str:
    """Why variants_of() returned nothing — one factual reason per product."""
    if size_option_index(p) is None:
        return "unsupported_size_structure"
    if any(not re.fullmatch(r"\d+(\.\d{1,2})?", str(v.get("price") or "")) or float(v.get("price") or 0) <= 0 for v in p.get("variants") or []):
        return "missing_price"
    return "malformed_size_values"


def _image_order(images: list) -> list:
    urls = [i.get("src") for i in images if i.get("src")]
    flat = [u for u in urls if re.search(r"[-_]F(?:[-_].*)?\.(?:jpg|jpeg|png|webp)$", u.split("?")[0], re.I)]
    return flat + [u for u in urls if u not in flat]


def _url_key(url: str) -> str:
    return hashlib.sha256(url.split("?")[0].encode()).hexdigest()


async def screen_image(url: str, client: httpx.AsyncClient) -> dict:
    """Automatic product-only screen (same vision analysis the review queue uses). Cached per image; never guessed from the filename."""
    key = _url_key(url)
    hit = await db.lulu_image_screens.find_one({"_id": key})
    if hit and hit.get("status") in ("clean", "person"):
        return hit
    rec = {"_id": key, "url": url.split("?")[0], "status": "error", "has_person": None, "reasoning": "", "at": now_iso()}
    try:
        r = await client.get(url, params={"width": 800})
        if r.status_code >= 400 or not r.content:
            raise RuntimeError(f"status {r.status_code}")
        ctype = (r.headers.get("content-type") or "image/jpeg").split(";")[0].strip()
        data = await ai_mod.analyze_image_person_modesty(r.content, ctype if "image" in ctype else "image/jpeg")
        has_person = bool(data.get("has_person"))
        rec.update({"status": "person" if has_person else "clean", "has_person": has_person, "reasoning": str(data.get("reasoning") or "")[:300],
                    "sha256": hashlib.sha256(r.content).hexdigest()})
    except Exception as e:  # noqa: BLE001
        rec["reasoning"] = f"screen failed: {type(e).__name__}"
    await db.lulu_image_screens.replace_one({"_id": key}, rec, upsert=True)
    return rec


async def build_record(p: dict, client: httpx.AsyncClient, max_images: int = 3) -> dict:
    handle = p["handle"]
    base = {"handle": handle, "shopify_product_id": f"gid://shopify/Product/{p['id']}", "title": (p.get("title") or "").strip(),
            "canonical_url": f"{STORE}/products/{handle}", "merchant": MERCHANT, "source": "storefront_products_json",
            "description": re.sub(r"<[^>]+>", " ", p.get("body_html") or "").strip()[:600], "chart_url": None, "chart_scope": None,
            "checked_at": now_iso(), "published_at": p.get("published_at"), "store_updated_at": p.get("updated_at"), **classify(p)}
    if (p.get("product_type") or "").lower() == "gift cards" or "gift card" in base["title"].lower():
        return {**base, "image_url": None, "variants": [], "photo_status": "excluded_gift_card", "ingest_reason": "Gift card — not a garment."}
    if SERVICE_RE.search(base["title"]) or SERVICE_RE.search(handle.replace("-", " ")):
        return {**base, "image_url": None, "variants": [], "photo_status": "excluded_service", "ingest_reason": "Shipping / delivery / service record — not a children's garment."}
    if base["category"] in OUT_OF_SCOPE_CATEGORIES:
        return {**base, "image_url": None, "variants": variants_of(p), "photo_status": "excluded_out_of_scope", "ingest_reason": f"{base['category']} is outside the clothing-matching catalog scope."}
    variants = variants_of(p)
    if not variants:
        why = variant_problem(p)
        return {**base, "image_url": None, "variants": [], "photo_status": f"held_{why}",
                "ingest_reason": {"unsupported_size_structure": "No explicit merchant Size option (one-off 'Title'/'Style' record) — unsupported size structure.",
                                  "missing_price": "A variant has no exact price.", "malformed_size_values": "Size option carries non-size values (e.g. store locations)."}[why]}
    base["variants"] = variants
    urls = _image_order(p.get("images") or [])
    if not urls:
        return {**base, "image_url": None, "photo_status": "held_no_image", "ingest_reason": "Storefront record has no product image."}
    screens = []
    for url in urls[:max_images]:
        s = await screen_image(url, client)
        screens.append({"url": s["url"], "status": s["status"], "reasoning": s.get("reasoning", "")})
        if s["status"] == "clean":
            return {**base, "image_url": url, "photo_status": "screened_product_only", "photo_sha256": s.get("sha256"), "image_screens": screens,
                    "ingest_reason": "Product-only image confirmed by automatic screening."}
    if any(s["status"] == "person" for s in screens) and all(s["status"] != "error" for s in screens):
        return {**base, "image_url": None, "photo_status": "held_person_detected", "image_screens": screens, "ingest_reason": "Every screened image shows a person; no product-only image available."}
    return {**base, "image_url": None, "photo_status": "held_screen_failed", "image_screens": screens, "ingest_reason": "Automatic image screening failed; retry later."}


async def run(seed_handles: set, on_done=None, concurrency: int = 4) -> dict:
    """Ingest every storefront product not already covered by the human-reviewed seed. Idempotent (upsert by handle)."""
    if _state["running"]:
        return {"running": True}
    _state.update({"running": True, "started_at": now_iso(), "finished_at": None, "progress": "fetching storefront", "error": ""})
    batch = hashlib.sha1(_state["started_at"].encode()).hexdigest()[:8]
    try:
        async with httpx.AsyncClient(timeout=40, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (Siblingo catalog ingest)"}) as client:
            store = await fetch_store(client)
            handles = [p["handle"] for p in store]
            await db.lulu_ingest_runs.insert_one({"batch": batch, "started_at": _state["started_at"], "store_total": len(store), "unique_handles": len(set(handles)),
                                                  "seed_handles": len(seed_handles), "seed_missing_from_store": sorted(seed_handles - set(handles))})
            todo = [p for p in store if p["handle"] not in seed_handles]
            sem = asyncio.Semaphore(concurrency)
            done = 0

            async def one(p):
                nonlocal done
                async with sem:
                    rec = await build_record(p, client)
                    rec["ingest_batch"] = batch
                    await db.lulu_catalog_products.replace_one({"handle": rec["handle"]}, rec, upsert=True)
                    done += 1
                    _state["progress"] = f"{done}/{len(todo)} storefront products processed"
            await asyncio.gather(*(one(p) for p in todo))
            # storefront products that disappeared since the last run are marked, never deleted
            await db.lulu_catalog_products.update_many({"handle": {"$nin": handles}, "removed_from_store": {"$ne": True}}, {"$set": {"removed_from_store": True, "removed_at": now_iso()}})
            await db.lulu_catalog_products.update_many({"handle": {"$in": handles}, "removed_from_store": True}, {"$unset": {"removed_from_store": "", "removed_at": ""}})
        _state["finished_at"] = now_iso()
        await db.lulu_ingest_runs.update_one({"batch": batch}, {"$set": {"finished_at": _state["finished_at"], "processed": len(todo)}})
        if on_done:
            await on_done()
    except Exception as e:  # noqa: BLE001
        _state["error"] = f"{type(e).__name__}: {e}"[:300]
        LOG.exception("Lulu ingest failed")
    finally:
        _state["running"] = False
    return await status_report(seed_handles)


async def status_report(seed_handles: set) -> dict:
    by_status = {r["_id"]: r["n"] async for r in db.lulu_catalog_products.aggregate([{"$match": {"removed_from_store": {"$ne": True}}}, {"$group": {"_id": "$photo_status", "n": {"$sum": 1}}}])}
    reasons = {r["_id"]: r["n"] async for r in db.lulu_catalog_products.aggregate([{"$match": {"photo_status": {"$nin": list(PRODUCT_ONLY)}}}, {"$group": {"_id": "$ingest_reason", "n": {"$sum": 1}}}])}
    last = await db.lulu_ingest_runs.find_one({}, sort=[("started_at", -1)], projection={"_id": 0})
    screened = await db.lulu_image_screens.count_documents({})
    import lulu_catalog
    seed_public = sum(1 for h in seed_handles if h in lulu_catalog.SEED_PRODUCTS and lulu_catalog.SEED_PRODUCTS[h]["photo_status"] == "reviewed_product_only" and lulu_catalog.SEED_PRODUCTS[h].get("image_url"))
    accounting = {"storefront_products": (last or {}).get("store_total"), "unique_handles": (last or {}).get("unique_handles"),
                  "duplicates": ((last or {}).get("store_total") or 0) - ((last or {}).get("unique_handles") or 0),
                  "seed_reviewed_public": seed_public, "seed_held_no_image": len(seed_handles) - seed_public, "seed_missing_from_store": (last or {}).get("seed_missing_from_store") or [],
                  "ingested_eligible": by_status.get("screened_product_only", 0),
                  "excluded": {"gift_card": by_status.get("excluded_gift_card", 0), "service_or_shipping": by_status.get("excluded_service", 0),
                               "out_of_scope_swimwear": by_status.get("excluded_out_of_scope", 0), "no_product_only_image_person_visible": by_status.get("held_person_detected", 0),
                               "no_image": by_status.get("held_no_image", 0), "image_screen_failed": by_status.get("held_screen_failed", 0),
                               "unsupported_size_structure": by_status.get("held_unsupported_size_structure", 0), "missing_price": by_status.get("held_missing_price", 0),
                               "malformed_size_values": by_status.get("held_malformed_size_values", 0)}}
    import lulu_family
    fam_live = await db.collections.count_documents({"source": lulu_family.SOURCE, "hidden": {"$ne": True}})
    return {"state": dict(_state), "last_run": last, "seed_reviewed": len(seed_handles), "accounting": accounting, "family_collections_live": fam_live, "ingested_by_status": by_status, "exclusion_reasons": reasons,
            "images_screened": screened, "public_total": len(seed_handles) + sum(n for s, n in by_status.items() if s in PRODUCT_ONLY),
            "policy": "Trusted Heimish store: no item-by-item modesty review; factual gates only (exact product/URL, priced size variants, screened product-only image)."}


async def load_ingested(seed_handles: set) -> dict:
    """Browsable ingested garment records (seed handles always win).

    Incomplete merchant records stay visible as unavailable browsing entries rather than
    being silently dropped. Only true non-garment storefront records (shipping/service
    records, gift cards, and equipment such as towels/bags/pool toys) remain outside the clothing catalog."""
    out = {}
    query = {"photo_status": {"$nin": list(NON_GARMENT_STATUSES)}, "removed_from_store": {"$ne": True}}
    import garment_form
    async for r in db.lulu_catalog_products.find(query, {"_id": 0}):
        if r["handle"] not in seed_handles and not garment_form.is_non_garment_equipment(r.get("title")):
            out[r["handle"]] = r
    return out


def _seed_handles():
    import lulu_catalog
    return set(lulu_catalog.SEED_PRODUCTS)


@admin_router.post("/run")
async def admin_run(admin: dict = Depends(require_admin)):
    import lulu_catalog
    if not _state["running"]:
        asyncio.create_task(run(_seed_handles(), on_done=lulu_catalog.reload_catalog))
    return {"started": True, "state": dict(_state)}


@admin_router.get("/status")
async def admin_status(admin: dict = Depends(require_admin)):
    return await status_report(_seed_handles())


if __name__ == "__main__":
    import lulu_catalog

    async def _main():
        rep = await run(set(lulu_catalog.SEED_PRODUCTS), on_done=lulu_catalog.reload_catalog)
        print(rep)
    asyncio.run(_main())
