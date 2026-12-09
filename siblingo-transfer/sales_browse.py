"""Public browse-sales: only exact, currently verified merchant markdowns.
Separate from the inactive internal sales division; never reads its mock/legacy index."""
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from db import db
import re
import lulu_catalog
import merchant_sizes

router = APIRouter(prefix="/api/on-sale")
EXCLUDED_MERCHANTS = {"leveret"}


def _with_optional_product_fields(out, p):
    import garment_form
    for key in ("season", "occasions", "color", "colors", "color_details", "subtype", "section_world"):
        if p.get(key):
            out[key] = p[key]
    if not out.get("subtype"):
        out["subtype"] = garment_form.garment_subtype(out.get("title") or p.get("title") or p.get("name"))
    if not out.get("section_world"):
        out["section_world"] = garment_form.world_for_category(garment_form.canonical_form(out.get("title") or p.get("title") or p.get("name"), out.get("category") or p.get("category"), p.get("clothing_type") or out.get("category") or p.get("category")))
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
        "seasons": sorted({lulu_catalog.display_season(i.get("season")) for i in items if i.get("season")}),
        "stores": sorted({i.get("retailer") for i in items if i.get("retailer")}),
        "sizes": sizes,
        "section_tree": lulu_catalog.section_tree(items),
    }


def _matches_size(item, wanted):
    if not wanted:
        return True
    have = {lulu_catalog.size_filter_key(s) for s in (item.get("sale") or {}).get("sizes") or [] if s}
    return any(merchant_sizes.matches(w, h) for w in wanted for h in have)


@router.get("/browse")
async def browse(q: str = Query("", max_length=100), occasion: str = "", department: str = "", category: str = "", season: str = "", lane: str = Query("", max_length=40), section_world: str = Query("", max_length=60), subcategory: str = Query("", max_length=60),
                 size: str = Query("", max_length=400), in_stock: bool = False, store: str = Query("", max_length=80),
                 colors: str = Query("", max_length=160), max_price: str = "", sort: str = "percent", compare: bool = False,
                 page: int = Query(1, ge=1), limit: int = Query(48, ge=1, le=96)):
    lulu = lulu_catalog.verified_sales()
    items = [_with_optional_product_fields({"id": i["handle"], "url": i["canonical_url"], **i}, i) for i in lulu["items"]]
    patpat, patpat_checked = await _patpat_markdowns()
    items += patpat
    items = [i for i in items if (i.get("retailer") or "").lower() not in EXCLUDED_MERCHANTS]
    all_items = list(items)
    facets = _facets(all_items)

    qf = q.casefold().strip()
    wanted_sizes = lulu_catalog.size_keys(size)
    wanted_colours = lulu_catalog._parse_colour_filters(colors)
    wanted_occasions = [o for o in occasion.split(",") if o]
    try:
        ceiling = lulu_catalog.money_cents(max_price) if max_price else None
    except (ValueError, ArithmeticError):
        raise HTTPException(400, "Enter a valid maximum price with up to two decimal places.")
    if sort not in {"percent", "price", "price_desc", "name"}:
        raise HTTPException(400, "Choose a supported sort order.")

    effective_lane = "Kids" if lane == "Kids / unisex" else lane
    def passes_noncolor(i):
        return ((not qf or qf in " ".join(str(x or "") for x in (i.get("title"), i.get("retailer"), i.get("category"))).casefold())
             and (not wanted_occasions or all(o in (i.get("occasions") or []) for o in wanted_occasions))
             and (not department or department in (i.get("departments") or []))
             and (not effective_lane or effective_lane in lulu_catalog.department_lanes(i))
             and (not section_world or section_world == (i.get("section_world") or "Clothing"))
             and (not subcategory or subcategory.casefold() == (i.get("subtype") or "other").casefold())
             and (not category or category == i.get("category"))
             and lulu_catalog.season_matches(season, i.get("season"))
             and (not store or (i.get("retailer") or "").casefold() == store.casefold())
             and _matches_size(i, wanted_sizes)
             and (ceiling is None or int(round(float((i.get("sale") or {}).get("current_price") or 0) * 100)) <= ceiling)
             and (not in_stock or bool((i.get("sale") or {}).get("sizes"))))

    def sort_items(source):
        out = list(source)
        if sort == "price":
            out.sort(key=lambda i: i["sale"]["current_price"])
        elif sort == "price_desc":
            out.sort(key=lambda i: -i["sale"]["current_price"])
        elif sort == "name":
            out.sort(key=lambda i: (i.get("title") or "").casefold())
        else:
            out.sort(key=lambda i: -i["sale"]["discount_percent"])
        return out

    noncolor_items = [i for i in items if passes_noncolor(i)]
    items = sort_items(i for i in noncolor_items if lulu_catalog._colour_match(i, wanted_colours))
    color_split = []
    if not items and len(wanted_colours) >= 2:
        seen = set()
        for role, colour in wanted_colours[:2]:
            lane_items = []
            for i in sort_items(i for i in noncolor_items if lulu_catalog._colour_match(i, [(role, colour)])):
                key = (i.get("retailer"), i.get("id"))
                if key in seen:
                    continue
                seen.add(key)
                lane_items.append(i)
            color_split.append({"role": role, "color": colour, "total": len(lane_items), "items": lane_items[:12]})

    comparison = None
    if compare:
        comparison = {
            "cheapest": sorted(items, key=lambda i: (i["sale"]["current_price"], -i["sale"]["discount_percent"]))[:12],
            "biggest_bargain": sorted(items, key=lambda i: (-i["sale"]["discount_percent"], i["sale"]["current_price"]))[:12],
        }
    total = len(items)
    start = (page - 1) * limit
    page_items = items[start:start + limit]
    sources = []
    for merchant in sorted({i.get("retailer") for i in all_items if i.get("retailer")}):
        merchant_items = [i for i in all_items if i.get("retailer") == merchant]
        sources.append({"merchant": merchant,
                        "method": "official partner catalog rows (exact SKUs)" if merchant == "PatPat" else "live store price + compare-at check",
                        "checked": len(merchant_items),
                        "refreshing": lulu["refreshing"] if merchant != "PatPat" else False,
                        "last_refresh": max((i.get("checked_at") or "" for i in merchant_items), default=None)})
    return JSONResponse(headers={"Cache-Control": "public, max-age=10, stale-while-revalidate=20"}, content={"items": page_items, "count": total, "page": page, "pages": (total + limit - 1) // limit, "facets": facets, "color_split": color_split, "comparison": comparison,
            "sources": sources,
            "empty_reason": None if items else ("The live store price check is still running — markdowns appear as sizes are verified." if lulu["refreshing"] and lulu["checked"] < lulu["total"]
                                                else "No verified markdowns match right now. We only list a sale when the store itself shows a lower price than its regular price on an in-stock size.")})
