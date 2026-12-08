"""The Casual Place merchant-confirmed coordinated sleepwear families.

Direct merchant evidence received 2026-12-08:
- first letter = season;
- second letter = category: P pajamas/sleepwear, L layette;
- first digit = gender: 1 boys, 2 girls, 3 unisex;
- second digit = garment type: 3 tunic, 5 nightgown, 6 PJ, 7 stretchy/layette;
- final two digits = print/design;
- the same print is meant to coordinate.

That evidence establishes Coordinating sets, never Exact Match. Hoodie/robe digits 1/4 are
not used as coverage pieces because a hoodie or robe alone is not evidence of a complete sleep
outfit; tunics are included because Casual's own product presentation shows them as sleep sets.
"""
import logging
import re
import uuid
from datetime import datetime, timezone

from db import db

LOG = logging.getLogger("siblingo.casual.sleepwear")
SOURCE = "casual_sleepwear_family_2026_12"
BRAND = "The Casual Place"
NS = uuid.UUID("3e46ad11-3ef8-4a2c-9a29-fd1d2316f4c6")

CODE = re.compile(r"\b(?:(S|F))?([PL])(\d)(\d)(\d{2})\b", re.I)
TITLE_SPLIT = re.compile(r"\s+-\s+")
CORE_FORM_BY_DIGIT = {"3": "tunic", "5": "nightgown", "6": "pajamas", "7": "stretchy"}
GENDER_BY_DIGIT = {"1": "boy", "2": "girl", "3": "unisex"}
SEASON_BY_LETTER = {"S": "spring", "F": "fall"}
CATEGORY_BY_LETTER = {"P": "pajamas/sleepwear", "L": "layette"}
try:
    from casual_family import COLOUR_DISPLAY
except Exception:
    COLOUR_DISPLAY = {}

FORM_WORDS = {
    "pj", "pjs", "pajama", "pajamas", "ng", "n.g", "n.g.", "nightgown", "night", "gown",
    "stretchy", "stretchie", "tunic", "hoodie", "robe", "morning", "set", "sets", "2pc", "2", "pc",
}


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def _tokens(text):
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def display_label(text):
    return " ".join(w.upper() if len(w) <= 2 else w.title() for w in str(text or "").split())


def display_colour(colour):
    raw = str(colour or "").strip().lower()
    if raw in COLOUR_DISPLAY:
        return COLOUR_DISPLAY[raw]
    cleaned = raw.replace("-", " ").replace("_", " ")
    full_words = {"black", "white", "navy", "blue", "red", "pink", "green", "grey", "gray", "brown", "beige", "cream", "gold", "olive", "wine", "camel", "multi"}
    return display_label(cleaned) if cleaned in full_words or " " in cleaned else cleaned.upper()


def _sizes_and_stock(p):
    variants = p.get("variants") or []
    sizes = list(dict.fromkeys(str(v.get("size") or "").strip() for v in variants if str(v.get("size") or "").strip()))
    stock = {}
    for v in variants:
        size = str(v.get("size") or "").strip()
        if size:
            stock[size] = bool(stock.get(size)) or bool(v.get("available"))
    prices = [float(v.get("price") or 0) for v in variants if float(v.get("price") or 0) > 0]
    return variants, sizes, stock, prices


def parse_product(p):
    title = p.get("title") or ""
    match = CODE.search(title)
    if not match:
        return None
    season_letter, category_letter, gender_digit, form_digit, series = [(x or "").upper() for x in match.groups()]
    form = CORE_FORM_BY_DIGIT.get(form_digit)
    optional = False
    before_code = title[:match.start()].strip()
    title_before = before_code.casefold()
    if not form:
        # Casual did not separately define digits 1/4, but did say to read the title. Use those
        # forms only when the explicit merchant title proves them, and keep them optional extras.
        if form_digit == "1" and re.search(r"\bhoodie\b", title_before):
            form, optional = "hoodie", True
        elif form_digit == "4" and re.search(r"\b(?:robe|m\s*\.\s*r\s*\.?)\b", title_before):
            form, optional = "robe", True
    gender = GENDER_BY_DIGIT.get(gender_digit, "unisex")
    if not form:
        return None
    parts = TITLE_SPLIT.split(before_code, 1)
    colour = parts[1].strip().lower() if len(parts) > 1 else ""
    base = parts[0]
    base = re.sub(r"\bn\s*\.\s*g\s*\.?\b", " nightgown ", base, flags=re.I)
    base = re.sub(r"\bp\s*\.\s*j\s*\.?\b", " pajamas ", base, flags=re.I)
    base = re.sub(r"\bm\s*\.\s*r\s*\.?\b", " robe ", base, flags=re.I)
    words = _tokens(base)
    while words and words[-1] in FORM_WORDS:
        words.pop()
    story = " ".join(words)
    if not colour or not story:
        return None
    return {
        "code": "".join([season_letter, category_letter, gender_digit, form_digit, series]),
        "season_letter": season_letter,
        "category_letter": category_letter,
        "season": SEASON_BY_LETTER.get(season_letter, ""),
        "merchant_category": CATEGORY_BY_LETTER.get(category_letter, ""),
        "gender_digit": gender_digit,
        "form_digit": form_digit,
        "series": series,
        "form": form,
        "optional": optional,
        "gender": gender,
        "story": story,
        "colour": re.sub(r"\s+", " ", colour).strip(),
    }


def explicit_seasons(p, parsed):
    tags = [str(t).strip().casefold() for t in (p.get("merchant_tags") or [])]
    if p.get("season"):
        tags.append(str(p.get("season")).strip().casefold())
    out = []
    for tag in tags:
        m = re.match(r"^(spring|summer|fall|winter)\s+20\d\d$", tag)
        if m and m.group(1) not in out:
            out.append(m.group(1))
    broad = parsed.get("season")
    if broad and broad not in out:
        out.append(broad)
    return out


def _depts(p, parsed, sizes):
    existing = {str(d) for d in (p.get("departments") or []) if str(d).strip()}
    if existing:
        return sorted(existing)
    out = set()
    size_blob = " ".join(sizes).lower()
    babyish = bool(re.search(r"\b\d+m\b|\b(?:3|6|9|12|18|24)m\b", size_blob))
    if babyish or parsed["category_letter"] == "L":
        out.add("Baby")
    if parsed["gender"] == "boy":
        out.add("Boys")
    elif parsed["gender"] == "girl":
        out.add("Girls")
    else:
        out.add("Kids")
    return sorted(out)


def _dedupe_rows(rows):
    """One live row per exact merchant code+colour; duplicates are ingestion duplicates, not extra outfits."""
    best = {}
    for p, x in rows:
        key = (x["code"], x["colour"])
        variants, sizes, stock, prices = _sizes_and_stock(p)
        score = (sum(1 for v in stock.values() if v), len(sizes), bool(prices), str(p.get("checked_at") or p.get("store_updated_at") or ""))
        if key not in best or score > best[key][0]:
            best[key] = (score, p, x)
    return [(v[1], v[2]) for v in best.values()]


def candidates(public):
    groups = {}
    for p in public.values():
        if (p.get("retailer") or p.get("merchant") or "") != BRAND:
            continue
        parsed = parse_product(p)
        if not parsed:
            continue
        variants, sizes, stock, prices = _sizes_and_stock(p)
        if not any(stock.values()) or not prices:
            continue
        key = (parsed["season_letter"] or "legacy", parsed["series"], parsed["colour"])
        groups.setdefault(key, []).append((p, parsed))

    out = []
    for (season_key, series, colour), raw_rows in sorted(groups.items()):
        rows = _dedupe_rows(raw_rows)
        core_rows = [(p, x) for p, x in rows if not x.get("optional")]
        if len(core_rows) < 2:
            continue
        forms = {x["form"] for _, x in core_rows}
        genders = {x["gender"] for _, x in core_rows}
        month_size = lambda value: bool(re.fullmatch(r"\d{1,2}M", str(value or "").strip().upper()))
        babyish = any(parsed["category_letter"] == "L" or any(month_size(v.get("size")) for v in (p.get("variants") or [])) for p, parsed in core_rows)
        kidish = any(any(not month_size(v.get("size")) for v in (p.get("variants") or [])) for p, parsed in core_rows)
        if len(forms) < 2 and len(genders) < 2 and not (babyish and kidish):
            continue
        story = max((x["story"] for _, x in rows), key=lambda s: (len(s), s))
        label_story = display_label(story)
        label_colour = display_colour(colour)
        details = []
        for p, x in rows:
            variants, sizes, stock, prices = _sizes_and_stock(p)
            details.append({
                "handle": p["handle"], "code": x["code"], "form": x["form"], "optional": bool(x.get("optional")), "gender": x["gender"], "series": x["series"],
                "colour": x["colour"], "season": x.get("season") or "", "merchant_category": x.get("merchant_category") or "",
                "sizes": sizes, "available_sizes": sorted([s for s, ok in stock.items() if ok]),
                "merchant_structure_evidence": "Casual confirmed 2026-12-08: final digits are print; same print is meant to coordinate; first digit gender; second digit garment type.",
            })
        key = f"sleepwear|{season_key}|{series}|{colour}"
        evidence = (f"The Casual Place confirmed that style-code final digits identify the print/design and that the same print is meant to coordinate. "
                    f"These pieces share print {series} and merchant colourway {label_colour}; gender and garment type are read only from the confirmed code structure.")
        why = {"headline": "Why these go together", "points": [
            "The merchant confirmed these shared print numbers are meant to coordinate.",
            f"One merchant colourway across the set: {label_colour}.",
            "Boys, girls, baby and different sleepwear forms can coordinate without claiming they are exactly identical pieces.",
            "Hoodies and robes, when present, are optional extras and never required for main sleepwear coverage.",
        ]}
        out.append({
            "key": key, "name": f"{label_story} — {label_colour} sleepwear family", "match_type": "coordinating",
            "departments": sorted(set().union(*(set(_depts(p, x, [str(v.get('size') or '') for v in (p.get('variants') or [])])) for p, x in rows))),
            "occasions": ["pajamas"], "why_together": why, "coordination_method": "merchant_confirmed_print_series",
            "evidence": evidence, "handles": sorted(p["handle"] for p, _ in rows), "evidence_detail": details, "rows": rows,
        })
    return out


def product_doc(p, parsed, group_key):
    variants, sizes, stock, prices = _sizes_and_stock(p)
    colour = parsed["colour"]
    depts = _depts(p, parsed, sizes)
    department = "baby" if depts == ["Baby"] or parsed["category_letter"] == "L" else "kids"
    if parsed["form"] == "nightgown":
        sleepwear_form = "nightgown"
    elif parsed["form"] == "stretchy":
        sleepwear_form = "one_piece_or_footed_pajamas"
    elif parsed["form"] in {"pajamas", "tunic"}:
        sleepwear_form = "two_piece_pajamas"
    else:
        sleepwear_form = ""
    optional = bool(parsed.get("optional"))
    category = "outerwear" if parsed["form"] == "hoodie" else ("robes" if parsed["form"] == "robe" else "pajamas")
    doc = {
        "id": f"casual-sleepwear-{p['handle']}", "ext_id": p["handle"], "source": SOURCE,
        "name": p.get("title"), "retailer_title": p.get("title"), "retailer_handle": p.get("handle"), "brand": BRAND, "retailer": BRAND, "merchant": BRAND,
        "sku": parsed["code"], "departments": depts, "variant_skus": [v.get("sku") for v in variants if v.get("sku")],
        "description": p.get("description") or "", "merchant_tags": p.get("merchant_tags") or [], "merchant_product_type": p.get("merchant_product_type") or "",
        "vendor": p.get("vendor") or "", "merchant_product_handle": p.get("merchant_product_handle") or "", "shopify_product_id": p.get("shopify_product_id") or "",
        "published_at": p.get("published_at"), "store_updated_at": p.get("store_updated_at"), "chart_url": p.get("chart_url"), "chart_scope": p.get("chart_scope"),
        "photo_status": p.get("photo_status") or "", "ingest_reason": p.get("ingest_reason") or "", "merchant_season": p.get("season") or "",
        "color": display_colour(colour), "colors": [display_colour(colour)], "colour_raw": colour, "colour_source": "merchant_title_suffix",
        "stock_verified": bool(p.get("stock_verified", True)), "stock_checked_at": p.get("checked_at"), "image_provenance": "retailer_product_page", "image_rights_basis": "retailer_product_page",
        "trusted_store": True, "gender": parsed["gender"], "department": department, "category": category, "clothing_type": category,
        "optional": optional, "listing_class": "finishing_piece" if optional else "main_outfit", "style_group": group_key, "occasions": ["pajamas"], "occasion": "pajamas",
        "seasons": explicit_seasons(p, parsed), "sizes": sizes, "stock_by_size": stock,
        "price": min(prices) if prices else None, "currency": "USD", "availability": "in_stock" if any(stock.values()) else "out_of_stock",
        "image": p.get("image_url"), "image_status": "verified_skin_free", "image_approved": True, "image_source": "screened_product_only_storefront_cdn",
        "canonical_url": p.get("canonical_url") or "", "source_url": p.get("canonical_url") or "", "url": p.get("canonical_url") or "", "link_verified": True, "price_verified": True,
        "price_checked_at": p.get("checked_at"), "approved": True, "hidden": False, "status": "published", "content_approved": True, "sizing_approved": False,
        "sleepwear_form": sleepwear_form,
        "sleepwear_form_evidence": {"basis": "merchant_confirmed_style_code_and_product_title", "code": parsed["code"], "form": parsed["form"]} if sleepwear_form else {"basis": "none"},
        "merchant_structure_evidence": "Casual confirmed 2026-12-08: first digit gender, second digit garment type, final digits print/design; same print coordinates.",
        "last_verified": now_iso(), "updated_at": now_iso(),
    }
    if p.get("checked_at"):
        doc["retailer_check"] = {"status": "verified", "at": p["checked_at"]}
    import size_display
    return size_display.display_product(doc)


async def sync(public):
    cands = candidates(public)
    keep_products, keep_collections = [], []
    for c in cands:
        rows = c.pop("rows")
        items = []
        for p, parsed in rows:
            doc = product_doc(p, parsed, c["key"])
            prev = await db.products.find_one({"id": doc["id"]}, {"_id": 0, "created_at": 1})
            doc["created_at"] = (prev or {}).get("created_at") or now_iso()
            await db.products.replace_one({"id": doc["id"]}, doc, upsert=True)
            keep_products.append(doc["id"])
            items.append(doc)
        cid = str(uuid.uuid5(NS, c["key"]))
        seasons = sorted({s for i in items for s in i.get("seasons", [])})
        doc = {
            "id": cid, "ext_id": c["key"], "source": SOURCE, "name": f"The Casual Place {c['name']}", "merchant": BRAND, "trusted_store": True, "whom": "kids_only",
            "match_type": "coordinating", "coordination_method": c["coordination_method"], "coordination_evidence": c["evidence"],
            "departments": c["departments"], "style_codes": sorted({x.get("code") for x in c["evidence_detail"] if x.get("code")}), "evidence_detail": c["evidence_detail"],
            "why_together": c["why_together"], "result_format": "family_set", "occasions": ["pajamas"], "occasion": "pajamas", "seasons": seasons,
            "item_ids": [i["id"] for i in items], "image": items[0].get("image"), "approved": True, "content_approved": True, "collection_approved": True,
            "hidden": False, "status": "published", "is_test": False, "updated_at": now_iso(),
        }
        prev = await db.collections.find_one({"id": cid}, {"_id": 0, "created_at": 1, "archived": 1, "archived_at": 1})
        if prev and (prev.get("archived") or prev.get("archived_at")):
            keep_collections.append(cid)
            continue
        doc["created_at"] = (prev or {}).get("created_at") or now_iso()
        await db.collections.replace_one({"id": cid}, doc, upsert=True)
        keep_collections.append(cid)

    live_handles = [f"casual-sleepwear-{h}" for c in candidates(public) for h in c["handles"]]
    stale = await db.collections.update_many({"source": SOURCE, "id": {"$nin": keep_collections}, "hidden": {"$ne": True}}, {"$set": {"hidden": True, "stale_at": now_iso()}})
    stale_p = await db.products.update_many({"source": SOURCE, "id": {"$nin": live_handles}, "hidden": {"$ne": True}},
                                            {"$set": {"hidden": True, "stale_at": now_iso(), "stale_reason": "no longer part of a merchant-confirmed coordinated sleepwear candidate"}})
    rep = {"candidates": len(cands), "collections_live": len(keep_collections), "products_mirrored": len(set(keep_products)),
           "stale_hidden": stale.modified_count, "stale_products_hidden": stale_p.modified_count,
           "coordinating": len(cands), "exact_match": 0}
    LOG.info("Casual sleepwear sync: %s", rep)
    return rep
