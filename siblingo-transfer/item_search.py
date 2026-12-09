"""Cross-retailer exact-size item search.

This search compares exact merchant size labels, including exact components explicitly
printed inside one merchant label (4/5 can be found as 4 or 5). It never converts sizes,
interpolates ranges, predicts fit, or guesses availability; unverified stock is explicitly unknown.
"""
import asyncio
import re
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Query

from db import db
from listing_gate import SAFE_IMAGE_STATUSES
from lulu_catalog import SHOPPABLE, parse_time, public_product, refresh_one, size_filter_key
import size_display
import merchant_sizes

router = APIRouter(prefix="/api/item-search", tags=["item-search"])

STOPWORDS = {
    "a", "an", "and", "at", "for", "from", "in", "is", "it", "of", "on", "or",
    "the", "to", "with", "my", "his", "her", "their", "child", "children", "kids", "kid",
}
DEAD_AVAILABILITY = {"out_of_stock", "sold_out", "expired", "removed", "unavailable", "marked_for_replacement"}

COLOR_FAMILY_WORDS = {
    "red": ["red", "burgundy", "maroon", "wine"],
    "orange": ["orange", "coral", "rust"],
    "yellow": ["yellow", "mustard", "gold"],
    "green": ["green", "olive", "sage", "mint", "emerald"],
    "blue": ["blue", "denim", "royal", "sky", "turquoise"],
    "navy": ["navy"],
    "purple": ["purple", "lavender", "lilac", "plum"],
    "pink": ["pink", "rose", "blush"],
    "cream": ["cream", "ivory", "beige", "ecru"],
    "white": ["white"],
    "grey": ["grey", "gray", "charcoal", "silver"],
    "black": ["black"],
    "brown": ["brown", "khaki", "camel", "tan"],
}


def same_color_family(value, color):
    value = (value or "").strip().casefold()
    color = (color or "").strip().casefold()
    if not value or not color:
        return False
    if value == color:
        return True
    return value in COLOR_FAMILY_WORDS.get(color, []) or color in COLOR_FAMILY_WORDS.get(value, [])


def color_matches(text, color, merchant_families=None, pixels=None):
    color = (color or "").strip().casefold()
    if not color:
        return True
    explicit = [str(family) for family in (merchant_families or []) if str(family).strip()]
    if explicit:
        # Search by the garment's dominant/first merchant color; accent colors remain visible evidence
        # but do not make a mostly different-colored garment a result for that accent.
        return same_color_family(explicit[0], color)
    main_pixels = [px for px in (pixels or []) if str((px or {}).get("role") or "").casefold() == "main"]
    if not main_pixels and pixels:
        main_pixels = sorted((px for px in pixels if isinstance(px, dict)), key=lambda px: float(px.get("share") or 0), reverse=True)[:1]
    if pixels:
        return any(same_color_family(str((px or {}).get("family") or ""), color) for px in main_pixels)
    words = COLOR_FAMILY_WORDS.get(color, [color])
    haystack = (text or "").casefold()
    return any(re.search(rf"\b{re.escape(word)}\b", haystack) for word in words)


def exact_variant_color_match(variant, color):
    """True/false when the selected exact-size variant carries merchant color evidence; None means fall back to product evidence."""
    variant_color = str((variant or {}).get("color") or "").strip()
    if not variant_color or not (color or "").strip():
        return None
    try:
        import color_enrichment
        families = color_enrichment.merchant_families(variant_color)
    except Exception:
        families = []
    if not families:
        return None
    return same_color_family(families[0], color)

COLOR_TOKENS = {
    "black", "blue", "brown", "burgundy", "cream", "gold", "gray", "grey", "green",
    "ivory", "navy", "orange", "pink", "plum", "purple", "red", "silver", "tan", "white", "yellow",
}


def token_form(token):
    plural = {
        "dress": "dress", "dresses": "dress", "pants": "pant", "shirts": "shirt", "skirts": "skirt",
        "pajamas": "pajama", "pyjamas": "pyjama", "leggings": "legging", "sweaters": "sweater",
        "cardigans": "cardigan", "nightgowns": "nightgown", "trousers": "trouser", "jumpers": "jumper",
        "blouses": "blouse", "tops": "top", "pjs": "pajama", "pj": "pajama", "swimsuits": "swimsuit",
        "shabbos": "shabbos", "shabbas": "shabbas",
    }.get(token)
    if plural:
        return plural
    if len(token) > 5 and token.endswith("sses"):
        return token[:-2]
    return token[:-1] if len(token) > 4 and token.endswith("s") else token


def search_tokens(text):
    cleaned = (text or "").casefold()
    cleaned = re.sub(r"\bn\.?\s*g\.?\b", " nightgown ", cleaned)
    cleaned = re.sub(r"\bp\.?\s*j\.?\b", " pajama ", cleaned)
    cleaned = re.sub(r"\bnight\s+gown\b", "nightgown", cleaned)
    cleaned = re.sub(r"\bsweat\s+shirt\b", "sweatshirt", cleaned)
    cleaned = re.sub(r"\bt\s*-?\s*shirt\b", "tshirt", cleaned)
    cleaned = re.sub(r"\b(?:bathing|swimming)\s+suits?\b", " swim suit ", cleaned)
    cleaned = re.sub(r"\bswim\s*suits?\b|\bswimwear\b", " swim suit ", cleaned)
    return {
        token_form(t) for t in re.findall(r"[a-z0-9]+", cleaned)
        if t not in STOPWORDS and len(t) > 1
    }


GARMENT_INTENTS = {
    "dress": {"dress", "jumper"},
    "shirt": {"shirt", "blouse", "top", "tee", "tshirt", "rugby", "polo"},
    "pants": {"pant", "trouser", "legging"},
    "skirt": {"skirt"},
    "pajama": {"pajama", "pyjama", "pj", "nightgown", "ng"},
    "nightgown": {"nightgown", "ng"},
    "sweater": {"sweater", "cardigan"},
    "cardigan": {"cardigan"},
    "leggings": {"legging"},
    "jumper": {"jumper"},
    "robe": {"robe"},
    "sweatshirt": {"sweatshirt"},
    "blazer": {"blazer"},
    "vest": {"vest"},
    "jacket": {"jacket"},
    "coat": {"coat"},
    "suit": {"suit"},
    "swimwear": {"swimsuit", "swim", "swimwear"},
    "romper": {"romper"},
    "onesie": {"onesie", "bodysuit"},
    "footie": {"footie", "sleeper", "stretchy"},
    "tunic": {"tunic"},
    "set": {"set", "outfit"},
}


def garment_constraint(query_tokens):
    """Structured garment-type constraint for plain garment searches; descriptions alone never satisfy it."""
    if {"night", "gown"} <= query_tokens:
        return GARMENT_INTENTS["nightgown"]
    if {"sweat", "shirt"} <= query_tokens:
        return GARMENT_INTENTS["sweatshirt"]
    for specific in ("leggings", "nightgown", "cardigan", "jumper", "robe", "swimwear"):
        terms = GARMENT_INTENTS[specific]
        if query_tokens & terms:
            return terms
    matches = []
    for canonical, terms in GARMENT_INTENTS.items():
        if canonical in ("leggings", "nightgown", "cardigan", "jumper", "robe", "swimwear"):
            continue
        if query_tokens & terms:
            matches.append(terms)
    if len(matches) != 1:
        return set()
    return matches[0]


ALL_GARMENT_TERMS = set().union(*GARMENT_INTENTS.values())


def garment_token_list(text):
    cleaned = re.sub(r"\bn\.?\s*g\.?\b", " nightgown ", (text or "").casefold())
    cleaned = re.sub(r"\bp\.?\s*j\.?\b", " pajama ", cleaned)
    return [
        token_form(t) for t in re.findall(r"[a-z0-9]+", cleaned)
        if t not in STOPWORDS and len(t) > 1
    ]


def swimwear_product(product):
    text = " ".join(str(product.get(key) or "") for key in ("title", "category")).casefold()
    return bool(re.search(r"\bswim\s*suits?\b|\bswimsuits?\b|\bswimwear\b", text))


def garment_type_ok(product, constraint, query_tokens=None):
    if not constraint:
        return True
    query_tokens = query_tokens or set()
    is_swimwear = swimwear_product(product)
    if constraint == GARMENT_INTENTS["swimwear"]:
        return is_swimwear
    if constraint == GARMENT_INTENTS["suit"] and is_swimwear and not (query_tokens & GARMENT_INTENTS["swimwear"]):
        return False
    # The final garment noun in the merchant title is the product's head type: a shirt-style
    # dress is a dress, and a dressy skirt is a skirt. Category is only a fallback for vague titles.
    for text in (product.get("title", ""), product.get("category", "")):
        hits = [token for token in garment_token_list(text) if token in ALL_GARMENT_TERMS]
        if hits:
            return hits[-1] in constraint
    return False


OCCASION_CONTEXT_TOKENS = {
    "shabbos", "shabbat", "shabbas", "yom", "tov", "weekday", "school", "wedding",
    "formal", "play", "everyday", "yomtov",
}


def occasion_constraint(query_tokens):
    """Occasion words are evidence constraints, not ordinary title keywords."""
    if {"yom", "tov"} <= query_tokens or "yomtov" in query_tokens:
        return {"yom_tov"}
    if query_tokens & {"shabbos", "shabbat", "shabbas"}:
        return {"shabbos", "yom_tov"}
    if "school" in query_tokens:
        return {"school"}
    if query_tokens & {"weekday", "everyday", "play"}:
        return {"weekday", "school"}
    if query_tokens & {"wedding", "formal"}:
        return {"wedding_formal"}
    return set()


def product_occasions(product):
    values = set()
    for value in product.get("occasions") or []:
        normalized = str(value or "").strip().casefold().replace(" ", "_")
        if normalized:
            values.add(normalized)
    single = str(product.get("occasion") or "").strip().casefold().replace(" ", "_")
    if single:
        values.add(single)
    return values


def occasion_ok(product, constraint):
    return not constraint or bool(product_occasions(product) & constraint)


GARMENT_TOKEN_WEIGHTS = {
    "shirt": {"shirt": 1.0, "tshirt": 0.95, "tee": 0.92, "rugby": 0.9, "blouse": 0.88, "top": 0.85},
    "blouse": {"blouse": 1.0, "shirt": 0.9, "top": 0.85, "tee": 0.72, "tshirt": 0.72},
    "top": {"top": 1.0, "tshirt": 0.95, "tee": 0.92, "shirt": 0.9, "blouse": 0.88},
    "tee": {"tee": 1.0, "tshirt": 0.98, "shirt": 0.84, "top": 0.8},
    "tshirt": {"tshirt": 1.0, "tee": 0.95, "shirt": 0.84, "top": 0.8},
    "rugby": {"rugby": 1.0, "shirt": 0.88, "top": 0.78},
    "pant": {"pant": 1.0, "trouser": 0.98, "legging": 0.88},
    "trouser": {"trouser": 1.0, "pant": 0.98},
    "onesie": {"onesie": 1.0, "bodysuit": 0.98},
    "bodysuit": {"bodysuit": 1.0, "onesie": 0.98},
    "footie": {"footie": 1.0, "sleeper": 0.98, "stretchy": 0.98},
    "sleeper": {"sleeper": 1.0, "footie": 0.98, "stretchy": 0.98},
}


def token_match_weight(token, text_tokens):
    if token in text_tokens:
        return 1.0
    matches = [weight for synonym, weight in GARMENT_TOKEN_WEIGHTS.get(token, {}).items() if synonym in text_tokens]
    return max(matches, default=0.0)


def token_match(token, text_tokens):
    return token_match_weight(token, text_tokens) > 0


def relevance(query, text):
    q = search_tokens(query)
    if not q:
        return 0.0
    t = search_tokens(text)
    # Treat gray/grey as the same shopper color intent.
    if "grey" in q or "gray" in q:
        q = (q | {"gray", "grey"}) if ({"gray", "grey"} & q) else q
    core = q - COLOR_TOKENS - OCCASION_CONTEXT_TOKENS
    requested_colors = q & COLOR_TOKENS
    matched_colors = requested_colors & t
    if core:
        core_overlap = sum(token_match_weight(token, t) for token in core) / len(core)
        if core_overlap == 0:
            return 0.0
        color_overlap = len(matched_colors) / max(1, len(requested_colors))
        phrase_bonus = 0.1 if query.casefold().strip() in (text or "").casefold() else 0.0
        score = min(1.0, core_overlap * 0.85 + color_overlap * 0.1 + phrase_bonus)
        # A requested color is a meaningful constraint. If the catalog text does not
        # support that color, keep the exact-size candidate visible only as a weak
        # similarity result rather than calling it a strong match.
        if requested_colors and not matched_colors:
            return min(score, 0.44)
        return score
    if not (q - OCCASION_CONTEXT_TOKENS):
        return 0.0
    overlap = sum(token_match_weight(token, t) for token in q) / len(q)
    phrase_bonus = 0.2 if query.casefold().strip() in (text or "").casefold() else 0.0
    return min(1.0, overlap + phrase_bonus)


def match_strength(score):
    return "strong" if score >= 0.82 else "similar"


def float_price(value):
    try:
        return float(Decimal(str(value)))
    except Exception:
        return None


def exact_variants(product, size):
    return [v for v in product.get("variants", []) if merchant_sizes.matches(size_filter_key(size), size_filter_key(v.get("size", "")))]


def exact_variant(product, size):
    return next(iter(exact_variants(product, size)), None)


def variant_for_color(variants, color):
    """Choose a same-size variant whose merchant color evidence matches; False means all color-evidenced variants conflict."""
    unknown = []
    for variant in variants:
        match = exact_variant_color_match(variant, color)
        if match is True:
            return variant, True
        if match is None:
            unknown.append(variant)
    if unknown:
        return unknown[0], None
    return (variants[0] if variants else None), False


async def lulu_candidates(query, size, exclude_retailer, color="", live_checks=3, limit=12):
    excluded = exclude_retailer.casefold().strip()
    query_tokens = search_tokens(query)
    type_constraint = garment_constraint(query_tokens)
    occasion_terms = occasion_constraint(query_tokens)
    base_rows = []
    for handle in SHOPPABLE:
        product = public_product(handle)
        if excluded and excluded in (product.get("retailer") or "").casefold():
            continue
        variants = exact_variants(product, size)
        if not variants or not garment_type_ok(product, type_constraint, query_tokens) or not occasion_ok(product, occasion_terms):
            continue
        variant, variant_match = variant_for_color(variants, color)
        text = " ".join([
            product.get("title", ""), product.get("handle", ""), product.get("category", ""),
            " ".join(product.get("departments") or []), product.get("description", ""),
            " ".join(product.get("colors") or []),
        ])
        score = relevance(query, text)
        details = product.get("color_details") or {}
        color_ok = variant_match if variant_match is not None else color_matches(text, color, details.get("merchant_families") or [], details.get("pixels") or [])
        if score >= 0.3 and color_ok:
            base_rows.append({"handle": handle, "score": score})
    base_rows.sort(key=lambda r: (-r["score"], r["handle"]))

    async def refresh(handle):
        try:
            await refresh_one(handle, force=True)
        except Exception:
            pass

    try:
        await asyncio.wait_for(asyncio.gather(*(refresh(r["handle"]) for r in base_rows[:live_checks])), timeout=4)
    except asyncio.TimeoutError:
        pass

    rows = []
    for candidate in base_rows:
        handle = candidate["handle"]
        source = SHOPPABLE[handle]
        product = public_product(handle)
        variants = exact_variants(product, size)
        variant, variant_match = variant_for_color(variants, color)
        if not variant or variant_match is False or product.get("removed"):
            continue
        available = variant.get("available")
        rows.append({
            "merchant": product.get("retailer") or source.get("merchant") or "Lulu Kids Clothing",
            "brand": product.get("retailer") or source.get("merchant") or "Lulu Kids Clothing",
            "title": product["title"],
            "size_label": variant.get("size"),
            "price": float_price(variant.get("price")),
            "currency": variant.get("currency", "USD"),
            "image_url": product.get("image_url", ""),
            "product_url": source.get("canonical_url", ""),
            "action_url": f"/catalog?q={quote(handle)}&size={quote(str(variant.get('size', '')))}",
            "source": "lulu_shopify",
            "availability": "available" if available is True else "unavailable" if available is False else "unknown",
            "match_strength": match_strength(candidate["score"]),
            "match_score": round(candidate["score"], 3),
            "checked_at": product.get("checked_at") if product.get("stock_verified") else None,
            "note": "Exact merchant size label; a range label is shown exactly as the merchant prints it. The merchant confirms final price and availability at checkout; parents choose the final size.",
        })
    return rows


def product_is_fresh(value):
    checked = parse_time(value)
    if not checked:
        return False
    age = datetime.now(timezone.utc) - checked
    return age.total_seconds() <= 48 * 3600


async def catalog_product_candidates(query, size, exclude_retailer, color="", limit=500):
    projection = {
        "name": 1, "retailer_title": 1, "brand": 1, "retailer": 1, "seller": 1, "store": 1,
        "category": 1, "clothing_type": 1, "colors": 1, "color": 1, "sizes": 1, "occasion": 1, "occasions": 1,
        "availability": 1, "last_verified": 1, "stock_verified_at": 1, "freshness": 1,
        "stock_by_size": 1, "variants": 1, "price": 1, "currency": 1,
        "image": 1, "image_status": 1, "affiliate_url": 1, "source_url": 1,
    }
    docs = await db.products.find({
        "approved": True,
        "hidden": {"$ne": True},
        "test_only": {"$ne": True},
    }, projection).limit(limit).to_list(limit)
    rows = []
    excluded = exclude_retailer.casefold().strip()
    query_tokens = search_tokens(query)
    type_constraint = garment_constraint(query_tokens)
    occasion_terms = occasion_constraint(query_tokens)
    for p in docs:
        retailer = (p.get("retailer") or p.get("seller") or p.get("store") or p.get("brand") or "").strip()
        if excluded and excluded in retailer.casefold():
            continue
        sizes = [str(s).strip() for s in (p.get("sizes") or []) if str(s).strip()]
        matched_size = next((s for s in sizes if merchant_sizes.matches(size_filter_key(size), size_filter_key(s))), None)
        type_product = {
            "title": " ".join([str(p.get("name") or ""), str(p.get("retailer_title") or "")]),
            "category": " ".join([str(p.get("category") or ""), str(p.get("clothing_type") or "")]),
            "occasion": p.get("occasion"),
            "occasions": p.get("occasions") or [],
        }
        if not matched_size or not garment_type_ok(type_product, type_constraint, query_tokens) or not occasion_ok(type_product, occasion_terms):
            continue
        text = " ".join([
            str(p.get("name") or ""), str(p.get("retailer_title") or ""), str(p.get("brand") or ""),
            str(p.get("category") or ""), str(p.get("clothing_type") or ""),
            " ".join(p.get("colors") or []), str(p.get("color") or ""),
        ])
        score = relevance(query, text)
        explicit_colors = list(p.get("colors") or []) + ([str(p.get("color"))] if p.get("color") else [])
        if score < 0.3 or not color_matches(text, color, explicit_colors, []):
            continue
        raw_availability = str(p.get("availability") or "unknown").strip().lower()
        stock_by_size = p.get("stock_by_size") or {}
        size_in_stock = None
        for label, in_stock in stock_by_size.items():
            if size_filter_key(str(label)) == size_filter_key(matched_size):
                size_in_stock = bool(in_stock)
                break
        freshness = p.get("freshness") or {}
        stock_checked_at = p.get("stock_verified_at") or freshness.get("stock_checked_at")
        stock_is_fresh = product_is_fresh(stock_checked_at)
        if raw_availability in DEAD_AVAILABILITY:
            availability = "unavailable"
        elif size_in_stock is not None:
            availability = ("available" if size_in_stock else "unavailable") if stock_is_fresh else "unknown"
        else:
            availability = "unknown"
        image = p.get("image") or ""
        if str(p.get("image_status") or "").lower() not in SAFE_IMAGE_STATUSES:
            image = ""
        action_url = p.get("affiliate_url") or p.get("source_url") or ""
        rows.append({
            "merchant": retailer or "Partner store",
            "brand": (p.get("brand") or retailer or "").strip(),
            "title": p.get("retailer_title") or p.get("name") or "Partner item",
            "size_label": size_display.display_size(matched_size),
            "merchant_size_label": matched_size,
            "price": float_price(p.get("price")),
            "currency": p.get("currency") or "USD",
            "image_url": image,
            "product_url": p.get("source_url") or "",
            "action_url": action_url if str(action_url).startswith("http") else "",
            "source": "approved_catalog",
            "availability": availability,
            "match_strength": match_strength(score),
            "match_score": round(score, 3),
            "checked_at": stock_checked_at if availability in {"available", "unavailable"} else None,
            "note": "Exact size label from the approved partner catalog; the merchant confirms final price and availability at checkout.",
        })
    return rows


def result_sort(row):
    availability_rank = {"available": 0, "unknown": 1, "unavailable": 2}.get(row["availability"], 3)
    match_rank = 0 if row["match_strength"] == "strong" else 1
    price = row["price"] if row["price"] is not None else 999999
    return (availability_rank, match_rank, -row["match_score"], price, row["merchant"], row["title"])


def canonical_link(url):
    if not url:
        return ""
    parts = urlsplit(str(url))
    ignored = {"aff_id", "affid", "affiliate_id", "clickid", "fbclid", "gclid", "irclickid", "mc_cid", "mc_eid", "ref", "source", "tag"}
    query = urlencode(sorted(
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.casefold().startswith("utm_") and k.casefold() not in ignored
    ))
    return (parts.netloc + parts.path.rstrip("/") + ("?" + query if query else "")).casefold()


def dedupe_results(rows):
    best = {}
    for row in rows:
        identity = canonical_link(row.get("product_url")) or canonical_link(row.get("action_url"))
        if not identity:
            identity = re.sub(r"\s+", " ", f"{row.get('brand', '')} {row.get('title', '')}".casefold()).strip()
        key = (row.get("merchant", "").casefold(), identity, size_filter_key(row.get("size_label", "")))
        if key not in best or result_sort(row) < result_sort(best[key]):
            best[key] = row
    return list(best.values())


@router.get("")
async def item_search(
    q: str = Query(min_length=2, max_length=100),
    size: str = Query(min_length=1, max_length=40),
    exclude_retailer: str = Query("", max_length=100),
    color: str = Query("", max_length=30),
    limit: int = Query(24, ge=1, le=48),
):
    if not search_tokens(q):
        raise HTTPException(400, "Enter a more specific item to search for.")
    lulu_rows, product_rows = await asyncio.gather(
        lulu_candidates(q, size, exclude_retailer, color),
        catalog_product_candidates(q, size, exclude_retailer, color),
    )
    rows = sorted(dedupe_results(lulu_rows + product_rows), key=result_sort)[:limit]
    counts = {
        "available": sum(1 for r in rows if r["availability"] == "available"),
        "unknown": sum(1 for r in rows if r["availability"] == "unknown"),
        "unavailable": sum(1 for r in rows if r["availability"] == "unavailable"),
    }
    return {
        "query": q,
        "size": size,
        "color": color,
        "results": rows,
        "counts": counts,
        "retailers_searched": sorted({r["merchant"] for r in rows}),
        "notes": [
            "Exact merchant size labels only — when one merchant label prints two sizes (for example 4/5), either printed component may find that same label. Siblingo never converts sizes or predicts fit.",
            "Availability can change; confirm the exact size and final price with the merchant before checkout.",
        ],
    }
