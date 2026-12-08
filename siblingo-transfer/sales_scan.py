"""Product-based sales scan: re-reads each cataloged product's OWN listing (never a bulk crawl), captures exact-variant
price / compare-at / availability, keeps append-only price history, maintains the internal sales index and hands price
changes to the existing saved-search watch evaluator. Adapters are per storefront technology; failures are recorded, never guessed."""
import asyncio
import logging
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from db import db
from retailer_verify import match_variant

logger = logging.getLogger("uptoo.sales_scan")
UA = "SIBLINGO-sales-scan/1.0 (read-only check of our own cataloged listings)"
STATUS_KEY = "sales_scan:last"
SCAN_INTERVAL_SECONDS = 86400
PACE_SECONDS = 1.0
# Retailer → adapter. Shopify storefronts expose `<product url>.js`; a retailer not listed here falls back to that adapter
# only when the URL answers with Shopify product JSON. Non-Shopify / blocked retailers need a feed (merchants.generic_feed).
RETAILER_ADAPTERS = {"Leveret": "shopify_storefront_json", "PatPat": "impact_catalog_feed", "QA106": "shopify_storefront_json"}  # PatPat: official Impact feed, never storefront probing
DIRECT_CATALOG_RETAILERS = {"Lulu Kids Clothing", "The Casual Place"}  # authoritative daily direct-catalog refresh; never re-probed here
SCAN_FILTER = {"canonical_url": {"$regex": "^https://"}, "is_test": {"$ne": True}, "demo": {"$ne": True}, "test_only": {"$ne": True},
               "archived": {"$ne": True}, "archived_at": {"$exists": False}, "legacy_unaffiliated": {"$ne": True}}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _cents(v):
    try:
        return round(float(v) / 100, 2) if v is not None else None
    except (TypeError, ValueError):
        return None


class AdapterBlocked(Exception):
    """Retailer refused the server-side read (Cloudflare/bot wall). Needs an official feed instead."""


async def shopify_storefront_json(url: str, cx: httpx.AsyncClient) -> dict:
    r = await cx.get(url.split("?")[0].rstrip("/") + ".js", headers={"Accept": "application/json"})
    if r.status_code in (403, 429, 503) and ("cloudflare" in r.text.lower() or "cf-ray" in {k.lower() for k in r.headers}):
        raise AdapterBlocked(f"HTTP {r.status_code} Cloudflare challenge")
    r.raise_for_status()
    try:
        data = r.json()
    except ValueError as e:
        raise ValueError(f"non-JSON response ({r.headers.get('content-type', '?')})") from e
    if not isinstance(data, dict) or "variants" not in data:
        raise ValueError("not Shopify product JSON")
    return data


ADAPTERS = {"shopify_storefront_json": shopify_storefront_json}


def pick_variant(p: dict, listing: dict):
    """Exact variant: stored retailer variant id → stored SKU(s) → size/color match. Never a guess across colours/sizes."""
    variants = listing.get("variants") or []
    rid = str(p.get("retailer_variant_id") or "")
    if rid:
        for v in variants:
            if str(v.get("id")) == rid:
                return v, "retailer_variant_id"
    skus = {str(s) for s in [p.get("retailer_sku"), p.get("sku")] if s} | {str(s) for s in (p.get("variant_skus") or {}).values()}
    size = (p.get("sizes") or [p.get("size") or ""])[0]
    if skus:
        hits = [v for v in variants if str(v.get("sku") or "") in skus]
        if len(hits) == 1:
            return hits[0], "sku"
        if hits and size:
            by_size = [v for v in hits if any((o or "").strip().lower() == size.strip().lower() for o in (v.get("option1"), v.get("option2"), v.get("option3")))]
            if len(by_size) == 1:
                return by_size[0], "sku+size"
    v = match_variant(listing, size, p.get("color") or "") if size else None
    return (v, "size+color") if v else (None, None)


def sale_facts(price, compare_at):
    if price is None or compare_at is None or compare_at <= price or price <= 0:
        return None
    amt = round(compare_at - price, 2)
    return {"original_price": compare_at, "current_price": price, "discount_amount": amt, "discount_percent": round(amt / compare_at * 100, 1)}


async def _record_history(p: dict, price, compare_at, availability, now: str):
    prev_price, prev_av = p.get("price"), p.get("availability")
    last = await db.price_history.find_one({"product_id": p["id"]}, sort=[("at", -1)])
    change = []
    if last is None:
        change.append("initial")
    if price is not None and prev_price is not None and price != prev_price:
        change.append("price_drop" if price < prev_price else "price_rise")
    if availability and prev_av and availability != prev_av:
        change.append("stock_change")
    if last is not None and (last.get("compare_at_price") or None) != (compare_at or None):
        change.append("compare_at_change")
    if not change:
        return None
    rec = {"product_id": p["id"], "retailer": p.get("retailer"), "at": now, "price": price, "compare_at_price": compare_at, "availability": availability,
           "prev_price": prev_price, "prev_availability": prev_av, "change": change, "source": "sales_scan"}
    await db.price_history.insert_one(rec)
    return change


async def _upsert_sales_index(p: dict, v: dict, price, compare_at, availability, now: str):
    facts = sale_facts(price, compare_at)
    if not facts or availability != "in_stock":
        await db.sales_index.update_one({"product_id": p["id"]}, {"$set": {"active": False, "deactivated_at": now, "reason": "no_verified_discount" if not facts else "out_of_stock"}})
        return False
    doc = {"product_id": p["id"], "active": True, "internal_only": True, "public": False, "merchant": p.get("retailer"), "brand": p.get("brand"),
           "name": p.get("name"), "canonical_url": p.get("canonical_url"), "affiliate_url": p.get("affiliate_url"), "image": p.get("image"),
           "department": p.get("department"), "gender": p.get("gender"), "category": p.get("category") or p.get("clothing_type"),
           "variant": {"id": str(v.get("id")), "sku": v.get("sku"), "title": v.get("title"), "size": (p.get("sizes") or [p.get("size")])[0]},
           **facts, "currency": p.get("currency") or "USD", "availability": availability,
           "sort_bargain": facts["discount_percent"], "sort_cheapest": price, "verified_at": now, "updated_at": now,
           "product_hidden": bool(p.get("hidden")), "product_approved": bool(p.get("approved"))}
    await db.sales_index.update_one({"product_id": p["id"]}, {"$set": doc, "$setOnInsert": {"first_seen_at": now}}, upsert=True)
    return True


async def run_sales_scan(retailers=None, fetcher=None, pace: float = PACE_SECONDS) -> dict:
    now = _now()
    q = dict(SCAN_FILTER)
    if retailers:
        q["retailer"] = {"$in": list(retailers)}
    prods = await db.products.find(q).to_list(5000)
    out = {"started_at": now, "products_checked": 0, "verified": 0, "failed": 0, "variant_not_found": 0, "price_changes": 0, "stock_changes": 0,
           "sales_indexed": 0, "sales_deactivated": 0, "retailers": {}}
    cache = {}
    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": UA}) as cx:
        for p in prods:
            retailer = p.get("retailer") or urlparse(p["canonical_url"]).netloc
            adapter_name = RETAILER_ADAPTERS.get(retailer)
            rs = out["retailers"].setdefault(retailer, {"adapter": adapter_name, "checked": 0, "verified": 0, "failed": 0, "skipped": 0, "errors": {}})
            if retailer in DIRECT_CATALOG_RETAILERS:
                rs["skipped"] += 1
                rs["errors"]["handled_by_direct_catalog_refresh"] = rs["errors"].get("handled_by_direct_catalog_refresh", 0) + 1
                continue
            if not adapter_name:
                # No supported read-only adapter for this storefront: never probe or bulk-crawl it; a feed/adapter is required.
                rs["skipped"] += 1
                rs["errors"]["adapter_missing_feed_required"] = rs["errors"].get("adapter_missing_feed_required", 0) + 1
                continue
            if adapter_name == "impact_catalog_feed":
                rs["skipped"] += 1  # refreshed by impact_feed_refresh in the same daily run
                rs["errors"]["handled_by_impact_feed"] = rs["errors"].get("handled_by_impact_feed", 0) + 1
                continue
            adapter = ADAPTERS[adapter_name]
            url = p["canonical_url"].split("?")[0]
            out["products_checked"] += 1
            rs["checked"] += 1
            if url not in cache:
                try:
                    if pace:
                        await asyncio.sleep(pace)
                    cache[url] = await (fetcher(url, cx) if fetcher else adapter(url, cx))
                except AdapterBlocked as e:
                    cache[url] = {"_error": f"blocked: {e}", "_kind": "blocked_feed_required"}
                except Exception as e:
                    err = str(e)[:140]
                    cache[url] = {"_error": err, "_kind": "destination_invalid" if re.search(r"\b(404|410)\b", err) else "fetch_failed"}
            listing = cache[url]
            if "_error" in listing:
                out["failed"] += 1
                rs["failed"] += 1
                rs["errors"][listing["_kind"]] = rs["errors"].get(listing["_kind"], 0) + 1
                prev = p.get("sales_scan") or {}
                # Transient/blocked failures keep every previously verified fact; only the attempt is recorded.
                await db.products.update_one({"_id": p["_id"]}, {"$set": {"sales_scan": {**prev, "last_attempt_at": now, "last_attempt_status": listing["_kind"], "last_attempt_error": listing["_error"]}}})
                continue
            v, how = pick_variant(p, listing)
            if not v:
                out["variant_not_found"] += 1
                rs["errors"]["variant_not_found"] = rs["errors"].get("variant_not_found", 0) + 1
                await db.products.update_one({"_id": p["_id"]}, {"$set": {"sales_scan": {**(p.get("sales_scan") or {}), "last_attempt_at": now, "last_attempt_status": "variant_not_found"}}})
                continue
            price, compare_at = _cents(v.get("price")), _cents(v.get("compare_at_price"))
            availability = "in_stock" if v.get("available") else "out_of_stock"
            change = await _record_history(p, price, compare_at, availability, now)
            if change and ("price_drop" in change or "price_rise" in change):
                out["price_changes"] += 1
            if change and "stock_change" in change:
                out["stock_changes"] += 1
            patch = {"price": price, "observed_price": price, "compare_at_price": compare_at, "availability": availability,
                     "retailer_variant_id": str(v.get("id")), "retailer_sku": v.get("sku") or p.get("retailer_sku"), "retailer_variant_title": v.get("title"),
                     "price_verified": True, "price_verified_at": now, "stock_verified": True, "stock_verified_at": now, "last_verified": now,
                     "sales_scan": {"status": "verified", "at": now, "matched_by": how, "price": price, "compare_at_price": compare_at, "availability": availability}}
            if compare_at and price and compare_at > price:
                patch["original_price"] = compare_at
                patch["discount_percent"] = sale_facts(price, compare_at)["discount_percent"]
            if change and ("price_drop" in change or "price_rise" in change):
                patch.update({"price_changed_from": p.get("price"), "price_changed_at": now})
            await db.products.update_one({"_id": p["_id"]}, {"$set": patch})
            if await _upsert_sales_index({**p, **patch}, v, price, compare_at, availability, now):
                out["sales_indexed"] += 1
            elif (p.get("compare_at_price") or 0) > (p.get("price") or 0):
                out["sales_deactivated"] += 1
            out["verified"] += 1
            rs["verified"] += 1
    out["finished_at"] = _now()
    out["active_sales_total"] = await db.sales_index.count_documents({"active": True})
    await db.meta.update_one({"key": STATUS_KEY}, {"$set": {"key": STATUS_KEY, **out}}, upsert=True)
    logger.info("sales scan: %s", {k: v for k, v in out.items() if k != "retailers"})
    return out


async def status() -> dict:
    last = await db.meta.find_one({"key": STATUS_KEY}, {"_id": 0}) or {}
    last["active_sales_total"] = await db.sales_index.count_documents({"active": True})
    last["history_rows"] = await db.price_history.count_documents({})
    cache_rows = await db.merchant_inventory_cache.find({}, {"checked_at": 1}).to_list(5000)
    now_dt = datetime.now(timezone.utc)
    fresh_count = 0
    for row in cache_rows:
        try:
            checked = datetime.fromisoformat(str(row.get("checked_at") or "").replace("Z", "+00:00"))
            fresh_count += bool(checked.tzinfo and (now_dt - checked).total_seconds() <= 26 * 3600)
        except (TypeError, ValueError):
            pass
    last["direct_catalog_cache"] = {"products": len(cache_rows), "fresh_within_26h": fresh_count,
                                    "coverage": round(fresh_count / len(cache_rows), 4) if cache_rows else 0}
    last["scan_interval_hours"] = SCAN_INTERVAL_SECONDS // 3600
    last["architecture"] = "Lulu/Casual sale truth comes from direct catalog inventory refresh; this legacy product scan covers only retailers with explicit adapters and PatPat uses the Impact feed."
    return last
