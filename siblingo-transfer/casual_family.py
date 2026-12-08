"""The Casual Place exact-family candidates from explicit merchant evidence.

Two narrow factual patterns qualify: (1) explicit matching prose such as "matches the Double
Trim rugby and sweatshirt" tied to one story/colour/style series, or (2) the merchant's own
`family` tag plus related FB garment-prefix/family-series codes in one exact merchant colour.
This does not infer coordination from colour alone and does not use Siblingo taste labels.
Occasions are copied only from explicit merchant phrases such as "everyday", "school",
"Shabbos" or "Yom Tov" in the exact family's own descriptions. For FB family-tag groups, the
merchant directly confirmed on 2026-12-08 that F means Fall, B means Sports/weekday, and that
all or most weekday pieces are family coordinating; those groups may therefore carry weekday
occasion evidence even when individual descriptions are silent.
"""
import logging
import re
import uuid
from datetime import datetime, timezone

from db import db

LOG = logging.getLogger("siblingo.casual.family")
SOURCE = "casual_family_2026_12"
BRAND = "The Casual Place"
NS = uuid.UUID("7d9749bb-e711-4c79-ae14-b8f232ec63c7")

DEPTS = ("Baby", "Boys", "Girls", "Kids", "Teens", "Children")
MAIN_FORMS = {"dress", "rugby", "sweatshirt", "shirt", "blouse", "top", "sweater", "cardigan", "overall", "romper", "jumper", "blazer", "vest", "pants", "polo", "set"}
TAIL_NOISE = MAIN_FORMS | {
    "girls", "boys", "girl", "boy", "kids", "kid", "baby", "toddler", "toddlers", "children",
    "crew", "crewneck", "long", "sleeve", "button", "down", "pc", "piece", "set", "styles", "style", "family", "2",
}
CODE = re.compile(r"\b((?:F[BT]|T)\d{4,6})\b", re.I)
TITLE_SPLIT = re.compile(r"\s+-\s+")
MATCH_PROSE = re.compile(r"\b(?:matches?|match)\s+the\b|\bpart of the\b|\bmatching\s+(?:the\s+)?[a-z]", re.I)


FORM_EVIDENCE = {
    "dress": r"\bdress(?:es)?\b", "rugby": r"\brugby\b", "sweatshirt": r"\bsweat\s*shirt(?:s)?\b",
    "shirt": r"\bshirt(?:s)?\b", "blouse": r"\bblouse(?:s)?\b", "top": r"\btop(?:s)?\b",
    "sweater": r"\bsweater(?:s)?\b", "cardigan": r"\bcardigan(?:s)?\b",
    "overall": r"\b(?:overall(?:s)?|shortall(?:s)?)\b", "romper": r"\bromper(?:s)?\b", "jumper": r"\bjumper(?:s)?\b",
    "blazer": r"\bblazer(?:s)?\b", "vest": r"\bvest(?:s)?\b", "pants": r"\b(?:pants|trousers)\b",
    "polo": r"\bpolo(?:s)?\b", "set": r"\b(?:2\s*pc\.?\s*)?sets?\b",
}


def form_named_in_evidence(form, evidence_text):
    pattern = FORM_EVIDENCE.get(form)
    return bool(pattern and re.search(pattern, evidence_text or "", re.I))

COLOUR_DISPLAY = {
    "crm": "Cream", "cream": "Cream", "denim": "Denim", "black": "Black", "green": "Green", "rust": "Rust",
    "navy": "Navy", "white": "White", "grey": "Grey", "gray": "Gray", "oatml": "Oatmeal", "icebl": "Ice Blue",
    "brgnd": "Burgundy", "gold": "Gold", "olive": "Olive", "mustd": "Mustard", "blued": "Blue Denim", "bkdnm": "Black Denim",
    "bluws": "Blue Wash", "blkws": "Black Wash", "camel": "Camel", "wine": "Wine", "blkcf": "Black Coffee", "nvbrn": "Navy/Brown", "ryblu": "Royal Blue",
}

FAMILY_CODE_PREFIXES = ("39", "31", "30", "25", "24", "23", "21", "17", "11")


def family_series(code):
    digits = re.sub(r"\D", "", code or "")
    for prefix in FAMILY_CODE_PREFIXES:
        if digits.startswith(prefix) and len(digits) > len(prefix):
            return digits[len(prefix):]
    return digits[-2:] if len(digits) >= 2 else ""


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def _tokens(text):
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def parse_product(p):
    title = p.get("title") or ""
    parts = TITLE_SPLIT.split(title, 1)
    base = parts[0]
    suffix = parts[1] if len(parts) > 1 else ""
    words = _tokens(base)
    while words and words[-1] in TAIL_NOISE:
        words.pop()
    story = " ".join(words)
    form = next((w for w in reversed(_tokens(base)) if w in MAIN_FORMS), "")
    code_match = CODE.search(title)
    code = code_match.group(1).upper() if code_match else ""
    digits = re.sub(r"\D", "", code)
    series = family_series(code) if code.upper().startswith("FB") else (digits[-2:] if len(digits) >= 2 else "")
    merchant_tags = [str(t).strip().casefold() for t in (p.get("merchant_tags") or [])]
    family_tag = "family" in merchant_tags and code.upper().startswith("FB")
    colour = ""
    colour_source = ""
    for v in p.get("variants") or []:
        if str(v.get("color") or "").strip():
            colour = str(v["color"]).strip().lower()
            colour_source = "merchant_variant_option"
            break
    if not colour and suffix:
        colour = CODE.sub("", suffix).strip().lower()
        colour_source = "merchant_title_suffix" if colour else ""
    colour = re.sub(r"\s+", " ", colour).strip()
    return {"story": story, "form": form, "colour": colour, "colour_source": colour_source, "series": series, "code": code, "family_tag": family_tag}


def display_colour(colour):
    return COLOUR_DISPLAY.get((colour or "").lower(), (colour or "").replace("-", " ").title())


def match_sentence(description):
    text = re.sub(r"\s+", " ", description or "").strip()
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        if MATCH_PROSE.search(sentence):
            return sentence[:240]
    return ""


def explicit_occasions(description):
    text = (description or "").casefold()
    out = []
    if re.search(r"\bshabbos\b|\bshabbat\b", text):
        out.append("shabbos")
    if re.search(r"\byom\s*tov\b|\byomtov\b", text):
        out.append("yom_tov")
    if re.search(r"\bschool\b", text):
        out.append("school")
    if re.search(r"\bevery\s*day\b|\beveryday\b", text):
        out.append("weekday")
    return list(dict.fromkeys(out))


def explicit_seasons(p):
    """Canonical season labels copied only from the merchant's own season/year tags."""
    tags = p.get("merchant_tags") or []
    if p.get("season"):
        tags = [*tags, p["season"]]
    out = []
    for tag in tags:
        m = re.match(r"^(spring|summer|fall|winter)\s+20\d\d$", str(tag).strip().casefold())
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def depts(p):
    return {d for d in (p.get("departments") or []) if d in DEPTS}


def _title_token_row(p):
    base = TITLE_SPLIT.split(p.get("title") or "", 1)[0]
    tokens = []
    for tok in _tokens(base):
        if tok == "stonewash":
            tokens.extend(["stone", "wash"])
        else:
            tokens.append(tok)
    return tokens


def _common_story(rows):
    token_rows = [_title_token_row(p) for p, _ in rows]
    if not token_rows:
        return ""
    first, rest = token_rows[0], token_rows[1:]
    common = [tok for tok in first if all(tok in row for row in rest)]
    noise = TAIL_NOISE | {"2pc", "suspender"}
    common = [tok for tok in common if tok not in noise]
    return " ".join(common)


def candidates(public):
    groups = {}
    for p in public.values():
        if (p.get("retailer") or p.get("merchant") or "") != BRAND or not depts(p):
            continue
        if not any(v.get("available") for v in p.get("variants") or []):
            continue  # a totally unavailable piece cannot cover any child in a shoppable family result
        parsed = parse_product(p)
        if not all(parsed.get(k) for k in ("form", "colour", "series")):
            continue
        if parsed.get("family_tag"):
            key = ("merchant-family-tag", parsed["series"], parsed["colour"], str(p.get("season") or "").casefold())
        else:
            if not parsed.get("story"):
                continue
            key = ("match-prose", parsed["story"], parsed["colour"], parsed["series"])
        groups.setdefault(key, []).append((p, parsed))

    out = []
    for key, all_rows in sorted(groups.items()):
        family_tag_group = key[0] == "merchant-family-tag"
        all_products = [p for p, _ in all_rows]
        linked_rows = []
        if family_tag_group:
            story = _common_story(all_rows)
            colour = key[2]
            series = key[1]
            rows = [(p, x) for p, x in all_rows if x.get("family_tag")]
            if not story or len(rows) != len(all_rows):
                continue
            linked_rows = [(p, x, False, True) for p, x in rows]
        else:
            _, story, colour, series = key
            evidence_rows = [p for p in all_products if MATCH_PROSE.search(p.get("description") or "")]
            if len(all_rows) < 2 or not evidence_rows:
                continue
            # Require the explicit matching evidence to name the same story; this blocks unrelated
            # same-suffix garments from joining merely because a generic word such as "plaid" appears.
            story_hit = any(story.split()[0] in (p.get("description") or "").casefold() for p in evidence_rows)
            if not story_hit:
                continue
            evidence_text = " ".join((p.get("description") or "") for p in evidence_rows).casefold()
            linked_rows = [(p, x, bool(MATCH_PROSE.search(p.get("description") or "")), form_named_in_evidence(x["form"], evidence_text))
                           for p, x in all_rows]
            rows = [(p, x) for p, x, own, named in linked_rows if own or named]

        forms = {x["form"] for _, x in rows}
        products = [p for p, _ in rows]
        if len(products) < 2 or len(forms) < 2:
            continue
        occasions = sorted({o for p in products for o in explicit_occasions(p.get("description"))})
        if family_tag_group and "weekday" not in occasions:
            # Direct merchant confirmation (2026-12-08): F means Fall and B means Sports/weekday.
            occasions.append("weekday")
            occasions.sort()
        if not family_tag_group and not occasions:
            continue
        label_story = " ".join(w.upper() if len(w) <= 2 else w.title() for w in story.split())
        label_colour = display_colour(colour)
        linked_lookup = {p["handle"]: {"own_match_prose": own, "named_in_group_evidence": named} for p, x, own, named in linked_rows}
        details = [{"handle": p["handle"], "code": x["code"], "form": x["form"], "departments": sorted(depts(p)), "colour": x["colour"],
                    "occasion_evidence": explicit_occasions(p.get("description")), "match_prose": bool(MATCH_PROSE.search(p.get("description") or "")),
                    "family_tag_evidence": bool(x.get("family_tag")), "merchant_tag_evidence": ["family"] if x.get("family_tag") else [],
                    "merchant_structure_evidence": "FB confirmed by merchant 2026-12-08: F=Fall; B=Sports/weekday; family pieces coordinate" if x.get("family_tag") else "",
                    "named_in_group_evidence": linked_lookup[p["handle"]]["named_in_group_evidence"], "match_text": match_sentence(p.get("description"))}
                   for p, x in rows]
        codes = ", ".join(x["code"] for _, x in rows if x["code"])
        if family_tag_group:
            evidence = (f"The merchant's own tags mark these pieces as 'family'; shared FB family series {series} "
                        f"({codes}) and one merchant colourway: {label_colour}. The merchant confirmed FB means Fall Sports/weekday family coordination.")
            method = "merchant_explicit_family_tag"
            points = ["The Casual Place merchant tags explicitly mark these pieces as family.",
                      "The merchant confirmed FB means Fall Sports/weekday and family coordination.",
                      f"Related FB style codes share merchant family series {series}.",
                      f"One merchant colourway across the set: {label_colour}.",
                      "Different garment forms let brothers and sisters wear the same fabric story without pretending they are the same garment."]
        else:
            evidence = (f"The merchant's own descriptions say these pieces match; shared story '{label_story}', colour {label_colour}, "
                        f"and related style-series suffix {series} ({codes}).")
            method = "merchant_explicit_match_prose"
            points = ["The Casual Place descriptions explicitly say these pieces match.",
                      f"One merchant colourway across the set: {label_colour}.",
                      "Different garment forms let brothers and sisters wear the same fabric story without pretending they are the same garment."]
        why = {"headline": "Why these go together", "points": points}
        group_key = "|".join(str(x) for x in key)
        # Merchant "match/family" evidence establishes coordination, not visual exactness. Exact Match
        # is reserved for stronger same-fabric/print/style counterpart evidence.
        out.append({"key": group_key, "name": f"{label_story} — {label_colour} family set", "match_type": "coordinating",
                    "departments": sorted(set().union(*(depts(p) for p in products))), "occasions": occasions, "why_together": why,
                    "coordination_method": method, "evidence": evidence, "handles": sorted(p["handle"] for p in products), "evidence_detail": details, "rows": rows})
    return out

def product_doc(p, parsed, group_key, occasions):
    ds = depts(p)
    has_boys = "Boys" in ds
    has_girls = "Girls" in ds
    gender = "boy" if has_boys and not has_girls else "girl" if has_girls and not has_boys else "unisex"
    form = parsed["form"]
    cat = "dresses" if form in {"dress", "jumper"} else "outfit_set" if form in {"overall", "romper", "set"} else "bottoms" if form == "pants" else "outerwear" if form == "blazer" else "tops"
    variants = p.get("variants") or []
    sizes = list(dict.fromkeys(v["size"] for v in variants if v.get("size")))
    stock = {}
    for v in variants:
        if v.get("size"):
            stock[v["size"]] = bool(stock.get(v["size"])) or bool(v.get("available"))
    prices = [float(v["price"]) for v in variants if v.get("price") and float(v.get("price") or 0) > 0]
    colour = parsed["colour"]
    doc = {"id": f"casual-family-{p['handle']}", "ext_id": p["handle"], "source": SOURCE, "name": p.get("title"), "brand": BRAND, "retailer": BRAND, "merchant": BRAND,
           "sku": parsed["code"] or p["handle"], "departments": sorted(ds), "variant_skus": [v.get("sku") for v in variants if v.get("sku")],
           "description": p.get("description") or "", "merchant_tags": p.get("merchant_tags") or [], "merchant_product_type": p.get("merchant_product_type") or "",
           "vendor": p.get("vendor") or "", "merchant_product_handle": p.get("merchant_product_handle") or "", "shopify_product_id": p.get("shopify_product_id") or "",
           "published_at": p.get("published_at"), "store_updated_at": p.get("store_updated_at"), "chart_url": p.get("chart_url"), "chart_scope": p.get("chart_scope"),
           "photo_status": p.get("photo_status") or "", "ingest_reason": p.get("ingest_reason") or "", "merchant_season": p.get("season") or "",
           "color": display_colour(colour), "colors": [display_colour(colour)], "colour_raw": colour, "colour_source": parsed["colour_source"],
           "stock_verified": bool(p.get("stock_verified", True)), "stock_checked_at": p.get("checked_at"), "image_provenance": "retailer_product_page", "image_rights_basis": "retailer_product_page",
           "trusted_store": True, "gender": gender, "department": "baby" if ds == {"Baby"} else "kids", "category": cat, "clothing_type": cat,
           "listing_class": "main_outfit", "style_group": group_key, "occasions": occasions, "occasion": occasions[0] if occasions else "",
           "seasons": explicit_seasons(p), "sizes": sizes, "stock_by_size": stock,
           "price": min(prices) if prices else None, "currency": "USD", "availability": "in_stock" if any(stock.values()) else "out_of_stock",
           "image": p.get("image_url"), "image_status": "verified_skin_free", "image_approved": True, "image_source": "screened_product_only_storefront_cdn",
           "canonical_url": p["canonical_url"], "source_url": p["canonical_url"], "url": p["canonical_url"], "link_verified": True, "price_verified": True,
           "price_checked_at": p.get("checked_at"), "approved": True, "hidden": False, "status": "published", "content_approved": True, "sizing_approved": False,
           "last_verified": now_iso(), "updated_at": now_iso()}
    if p.get("checked_at"):
        doc["retailer_check"] = {"status": "verified", "at": p["checked_at"]}
    evidence_sentence = match_sentence(p.get("description"))
    if evidence_sentence:
        doc["match_evidence"] = evidence_sentence
    occasions = explicit_occasions(p.get("description"))
    if occasions:
        doc["occasion_evidence"] = occasions
    import size_display
    return size_display.display_product(doc)


async def sync(public):
    cands = candidates(public)
    keep_products, keep_collections = [], []
    for c in cands:
        rows = c.pop("rows")
        items = []
        for p, parsed in rows:
            doc = product_doc(p, parsed, c["key"], c["occasions"])
            prev = await db.products.find_one({"id": doc["id"]}, {"_id": 0, "created_at": 1})
            doc["created_at"] = (prev or {}).get("created_at") or now_iso()
            await db.products.replace_one({"id": doc["id"]}, doc, upsert=True)
            keep_products.append(doc["id"])
            items.append(doc)
        cid = str(uuid.uuid5(NS, c["key"]))
        seasons = sorted({s for i in items for s in i.get("seasons", [])})
        doc = {"id": cid, "ext_id": c["key"], "source": SOURCE, "name": f"The Casual Place {c['name']}", "merchant": BRAND, "trusted_store": True, "whom": "kids_only",
               "match_type": c.get("match_type") or "coordinating", "coordination_method": c.get("coordination_method") or "merchant_explicit_match_prose", "coordination_evidence": c["evidence"],
               "departments": c["departments"], "style_codes": sorted({x.get("code") for x in c["evidence_detail"] if x.get("code")}), "evidence_detail": c["evidence_detail"],
               "why_together": c["why_together"], "result_format": "family_set", "occasions": c["occasions"], "occasion": c["occasions"][0] if c["occasions"] else "", "seasons": seasons,
               "item_ids": [i["id"] for i in items], "image": items[0].get("image"), "approved": True, "content_approved": True, "collection_approved": True,
               "hidden": False, "status": "published", "is_test": False, "updated_at": now_iso()}
        prev = await db.collections.find_one({"id": cid}, {"_id": 0, "created_at": 1, "archived": 1, "archived_at": 1})
        if prev and (prev.get("archived") or prev.get("archived_at")):
            keep_collections.append(cid)
            continue
        doc["created_at"] = (prev or {}).get("created_at") or now_iso()
        await db.collections.replace_one({"id": cid}, doc, upsert=True)
        keep_collections.append(cid)

    live_handles = [f"casual-family-{h}" for c in candidates(public) for h in c["handles"]]
    stale = await db.collections.update_many({"source": SOURCE, "id": {"$nin": keep_collections}, "hidden": {"$ne": True}}, {"$set": {"hidden": True, "stale_at": now_iso()}})
    stale_p = await db.products.update_many({"source": SOURCE, "id": {"$nin": live_handles}, "hidden": {"$ne": True}},
                                            {"$set": {"hidden": True, "stale_at": now_iso(), "stale_reason": "no longer part of a truthful explicit-match candidate"}})
    rep = {"candidates": len(cands), "collections_live": len(keep_collections), "products_mirrored": len(set(keep_products)),
           "stale_hidden": stale.modified_count, "stale_products_hidden": stale_p.modified_count,
           "exact_match": sum(1 for c in cands if c.get("match_type") == "exact_match"),
           "coordinating": sum(1 for c in cands if c.get("match_type") == "coordinating")}
    LOG.info("Casual family sync: %s", rep)
    return rep
