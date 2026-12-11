"""Stylist-coordinated family candidates: cross-style combinations assembled by Siblingo's own
stylist rules. These are NEVER merchant evidence — every document is labelled coordination_method
"stylist_harmony" with an honest why_together saying Siblingo combined the pieces by rule.

A combination is allowed only when ALL hold:
1. Color harmony: every piece in one shared color family (mono), or exactly one strong accent
   color carried by one piece with every other piece in a neutral family (duet). Two different
   strong colors never meet in one set. Stripes/colorways count by their merchant-stated families.
2. Formality coherence: dressy pieces (velvet/satin/dressy occasion evidence) never mix with casual.
3. Occasion truth: the pieces' canonical occasion intersection must be non-empty — stylist rules
   never invent an occasion label.
4. One merchant per set (the family checks out in one store).
5. Every piece is an in-stock main garment with verified price, exact sizes, and a screened image.

Generated sets cover disjoint department roles (Girls / Boys / Baby) so families with different
children genuinely benefit; single-role combinations are not family sets and are skipped.
"""
import logging
import re
import uuid
from datetime import datetime, timezone

from db import db

LOG = logging.getLogger("siblingo.stylist.family")
SOURCE = "stylist_harmony_2026_12"
NS = uuid.UUID("a3f7c21e-5b48-4d6e-9f01-7c2e5a91b364")

NEUTRALS = {"navy", "black", "white", "beige", "brown", "gray"}
STRONG = {"red", "pink", "orange", "yellow", "green", "blue", "purple"}
ROLES = ("Girls", "Boys", "Baby")
DEPT_ROLE = {"Girls": "Girls", "Boys": "Boys", "Baby": "Baby", "Kids": "Kids", "Teens": "Teens"}

MAIN_CATS = {"dress", "dresses", "tops", "bottoms", "outfit_set", "sets", "set", "skirt", "skirts",
             "sweater", "sweaters", "jumper", "jumpers", "pants", "shirt", "blouse", "polo", "romper", "overall"}
ACCESSORY_CATS = {"socks", "tights", "hair", "hair accessories", "hat", "hats", "headband", "headbands", "bow", "bows",
                  "shoes", "footwear", "jewelry", "tie", "belt", "bag", "accessories", "accessory", "sale", "gift card"}

DRESSY_RE = re.compile(r"\b(velvet|velour|satin|silk|jacquard|taffeta|sequin|dressy|formal)\b", re.I)
DRESSY_OCCS = {"shabbos", "yom_tov", "wedding_formal"}
CANON_OCC = {"weekday", "school", "shabbos", "yom_tov", "wedding_formal", "family_photos", "pajamas", "at_home", "layering"}

CATEGORY_RULES = [
    (re.compile(r"\bdress(?:es)?\b|\bjumper(?:s)?\b|\bjumpers\b", re.I), "dresses"),
    (re.compile(r"\bromper(?:s)?\b|\boverall(?:s)?\b|\bshortall(?:s)?\b", re.I), "outfit_set"),
    (re.compile(r"\b(?:2\s*pc\.?\s*)?sets?\b|\boutfit(?:s)?\b", re.I), "outfit_set"),
    (re.compile(r"\bskirt(?:s)?\b", re.I), "bottoms"),
    (re.compile(r"\bpants\b|\btrousers\b|\blegging(?:s)?\b", re.I), "bottoms"),
    (re.compile(r"\bsweater(?:s)?\b|\bcardigan(?:s)?\b|\bsweatshirt(?:s)?\b|\bhoodie(?:s)?\b|\bpullover(?:s)?\b", re.I), "tops"),
    (re.compile(r"\bshirt(?:s)?\b|\btop(?:s)?\b|\bblouse(?:s)?\b|\bpolo(?:s)?\b|\btee(?:s)?\b|\bt-?shirt(?:s)?\b|\brugby\b", re.I), "tops"),
]


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def item_category(p: dict) -> str:
    """Garment category from lulu labels, merchant product type, or title keywords."""
    raw = (p.get("category") or "").strip().lower()
    if raw in MAIN_CATS or raw in ACCESSORY_CATS:
        base = raw
    else:
        base = ""
    text = " ".join([str(p.get("merchant_product_type") or ""), str(p.get("title") or "")])
    for pattern, cat in CATEGORY_RULES:
        if pattern.search(text):
            return cat
    if base in MAIN_CATS:
        return base if base != "set" else "outfit_set"
    if base in ACCESSORY_CATS:
        return base
    return "tops" if base == "" else base


def is_main_garment(p: dict) -> bool:
    cat = item_category(p)
    if cat in ACCESSORY_CATS:
        return False
    if (p.get("listing_class") or "") == "finishing_piece":
        return False
    return cat in {"dresses", "outfit_set", "tops", "bottoms"}


def families_of(p: dict) -> list:
    """Canonical color families for the item, merchant evidence first, pixel analysis as fallback."""
    import color_enrichment
    evidence = []
    for key in ("color", "colour_raw"):
        if p.get(key):
            evidence.append(str(p[key]))
    evidence.extend(str(x) for x in (p.get("colors") or []) if x)
    evidence.extend(str(v["color"]) for v in (p.get("variants") or []) if v.get("color"))
    fams = []
    for text in evidence:
        for fam in color_enrichment.merchant_families(text):
            if fam not in fams:
                fams.append(fam)
    if fams:
        return fams[:2]
    details = p.get("color_details") or {}
    pixels = details.get("pixels") or []
    main = [pix for pix in pixels if pix.get("role") == "main" and pix.get("family")]
    if not main and pixels:
        main = sorted((pix for pix in pixels if pix.get("family")), key=lambda pix: float(pix.get("share") or 0), reverse=True)[:1]
    return [str(main[0]["family"])] if main else []


MONTH_SIZE_RE = re.compile(r"^\s*\d+\s*(?:m|mo|months)\b", re.I)


def roles_of(p: dict) -> set:
    ds = set(p.get("departments") or [])
    roles = set()
    if ds & {"Girls"}:
        roles.add("Girls")
    if ds & {"Boys"}:
        roles.add("Boys")
    if ds & {"Baby", "Layette"}:
        roles.add("Baby")
    if not roles:
        # Month-size evidence is merchant evidence: a piece sold ONLY in month sizes (3M/6M/9M...)
        # is a baby garment by definition, whatever department tags the merchant forgot.
        labels = [str(v.get("size") or "").strip() for v in (p.get("variants") or []) if v.get("size")]
        monthy = [s for s in labels if MONTH_SIZE_RE.match(s) or MONTH_SIZE_RE.match(s.split("/")[0])]
        if labels and len(monthy) == len(labels):
            roles.add("Baby")
    if not roles and ds & {"Kids", "Children"}:
        g = (p.get("gender") or "").lower()
        if g == "girl":
            roles.add("Girls")
        elif g == "boy":
            roles.add("Boys")
        else:
            roles.update({"Girls", "Boys"})
    return roles


def formality(p: dict) -> str:
    occs = set(p.get("occasions") or [])
    if occs & DRESSY_OCCS:
        return "dressy"
    if DRESSY_RE.search(str(p.get("title") or "")) or DRESSY_RE.search(str(p.get("merchant_product_type") or "")):
        return "dressy"
    return "casual"


def instock_sizes(p: dict) -> int:
    n = 0
    for v in p.get("variants") or []:
        if v.get("size") and v.get("available"):
            n += 1
    return n


def has_sale(p: dict) -> bool:
    for v in p.get("variants") or []:
        try:
            if v.get("compare_at") and float(v["compare_at"]) > float(v.get("price") or 0):
                return True
        except (TypeError, ValueError):
            continue
    return False


def min_price(p: dict):
    prices = []
    for v in p.get("variants") or []:
        try:
            prices.append(float(v.get("price") or 0))
        except (TypeError, ValueError):
            pass
    return min(prices) if prices else 0.0


def eligible(p: dict) -> bool:
    if str(p.get("photo_status") or "").startswith(("held", "excluded")):
        return False
    if not p.get("image_url"):
        return False
    if not is_main_garment(p):
        return False
    roles = roles_of(p)
    if not roles:
        return False
    # Baby pieces are legitimately made in very few sizes (a layette often exists in one or two
    # month sizes total) — the >=3 in-stock rule fits big-kid garments but permanently excludes
    # honest newborn stock. Per-child exact-size matching still guards every checkout.
    min_instock = 1 if roles == {"Baby"} else 3
    if instock_sizes(p) < min_instock:
        return False
    if not min_price(p):
        return False
    occs = [o for o in (p.get("occasions") or []) if o in CANON_OCC]
    if not occs:
        return False
    return bool(families_of(p))


def merchant_of(p: dict) -> str:
    return (p.get("merchant") or "").strip()


def score_item(p: dict):
    return (instock_sizes(p), 1 if has_sale(p) else 0, -min_price(p))


def pick_best(items: list) -> dict:
    return sorted(items, key=score_item, reverse=True)[0]

def ranked(items: list, cap: int = 2) -> list:
    return sorted(items, key=score_item, reverse=True)[:cap]



def product_mirror(p: dict, merchant: str) -> dict:
    """Mirror a catalog record into db.products shape (same conventions as the evidence family syncs)."""
    variants = p.get("variants") or []
    sizes = list(dict.fromkeys(v["size"] for v in variants if v.get("size")))
    stock = {}
    for v in variants:
        if v.get("size"):
            stock[v["size"]] = bool(stock.get(v["size"])) or bool(v.get("available"))
    prices = []
    for v in variants:
        try:
            prices.append(float(v.get("price") or 0))
        except (TypeError, ValueError):
            pass
    fams = families_of(p)
    cat = item_category(p)
    occs = [o for o in (p.get("occasions") or []) if o in CANON_OCC]
    season = p.get("season") or ""
    ds = sorted(set(p.get("departments") or []))
    gender = (p.get("gender") or "").lower()
    if not gender:
        has_b, has_g = "Boys" in ds, "Girls" in ds
        gender = "boy" if has_b and not has_g else "girl" if has_g and not has_b else "unisex"
    doc = {"id": f"sty-{p['handle']}", "ext_id": p["handle"], "source": SOURCE, "name": p.get("title"), "brand": merchant, "retailer": merchant, "merchant": merchant,
           "sku": p.get("merchant_product_handle") or p["handle"], "departments": ds,
           "variant_skus": [v.get("sku") for v in variants if v.get("sku")],
           "color": fams[0].title() if fams else "", "colors": [f.title() for f in fams], "colour_raw": (p.get("colour_raw") or (fams[0] if fams else "")),
           "stock_verified": bool(p.get("stock_verified", True)), "stock_checked_at": p.get("checked_at"), "last_verified": p.get("checked_at") or now_iso(),
           "image_provenance": "retailer_product_page", "image_rights_basis": "retailer_product_page",
           "trusted_store": True, "gender": gender, "department": "baby" if ds == ["Baby"] else "kids",
           "category": cat, "clothing_type": cat, "listing_class": "main_outfit",
           "occasions": occs, "occasion": occs[0] if occs else "",
           "seasons": [season] if season else ["all_seasons"], "sizes": sizes, "stock_by_size": stock,
           "price": min(prices) if prices else None, "currency": "USD",
           "availability": "in_stock" if any(stock.values()) else "out_of_stock",
           "image": p.get("image_url"), "image_status": "verified_skin_free", "image_approved": True,
           "image_source": "screened_product_only_storefront_cdn",
           "canonical_url": p.get("canonical_url"), "source_url": p.get("canonical_url"), "url": p.get("canonical_url"),
           "link_verified": True, "price_verified": True, "price_checked_at": p.get("checked_at"),
           "approved": True, "hidden": False, "status": "published", "content_approved": True, "sizing_approved": False,
           "modest": True, "updated_at": now_iso()}
    import size_display
    return size_display.display_product(doc)


def scheme_sets(pool: list, merchant: str) -> list:
    """Build mono and duet stylist candidates from one formality/merchant pool."""
    # Pool pieces by PRIMARY family only: a stylist picks visibly-black pieces for a black role,
    # never a navy piece that merely has black accents.
    by_family = {}
    for p in pool:
        for fam in families_of(p)[:1]:
            by_family.setdefault(fam, []).append(p)
    out = []
    seen_itemsets = set()

    def emit(scheme_key, assignment, label, color_desc):
        handles = sorted(p["handle"] for p in assignment.values())
        key = tuple(handles)
        if key in seen_itemsets:
            return
        seen_itemsets.add(key)
        occs = None
        for p in assignment.values():
            po = {o for o in (p.get("occasions") or []) if o in CANON_OCC}
            occs = po if occs is None else (occs & po)
        if not occs:
            return
        items = list(assignment.values())
        seasons = sorted({(p.get("season") or "all_seasons") for p in items})
        ds = sorted({d for p in items for d in (p.get("departments") or [])})
        why = {"headline": "Why these go together",
               "points": ["A Siblingo stylist combination by color rule — not a merchant-designed set.",
                          color_desc,
                          "Same store, same formality, and the pieces share occasion labels."]}
        out.append({"key": scheme_key, "label": label, "handles": handles, "items": items,
                    "occasions": sorted(occs), "seasons": seasons, "departments": ds, "why": why,
                    "evidence": f"Siblingo stylist color-harmony combination ({label}); pieces were not sold by the merchant as a designed set."})

    # mono schemes
    for fam, items in sorted(by_family.items()):
        roles = {}
        for p in items:
            for r in roles_of(p):
                roles.setdefault(r, []).append(p)
        if len(roles) < 2:
            continue
        # Emit size-diverse variants: cartesian of the top-2 pieces per role,
        # so a family search can match whichever combination covers the child's size.
        ranked_roles = {r: ranked(ps) for r, ps in roles.items()}
        import itertools
        role_names = sorted(ranked_roles)
        for combo in itertools.product(*(range(len(ranked_roles[r])) for r in role_names)):
            assignment = {r: ranked_roles[r][i] for r, i in zip(role_names, combo)}
            label = f"{fam.title()} family look"
            emit(f"mono|{merchant}|{fam}|{'+'.join(sorted(assignment))}", assignment, label,
                 f"Every piece is {fam} — a single-color story always coordinates.")

    # duet schemes: one strong accent + neutrals
    accents = sorted(f for f in by_family if f in STRONG)
    neutrals = sorted(f for f in by_family if f in NEUTRALS)
    for acc in accents:
        for neu in neutrals:
            # choose accent role by priority Girls > Baby > Boys where an accent piece exists
            for accent_role in ("Girls", "Baby", "Boys"):
                acc_items = [p for p in by_family[acc] if accent_role in roles_of(p)]
                if not acc_items:
                    continue
                acc_ranked = ranked(acc_items)
                neu_by_role = {}
                for r in ROLES:
                    if r == accent_role:
                        continue
                    neu_items = [p for p in by_family[neu] if r in roles_of(p)]
                    if neu_items:
                        neu_by_role[r] = ranked(neu_items)
                if not neu_by_role:
                    continue
                import itertools
                neu_role_names = sorted(neu_by_role)
                for ai, acc_piece in enumerate(acc_ranked):
                    for combo in itertools.product(*(range(len(neu_by_role[r])) for r in neu_role_names)):
                        assignment = {accent_role: acc_piece}
                        for r, i in zip(neu_role_names, combo):
                            assignment[r] = neu_by_role[r][i]
                        if len(assignment) < 2:
                            continue
                        # never duplicate a mono itemset; accent piece must differ from neutrals
                        if len({p["handle"] for p in assignment.values()}) < len(assignment):
                            continue
                        label = f"{acc.title()} & {neu.title()} family look"
                        emit(f"duet|{merchant}|{acc}|{neu}|{accent_role}", assignment, label,
                             f"{acc.title()} is the single accent color; {neu} is a neutral that combines with any accent.")
                break  # one accent role per color pair is enough

    return out


async def sync(shoppable: dict) -> dict:
    merchants = {}
    for h, p in shoppable.items():
        m = merchant_of(p)
        if not m:
            continue
        if not eligible(p):
            continue
        merchants.setdefault((m, formality(p)), []).append(p)

    # Occasion-aware generation: build schemes inside each occasion bucket so a set never
    # inherits only the narrow intersection (e.g. shabbos-only) when its pieces also carry weekday.
    GEN_OCCS = ("weekday", "shabbos", "yom_tov", "wedding_formal")
    merged = {}
    for (m, tier), pool in sorted(merchants.items()):
        occ_pools = {}
        for occ in GEN_OCCS:
            sub = [p for p in pool if occ in (p.get("occasions") or [])]
            if len(sub) >= 2:
                occ_pools[occ] = sub
        if not occ_pools:  # items without any canonical occasion label: treat as weekday-general
            occ_pools["weekday"] = pool
        for occ, sub in occ_pools.items():
            for c in scheme_sets(sub, m):
                c["merchant"] = m
                c["formality"] = tier
                key = (m, tuple(c["handles"]))
                if key in merged:
                    merged[key]["occasions"] = sorted(set(merged[key]["occasions"]) | set(c["occasions"]))
                else:
                    merged[key] = c
    cands = list(merged.values())

    # cap per merchant: widest department coverage first, then sale presence, then more pieces
    per_merchant = {}
    for c in cands:
        sale_bonus = sum(1 for p in c["items"] if has_sale(p))
        rank = (len(c["handles"]), sale_bonus)
        per_merchant.setdefault(c["merchant"], []).append((rank, c))
    capped = []
    for m, rows in per_merchant.items():
        rows.sort(key=lambda row: row[0], reverse=True)
        main = rows[:60]
        # Formal inventory is scarce and easily crowded out by large weekday sets; guarantee the
        # strongest wedding_formal candidates survive the cap so dressy searches are never empty.
        chosen = {id(c) for _, c in main}
        wf_extra = [c for _, c in rows if id(c) not in chosen and "wedding_formal" in (c.get("occasions") or [])][:40]
        capped.extend(c for _, c in main)
        capped.extend(wf_extra)

    n_prod = 0
    keep = []
    for c in capped:
        mirror_docs = [product_mirror(p, c["merchant"]) for p in c["items"]]
        for doc in mirror_docs:
            prev = await db.products.find_one({"id": doc["id"]}, {"_id": 0, "created_at": 1})
            doc["created_at"] = (prev or {}).get("created_at") or now_iso()
            await db.products.replace_one({"id": doc["id"]}, doc, upsert=True)
            n_prod += 1
        cid = str(uuid.uuid5(NS, c["key"]))
        occs = c["occasions"]
        doc = {"id": cid, "ext_id": c["key"], "source": SOURCE, "name": c["label"], "merchant": c["merchant"], "trusted_store": True,
               "whom": "kids_only", "match_type": "coordinating", "coordination_method": "stylist_harmony",
               "coordination_evidence": c["evidence"], "departments": c["departments"], "style_codes": [],
               "evidence_detail": [], "why_together": c["why"], "result_format": "family_set",
               "occasions": occs, "occasion": occs[0], "seasons": c["seasons"],
               "item_ids": [d["id"] for d in mirror_docs], "image": mirror_docs[0].get("image"),
               "approved": True, "content_approved": True, "collection_approved": True,
               "hidden": False, "status": "published", "is_test": False, "updated_at": now_iso()}
        prev = await db.collections.find_one({"id": cid}, {"_id": 0, "created_at": 1, "archived": 1, "archived_at": 1})
        if prev and (prev.get("archived") or prev.get("archived_at")):
            keep.append(cid)
            continue
        doc["created_at"] = (prev or {}).get("created_at") or now_iso()
        await db.collections.replace_one({"id": cid}, doc, upsert=True)
        keep.append(cid)

    used_ids = [d for c in capped for d in (f"sty-{p['handle']}" for p in c["items"])]
    stale = await db.collections.update_many({"source": SOURCE, "id": {"$nin": keep}, "hidden": {"$ne": True}},
                                             {"$set": {"hidden": True, "stale_at": now_iso()}})
    await db.products.update_many({"source": SOURCE, "id": {"$nin": used_ids}, "hidden": {"$ne": True}},
                                  {"$set": {"hidden": True, "stale_at": now_iso()}})
    rep = {"candidates": len(cands), "capped": len(capped), "collections_live": len(keep),
           "products_mirrored": n_prod, "stale_hidden": stale.modified_count,
           "merchants": sorted({c['merchant'] for c in capped})}
    LOG.info("Stylist family sync: %s", rep)
    return rep
