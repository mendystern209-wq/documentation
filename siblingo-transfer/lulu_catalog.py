"""Reviewed Lulu winter catalog, exact-variant refresh, and evidence-based commissions.

No customer records, inventory quantities, credentials, inferred sizing or automatic
earnings. Public checkout remains off until merchant agreement AND a merchant-side
order test have been recorded by the owner. Catalog browsing is independent.
"""
import functools
from fastapi.responses import JSONResponse
from fastapi.encoders import jsonable_encoder
import asyncio
import hashlib
import colorsys
import json
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, ConfigDict
from pymongo import UpdateOne

from auth import require_admin, get_optional_user
from db import db
import merchant_sizes

router = APIRouter(prefix="/api/lulu", tags=["lulu"])
admin_router = APIRouter(prefix="/api/admin/lulu", dependencies=[Depends(require_admin)])
LOG = logging.getLogger("siblingo.lulu")
LULU_ENDPOINT = "https://lulu-web-store.myshopify.com/api/2026-10/graphql.json"
ENDPOINT = LULU_ENDPOINT  # backwards-compatible name for the original Lulu integration
SEED = json.loads((Path(__file__).parent / "data/lulu_winter_reviewed.json").read_text())
SEED_PRODUCTS = {p["handle"]: p for p in SEED["products"]}  # human-reviewed winter export (kept verbatim)
PRODUCT_ONLY_STATUSES = {"reviewed_product_only", "screened_product_only"}


def money_cents(value):
    d = Decimal(str(value))
    if not d.is_finite() or d < 0 or d.as_tuple().exponent < -2:
        raise ValueError("Use a nonnegative amount with at most two decimal places")
    return int(d * 100)


def positive_price(value) -> bool:
    """A garment is purchasable only with a real positive merchant price; zero is missing evidence, never free clothing."""
    try:
        return money_cents(value) > 0
    except (ValueError, ArithmeticError):
        return False


PRODUCTS = dict(SEED_PRODUCTS)  # seed + broad trusted-Heimish ingestion (lulu_ingest), mutated in place by reload_catalog()
PUBLIC = dict(PRODUCTS)  # every browsable garment record, including incomplete entries shown as unavailable


def shopping_ready(p: dict) -> bool:
    return (p.get("photo_status") in PRODUCT_ONLY_STATUSES and bool(p.get("image_url"))
            and any(positive_price(v.get("price")) for v in p.get("variants") or []))


def availability_checkable(p: dict) -> bool:
    return bool(p.get("shopify_product_id") and any(positive_price(v.get("price")) for v in p.get("variants") or []))


ACCESSORY_CLASSES = ("finishing_piece", "accessory")
ACCESSORY_CATEGORIES = ("socks", "tights", "tights_socks", "hat", "hats", "cap", "caps", "shoes", "shoe socks", "footwear", "hair", "hair_accessory", "hair_accessories", "belt", "jewelry", "accessory", "accessories")
_accessory_rows_memo = {"at": 0.0, "rows": []}


def partner_departments(p: dict):
    """Navigation lanes only from explicit partner feed department/family-member fields."""
    values = list(p.get("departments") or [])
    if p.get("department"):
        values.append(p.get("department"))
    if p.get("family_member"):
        values.append(p.get("family_member"))
    out = []
    for value in values:
        key = str(value or "").strip().casefold()
        lane = {"baby": "Baby", "layette": "Baby", "boys": "Boys", "boy": "Boys", "girls": "Girls", "girl": "Girls",
                "teens": "Teens", "teen": "Teens", "kids": "Kids", "children": "Kids", "unisex": "Kids"}.get(key)
        if lane and lane not in out:
            out.append(lane)
    return out


def external_accessory_row(p: dict):
    """Public catalog shape for an owner-approved partner accessory backed by exact Impact/merchant feed rows."""
    variants = []
    by_sku = p.get("affiliate_urls_by_sku") or {}
    raw_variants = p.get("variants") or []
    single_variant_product_price = p.get("price") if len(raw_variants) == 1 else None
    single_variant_original_price = p.get("original_price") if len(raw_variants) == 1 else None
    for index, v in enumerate(raw_variants):
        size = str(v.get("size") or "One Size").strip()
        price_value = v.get("price") if v.get("price") not in (None, "") else single_variant_product_price
        try:
            cents = money_cents(price_value)
        except (ValueError, ArithmeticError):
            cents = 0
        if cents <= 0:
            continue
        sku = str(v.get("sku") or (p.get("sku") if len(raw_variants) == 1 else "") or "").strip()
        availability = v.get("availability") or (p.get("stock_by_size") or {}).get(size) or p.get("availability")
        original_price_value = v.get("original_price") if v.get("original_price") not in (None, "") else single_variant_original_price
        variants.append({
            "id": f"impact:{sku or p.get('id')}:{index}", "sku": sku, "size": size,
            "price": cents / 100, "available": availability == "in_stock",
            **({"original_price": money_cents(original_price_value) / 100} if original_price_value not in (None, "") else {}),
            "affiliate_url": v.get("affiliate_url") or by_sku.get(sku) or p.get("affiliate_url"),
            "availability_source": "partner_catalog",
        })
    if not variants:
        return None
    base = {
        "handle": p.get("id"), "title": p.get("name") or p.get("retailer_title") or "Accessory",
        "image_url": p.get("image"), "retailer": p.get("retailer") or p.get("merchant") or "PatPat",
        "merchant": p.get("merchant") or p.get("retailer") or "PatPat",
        "canonical_url": p.get("canonical_url"), "description": __import__("html").unescape(p.get("description") or ""),
        "category": p.get("category") or "accessories", "clothing_type": p.get("clothing_type") or p.get("category") or "accessories",
        "departments": partner_departments(p), "occasions": [], "season": "",
        "variants": variants,
    }
    row = apply_display_category(dict(base), {**p, "title": base["title"], "category": p.get("category") or "accessories", "clothing_type": base["clothing_type"]})
    if row.get("category") != "Accessories":
        row["category"] = "Accessories"
        row["section_world"] = "Accessories"
    if not row.get("subtype"):
        row["subtype"] = "other"
    row.update({
        "external_partner": True, "affiliate_network": p.get("affiliate_network") or "Impact",
        "shopping_ready": bool(row.get("image_url") and row.get("canonical_url") and any(v.get("affiliate_url") for v in variants)),
        "availability_checkable": True, "in_stock": any(v["available"] for v in variants),
        "merchant_limitation": "This partner accessory uses the latest official Impact/PatPat catalog evidence; final price and stock are confirmed by PatPat.",
        "photo_status": "approved_partner_product_photo", "source": p.get("source") or "impact_partner_catalog",
        "price_from": min(v["price"] for v in variants), "stock_verified": bool(p.get("stock_verified")),
        "last_verified": p.get("last_verified"), "color": p.get("color") or "", "colour_source": p.get("colour_source"),
        "affiliate_url": p.get("affiliate_url"), "affiliate_url_by_size": {v["size"]: v.get("affiliate_url") for v in variants if v.get("affiliate_url")},
    })
    try:
        import color_enrichment
        colors, details = color_enrichment.merged_details({**row, "handle": row["handle"]}, [])
        row["colors"] = colors
        row["color_details"] = details
    except Exception:
        row["colors"] = []
    return row


async def approved_accessory_rows():
    import time as _t
    if _t.monotonic() - _accessory_rows_memo["at"] < 60:
        return list(_accessory_rows_memo["rows"])
    q = {"approved": True, "owner_picked": True, "hidden": {"$ne": True}, "is_test": {"$ne": True}, "test_only": {"$ne": True},
         "image_approved": True, "price_verified": True, "link_verified": True,
         "status": {"$nin": ["draft", "archived", "rejected"]}, "review_status": {"$ne": "rejected"},
         "$or": [{"listing_class": {"$in": list(ACCESSORY_CLASSES)}}, {"category": {"$in": list(ACCESSORY_CATEGORIES)}}, {"clothing_type": {"$in": list(ACCESSORY_CATEGORIES)}}]}
    docs = await db.products.find(q, {"_id": 0}).to_list(200)
    rows = []
    for doc in docs:
        try:
            row = external_accessory_row(doc)
            if row:
                rows.append(row)
        except Exception:
            LOG.info("approved accessory skipped for catalog", exc_info=True)
    _accessory_rows_memo.update(at=_t.monotonic(), rows=rows)
    return list(rows)


SHOPPABLE = {h: p for h, p in PRODUCTS.items() if shopping_ready(p)}


def merchant_name(p: dict) -> str:
    return p.get("merchant") or "Lulu Kids Clothing"


def merchant_endpoint(p: dict) -> str:
    if merchant_name(p) == "The Casual Place":
        return "https://thecasualplace.myshopify.com/api/2026-10/graphql.json"
    if merchant_name(p) == "Chambray Kids":
        return "https://chambraykids.myshopify.com/api/2026-10/graphql.json"
    return LULU_ENDPOINT


def merchant_hosts(p: dict) -> set:
    if merchant_name(p) == "The Casual Place":
        return {"thecasualplace.com", "www.thecasualplace.com", "thecasualplace.myshopify.com"}
    if merchant_name(p) == "Chambray Kids":
        return {"chambraykids.com", "www.chambraykids.com", "chambraykids.myshopify.com"}
    return {"www.lulukidsclothing.com", "lulukidsclothing.com", "lulu-web-store.myshopify.com"}


def merchant_limitation(p: dict) -> str:
    merchant = merchant_name(p)
    status = p.get("photo_status") or ""
    if status == "held_person_detected":
        return "A product-only image is not available for this item, so Siblingo cannot verify it yet."
    if status == "held_missing_price" or (p.get("variants") and not any(positive_price(v.get("price")) for v in p.get("variants") or [])):
        return f"{merchant} does not provide an exact positive price for this item, so Siblingo cannot verify it for shopping."
    if status == "held_unsupported_size_structure":
        return f"{merchant} does not provide exact size options for this item."
    if status == "held_malformed_size_values":
        return f"{merchant} provides size values Siblingo cannot verify for this item."
    if not p.get("image_url"):
        return f"{merchant} does not provide a usable product-only image for this item."
    return f"{merchant} does not provide enough exact product information for Siblingo to check this item."


async def reload_catalog():
    """Seed records always win; ingested storefront records (screened product-only image, priced size variants) join them."""
    import lulu_ingest
    extra = await lulu_ingest.load_ingested(set(SEED_PRODUCTS))
    try:
        import casual_ingest
        casual_extra = await casual_ingest.load_ingested()
    except Exception as exc:
        casual_extra = {}
        LOG.warning("Casual catalog could not be loaded: %s", exc)
    try:
        import chambray_ingest
        chambray_extra = await chambray_ingest.load_ingested()
    except Exception as exc:
        chambray_extra = {}
        LOG.warning("Chambray catalog could not be loaded: %s", exc)
    PRODUCTS.clear()
    PRODUCTS.update(SEED_PRODUCTS)
    PRODUCTS.update(extra)
    PRODUCTS.update(casual_extra)
    PRODUCTS.update(chambray_extra)
    PUBLIC.clear()
    PUBLIC.update(PRODUCTS)
    SHOPPABLE.clear()
    SHOPPABLE.update({h: p for h, p in PRODUCTS.items() if shopping_ready(p)})
    if "_row_memo" in globals():
        _row_memo.clear()
    await load_curation()  # owner occasion/category labels applied on top of store-derived ones
    import color_enrichment
    try:
        await asyncio.wait_for(color_enrichment.load_into_products(SHOPPABLE), timeout=8)
    except Exception:
        pass
    LOG.info("Catalog loaded: lulu_seed=%s lulu_ingested=%s casual=%s public=%s curated=%s", len(SEED_PRODUCTS), len(extra), len(casual_extra), len(PUBLIC), len(CURATED))
    fam = None
    if os.environ.get("STARTUP_WRITES", "1").lower() not in {"0", "off", "false", "readonly"}:
        # Catalog tag migration (2026-12-11): incremental merchant ingest never reclassifies existing
        # products, so formalwear/dept rules added later never reach long-lived catalog docs. Re-derive
        # the tags in memory on every load — idempotent, union-adds only, same evidence rules as ingest.
        import re as _re_mig
        _formal_re = _re_mig.compile(r"\b((?<!swim )suit|blazer|tuxedo|gown|dress shirt|formal|occasion dress|party dress|velvet|satin|taffeta|dress pants|dressy)\b", _re_mig.I)
        _retagged = 0
        _kids_expanded = 0
        for _p in SHOPPABLE.values():
            _occs = list(_p.get("occasions") or [])
            if "wedding_formal" not in _occs:
                _ev = " ".join([str(_p.get("merchant_product_type") or ""), " ".join(str(t) for t in (_p.get("merchant_tags") or [])), str(_p.get("title") or "")]).lower()
                if "pajama" not in _ev and _formal_re.search(_ev):
                    for _add in ("wedding_formal", "yom_tov", "shabbos", "weekday"):
                        if _add not in _occs:
                            _occs.append(_add)
                    _p["occasions"] = _occs
                    _retagged += 1
            _ds = list(_p.get("departments") or [])
            if _ds and all(d in ("Kids", "Children") for d in _ds):
                _p["departments"] = sorted(set(_ds) | {"Boys", "Girls"})
                _kids_expanded += 1
        if _retagged or _kids_expanded:
            LOG.warning("catalog tag migration: formalwear_retagged=%s kids_expanded=%s", _retagged, _kids_expanded)
        import lulu_family
        fam = await lulu_family.sync(SHOPPABLE)  # truthful cross-department family candidates → ordinary matching
        import casual_family
        casual_fam = await casual_family.sync(SHOPPABLE)
        import casual_sleepwear
        casual_sleep = await casual_sleepwear.sync(SHOPPABLE)
        stylist_rep = None
        try:
            import stylist_family
            stylist_rep = await stylist_family.sync(SHOPPABLE)
        except Exception:  # noqa: BLE001
            LOG.exception("Stylist family sync failed")
        fam = {"lulu": fam, "casual": casual_fam, "casual_sleepwear": casual_sleep, "stylist": stylist_rep}
    return {"seed": len(SEED_PRODUCTS), "ingested": len(extra), "public": len(PUBLIC), "family": fam}
MERCHANT_BRAND = "Lulu Kids Clothing"
FRESH_FOR = timedelta(hours=26)
REFERRAL_DAYS = 30
_cache = {}
_locks = {}
_semaphore = asyncio.Semaphore(5)
_refreshing = False
_last_run = None
_last_errors = 0
AFTER_BULK_REFRESH_HOOK = None


def inventory_signature(result):
    """Comparable exact-variant price/compare-at/availability facts; no timestamps or object ordering noise."""
    if not result:
        return None
    if result.get("removed"):
        return ("removed",)
    rows = []
    for v in result.get("variants") or []:
        rows.append((str(v.get("id") or ""), str(v.get("sku") or ""), str(v.get("size") or ""), str(v.get("color") or ""),
                     str(v.get("price") or ""), str(v.get("compare_at") or ""), bool(v.get("available")), bool(v.get("backorder"))))
    return tuple(sorted(rows))


PRODUCT_QUERY = """query($handle:String!,$after:String) { product(handle:$handle) {
 id handle variants(first:150,after:$after) { nodes { id sku selectedOptions {name value}
 availableForSale currentlyNotInStock price {amount currencyCode} compareAtPrice {amount currencyCode} }
 pageInfo {hasNextPage endCursor} } } }"""
CART_MUTATION = """mutation($input:CartInput!) { cartCreate(input:$input) {
 cart { id checkoutUrl attributes {key value} lines(first:50) {nodes {quantity merchandise {... on ProductVariant {id price {amount currencyCode}}}}} }
 userErrors {field message code} warnings {code message} } }"""


def now():
    return datetime.now(timezone.utc)


def parse_time(value):
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError, TypeError):
        return None


def fresh(value):
    d = parse_time(value)
    return bool(d and timedelta(0) <= now() - d <= FRESH_FOR)


def commission_cents(net_cents, basis_points=1000):
    """Commission in cents from basis points. Default preserves the existing 10% Lulu/Casual-style agreement semantics."""
    return int((Decimal(net_cents) * Decimal(basis_points) / Decimal(10000)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


async def graphql(query, variables, endpoint=ENDPOINT):
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=25, follow_redirects=False) as cx:
                r = await cx.post(endpoint, json={"query": query, "variables": variables})
            r.raise_for_status()
            body = r.json()
            if body.get("errors"):
                raise ValueError("Shopify rejected the query")
            return body["data"]
        except (httpx.HTTPError, ValueError, KeyError):
            if attempt == 2:
                raise HTTPException(503, "The merchant could not be checked. Please try again.")
            await asyncio.sleep(0.5 * (attempt + 1))


async def persist_inventory(result):
    try:
        doc = dict(result)
        doc["_id"] = result["handle"]
        await db.merchant_inventory_cache.replace_one({"_id": result["handle"]}, doc, upsert=True)
    except Exception:  # noqa: BLE001
        LOG.exception("Inventory cache persistence failed for %s", result.get("handle"))


async def load_inventory_cache():
    async for doc in db.merchant_inventory_cache.find({}):
        handle = doc.pop("_id", None)
        if handle in PUBLIC:
            _cache[handle] = doc


async def refresh_one(handle, force=False):
    if handle not in PUBLIC:
        raise HTTPException(404, "Product unavailable")
    if not availability_checkable(PUBLIC[handle]):
        raise HTTPException(422, merchant_limitation(PUBLIC[handle]))
    lock = _locks.setdefault(handle, asyncio.Lock())
    async with lock:
        old = _cache.get(handle)
        if not force and old and now() - parse_time(old["checked_at"]) < timedelta(minutes=5):
            return old
        async with _semaphore:
            after, variants = None, []
            for _ in range(12):
                product_record = PUBLIC[handle]
                query_handle = product_record.get("merchant_product_handle", handle)
                body = await graphql(PRODUCT_QUERY, {"handle": query_handle, "after": after}, endpoint=merchant_endpoint(product_record))
                p = body.get("product")
                if not p:
                    result = {"handle": handle, "checked_at": now().isoformat(), "variants": [], "removed": True}
                    _cache[handle] = result
                    await persist_inventory(result)
                    return result
                if p["id"] != PUBLIC[handle]["shopify_product_id"] or p["handle"] != query_handle:
                    raise HTTPException(503, "Product identity needs review")
                for v in p["variants"]["nodes"]:
                    price = v["price"]
                    if price["currencyCode"] != "USD":
                        raise HTTPException(503, "Product currency needs review")
                    money_cents(price["amount"])
                    options = v["selectedOptions"]
                    import lulu_ingest
                    variants.append({"id": v["id"], "sku": v.get("sku", ""), "options": options,
                                     "size": lulu_ingest.variant_size(options),  # explicit Size option only — never other options concatenated
                                     **({"color": c} if (c := next(((o["value"] or "").strip() for o in options if "colo" in o["name"].lower()), "")) else {}),
                                     "price": price["amount"], "currency": "USD", "available": bool(v["availableForSale"] and not v["currentlyNotInStock"]),
                                     "backorder": bool(v["currentlyNotInStock"]),
                                     **({"compare_at": v["compareAtPrice"]["amount"]} if (v.get("compareAtPrice") or {}).get("amount") and v["compareAtPrice"].get("currencyCode") == "USD"
                                        and money_cents(v["compareAtPrice"]["amount"]) > money_cents(price["amount"]) else {})})
                page = p["variants"]["pageInfo"]
                if not page["hasNextPage"]:
                    break
                if not page["endCursor"] or page["endCursor"] == after:
                    raise HTTPException(503, "Variant pagination could not be verified")
                after = page["endCursor"]
            else:
                raise HTTPException(503, "Variant pagination exceeded safety limit")
            if len({v["id"] for v in variants}) != len(variants):
                raise HTTPException(503, "Duplicate variant identity")
            result = {"handle": handle, "checked_at": now().isoformat(), "variants": variants, "removed": False}
            _cache[handle] = result
            await persist_inventory(result)
            return result


CURATED = {}  # handle → owner-curated classification fields (occasions/season/category/departments), from lulu_curation_overrides
_CURATABLE = ("occasions", "season", "category", "departments")


def apply_curation(handle, fields):
    """Owner labels override store-derived labels for filters/matching; the store value is kept under store_<field>. Never blocks publication."""
    CURATED[handle] = dict(fields or {})
    for store in (PUBLIC, PRODUCTS):
        p = store.get(handle)
        if not p:
            continue
        for f in _CURATABLE:
            if fields.get(f) not in (None, "", []):
                p.setdefault(f"store_{f}", p.get(f))
                p[f] = fields[f]
                p.setdefault("curation_sources", {})[f] = "owner"


def clear_curation(handle):
    """Owner reset: drop curated labels and restore the store-derived values."""
    CURATED.pop(handle, None)
    for store in (PUBLIC, PRODUCTS):
        p = store.get(handle)
        if not p:
            continue
        for f in _CURATABLE:
            if f"store_{f}" in p:
                p[f] = p.pop(f"store_{f}")
        p.pop("curation_sources", None)


async def load_curation():
    global _curation_gen
    _curation_gen += 1
    async for ov in db.lulu_curation_overrides.find({}, {"_id": 0, "handle": 1, "fields": 1}):
        apply_curation(ov["handle"], ov.get("fields") or {})


def _display_variant(v: dict) -> dict:
    import lulu_ingest
    shown = lulu_ingest.display_size(v.get("size", ""))
    return {**v, "size": shown} | ({"merchant_size_label": v["size"]} if shown.casefold() != (v.get("size") or "").strip().casefold() else {})


def sale_summary(variants, verified):
    """Exact store markdown (compare-at > price on an in-stock, live-checked size). None when nothing verified."""
    if not verified:
        return None

    def real_markdown(v):
        try:
            return (v.get("available") is True and positive_price(v.get("price"))
                    and v.get("compare_at") is not None
                    and money_cents(v.get("compare_at")) > money_cents(v.get("price")))
        except (ValueError, ArithmeticError):
            return False

    on = [v for v in variants if real_markdown(v)]
    if not on:
        return None

    def detail(v):
        original = money_cents(v["compare_at"])
        current = money_cents(v["price"])
        return {"size": v.get("size"), "original_price": original / 100, "current_price": current / 100,
                "discount_amount": (original - current) / 100, "discount_percent": round((original - current) / original * 100, 1)}

    size_sales = [detail(v) for v in on if v.get("size")]
    best = max(on, key=lambda v: money_cents(v["compare_at"]) - money_cents(v["price"]))
    orig, cur = money_cents(best["compare_at"]), money_cents(best["price"])
    return {"original_price": orig / 100, "current_price": cur / 100, "discount_amount": (orig - cur) / 100,
            "discount_percent": round((orig - cur) / orig * 100, 1), "sizes": [v["size"] for v in on if v.get("size")],
            "size_sales": size_sales, "verified": "store_live_check"}


def verified_sales():
    out = []
    for handle, p in SHOPPABLE.items():
        inv = _cache.get(handle)
        if not inv or inv.get("removed"):
            continue
        sale = sale_summary([_display_variant(v) for v in (inv.get("variants") or [])], fresh(inv.get("checked_at")))
        if sale:
            pub = public_product(handle)
            out.append({k: pub.get(k) for k in ("handle", "title", "image_url", "canonical_url", "retailer", "departments", "category", "subtype", "section_world", "occasions", "season", "color", "colors", "color_details")} | {"sale": sale, "checked_at": inv.get("checked_at")})
    return {"items": sorted(out, key=lambda x: -x["sale"]["discount_percent"]), "checked": sum(1 for h in PUBLIC if fresh((_cache.get(h) or {}).get("checked_at"))), "total": len(PUBLIC), "refreshing": _refreshing, "last_refresh": _last_run}




def display_departments(values):
    """Shopper-facing department lanes; raw merchant demographic buckets remain in merchant evidence.
    Children/Kids are the same broad kids lane, and Layette is presented inside Baby to avoid duplicate
    confusing filter choices while Boys/Girls/Teens stay distinct."""
    out = []
    for value in values or []:
        raw = str(value or "").strip()
        key = raw.casefold()
        mapped = {"children": "Kids", "child": "Kids", "kids": "Kids", "layette": "Baby", "baby": "Baby"}.get(key, raw)
        if mapped and mapped not in out:
            out.append(mapped)
    return out


def display_season(value):
    """Shopper-facing broad season; merchant year-specific values such as fall 2025 collapse into fall."""
    raw = str(value or "").strip()
    key = raw.casefold()
    for season in ("spring", "summer", "fall", "winter"):
        if key == season or key.startswith(season + " "):
            return season
    return raw


def apply_display_category(row, source):
    """Use a canonical garment form derived from explicit merchant title/category evidence for filtering,
    while preserving the noisy/raw merchant category separately. Owner-curated category labels win."""
    raw = source.get("category") or row.get("category") or ""
    if raw:
        row.setdefault("merchant_category", raw)
    curated = (source.get("curation_sources") or {}).get("category") == "owner"
    import garment_form
    if not curated:
        row["category"] = garment_form.canonical_form(source.get("title") or row.get("title"), raw, source.get("clothing_type") or raw)
    row["subtype"] = garment_form.garment_subtype(source.get("title") or row.get("title"))
    row["section_world"] = garment_form.world_for_category(row.get("category"))
    return row

def public_product(handle):
    p = PUBLIC[handle]
    inventory = _cache.get(handle, p)
    verified = fresh(inventory.get("checked_at"))
    priced_source_variants = [v for v in inventory["variants"] if positive_price(v.get("price"))]
    variants = [_display_variant({**v, "available": v["available"] if verified else None}) for v in priced_source_variants]
    removed = inventory.get("removed", False)
    ready = shopping_ready(p) and not removed and bool(priced_source_variants)
    checkable = ready and availability_checkable(p) and not removed
    merchant = merchant_name(p)
    reason = None if ready else (f"{merchant} no longer provides this item." if removed else merchant_limitation(p))
    row_keys = ("handle", "title", "image_url", "chart_url", "chart_scope", "occasions", "departments", "category", "season", "description", "canonical_url")
    row = {k: p[k] for k in row_keys if k in p} | {"retailer": merchant, "curation_sources": p.get("curation_sources") or {}} | {
        "variants": variants, "checked_at": inventory.get("checked_at"), "stock_verified": verified,
        "removed": removed, "price_from": min((Decimal(v["price"]) for v in variants), default=None),
        "in_stock": any(v["available"] is True for v in variants), "currency": "USD", "sale": sale_summary(variants, verified),
        "shopping_ready": ready, "availability_checkable": checkable,
        "unavailable_reason": reason,
        "availability_label": "Available to check" if ready else "Not available"}
    row["merchant_departments"] = list(p.get("departments") or [])
    row["departments"] = display_departments(row.get("departments") or [])
    for key in ("color", "colors", "color_details", "merchant_tags", "merchant_product_type", "vendor"):
        if p.get(key):
            row[key] = p[key]
    return apply_display_category(row, p)


@functools.lru_cache(maxsize=4096)
def size_filter_key(value):
    """Match capitalization/spacing only (plus the merchant's own documented label typos); never equate different merchant sizes."""
    import lulu_ingest
    return lulu_ingest.display_size(value).strip().casefold()


def season_matches(wanted, actual):
    """Broad shopper seasons also cover merchant year-specific seasons such as fall 2025."""
    if not wanted:
        return True
    w = str(wanted).casefold().strip()
    a = str(actual or "").casefold().strip()
    return w == a or (w in {"spring", "summer", "fall", "winter"} and a.startswith(w + " "))


def size_keys(size_param: str) -> set:
    """Comma-separated exact merchant sizes chosen by the shopper (ORed). A merchant-printed component of a range label can match that same label; never converted, interpolated, or guessed."""
    return {size_filter_key(x) for x in (size_param or "").split(",") if x.strip()}


def size_filter_options(rows):
    import lulu_ingest
    labels = {size_filter_key(v["size"]): lulu_ingest.display_size(v["size"]).upper()
              for p in rows for v in p["variants"] if v["size"].strip() and lulu_ingest.is_size_label(v["size"])}
    def sort_key(label):
        # Month labels first, then numeric labels, naturally ordered in each group.
        return (0 if "M" in label else 1,
                tuple((0, int(t)) if t.isdigit() else (1, t)
                      for t in re.split(r"(\d+)", label) if t))
    return sorted(labels.values(), key=sort_key)


async def tracking_config(merchant=MERCHANT_BRAND):
    """Merchant-specific referral/order-test confirmation; legacy fields are treated as the original Lulu configuration."""
    c = await db.lulu_tracking.find_one({"_id": "configuration"}) or {}
    conf = ((c.get("merchant_confirmations") or {}).get(merchant) or {})
    if merchant == MERCHANT_BRAND and not conf:
        conf = {k: c.get(k) for k in ("enabled", "merchant_confirmation", "merchant_order_test", "commission_basis_points", "updated_at") if c.get(k) is not None}
    enabled = bool(conf.get("enabled") and conf.get("merchant_confirmation") and conf.get("merchant_order_test"))
    return {"enabled": enabled, "merchant": merchant, "merchant_confirmation": conf.get("merchant_confirmation"),
            "merchant_order_test": conf.get("merchant_order_test"), "commission_basis_points": int(conf.get("commission_basis_points") or 1000),
            "updated_at": conf.get("updated_at")}


_row_memo = {}          # handle -> (key, row): a row is rebuilt only when its live inventory or curation changes
_facet_memo = {"key": None, "value": None}
_tracking_memo = {"at": 0.0, "value": None}
_curation_gen = 0


def catalog_row(handle):
    inv = _cache.get(handle)
    key = (_curation_gen, id(inv), (inv or {}).get("checked_at"), fresh((inv or {}).get("checked_at")))
    hit = _row_memo.get(handle)
    if hit and hit[0] == key:
        return hit[1]
    row = public_product(handle)
    if row:
        import html as _html
        for field in ("title", "description", "subtype"):
            if isinstance(row.get(field), str) and "&" in row[field]:
                row[field] = _html.unescape(row[field])
    _row_memo[handle] = (key, row)
    return row


def catalog_rows():
    rows = [catalog_row(h) for h in PUBLIC]
    for stale in _row_memo.keys() - PUBLIC.keys():
        _row_memo.pop(stale, None)
    return rows


def _colour_text(p):
    vals = []
    if p.get("color"):
        vals.append(str(p["color"]))
    vals.extend(str(x) for x in (p.get("colors") or []) if x)
    return " ".join(vals).casefold()


def _primary_colour_text(p):
    vals = []
    if p.get("color"):
        vals.append(str(p["color"]))
    vals.extend(str(x) for x in (p.get("colors") or [])[:1] if x)
    # Real variant-level colors are purchase truth: a listing that sells the color inside counts as available in it.
    vals.extend(str(v["color"]) for v in (p.get("variants") or []) if v.get("color"))
    import color_enrichment
    # The merchant's own title colorway is primary evidence even when enrichment left the colors list empty.
    vals.append(color_enrichment.hyphen_color_evidence(p.get("title") or ""))
    return " ".join(vals).casefold()


def _accent_colour_text(p):
    vals = [str(x) for x in (p.get("colors") or [])[1:] if x]
    for pix in ((p.get("color_details") or {}).get("pixels") or []):
        if pix.get("role") == "accent" and pix.get("family"):
            vals.append(str(pix["family"]))
    return " ".join(vals).casefold()


# Garment-position color roles: main/accent describe where the color sits INSIDE one piece;
# top/bottom/accessories gate which garment family may carry it; "any" means the color counts
# wherever it honestly appears (main or accent) — the shopper-facing default, so a color never
# silently hides pieces that really contain it.
COLOUR_ROLES = ("main", "accent", "top", "bottom", "accessories", "any")
UPPER_CATS = {"Tops", "Sweaters", "Outerwear", "Jumpers"}
LOWER_CATS = {"Pants", "Skirts"}
ACCESSORY_CATS_FILTER = {"Accessories"}


def _parse_colour_filters(colors):
    out = []
    for raw in (colors or "").split(","):
        raw = raw.strip().casefold()
        if not raw:
            continue
        if ":" in raw:
            role, colour = raw.split(":", 1)
            role = role if role in COLOUR_ROLES else "any"
        else:
            role, colour = "any", raw
        if colour and (role, colour) not in out:
            out.append((role, colour))
    return out[:3]


def _is_hex_colour(colour):
    return bool(re.fullmatch(r"#[0-9a-f]{6}", colour or ""))


def _hsv_hex(colour):
    n = int(colour[1:], 16)
    return colorsys.rgb_to_hsv(((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255)


def _hex_shade_close(target, actual):
    th, ts, tv = _hsv_hex(target)
    ah, av, avv = None, None, None
    ah, asat, avv = _hsv_hex(actual)
    hue_gap = min(abs(th - ah), 1 - abs(th - ah))
    # Neutrals compare by lightness only with other neutrals. A saturated target must never
    # match a gray/white garment merely because their brightness values happen to be close.
    if ts < 0.12 or asat < 0.12:
        return ts < 0.12 and asat < 0.12 and abs(tv - avv) <= 0.24
    # Exact-shade evidence must stay inside the same broad color family once both colors are
    # clearly saturated: a bright pink target is not a red garment, and navy is not black.
    if ts >= 0.22 and asat >= 0.22 and _hex_family(target) != _hex_family(actual):
        return False
    return hue_gap <= 0.045 and abs(ts - asat) <= 0.28 and abs(tv - avv) <= 0.22


def _hex_family(colour):
    n = int(colour[1:], 16)
    import color_enrichment
    return color_enrichment._nearest_family((n >> 16) & 255, (n >> 8) & 255, n & 255)


def _role_pixels(p, role):
    return [pix for pix in ((p.get("color_details") or {}).get("pixels") or []) if pix.get("role") == role and pix.get("hex")]


def _colour_role_match(p, role, colour, text):
    if not _is_hex_colour(colour):
        return colour in text
    target_family = _hex_family(colour)
    ts_family_sat = _hsv_hex(colour)[1] >= 0.22
    merchant = [str(x).casefold() for x in (((p.get("color_details") or {}).get("merchant_families")) or [])]
    # Merchant color words are primary evidence. Pixel analysis may support an exact shade,
    # but it must not override a merchant main color (stripe averages can otherwise make
    # burgundy/white look pink or mint/gray look like another color).
    if role == "main" and merchant and merchant[0] != target_family:
        return False
    if role == "accent" and len(merchant) > 1 and target_family not in merchant[1:]:
        return False
    pixels = _role_pixels(p, role)
    if pixels:
        # Family guard on pixel evidence too: a royal-blue pixel is never a navy match even when
        # its shade is numerically close, and a bright pink pixel is never red. Shade closeness only
        # decides WITHIN the same family.
        def _pix_ok(pix):
            hexv = str(pix.get("hex") or "").casefold()
            if not _is_hex_colour(hexv):
                return False
            if ts_family_sat and _hex_family(hexv) != target_family:
                return False
            return _hex_shade_close(colour, hexv)
        return any(_pix_ok(pix) for pix in pixels)
    return target_family in text


def _colour_match(p, wanted):
    if not wanted:
        return True
    primary = _primary_colour_text(p)
    accent = _accent_colour_text(p)
    combined = primary + " " + accent
    for role, colour in wanted:
        if role == "any":
            ok = _colour_role_match(p, "main", colour, primary) or _colour_role_match(p, "accent", colour, accent)
        elif role in ("top", "bottom", "accessories"):
            cats = UPPER_CATS if role == "top" else LOWER_CATS if role == "bottom" else ACCESSORY_CATS_FILTER
            ok = p.get("category") in cats and _colour_role_match(p, "main", colour, primary)
        else:
            ok = _colour_role_match(p, role, colour, primary if role == "main" else accent)
        if not ok:
            return False
    return True


def _colour_rank(row, wanted):
    # Featured colour browsing ranks stronger visual evidence first: explicit/main-family
    # evidence before accents, then larger observed pixel share. Filtering remains exact.
    p = row[2]
    colors = [str(x).casefold() for x in (p.get("colors") or [])]
    pixels = ((p.get("color_details") or {}).get("pixels") or [])
    score = 0.0
    for role, colour in wanted:
        exact_hex = _is_hex_colour(colour)
        match_family = _hex_family(colour) if exact_hex else colour
        if role == "main":
            if colors and colors[0] == match_family:
                score += 5
            for pix in pixels:
                if pix.get("role") == "main" and (exact_hex and _hex_shade_close(colour, str(pix.get("hex") or "").casefold()) or (not exact_hex and pix.get("family") == colour)):
                    score += 3 + float(pix.get("share") or 0) * 4
        else:
            if match_family in colors[1:]:
                score += 4
            for pix in pixels:
                if pix.get("role") == "accent" and (exact_hex and _hex_shade_close(colour, str(pix.get("hex") or "").casefold()) or (not exact_hex and pix.get("family") == colour)):
                    score += 2.5 + float(pix.get("share") or 0) * 3
    return -score


def _title_color_key(title):
    """Grouping key for color siblings: the title with every known merchant color phrase stripped.
    Sibling listings differ only in their color words, so they collapse to one key."""
    import color_enrichment
    text = str(title or "").casefold()
    for alias in sorted(color_enrichment.ALIASES, key=len, reverse=True):
        text = re.sub(r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])", " ", text)
    for token in sorted(color_enrichment.COLOR_TOKEN_FAMILIES, key=len, reverse=True):
        low = token.casefold()
        text = re.sub(r"(?<![a-z0-9])" + re.escape(low) + r"(?![a-z0-9])", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _sibling_color_label(p):
    import color_enrichment
    fams = color_enrichment.merchant_families(color_enrichment.hyphen_color_evidence(p.get("title") or ""))
    if fams:
        first = fams[0]
        return str(first[0] if isinstance(first, list) else first)
    cols = p.get("colors") or []
    return str(cols[0]) if cols else ""


_sibling_memo = {}


def sibling_groups(rows):
    """handle -> [{handle, color, title}] for every listing sharing one color-sibling style group."""
    sig = (len(rows), str(_last_run))
    if _sibling_memo.get("sig") == sig:
        return _sibling_memo["groups"]
    buckets = {}
    for p in rows:
        stem = _title_color_key(p.get("title") or "")
        if not stem:
            continue
        buckets.setdefault(((p.get("retailer") or "").casefold(), stem), []).append(p)
    groups = {}
    for members in buckets.values():
        if len(members) < 2:
            continue
        entries = sorted(
            ({"handle": m["handle"], "color": _sibling_color_label(m), "title": m.get("title") or ""} for m in members),
            key=lambda e: e["title"].casefold())
        for m in members:
            groups[m["handle"]] = entries
    _sibling_memo.clear()
    _sibling_memo.update(sig=sig, groups=groups)
    return groups


def department_lanes(p):
    """Browsing lanes derived from merchant department evidence. A shared/unisex product may appear in more than one lane."""
    deps = {str(d).casefold() for d in (p.get("departments") or [])}
    lanes = []
    if deps & {"baby", "layette"}:
        lanes.append("Baby")
    if "boys" in deps:
        lanes.append("Boys")
    if "girls" in deps:
        lanes.append("Girls")
    if "teens" in deps:
        lanes.append("Teens")
    if deps & {"kids", "children"}:
        lanes.append("Kids")
    if not lanes and p.get("category") == "Accessories":
        lanes.append("Kids")  # accessories without a merchant gender assignment stay browsable in the shared kids lane instead of disappearing from section navigation
    return lanes


def section_tree(rows):
    lanes = ["Baby", "Boys", "Girls", "Teens", "Kids"]
    worlds = ["Tops", "Sweaters & layers", "Bottoms", "Dresses & one-pieces", "Sets & outfits", "Pajamas & at-home", "Outerwear & formal layers", "Swim", "Accessories", "Clothing"]
    tree = {lane: {world: {} for world in worlds} for lane in lanes}
    for p in rows:
        world = p.get("section_world") or "Clothing"
        subtype = p.get("subtype") or "other"
        for lane in department_lanes(p):
            if lane in tree and world in tree[lane]:
                tree[lane][world][subtype] = tree[lane][world].get(subtype, 0) + 1
    out = []
    for lane in lanes:
        worlds_out = []
        for world in worlds:
            subs = sorted(({"id": k, "label": k.capitalize(), "count": v} for k, v in tree[lane][world].items()), key=lambda x: (-x["count"], x["label"]))
            if subs:
                worlds_out.append({"id": world, "label": world, "count": sum(x["count"] for x in subs), "children": subs})
        if worlds_out:
            out.append({"id": lane, "label": "Boys/Girls" if lane == "Kids" else lane, "count": sum(x["count"] for x in worlds_out), "children": worlds_out})
    return out


def catalog_facets(rows):
    key = tuple(id(r) for r in rows)
    if _facet_memo["key"] != key:
        _facet_memo.update(key=key, value={"occasions": sorted({o for p in rows for o in p["occasions"]}),
                                           "departments": sorted({d for p in rows for d in p["departments"]}),
                                           "categories": sorted({p["category"] for p in rows}),
                                           "seasons": sorted({display_season(p["season"]) for p in rows if p.get("season")}),
                                           "stores": sorted({p["retailer"] for p in rows}),
                                           "sizes": size_filter_options(rows), "section_tree": section_tree(rows)})
    return _facet_memo["value"]


async def tracking_enabled_cached():
    import time as _t
    if _t.monotonic() - _tracking_memo["at"] > 30:
        _tracking_memo.update(at=_t.monotonic(), value=(await tracking_config())["enabled"])
    return _tracking_memo["value"]


_tracking_merchant_memo = {}


async def tracking_enabled_for_merchant(merchant):
    import time as _t
    hit = _tracking_merchant_memo.get(merchant)
    if hit and _t.monotonic() - hit[0] <= 30:
        return hit[1]
    enabled = (await tracking_config(merchant))["enabled"]
    _tracking_merchant_memo[merchant] = (_t.monotonic(), enabled)
    return enabled


async def tracking_by_merchant(rows):
    merchants = sorted({p.get("retailer") or MERCHANT_BRAND for p in rows})
    enabled = await asyncio.gather(*(tracking_enabled_for_merchant(m) for m in merchants))
    return dict(zip(merchants, enabled))


@router.get("/go/{handle}")
async def catalog_store_click(handle: str, request: Request, size: str = "", surface: str = "catalog"):
    """First-party outbound click for direct-merchant catalog items (Lulu, Casual Place, Chambray).
    Logs a pseudonymous click id in affiliate_clicks, then redirects to the merchant's own product
    URL with UTM parameters so the store can see Siblingo traffic in its analytics — closing the
    attribution gap where direct canonical links with rel=noreferrer hid every referral."""
    import uuid as _uuid
    from fastapi.responses import RedirectResponse
    rows = {p.get("handle"): p for p in catalog_rows()}
    p = rows.get(handle)
    if not p or not str(p.get("canonical_url") or "").startswith("http"):
        raise HTTPException(404, "Store link not available")
    click_id = secrets.token_urlsafe(8)
    try:
        await db.affiliate_clicks.insert_one({
            "id": str(_uuid.uuid4()), "click_id": click_id, "kind": "catalog_store_click",
            "merchant": p.get("retailer") or MERCHANT_BRAND, "handle": handle,
            "size": size or None, "surface": surface,
            "url": p.get("canonical_url"), "at": datetime.now(timezone.utc).isoformat(),
            "ref": request.headers.get("referer", "")[:200]})
    except Exception:
        pass  # a logging hiccup must never block a shopper's click
    url = p["canonical_url"]
    sep = "&" if "?" in url else "?"
    url += f"{sep}utm_source=siblingo&utm_medium=family_sets&utm_campaign=siblingo_catalog&sibclick={click_id}"
    return RedirectResponse(url, status_code=302)


@router.get("/go-cart")
async def catalog_cart_click(request: Request, u: str = Query("", max_length=4000), merchant: str = Query("", max_length=80)):
    """Tracked redirect for family-cart store checkouts — the highest-value click Siblingo produces.
    Validates the destination host against the known merchant domains, logs the click, redirects."""
    import uuid as _uuid
    from fastapi.responses import RedirectResponse
    from urllib.parse import urlparse as _up
    if not u.startswith("http"):
        raise HTTPException(400, "Invalid cart link")
    host = (_up(u).hostname or "").lower()
    allowed = set()
    for p in catalog_rows():
        cu = str(p.get("canonical_url") or "")
        if cu.startswith("http"):
            h = (_up(cu).hostname or "").lower()
            if h:
                allowed.add(h)
                if h.startswith("www."):
                    allowed.add(h[4:])
                else:
                    allowed.add("www." + h)
    if host not in allowed:
        raise HTTPException(409, "Destination is not a partner store")
    click_id = secrets.token_urlsafe(8)
    try:
        await db.affiliate_clicks.insert_one({
            "id": str(_uuid.uuid4()), "click_id": click_id, "kind": "family_cart_checkout",
            "merchant": merchant or host, "surface": "family_cart",
            "url": u[:500], "at": datetime.now(timezone.utc).isoformat(),
            "ref": request.headers.get("referer", "")[:200]})
    except Exception:
        pass
    sep = "&" if "?" in u else "?"
    return RedirectResponse(f"{u}{sep}utm_source=siblingo&utm_medium=family_cart&sibclick={click_id}", status_code=302)


@router.get("/catalog")
async def catalog(q: str = Query("", max_length=100), occasion: str = "", department: str = "", category: str = "", season: str = "", lane: str = Query("", max_length=40), section_world: str = Query("", max_length=60), subcategory: str = Query("", max_length=60),
                  size: str = Query("", max_length=400), in_stock: bool = False, saved: str = Query("", max_length=20000), store: str = Query("", max_length=80), colors: str = Query("", max_length=160),
                  page: int = Query(1, ge=1), limit: int = Query(24, ge=1, le=48), max_price: str = "", sort: str = "featured", compare: bool = False):
    all_rows = catalog_rows()
    removed = [p["handle"] for p in all_rows if p.get("removed")]  # storefront disappearance is explicit; incomplete records are still browsable
    accessory_rows = await approved_accessory_rows()
    rows = [p for p in all_rows if not p.get("removed")] + accessory_rows
    all_visible_rows = rows
    wanted = size_keys(size)
    facets = catalog_facets(rows)
    saved_handles = set(saved.split(",")) if saved else None
    qf = q.casefold()
    wanted_colours = _parse_colour_filters(colors)
    effective_lane = "Kids" if lane == "Kids / unisex" else lane
    def passes_noncolor(p):
        return ((saved_handles is None or p["handle"] in saved_handles)
            and (not qf or qf in (p["title"] + " " + p["handle"]).casefold())
            and (not occasion or all(o in p["occasions"] for o in occasion.split(",") if o)) and (not department or department in p["departments"])
            and (not store or p["retailer"].casefold() == store.casefold())
            and (not effective_lane or effective_lane in department_lanes(p))
            and (not section_world or section_world == (p.get("section_world") or "Clothing"))
            and (not subcategory or subcategory.casefold() == (p.get("subtype") or "other").casefold())
            and (not category or category == p["category"]) and season_matches(season, p.get("season"))
            and (not in_stock or p["in_stock"]))
    noncolor_rows = [p for p in rows if passes_noncolor(p)]
    rows = [p for p in noncolor_rows if _colour_match(p, wanted_colours)]
    try:
        ceiling = money_cents(max_price) if max_price else None
    except (ValueError, ArithmeticError):
        raise HTTPException(400, "Enter a valid maximum price with up to two decimal places.")
    if sort not in {"featured", "price_asc", "price_desc", "name", "bargain", "compare"}:
        raise HTTPException(400, "Choose a supported sort order.")

    def _interleave_stores(rows):
        from collections import deque
        buckets = {}
        order = []
        for m in rows:
            r = m[2].get("retailer") or ""
            if r not in buckets:
                buckets[r] = deque()
                order.append(r)
            buckets[r].append(m)
        out = []
        while any(buckets[r] for r in order):
            for r in order:
                if buckets[r]:
                    out.append(buckets[r].popleft())
        return out

    def build_matched(source_rows, colour_wanted=None):
        out = []  # (matching_price, matching_sizes, row) — memoized rows are never mutated
        for p in source_rows:
            candidates = [v for v in p["variants"] if
                          (not wanted or any(merchant_sizes.matches(w, size_filter_key(v["size"])) for w in wanted)) and
                          (not in_stock or v["available"] is True) and
                          (ceiling is None or money_cents(v["price"]) <= ceiling)]
            purchasable = [v for v in candidates if v["available"] is True]
            if candidates:
                # Current-price ordering is shopper truth, not archival catalogue truth: variants the merchant
                # currently marks unavailable never make an item win Cheapest first. Exact-size evidence still
                # names every merchant label that structurally matched, even when those sizes are unavailable.
                current_price = min(money_cents(v["price"]) for v in purchasable) / 100 if purchasable else None
                out.append((current_price, [v["size"] for v in candidates] if wanted else [], p))
            elif not p["variants"] and not wanted and not in_stock and ceiling is None:
                out.append((None, [], p))  # incomplete browsing entry: visible, never presented as an exact-size or in-stock match
        if sort == "featured":
            unavailable = lambda m: m[2].get("variants") and not m[2].get("in_stock")
            if colour_wanted:
                out.sort(key=lambda m: (not m[2].get("shopping_ready"), bool(unavailable(m)), _colour_rank(m, colour_wanted), m[2]["title"].casefold(), m[2]["handle"]))
            else:
                out.sort(key=lambda m: (not m[2].get("shopping_ready"), bool(unavailable(m)), m[2]["title"].casefold(), m[2]["handle"]))
        if sort == "bargain":
            def _discount_percent(m):
                best = 0.0
                for v in m[2]["variants"]:
                    ca = v.get("compare_at")
                    if ca and money_cents(ca) > money_cents(v["price"]):
                        best = max(best, (money_cents(ca) - money_cents(v["price"])) / money_cents(ca) * 100)
                return best
            out.sort(key=lambda m: (-_discount_percent(m), m[0] if m[0] is not None else 10**9, m[2]["title"].casefold(), m[2]["handle"]))
        if sort.startswith("price_"):
            # Missing merchant prices are unknown, not expensive/free: they always stay after priced rows.
            priced = [m for m in out if m[0] is not None]
            unpriced = [m for m in out if m[0] is None]
            priced.sort(key=lambda m: (m[0], m[2]["title"], m[2]["handle"]), reverse=sort == "price_desc")
            unpriced.sort(key=lambda m: (m[2]["title"], m[2]["handle"]))
            out = priced + unpriced
        elif sort == "name":
            out.sort(key=lambda m: (m[2]["title"].casefold(), m[2]["handle"]))
        return out

    matched = build_matched(rows, wanted_colours)
    if sort == "featured":
        ready_rows = [m for m in matched if m[2].get("shopping_ready")]
        other_rows = [m for m in matched if not m[2].get("shopping_ready")]
        matched = _interleave_stores(ready_rows) + _interleave_stores(other_rows)

    def comparison_entry(entry):
        mp, ms, p = entry
        if not p.get("shopping_ready"):
            return None  # comparison lanes mean shopper-usable now, not merely merchant stock data
        candidates = [v for v in p["variants"] if
                      v.get("available") is True and positive_price(v.get("price")) and
                      (not wanted or any(merchant_sizes.matches(w, size_filter_key(v["size"])) for w in wanted)) and
                      (ceiling is None or money_cents(v["price"]) <= ceiling)]
        if not candidates:
            return None
        cheapest_variant = min(candidates, key=lambda v: money_cents(v["price"]))
        cheapest_price = money_cents(cheapest_variant["price"]) / 100
        bargain_variant = None
        bargain_percent = 0
        for v in candidates:
            try:
                original = money_cents(v.get("compare_at"))
                current = money_cents(v.get("price"))
            except (ValueError, ArithmeticError):
                continue
            if original > current > 0:
                percent = round((original - current) / original * 100, 1)
                if percent > bargain_percent or (percent == bargain_percent and bargain_variant is not None and current < money_cents(bargain_variant["price"])):
                    bargain_percent = percent
                    bargain_variant = v
        out = {**p, "matching_price": mp, "matching_sizes": ms, "comparison_price": cheapest_price, "color_variants": sibling_groups(all_visible_rows).get(p["handle"], [])}
        if bargain_variant is not None:
            out.update({"comparison_original_price": money_cents(bargain_variant["compare_at"]) / 100,
                        "comparison_bargain_price": money_cents(bargain_variant["price"]) / 100,
                        "comparison_discount_percent": bargain_percent})
        return out

    comparison = None
    if compare or sort == "compare":
        entries = [x for x in (comparison_entry(m) for m in matched) if x]
        cheapest_entries = [{**x, "comparison_show_bargain": False} for x in sorted((x for x in entries if not x.get("comparison_discount_percent")), key=lambda x: (x["comparison_price"], x["title"].casefold(), x["handle"]))[:12]]
        bargain_entries = [{**x, "comparison_price": x["comparison_bargain_price"], "comparison_show_bargain": True}
                           for x in sorted((x for x in entries if x.get("comparison_discount_percent")), key=lambda x: (-x["comparison_discount_percent"], x["comparison_bargain_price"], x["title"].casefold(), x["handle"]))[:12]]
        comparison = {"cheapest": cheapest_entries, "biggest_bargain": bargain_entries}

    color_split = []
    if not matched and len(wanted_colours) >= 2:
        seen_handles = set()
        for role, colour in wanted_colours[:2]:
            one_rows = [p for p in noncolor_rows if _colour_match(p, [(role, colour)]) and p["handle"] not in seen_handles]
            one_matched = build_matched(one_rows, [(role, colour)])
            seen_handles.update(p["handle"] for _, _, p in one_matched)
            color_split.append({"role": role, "color": colour, "total": len(one_matched),
                                "products": [{**p, "matching_price": mp, "matching_sizes": ms} for mp, ms, p in one_matched[:12]]})
    # Cross-piece two-color pairings: when no single piece carries both colors, a shopper can still
    # wear the combination — an upper garment in one color with a lower garment in the other.
    # Both orientations are offered ("blue shirt + green pants, or opposite"). Sizes and prices are
    # already exact-match filtered upstream; only currently priced pieces pair.
    color_pairings = []
    if color_split:
        lanes = []
        for lane in color_split[:2]:
            prods = lane["products"]
            lanes.append({"color": lane["color"],
                          "upper": [p for p in prods if p.get("category") in UPPER_CATS][:6],
                          "lower": [p for p in prods if p.get("category") in LOWER_CATS][:6]})
        if len(lanes) == 2:
            PAIR_KEYS = ("handle", "title", "image_url", "retailer", "category", "matching_price", "matching_sizes")
            def _combo(upper, lower):
                if upper.get("matching_price") is None or lower.get("matching_price") is None:
                    return None
                return {"upper": {k: upper.get(k) for k in PAIR_KEYS},
                        "lower": {k: lower.get(k) for k in PAIR_KEYS},
                        "combined_price": round((upper["matching_price"] or 0) + (lower["matching_price"] or 0), 2)}
            a, b = lanes
            orient1 = [c for c in (_combo(u, l) for u, l in zip(a["upper"][:3], b["lower"][:3])) if c]
            orient2 = [c for c in (_combo(u, l) for u, l in zip(b["upper"][:3], a["lower"][:3])) if c]
            mixed = []
            for pair in zip(orient1 + [None] * 3, orient2 + [None] * 3):
                mixed.extend(x for x in pair if x)
            color_pairings = mixed[:6]
    start = (page - 1) * limit
    sibgroups = sibling_groups(all_visible_rows)
    products = [{**p, "matching_price": mp, "matching_sizes": ms, "color_variants": sibgroups.get(p["handle"], [])} for mp, ms, p in matched[start:start + limit]]
    base_total = len(PUBLIC) + len(accessory_rows)
    accessory_ready = sum(1 for p in accessory_rows if p.get("shopping_ready"))
    body = {"products": products, "total": len(matched), "catalog_total": base_total, "listed_total": base_total - len(removed), "removed_at_store": len(removed),
            "held_for_photos": sum(1 for p in PRODUCTS.values() if not shopping_ready(p)), "shopping_ready_total": len(SHOPPABLE) + accessory_ready, "incomplete_total": len(PUBLIC) - len(SHOPPABLE) + len(accessory_rows) - accessory_ready,
            "page": page, "pages": (len(matched) + limit - 1) // limit, "facets": facets, "color_split": color_split, "color_pairings": color_pairings, "comparison": comparison,
            "tracking_enabled": await tracking_enabled_cached(), "tracking_by_merchant": await tracking_by_merchant(all_visible_rows), "refreshing": _refreshing,
            "last_refresh": _last_run, "refresh_failures": _last_errors}
    return JSONResponse(jsonable_encoder(body), headers={"Cache-Control": "public, max-age=10, stale-while-revalidate=20", "Vary": "Accept-Encoding"})


@router.get("/products/{handle}/availability")
async def availability(handle: str):
    if handle in PRODUCTS:
        await refresh_one(handle, force=True)
        return public_product(handle)
    accessory = next((r for r in await approved_accessory_rows() if r["handle"] == handle), None)
    if accessory:
        return {**accessory, "checked_at": accessory.get("last_verified") or now().isoformat()}
    raise HTTPException(404, "Product not found")


class CheckoutInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    handle: str = Field(max_length=150)
    variant_id: str = Field(pattern=r"^gid://shopify/ProductVariant/[0-9]+$")
    expected_price: str | None = Field(default=None, max_length=20)


class LookQuoteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[CheckoutInput] = Field(min_length=1, max_length=40)


@router.post("/look/quote")
async def look_quote(data: LookQuoteInput):
    try:
        for i in data.items:
            if i.expected_price is not None: money_cents(i.expected_price)
    except (ValueError, ArithmeticError):
        raise HTTPException(400, "Invalid expected price")
    handles = list(dict.fromkeys(i.handle for i in data.items))
    results = await asyncio.gather(*(refresh_one(h, force=True) for h in handles), return_exceptions=True)
    live = dict(zip(handles, results))
    items = []
    for i in data.items:
        result = live[i.handle]
        if i.handle not in SHOPPABLE:
            items.append({"handle": i.handle, "variant_id": i.variant_id, "available": None,
                          "price_cents": None, "error": merchant_limitation(PUBLIC.get(i.handle, {}))})
            continue
        v = next((v for v in result["variants"] if v["id"] == i.variant_id), None) if isinstance(result, dict) else None
        if not v or not positive_price(v.get("price")):
            items.append({"handle": i.handle, "variant_id": i.variant_id, "available": None,
                          "price_cents": None, "error": "This exact item could not be verified. Choose another item or try again."})
            continue
        cents = money_cents(v["price"])
        items.append({"handle": i.handle, "variant_id": i.variant_id, "size": v["size"],
                      "available": v["available"], "price_cents": cents, "currency": "USD",
                      "checked_at": result["checked_at"],
                      "price_changed": i.expected_price is not None and money_cents(i.expected_price) != cents})
    return {"items": items, "checked_at": now().isoformat(),
            "all_available": all(i["available"] is True for i in items),
            "total_cents": sum(i["price_cents"] for i in items) if all(i["price_cents"] is not None for i in items) else None}


async def create_referral_cart_group(items, referral_id, test=False):
    """Create one attributed merchant cart for exact verified variants.

    Shopify cart permalinks cannot carry Siblingo attribution. Cart API attributes are therefore
    required for order reconciliation. Items must all belong to one merchant; cross-store carts stay separate.
    """
    handles = list(dict.fromkeys(i.handle for i in items))
    refreshed = dict(zip(handles, await asyncio.gather(*(refresh_one(h, force=True) for h in handles), return_exceptions=True)))
    verified = []
    merchants = set()
    for data in items:
        if data.handle not in SHOPPABLE:
            raise HTTPException(422, merchant_limitation(PUBLIC.get(data.handle, {})))
        live = refreshed.get(data.handle)
        variant = next((v for v in live.get("variants", []) if v["id"] == data.variant_id), None) if isinstance(live, dict) else None
        if not variant or not variant["available"] or not positive_price(variant.get("price")):
            raise HTTPException(409, "That exact size is no longer available. Please select another size.")
        if data.expected_price is not None:
            try:
                same_price = money_cents(data.expected_price) == money_cents(variant["price"])
            except (ValueError, ArithmeticError):
                raise HTTPException(400, "Invalid expected price")
            if not same_price:
                raise HTTPException(409, "The price changed. Check the selected size again before continuing.")
        product_record = PUBLIC[data.handle]
        merchants.add(merchant_name(product_record))
        verified.append((data, variant, product_record))
    if len(merchants) != 1:
        raise HTTPException(400, "Items from different stores must checkout in separate carts")
    product_record = verified[0][2]
    quantities = {}
    for data, variant, _ in verified:
        quantities[variant["id"]] = quantities.get(variant["id"], 0) + 1
    attributes = [{"key": "Siblingo referral", "value": referral_id}, {"key": "Siblingo source", "value": "siblingo.co"}]
    if test:
        attributes.append({"key": "Siblingo test", "value": "yes - not a sale"})
    lines_input = [{"merchandiseId": vid, "quantity": qty} for vid, qty in quantities.items()]
    result = (await graphql(CART_MUTATION, {"input": {"lines": lines_input, "attributes": attributes}}, endpoint=merchant_endpoint(product_record)))["cartCreate"]
    cart = result.get("cart")
    if result.get("userErrors") or result.get("warnings") or not cart:
        raise HTTPException(409, f"{merchant_name(product_record)} could not confirm this cart. Please recheck your selection.")
    attrs = {a["key"]: a["value"] for a in cart["attributes"]}
    lines = cart["lines"]["nodes"]
    checkout = urlparse(cart["checkoutUrl"])
    returned_quantities = {}
    returned_prices = {}
    for line in lines:
        vid = line["merchandise"]["id"]
        returned_quantities[vid] = returned_quantities.get(vid, 0) + int(line.get("quantity") or 0)
        price = line["merchandise"].get("price", {})
        if price.get("currencyCode") != "USD" or price.get("amount") is None:
            raise HTTPException(409, "The cart price changed. Check the selected size again before continuing.")
        returned_prices[vid] = price["amount"]
    expected_prices = {variant["id"]: variant["price"] for _, variant, _ in verified}
    if attrs.get("Siblingo referral") != referral_id or returned_quantities != quantities:
        raise HTTPException(503, "Cart verification failed")
    for vid, expected in expected_prices.items():
        if money_cents(returned_prices.get(vid, "0")) != money_cents(expected):
            raise HTTPException(409, "The cart price changed. Check the selected size again before continuing.")
    if checkout.scheme != "https" or checkout.hostname not in merchant_hosts(product_record):
        raise HTTPException(503, "Checkout destination needs review")
    return cart, verified


async def create_referral_cart(data, referral_id, test=False):
    cart, verified = await create_referral_cart_group([data], referral_id, test=test)
    return cart, verified[0][1]


@router.post("/look/checkout")
async def look_checkout(data: LookQuoteInput, request: Request, response: Response, user: dict | None = Depends(get_optional_user)):
    """Create one attributed Shopify cart for same-merchant family-cart items.

    This replaces untracked cart permalinks. The shopper still checks out only with the merchant;
    Siblingo records pseudonymous referral/cart evidence for later commission reconciliation.
    """
    first_product = PUBLIC.get(data.items[0].handle, {}) if data.items else {}
    checkout_merchant = merchant_name(first_product)
    if not (await tracking_config(checkout_merchant))["enabled"]:
        raise HTTPException(409, "Shopping links open after the merchant confirms the referral test.")
    if any(i.expected_price is None for i in data.items):
        raise HTTPException(400, "Check and confirm the selected prices first")
    rid = request.cookies.get("siblingo_lulu_referral", "")
    previous = await db.lulu_referrals.find_one({"_id": rid}) if re.fullmatch(r"[a-f0-9]{32}", rid) else None
    created = parse_time(previous.get("created_at")) if previous else None
    if not created or not timedelta(0) <= now() - created <= timedelta(days=REFERRAL_DAYS):
        rid, created = secrets.token_hex(16), now()
    cart, verified = await create_referral_cart_group(data.items, rid)
    merchant = merchant_name(verified[0][2])
    item_rows = [{"handle": i.handle, "variant_id": v["id"], "size": v.get("size"), "price": v.get("price")} for i, v, _ in verified]
    await db.lulu_referrals.update_one({"_id": rid}, {"$setOnInsert": {"created_at": created.isoformat(), "test": False},
        "$set": {"last_cart_at": now().isoformat(), "merchant": merchant, "kind": "family_multi_item_cart", "user_id": str(user["_id"]) if user else "",
                 "items": item_rows, "item_count": len(item_rows), "cart_hash": hashlib.sha256(cart["id"].encode()).hexdigest()}}, upsert=True)
    response.set_cookie("siblingo_lulu_referral", rid, max_age=max(1, int((created + timedelta(days=30) - now()).total_seconds())),
                        httponly=True, secure=True, samesite="lax", path="/api/lulu")
    response.headers["Cache-Control"] = "no-store"
    return {"checkout_url": cart["checkoutUrl"], "referral_id": rid, "merchant": merchant, "item_count": len(item_rows), "currency": "USD"}


@router.post("/checkout")
async def checkout(data: CheckoutInput, request: Request, response: Response, user: dict | None = Depends(get_optional_user)):
    checkout_merchant = merchant_name(PUBLIC.get(data.handle, {}))
    if not (await tracking_config(checkout_merchant))["enabled"]:
        raise HTTPException(409, "Shopping links open after the merchant confirms the referral test.")
    if data.expected_price is None:
        raise HTTPException(400, "Check and confirm the selected size price first")
    rid = request.cookies.get("siblingo_lulu_referral", "")
    previous = await db.lulu_referrals.find_one({"_id": rid}) if re.fullmatch(r"[a-f0-9]{32}", rid) else None
    created = parse_time(previous.get("created_at")) if previous else None
    if not created or not timedelta(0) <= now() - created <= timedelta(days=REFERRAL_DAYS):
        rid, created = secrets.token_hex(16), now()
    cart, variant = await create_referral_cart(data, rid)
    await db.lulu_referrals.update_one({"_id": rid}, {"$setOnInsert": {"created_at": created.isoformat(), "test": False},
        "$set": {"last_cart_at": now().isoformat(), "merchant": merchant_name(PUBLIC.get(data.handle, {})), "handle": data.handle, "variant_id": variant["id"],
                  "user_id": str(user["_id"]) if user else "", "cart_hash": hashlib.sha256(cart["id"].encode()).hexdigest()}}, upsert=True)
    response.set_cookie("siblingo_lulu_referral", rid, max_age=max(1, int((created + timedelta(days=30) - now()).total_seconds())),
                        httponly=True, secure=True, samesite="lax", path="/api/lulu")
    response.headers["Cache-Control"] = "no-store"
    return {"checkout_url": cart["checkoutUrl"], "referral_id": rid, "price": variant["price"], "currency": "USD"}


@admin_router.post("/test-cart")
async def test_cart(data: CheckoutInput):
    rid = secrets.token_hex(16)
    cart, variant = await create_referral_cart(data, rid, test=True)
    await db.lulu_referrals.insert_one({"_id": rid, "test": True, "created_at": now().isoformat(), "merchant": merchant_name(PUBLIC.get(data.handle, {})), "handle": data.handle,
                                      "variant_id": variant["id"], "cart_hash": hashlib.sha256(cart["id"].encode()).hexdigest()})
    return {"test": True, "referral_id": rid, "attributes_verified": True, "checkout_url": cart["checkoutUrl"],
            "message": "Cart only: no order or charge. Ask the merchant to verify the referral on a merchant-side test order."}


class TrackingApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    merchant: str = Field(default=MERCHANT_BRAND, min_length=2, max_length=100)
    enabled: bool
    merchant_confirmation: str = Field(min_length=5, max_length=300)
    merchant_order_test: str = Field(min_length=5, max_length=150)
    test_referral_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    commission_basis_points: int = Field(default=1000, ge=1, le=5000)


@admin_router.post("/tracking")
async def approve_tracking(data: TrackingApproval):
    test_ref = await db.lulu_referrals.find_one({"_id": data.test_referral_id, "test": True})
    if not test_ref:
        raise HTTPException(400, "Record a verified test cart first")
    if test_ref.get("merchant") and test_ref["merchant"] != data.merchant:
        raise HTTPException(400, "Test cart belongs to a different merchant")
    conf = data.model_dump()
    merchant = conf.pop("merchant")
    conf["updated_at"] = now().isoformat()
    updates = {f"merchant_confirmations.{merchant}": conf, "updated_at": conf["updated_at"]}
    if merchant == MERCHANT_BRAND:
        updates.update(conf)  # preserve the original flat Lulu configuration shape for existing readers
    await db.lulu_tracking.update_one({"_id": "configuration"}, {"$set": updates}, upsert=True)
    return await tracking_config(merchant)


class OrderEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    merchant: str = Field(default=MERCHANT_BRAND, min_length=2, max_length=100)
    order_id: str = Field(pattern=r"^[A-Za-z0-9#_-]{1,60}$")
    referral_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    ordered_at: datetime
    net_merchandise: str = Field(max_length=20)
    refunded_merchandise: str = Field(default="0.00", max_length=20)
    evidence_ref: str = Field(min_length=5, max_length=200)
    revision: int = Field(default=1, ge=1, le=10000)


def order_amounts(data, basis_points):
    try:
        gross, refunded = money_cents(data.net_merchandise), money_cents(data.refunded_merchandise)
    except (ValueError, ArithmeticError):
        raise HTTPException(400, "Invalid merchandise amount")
    if refunded > gross:
        raise HTTPException(400, "Refund cannot exceed net merchandise")
    return gross, refunded, commission_cents(gross - refunded, basis_points)


@admin_router.post("/orders")
async def record_order(data: OrderEvidence):
    """Manual merchant statement reconciliation only. No customer fields accepted."""
    ref = await db.lulu_referrals.find_one({"_id": data.referral_id, "test": False})
    created = parse_time(ref.get("created_at")) if ref else None
    ordered = data.ordered_at if data.ordered_at.tzinfo else data.ordered_at.replace(tzinfo=timezone.utc)
    if not created or not timedelta(0) <= ordered - created <= timedelta(days=30) or ordered > now():
        raise HTTPException(400, "No eligible recorded referral within the 30-day window")
    referral_merchant = (ref or {}).get("merchant") or MERCHANT_BRAND
    if data.merchant != referral_merchant:
        raise HTTPException(400, "Order merchant does not match the referral merchant")
    tracking = await tracking_config(referral_merchant)
    basis_points = int(tracking.get("commission_basis_points") or 1000)
    gross, refunded, commission = order_amounts(data, basis_points)
    key = f"{referral_merchant}:{data.order_id}:{data.revision}"
    record = {"_id": key, "merchant": referral_merchant, "order_id": data.order_id, "revision": data.revision, "referral_id": data.referral_id,
              "ordered_at": ordered.isoformat(), "net_merchandise_cents": gross, "refunded_merchandise_cents": refunded,
              "commission_basis_points": basis_points, "commission_cents": commission, "currency": "USD", "evidence_ref": data.evidence_ref, "recorded_at": now().isoformat()}
    old = await db.lulu_order_events.find_one({"_id": key})
    if old:
        if any(old.get(k) != v for k, v in record.items() if k != "recorded_at"):
            raise HTTPException(409, "This revision already exists with different evidence. Use a new revision.")
        return {"duplicate": True, "order_id": data.order_id}
    previous = await db.lulu_order_events.find_one({"merchant": referral_merchant, "order_id": data.order_id}, sort=[("revision", -1)])
    if data.revision != (previous["revision"] + 1 if previous else 1):
        raise HTTPException(409, "Order revisions must be consecutive")
    try:
        await db.lulu_order_events.insert_one(record)
    except Exception as exc:
        if getattr(exc, "code", None) == 11000:
            raise HTTPException(409, "Order revision was recorded concurrently. Refresh and retry.")
        raise
    return {"duplicate": False, "order_id": data.order_id, "commission_cents": commission}


@admin_router.get("/status")
async def status():
    events = await db.lulu_order_events.find({}, {"_id": 0}).sort("revision", -1).to_list(10000)
    latest = {}
    for e in events:
        merchant = e.get("merchant") or MERCHANT_BRAND
        latest.setdefault((merchant, e["order_id"]), e)
    payments = await db.lulu_payouts.find({}, {"_id": 0}).to_list(10000)
    earned = sum(e["commission_cents"] for e in latest.values())
    paid = sum(p["amount_cents"] for p in payments)
    months = {}
    merchant_totals = {}
    for e in latest.values():
        merchant = e.get("merchant") or MERCHANT_BRAND
        month = parse_time(e["ordered_at"]).astimezone(ZoneInfo("America/New_York")).strftime("%Y-%m")
        key = (merchant, month)
        m = months.setdefault(key, {"merchant": merchant, "month": month, "orders": 0, "net_merchandise_cents": 0, "commission_cents": 0})
        m["orders"] += 1
        m["net_merchandise_cents"] += e["net_merchandise_cents"] - e["refunded_merchandise_cents"]
        m["commission_cents"] += e["commission_cents"]
        t = merchant_totals.setdefault(merchant, {"merchant": merchant, "orders": 0, "earned_commission_cents": 0, "paid_commission_cents": 0})
        t["orders"] += 1
        t["earned_commission_cents"] += e["commission_cents"]
    for payment in payments:
        merchant = payment.get("merchant") or MERCHANT_BRAND
        t = merchant_totals.setdefault(merchant, {"merchant": merchant, "orders": 0, "earned_commission_cents": 0, "paid_commission_cents": 0})
        t["paid_commission_cents"] += payment["amount_cents"]
    for t in merchant_totals.values():
        t["outstanding_commission_cents"] = t["earned_commission_cents"] - t["paid_commission_cents"]
    return {"catalog_total": len(PUBLIC), "held_for_photos": sorted(set(PRODUCTS) - set(PUBLIC)),
            "tracking": await tracking_config(), "refreshing": _refreshing, "last_refresh": _last_run, "refresh_failures": _last_errors,
            "referrals": await db.lulu_referrals.count_documents({"test": False}),
            "test_carts": await db.lulu_referrals.count_documents({"test": True}), "verified_orders": len(latest),
            "earned_commission_cents": earned, "paid_commission_cents": paid, "outstanding_commission_cents": earned - paid, "currency": "USD",
            "orders": list(latest.values()), "monthly_reports": sorted(months.values(), key=lambda m: (m["month"], m["merchant"]), reverse=True),
            "merchant_totals": sorted(merchant_totals.values(), key=lambda m: m["merchant"]),
            "payouts": payments, "automated_order_feed": False,
            "note": "Referral clicks and test carts are not sales. Earnings require merchant order evidence; refunds use new immutable revisions. Payouts are not collected automatically."}


class PayoutEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    merchant: str = Field(default=MERCHANT_BRAND, min_length=2, max_length=100)
    payment_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    amount: str = Field(max_length=20)
    paid_at: datetime
    evidence_ref: str = Field(min_length=5, max_length=200)


@admin_router.post("/payouts")
async def record_payout(data: PayoutEvidence):
    try:
        amount = money_cents(data.amount)
    except (ValueError, ArithmeticError):
        raise HTTPException(400, "Invalid payment amount")
    paid_at = data.paid_at if data.paid_at.tzinfo else data.paid_at.replace(tzinfo=timezone.utc)
    if amount <= 0 or paid_at > now():
        raise HTTPException(400, "Record only a positive payment already received")
    key = f"{data.merchant}:{data.payment_id}"
    record = {"_id": key, "merchant": data.merchant, "payment_id": data.payment_id, "amount_cents": amount,
              "paid_at": paid_at.isoformat(), "evidence_ref": data.evidence_ref, "recorded_at": now().isoformat()}
    old = await db.lulu_payouts.find_one({"_id": key})
    if old:
        if any(old.get(k) != v for k, v in record.items() if k != "recorded_at"):
            raise HTTPException(409, "Payment reference already has different evidence")
        return {"duplicate": True}
    await db.lulu_payouts.insert_one(record)
    return {"duplicate": False, "recorded_only": True, "amount_cents": amount}


async def refresh_all():
    """Bulk availability sync from the merchant's public storefront export.

    Exact shopper-initiated checks still use GraphQL in refresh_one(); the full-catalog
    daily sync must not fan out into more than a thousand individual GraphQL calls."""
    global _refreshing, _last_run, _last_errors
    if _refreshing:
        return {"skipped": True, "merchant_failures": 0}
    _refreshing = True
    try:
        import lulu_ingest
        store = []
        lulu_failed = False
        try:
            store = await lulu_ingest.fetch_store()
        except Exception:  # noqa: BLE001
            lulu_failed = True
            LOG.exception("Lulu bulk storefront fetch failed; keeping the previous inventory cache")
        by_handle = {p.get("handle"): p for p in store if p.get("handle")}
        casual_store = []
        casual_by_handle = {}
        casual_ingest = None
        casual_failed = False
        ext_modules = {}
        try:
            import casual_ingest
            import chambray_ingest
            casual_store = await casual_ingest.fetch_store()
            casual_by_handle = {casual_ingest.public_handle(p.get("handle")): p for p in casual_store if p.get("handle")}
            for _h in list(casual_by_handle):
                ext_modules[_h] = casual_ingest
            try:
                chambray_store = await chambray_ingest.fetch_store()
                for _p in chambray_store:
                    if _p.get("handle"):
                        _ph = chambray_ingest.public_handle(_p["handle"])
                        casual_by_handle[_ph] = _p
                        ext_modules[_ph] = chambray_ingest
                casual_store = casual_store + chambray_store
            except Exception:  # noqa: BLE001
                LOG.exception("Chambray bulk storefront fetch failed; keeping the previous inventory cache")
        except Exception:  # noqa: BLE001
            casual_failed = True
            LOG.exception("Casual bulk storefront fetch failed; keeping the previous inventory cache")
        checked_at = now().isoformat()
        errors = int(lulu_failed) + int(casual_failed)
        before = {handle: inventory_signature(result) for handle, result in _cache.items()}
        for handle, record in PUBLIC.items():
            is_casual = merchant_name(record) in ("The Casual Place", "Chambray Kids")
            if (is_casual and casual_failed) or (not is_casual and lulu_failed):
                continue
            raw = (casual_by_handle if is_casual else by_handle).get(handle)
            if not raw:
                _cache[handle] = {"handle": handle, "checked_at": checked_at, "variants": [], "removed": True}
                continue
            try:
                variants = []
                source_variants = (ext_modules.get(handle) or casual_ingest).variants_of(raw) if is_casual else lulu_ingest.variants_of(raw)
                for rv in source_variants:
                    v = dict(rv)
                    compare = v.pop("compare_at_price", None)
                    if compare:
                        try:
                            if money_cents(compare) > money_cents(v["price"]):
                                v["compare_at"] = compare
                        except (ValueError, ArithmeticError):
                            pass
                    variants.append(v)
                _cache[handle] = {"handle": handle, "checked_at": checked_at, "variants": variants, "removed": False}
            except Exception:  # noqa: BLE001
                errors += 1
        updates = []
        for handle, result in _cache.items():
            doc = dict(result)
            doc["_id"] = handle
            updates.append(UpdateOne({"_id": handle}, {"$set": doc}, upsert=True))
        for start_index in range(0, len(updates), 500):
            await db.merchant_inventory_cache.bulk_write(updates[start_index:start_index + 500], ordered=False)
        changed_handles = [handle for handle, result in _cache.items()
                           if handle in before and before.get(handle) != inventory_signature(result)]
        _last_errors = errors
        _last_run = now().isoformat()
        LOG.info("Bulk refresh complete: products=%s lulu_storefront=%s casual_storefront=%s failures=%s inventory_changes=%s", len(PUBLIC), len(store), len(casual_store), errors, len(changed_handles))
        if changed_handles and AFTER_BULK_REFRESH_HOOK:
            try:
                await AFTER_BULK_REFRESH_HOOK()
            except Exception:  # noqa: BLE001
                LOG.exception("post-refresh collection alert evaluation failed")
        return {"merchant_failures": int(lulu_failed) + int(casual_failed), "lulu_storefront": len(store), "casual_storefront": len(casual_store), "errors": errors,
                "inventory_changes": len(changed_handles), "changed_handles": changed_handles[:200]}
    finally:
        _refreshing = False


async def refresh_all_with_retry():
    for attempt in range(3):
        try:
            outcome = await refresh_all()
            if not outcome or outcome.get("merchant_failures", 0) == 0:
                return
            LOG.warning("Bulk inventory refresh attempt %s had merchant fetch failures", attempt + 1)
        except Exception:  # noqa: BLE001
            LOG.exception("Bulk inventory refresh attempt %s failed", attempt + 1)
        if attempt < 2:
            await asyncio.sleep(120 * (attempt + 1))


def fresh_cache_coverage():
    if not PUBLIC:
        return 0
    return sum(1 for h in PUBLIC if fresh((_cache.get(h) or {}).get("checked_at"))) / len(PUBLIC)


async def refresh_loop():
    if fresh_cache_coverage() < 0.8:
        await refresh_all_with_retry()
    while True:
        local = now().astimezone(ZoneInfo("America/New_York"))
        target = local.replace(hour=8, minute=0, second=0, microsecond=0)
        if target <= local:
            target += timedelta(days=1)
        await asyncio.sleep((target.astimezone(timezone.utc) - now()).total_seconds())
        try:
            import lulu_ingest
            await lulu_ingest.run(set(SEED_PRODUCTS), on_done=reload_catalog, concurrency=2)
        except Exception:  # noqa: BLE001
            LOG.exception("Daily Lulu ingestion failed")
        try:
            import casual_ingest
            await casual_ingest.run(on_done=reload_catalog)
        except Exception:  # noqa: BLE001
            LOG.exception("Daily Casual Place ingestion failed")
        try:
            import chambray_ingest
            await chambray_ingest.run(on_done=reload_catalog)
        except Exception:  # noqa: BLE001
            LOG.exception("Daily Chambray ingestion failed")
        await refresh_all_with_retry()


async def _ingest_stores_if_empty():
    try:
        import chambray_ingest
        n = await db.chambray_catalog_products.count_documents({})
        if not n:
            LOG.info("Chambray catalog empty at startup; running initial ingestion")
            await chambray_ingest.run(on_done=reload_catalog)
    except Exception:  # noqa: BLE001
        LOG.exception("Startup Chambray ingestion failed")


async def start():
    try:
        await reload_catalog()
        await load_inventory_cache()
    except Exception:  # noqa: BLE001
        LOG.exception("Lulu catalog reload failed; serving the reviewed seed only")
    try:
        asyncio.create_task(_ingest_stores_if_empty())
    except Exception:  # noqa: BLE001
        pass
    if os.environ.get("STARTUP_WRITES", "1").lower() in {"0", "off", "false", "readonly"}:
        return
    await db.lulu_order_events.create_index([("order_id", 1), ("revision", 1)], unique=True)
    asyncio.create_task(refresh_loop())
    import color_enrichment
    asyncio.create_task(color_enrichment.enrich_missing(SHOPPABLE))
