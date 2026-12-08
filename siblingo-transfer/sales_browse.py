"""Public browse-sales: only exact, currently verified merchant markdowns.
Separate from the inactive internal sales division; never reads its mock/legacy index."""
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from db import db
import re
import lulu_catalog

router = APIRouter(prefix="/api/on-sale")
EXCLUDED_MERCHANTS = {"leveret"}


def _with_optional_product_fields(out, p):
    for key in ("season", "occasions", "color", "colors", "color_details"):
        if p.get(key):
            out[key] = p[key]
    return out


async def _patpat_markdowns() -> tuple[list, str | None]:
    out, checked_at = [], None
    q = {"source": "impact_catalog_feed", "approved": True, "hidden": {"$ne": True}, "is_test": {"$ne": True}}
    async for p in db.products.find(q, {"_id": 0}):
        checked_at = max(checked_at or "", (p.get("last_refresh") or {}).get("at") or p.get("source_captured_at") or "")
        on = [v for v in p.get("variants") or [] if v.get("original_price") and v.get("availability") == "in_stock" and v["original_price"] > v["price"] > 0]
        if not on:
            continue
        best = max(on, key=lambda v: v["original_price"] - v["price"])
        amt = round(best["original_price"] - best["price"], 2)
        row = {"id": p["id"], "title": p["name"], "image_url": p.get("image"), "url": best.get("affiliate_url") or p.get("affiliate_url") or p.get("canonical_url"),
               "retailer": p.get("retailer") or "PatPat", "category": p.get("category"), "departments": [p.get("department")] if p.get("department") else [],
               "sale": {"original_price": best["original_price"], "current_price": best["price"], "discount_amount": amt,
                        "discount_percent": round(amt / best["original_price"] * 100, 1), "sizes": [v["size"] for v in on if v.get("size")], "verified": "official_partner_catalog"},
               "checked_at": (p.get("last_refresh") or {}).get("at")}
        out.append(_with_optional_product_fields(row, p))
    return out, checked_at or None


def _size_sort_key(label):
    return (0 if "M" in label.upper() else 1,
            tuple((0, int(t)) if t.isdigit() else (1, t) for t in re.split(r"(\d+)", label.upper()) if t))


def _facets(items):
    import lulu_ingest
    size_labels = {}
    for i in items:
        for size in (i.get("sale") or {}).get("sizes") or []:
            if size:
                size_labels[lulu_catalog.size_filter_key(size)] = lulu_ingest.display_size(size).upper()
    sizes = sorted(size_labels.values(), key=_size_sort_key)
    return {
        "occasions": sorted({o for i in items for o in (i.get("occasions") or []) if o}),
        "departments": sorted({d for i in items for d in (i.get("departments") or []) if d}),
        "categories": sorted({i.get("category") for i in items if i.get("category")}),
        "seasons": sorted({i.get("season") for i in items if i.get("season")}),
        "stores": sorted({i.get("retailer") for i in items if i.get("retailer")}),
        "sizes": sizes,
    }


def _matches_size(item, wanted):
    if not wanted:
        return True
    have = {lulu_catalog.size_filter_key(s) for s in (item.get("sale") or {}).get("sizes") or [] if s}
    return bool(have & wanted)


@router.get("/browse")
async def browse(q: str = Query("", max_length=100), occasion: str = "", department: str = "", category: str = "", season: str = "",
                 size: str = Query("", max_length=400), in_stock: bool = False, store: str = Query("", max_length=80),
                 colors: str = Query("", max_length=160), max_price: str = "", sort: str = "percent",
                 page: int = Query(1, ge=1), limit: int = Query(48, ge=1, le=96)):
    lulu = lulu_catalog.verified_sales()
    items = [{"id": i["handle"], "url": i["canonical_url"], **i} for i in lulu["items"]]
    patpat, patpat_checked = await _patpat_markdowns()
    items += patpat
    items = [i for i in items if (i.get("retailer") or "").lower() not in EXCLUDED_MERCHANTS]
    facets = _facets(items)

    qf = q.casefold().strip()
    wanted_sizes = lulu_catalog.size_keys(size)
    wanted_colours = lulu_catalog._parse_colour_filters(colors)
    wanted_occasions = [o for o in occasion.split(",") if o]
    try:
        ceiling = lulu_catalog.money_cents(max_price) if max_price else None
    except (ValueError, ArithmeticError):
        raise HTTPException(400, "Enter a valid maximum price with up to two decimal places.")
    if sort not in {"percent", "price", "name"}:
        raise HTTPException(400, "Choose a supported sort order.")

    items = [i for i in items
             if (not qf or qf in " ".join(str(x or "") for x in (i.get("title"), i.get("retailer"), i.get("category"))).casefold())
             and (not wanted_occasions or all(o in (i.get("occasions") or []) for o in wanted_occasions))
             and (not department or department in (i.get("departments") or []))
             and (not category or category == i.get("category"))
             and (not season or season == i.get("season"))
             and (not store or (i.get("retailer") or "").casefold() == store.casefold())
             and _matches_size(i, wanted_sizes)
             and lulu_catalog._colour_match(i, wanted_colours)
             and (ceiling is None or int(round(float((i.get("sale") or {}).get("current_price") or 0) * 100)) <= ceiling)
             and (not in_stock or bool((i.get("sale") or {}).get("sizes")))]

    if sort == "price":
        items.sort(key=lambda i: i["sale"]["current_price"])
    elif sort == "name":
        items.sort(key=lambda i: (i.get("title") or "").casefold())
    else:
        items.sort(key=lambda i: -i["sale"]["discount_percent"])

    total = len(items)
    start = (page - 1) * limit
    page_items = items[start:start + limit]
    extra_merchants = sorted({i.get("retailer") for i in items if i.get("retailer") and i.get("retailer") not in {"Lulu Kids Clothing", "PatPat"}})
    sources = [{"merchant": "Lulu Kids Clothing", "method": "live store price + compare-at check", "checked": lulu["checked"], "total": lulu["total"], "refreshing": lulu["refreshing"], "last_refresh": lulu["last_refresh"]},
               {"merchant": "PatPat", "method": "official partner catalog rows (exact SKUs)", "checked": len(patpat), "last_refresh": patpat_checked}]
    for merchant in extra_merchants:
        merchant_items = [i for i in items if i.get("retailer") == merchant]
        sources.append({"merchant": merchant, "method": "live store price + compare-at check", "checked": len(merchant_items), "last_refresh": max((i.get("checked_at") or "" for i in merchant_items), default=None)})
    return JSONResponse(headers={"Cache-Control": "public, max-age=10, stale-while-revalidate=20"}, content={"items": page_items, "count": total, "page": page, "pages": (total + limit - 1) // limit, "facets": facets,
            "sources": sources,
            "empty_reason": None if items else ("Lulu's live price check is still running — markdowns appear as sizes are verified." if lulu["refreshing"] and lulu["checked"] < lulu["total"]
                                                else "No verified markdowns match right now. We only list a sale when the store itself shows a lower price than its regular price on an in-stock size.")})
