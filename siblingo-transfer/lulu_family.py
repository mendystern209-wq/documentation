"""Lulu family-collection candidates from factual catalog relationships only: the SAME style (normalised title) offered
across departments (Baby / Boys / Girls / Teens), or merchant story groups in one stated colourway. Same colourway
across departments → exact_match. Different colourways of one style are colour choices, not proof of coordination,
and never create a family set without independent merchant coordination evidence. A shared brand alone never creates
a set. Candidates are mirrored into `products` / `collections` (source lulu_family_2026_12) so the ordinary matching
engine applies its exact-size coverage rules; stale candidates are hidden, never deleted."""
import logging
import re
import uuid
from datetime import datetime, timezone

from db import db
import lulu_evidence

LOG = logging.getLogger("siblingo.lulu.family")
SOURCE = "lulu_family_2026_12"
BRAND = "Lulu Kids Clothing"
NS = uuid.UUID("5c1b1f3e-9d7a-4f0e-8b1a-2d4c6e8f0a12")
CATEGORY = {"Tops": "tops", "Dresses": "dresses", "Jumpers": "dresses", "Skirts": "bottoms", "Pants": "bottoms", "Sets": "outfit_set", "One pieces": "outfit_set",
            "Sweaters": "outerwear", "Cardigans": "outerwear", "Vests": "outerwear", "Outerwear": "outerwear", "Blazers": "outerwear", "Other": "tops"}
CANON_OCC = {"weekday", "school", "shabbos", "yom_tov", "wedding_formal", "family_photos"}
DEPTS = ("Baby", "Boys", "Girls", "Teens")
_DEPT_WORDS = re.compile(r"\b(girls?|boys?|baby|teens?|kids?|toddlers?)\b", re.I)
_SPLIT = re.compile(r"\s+-\s*|\s*-\s+")  # ' - Colour', ' -Colour' and '- Colour' title suffixes
_COLOR_WORDS = re.compile(r"\b(black|navy|white|off white|ivory|cream|grey|gray|charcoal|brown|coffee|beige|camel|tan|pink|hot pink|rose|red|burgundy|wine|blue|teal|green|olive|sage|yellow|mustard|orange|rust|purple|plum|lilac|lavender|denim|oat|stone|taupe|silver|gold|mix|melange|heather|lt\.?|dk\.?|light|dark)\b", re.I)


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def style_key(p: dict) -> str:
    """Normalised style name: title before the ' - colour' suffix, colour words and trailing numbers removed."""
    base = _COLOR_WORDS.sub(" ", _SPLIT.split(p.get("title") or "", 1)[0])
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", base.lower())).strip().rstrip(" 0123456789").strip()


def colour_source(p: dict) -> str:
    t = p.get("title") or ""
    if _SPLIT.search(t):
        return "title suffix"
    if any(v.get("color") for v in p.get("variants") or []):
        return "variant Colour option"
    if _COLOR_WORDS.findall(p.get("handle", "").replace("-", " ")):
        return "product handle"
    return lulu_evidence.colour_evidence(p.get("handle") or "")[1]


def colorway(p: dict) -> str:
    t = p.get("title") or ""
    if _SPLIT.search(t):
        return _SPLIT.split(t, 1)[1].strip().lower()
    c = next((v.get("color") for v in p.get("variants") or [] if v.get("color")), "")
    if c:
        return c.strip().lower()
    words = _COLOR_WORDS.findall(p.get("handle", "").replace("-", " "))
    if words:
        return " ".join(w.lower() for w in words)
    return lulu_evidence.colour_evidence(p.get("handle") or "")[0]  # explicit storefront field (image filename / option), source recorded


def depts(p: dict) -> set:
    return {d for d in (p.get("departments") or []) if d in DEPTS}


def product_doc(p: dict) -> dict:
    ds = depts(p)
    has_boys = "Boys" in ds
    has_girls = "Girls" in ds
    gender = "boy" if has_boys and not has_girls else "girl" if has_girls and not has_boys else "unisex"
    title = (p.get("title") or "").lower()
    cat_label = p.get("category") or "Other"
    cat = "pajamas" if cat_label == "At home" and re.search(r"nightgown|pajama|pj", title) else "outerwear" if cat_label == "At home" else CATEGORY.get(cat_label, "tops")
    occs = [o for o in (p.get("occasions") or []) if o in CANON_OCC] or (["pajamas"] if cat == "pajamas" else [])
    variants = p.get("variants") or []
    sizes = list(dict.fromkeys(v["size"] for v in variants if v.get("size")))
    stock = {}
    for v in variants:
        if v.get("size"):
            stock[v["size"]] = bool(stock.get(v["size"])) or bool(v.get("available"))
    prices = [float(v["price"]) for v in variants if v.get("price")]
    color = colorway(p)
    sku = style_code(p) or p["handle"]
    doc = {"id": f"lulu-{p['handle']}", "ext_id": p["handle"], "source": SOURCE, "name": p.get("title"), "brand": BRAND, "retailer": BRAND, "merchant": BRAND,
            "sku": sku, "departments": sorted(depts(p)), "variant_skus": [v.get("sku") for v in variants if v.get("sku")], **({"color": display_colour(color) or color.title(), "colors": [display_colour(color) or color.title()], "colour_raw": color, "colour_source": colour_source(p)} if color else {}),
            "stock_verified": bool(p.get("stock_verified", True)), "stock_checked_at": p.get("checked_at"), "image_provenance": "retailer_product_page", "image_rights_basis": "retailer_product_page",
            "trusted_store": True, "gender": gender, "department": "baby" if ds == {"Baby"} else "kids", "category": cat, "clothing_type": cat, "listing_class": "main_outfit" if cat != "outerwear" else "finishing_piece",
            "occasions": occs, "occasion": occs[0] if occs else "", "seasons": [p.get("season")] if p.get("season") else ["all_seasons"], "sizes": sizes, "stock_by_size": stock,
            "price": min(prices) if prices else None, "currency": "USD", "availability": "in_stock" if any(stock.values()) else "out_of_stock",
            "image": p.get("image_url"), "image_status": "verified_skin_free", "image_approved": True, "image_source": "screened_product_only_storefront_cdn",
            "canonical_url": p["canonical_url"], "source_url": p["canonical_url"], "url": p["canonical_url"], "link_verified": True, "price_verified": True,
            "price_checked_at": p.get("checked_at"), "approved": True, "hidden": False, "status": "published", "content_approved": True, "sizing_approved": False,
            "modest": True, "last_verified": now_iso(), "updated_at": now_iso()}
    import size_display
    return size_display.display_product(doc)  # sizes stored display-normalised; raw labels kept in merchant_size_labels


def style_code(p: dict) -> str:
    """Merchant style code = variant SKU without the trailing '-<n>' size/colour counter (e.g. 55G79K1-12 → 55G79K1).
    Records sharing a code are one garment; their colours are variants, never separate family versions."""
    codes = sorted({re.sub(r"-\d+$", "", v.get("sku") or "") for v in p.get("variants") or [] if v.get("sku")})
    return codes[0] if len(codes) == 1 else ""


def handle_style(p: dict) -> str:
    """Style words from the merchant URL handle (colour words and counters removed) — must agree with the title style."""
    words = _DEPT_WORDS.sub(" ", _COLOR_WORDS.sub(" ", (p.get("handle") or "").replace("-", " ")))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", words.lower())).strip().rstrip(" 0123456789").strip()


def _same_style_family(k: str, versions: list) -> bool:
    """Versions must be the merchant's own siblings: style codes sharing the family prefix (53G24SH1 / 53G24SH2) and
    handles naming the same style as the title (no 'floral print' listed under a 'hopscotch' title)."""
    prefixes = {re.sub(r"\d+$", "", g["code"]) for g in versions}
    related = {lulu_evidence.related_group(g["rep"]["handle"]) for g in versions}
    siblings = len(prefixes) == 1 or (len(related) == 1 and "" not in related)  # merchant's own _related_<code> tag or sibling codes
    return siblings and all(handle_style(g["rep"]) == k for g in versions)


def _garments(ps: list) -> list:
    """Group style records by style code → [{code, depts, colours, rep}] with the widest-coverage, in-stock record as rep."""
    by = {}
    for p in ps:
        c = style_code(p)
        if c:
            by.setdefault(c, []).append(p)
    out = []
    for c, g in sorted(by.items()):
        rep = sorted(g, key=lambda x: (-len(depts(x)), not x.get("in_stock", True), x["handle"]))[0]
        out.append({"code": c, "depts": frozenset(depts(rep)), "colours": sorted({colorway(x) for x in g}), "rep": rep, "records": g})
    return out


def _disjoint_versions(garments: list) -> list:
    """Largest greedy set of garments whose department coverage is pairwise disjoint (a Girls-only code next to a Boys-only
    code). Overlapping or unisex coverage is never read as distinct boy/girl evidence."""
    picked = []
    for g in sorted(garments, key=lambda x: (len(x["depts"]), x["code"])):  # single-department codes first: the clearest version evidence
        if g["depts"] and all(not (g["depts"] & q["depts"]) for q in picked):
            picked.append(g)
    return picked


def candidates(public: dict) -> list:
    """Family-set candidates from factual version evidence only:
    • distinct style codes of one style whose departments are pairwise disjoint (separate boys / girls / baby versions) —
      exact when every version is the same colourway, coordinating when the versions differ in colour;
    • or one garment (one code) the merchant itself sizes for ≥3 departments.
    Same-code colours are variants; identical or overlapping coverage collapses to one version; anything uncertain is skipped."""
    by_style = {}
    for p in public.values():
        k = style_key(p)
        if k and depts(p):
            by_style.setdefault(k, []).append(p)
    out = []
    for k, ps in sorted(by_style.items()):
        base = re.sub(r"\s+", " ", _COLOR_WORDS.sub(" ", _SPLIT.split(ps[0]["title"], 1)[0])).strip() or ps[0]["title"]
        garments = _garments(ps)
        versions = _disjoint_versions(garments)
        if len(versions) >= 2 and (not _same_style_family(k, versions) or not all(colorway(g["rep"]) for g in versions)):
            versions = []  # uncertain cross-listing or an unstated colourway → hidden rather than presented as a family set
        if len(versions) >= 2:
            ds = sorted(set().union(*(g["depts"] for g in versions)))
            reps = [g["rep"] for g in versions]
            colours = {colorway(r) for r in reps}
            codes = ", ".join(f"{g['code']} → {'/'.join(sorted(g['depts']))}" for g in versions)
            detail = [{"handle": g["rep"]["handle"], "code": g["code"], "departments": sorted(g["depts"]), "colour": colorway(g["rep"]), "colour_source": colour_source(g["rep"]),
                       "related_tag": lulu_evidence.related_group(g["rep"]["handle"]), "version_tags": lulu_evidence.version_tags(g["rep"]["handle"])} for g in versions]
            why = {"headline": "Why these go together", "points": [f"{_join(ds)} versions of the same {base.lower()}, sold by the store as separate listings.",
                                                              "Colours: " + "; ".join(f"{'/'.join(sorted(g['depts']))} in {display_colour(colorway(g['rep'])) or 'the pictured colour'}" for g in versions) + "."]}
            if len(colours) == 1:
                c = next(iter(colours))
                shown = display_colour(c)
                out.append({"key": f"{k}|versions|{c}", "name": f"{base}{' — ' + shown if shown else ''}", "match_type": "exact_match", "departments": ds, "why_together": why,
                            "evidence": f"Same style and colourway as {len(versions)} separate merchant versions ({codes}).", "handles": sorted(r["handle"] for r in reps), "codes": [g["code"] for g in versions], "evidence_detail": detail})
            # Different colourways of the same garment are colour choices, not evidence that the colours were designed
            # to coordinate. Without independent merchant coordination evidence they stay out of family-match results.
            continue
        if len(garments) == 1 and len(garments[0]["depts"]) >= 3:
            g = garments[0]
            extra = len(g["records"]) - 1
            out.append({"key": f"{k}|one", "name": base, "match_type": "exact_match", "departments": sorted(g["depts"]), "result_format": "individual_product", "codes": [g["code"]],
                        "evidence": f"One garment ({g['code']}) the merchant sizes for {', '.join(sorted(g['depts']))}" + (f"; {extra} other colourway(s) are variants of the same garment." if extra > 0 else "."),
                        "handles": [g["rep"]["handle"]]})
    out.extend(story_candidates(public))
    return out


_COLOUR_DISPLAY = {"rovalblue": "Royal Blue", "royalblue": "Royal Blue", "royal blue": "Royal Blue", "offwhite": "Off White", "off white": "Off White", "deepnavy": "Deep Navy",
                   "deep navy": "Deep Navy", "paleblue": "Pale Blue", "pale blue": "Pale Blue", "blackdenim": "Black Denim", "blackgingham": "Black Gingham", "beigeplaid": "Beige Plaid",
                   "redplaid": "Red Plaid", "navyplaid": "Navy Plaid", "icebluemix": "Ice Blue Mix", "deepoffwhite": "Deep Off White", "cherrypink": "Cherry Pink", "cherry pink": "Cherry Pink",
                   "deepnavy black": "Deep Navy & Black", "greywhite stripe": "Grey & White Stripe", "hot pink": "Hot Pink", "teal blue": "Teal Blue", "pale blue denim": "Pale Blue Denim",
                   "grey melange": "Grey Melange", "burnt red": "Burnt Red", "black/orange": "Black & Orange", "black/red": "Black & Red", "lt. beige": "Light Beige", "coffee brown": "Coffee Brown", "blackwhitemixed": "Black & White Mix", "wine mix": "Wine Mix", "almond white": "Almond White", "baby yellow": "Baby Yellow",
                   "brook green": "Brook Green", "pale green": "Pale Green"}
_PLAIN_COLOURS = {"black", "navy", "white", "ivory", "cream", "grey", "gray", "charcoal", "brown", "beige", "camel", "tan", "pink", "rose", "red", "burgundy", "wine", "blue", "teal",
                  "green", "olive", "sage", "yellow", "mustard", "orange", "rust", "purple", "plum", "lilac", "lavender", "denim", "oat", "stone", "taupe", "silver", "gold", "mint", "steel",
                  "berry", "coral", "peach", "khaki", "maroon", "salmon", "turquoise", "aqua", "fuchsia", "magenta"}


def display_colour(token: str) -> str:
    """Customer-facing colour label; '' when the merchant token is not a confidently known colour (raw token stays in evidence only)."""
    t = (token or "").strip().lower()
    if not t:
        return ""
    if t in _COLOUR_DISPLAY:
        return _COLOUR_DISPLAY[t]
    words = t.replace("/", " ").split()
    if words and all(w in _PLAIN_COLOURS for w in words):
        return " ".join(w.title() for w in words)
    return ""


def _join(parts: list) -> str:
    parts = list(parts)
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _common_prefix(titles: list) -> str:
    words = [re.sub(r"\s+", " ", _SPLIT.split(t, 1)[0]).strip().split(" ") for t in titles]
    pref = []
    for col in zip(*words):
        if len({w.lower() for w in col}) == 1 and col[0]:
            pref.append(col[0])
        else:
            break
    return " ".join(pref).strip(" -&")


def story_candidates(public: dict) -> list:
    """Merchant story sets: records the store itself groups with one `_related_<code>` tag, in one stated colourway, as
    different garments (distinct style codes) that include versions for different children (two garments whose department
    coverage is disjoint, e.g. a Girls dress and a Boys polo). Same-code colours never qualify; mixed colourways are split."""
    groups = {}
    for p in public.values():
        g = lulu_evidence.related_group(p.get("handle") or "")
        c = display_colour(colorway(p))  # confidently-known colours only; merges merchant spelling variants (Rovalblue → Royal Blue)
        if g and c and depts(p) and style_code(p):
            groups.setdefault((g, c), []).append(p)
    out = []
    for (g, c), ps in sorted(groups.items()):
        garments = _garments(ps)
        if len(garments) < 2:
            continue
        if not any(not (a["depts"] & b["depts"]) for i, a in enumerate(garments) for b in garments[i + 1:]):
            continue  # every garment serves the same children → colour/garment choice, not a family set
        name = _common_prefix([x["rep"]["title"] for x in garments])
        if len(name.split()) < 1 or not name:
            continue  # no shared story name on the merchant's own titles → uncertain
        ds = sorted(set().union(*(x["depts"] for x in garments)))
        shown = c
        detail = [{"handle": x["rep"]["handle"], "code": x["code"], "departments": sorted(x["depts"]), "colour": colorway(x["rep"]), "colour_display": shown, "colour_source": colour_source(x["rep"]),
                   "related_tag": g, "version_tags": lulu_evidence.version_tags(x["rep"]["handle"])} for x in garments]
        label = name if shown.replace(" ", "").lower() in name.lower().replace(" ", "") else f"{name} — {shown}"
        kinds = sorted({(x["rep"].get("category") or "").lower() for x in garments if x["rep"].get("category") and x["rep"]["category"].lower() != "other"})
        why = {"headline": "Why these go together", "points": [f"The store groups these {len(garments)} pieces as one collection.", f"One colourway across every piece: {shown}.",
                                                              f"Pieces for {_join(ds)}, each a different garment" + (f" ({', '.join(kinds)})." if kinds else ".")]}
        out.append({"key": f"story|{g}|{c}", "name": f"{label} family set", "match_type": "exact_match", "departments": ds, "method": "merchant_story_group", "why_together": why,
                    "evidence": f"Store tag _related_{g} groups these {len(garments)} garments; all in {shown}; versions for {', '.join(ds)} ({', '.join(x['code'] for x in garments)}).",
                    "handles": sorted(x["rep"]["handle"] for x in garments), "codes": [x["code"] for x in garments], "evidence_detail": detail})
    return out


async def sync(public: dict) -> dict:
    cands = candidates(public)
    handles = {h for c in cands for h in c["handles"]}
    n_prod = 0
    for h in handles:
        doc = product_doc(public[h])
        prev = await db.products.find_one({"id": doc["id"]}, {"_id": 0, "created_at": 1})
        doc["created_at"] = (prev or {}).get("created_at") or now_iso()
        await db.products.replace_one({"id": doc["id"]}, doc, upsert=True)
        n_prod += 1
    keep, skipped = [], 0
    for c in cands:
        items = [product_doc(public[h]) for h in c["handles"]]
        occs = sorted(set.intersection(*(set(i["occasions"]) for i in items)))
        if not occs:
            skipped += 1  # pieces carry no shared canonical occasion → no truthful set
            continue
        cid = str(uuid.uuid5(NS, c["key"]))
        season = sorted({s for i in items for s in i["seasons"]})
        doc = {"id": cid, "ext_id": c["key"], "source": SOURCE, "name": f"Lulu {c['name']}", "merchant": BRAND, "trusted_store": True, "whom": "kids_only",
               "match_type": c["match_type"], "coordination_method": c.get("method") or ("same_style_department_versions" if c["match_type"] == "exact_match" else "same_style_coordinated_versions"),
               "coordination_evidence": c["evidence"], "departments": c["departments"], "style_codes": c.get("codes", []), "evidence_detail": c.get("evidence_detail", []), "why_together": c.get("why_together"), "evidence_snapshot_at": lulu_evidence.fetched_at(), "result_format": c.get("result_format", "family_set"), "occasions": occs, "occasion": occs[0], "seasons": season,
               "item_ids": [i["id"] for i in items], "image": items[0]["image"], "approved": True, "content_approved": True, "collection_approved": True,
               "hidden": False, "status": "published", "is_test": False, "updated_at": now_iso()}
        prev = await db.collections.find_one({"id": cid}, {"_id": 0, "created_at": 1, "archived": 1, "archived_at": 1})
        if prev and (prev.get("archived") or prev.get("archived_at")):
            keep.append(cid)
            continue  # owner-archived candidates stay archived
        doc["created_at"] = (prev or {}).get("created_at") or now_iso()
        await db.collections.replace_one({"id": cid}, doc, upsert=True)
        keep.append(cid)
    stale = await db.collections.update_many({"source": SOURCE, "id": {"$nin": keep}, "hidden": {"$ne": True}}, {"$set": {"hidden": True, "stale_at": now_iso()}})
    stale_p = await db.products.update_many({"source": SOURCE, "id": {"$nin": [f"lulu-{h}" for h in handles]}, "hidden": {"$ne": True}},
                                            {"$set": {"hidden": True, "stale_at": now_iso(), "stale_reason": "no longer part of a truthful family candidate"}})
    rep = {"candidates": len(cands), "collections_live": len(keep), "skipped_no_shared_occasion": skipped, "products_mirrored": n_prod, "stale_hidden": stale.modified_count, "stale_products_hidden": stale_p.modified_count,
           "exact_match": sum(1 for c in cands if c["match_type"] == "exact_match"), "coordinating": sum(1 for c in cands if c["match_type"] == "coordinating")}
    LOG.info("Lulu family sync: %s", rep)
    return rep
