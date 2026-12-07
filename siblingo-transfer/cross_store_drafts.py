"""Siblingo-combined cross-store head-to-toe DRAFTS: an approved trusted Lulu core garment plus approved PatPat finishing pieces.
Each item keeps its own merchant (never presented as a Lulu set); occasions are inherited conservatively from the core clothing;
drafts stay hidden in owner review and are never published automatically."""
import re
import look_curation
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from auth import require_admin
from db import db

router = APIRouter(prefix="/api/admin/accessories/cross-store-drafts")

SOURCE = "siblingo_cross_store_draft_v1"
LULU = "Lulu Kids Clothing"
PATPAT = "PatPat"
CORE_CATEGORIES = {"Sets", "One pieces", "Dresses", "Jumpers"}  # complete core garments only
CANON_OCC = ("weekday", "school", "shabbos", "yom_tov", "wedding_formal", "family_photos")
ACCESSORY_Q = {"approved": True, "hidden": {"$ne": True}, "is_test": {"$ne": True}, "is_demo": {"$ne": True}, "retailer": re.compile(f"^{PATPAT}$", re.I),
               "$or": [{"listing_class": {"$in": ["finishing_piece", "accessory"]}}, {"category": {"$in": ["socks", "tights", "hats", "hat", "hair_accessories", "shoes", "footwear", "accessories"]}}]}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _audience_ok(core: dict, acc: dict) -> bool:
    """Factual audience overlap only: baby accessories pair with Baby-department garments (girls-only pieces need a Girls department);
    otherwise the departments must overlap."""
    dept = (acc.get("department") or "").lower()
    core_depts = {d.lower() for d in core.get("departments") or []}
    g = (acc.get("gender") or "unisex").lower()
    if g == "girl" and "girls" not in core_depts or g == "boy" and "boys" not in core_depts:
        return False
    acc_depts = {d.lower() for d in acc.get("departments") or []}
    if acc_depts:  # exact merchant size range → departments (feed-imported pieces)
        return bool(acc_depts & core_depts)
    if dept in ("baby", "toddler"):  # the trusted store's Baby department spans 6M–3X, i.e. baby and toddler sizes
        return "baby" in core_depts
    return bool(core_depts & {dept, "children"}) if dept else False


def _slot(acc: dict) -> str:
    c = f"{acc.get('finishing_category') or ''} {acc.get('category') or ''} {acc.get('clothing_type') or ''}".lower()
    return "feet" if "footwear" in c or "shoe" in c else "legs" if "sock" in c or "tight" in c else "head"


def _fits_core_sizes(acc: dict, core: dict) -> bool:
    """Truthful size-range fit: month-sized pieces for garments sold in month sizes, year-sized pieces for 2–3 year garments."""
    core_sizes = " ".join(v.get("size", "") for v in core.get("variants") or []).upper()
    acc_sizes = " ".join(acc.get("sizes") or []).upper()
    core_months, acc_months = bool(re.search(r"\d+M\b", core_sizes)), bool(re.search(r"\d+\s*M\b", acc_sizes))
    core_years = bool(re.search(r"\b(24M/2|2|3|3/3X|\d-\dY)\b", core_sizes))
    acc_years = any(int(lo) <= 3 and int(hi) >= 2 for lo, hi in re.findall(r"(\d+)\s*-\s*(\d+)\s*Y\b", acc_sizes))  # a year range must actually overlap the 2–3Y garment sizes
    return (core_months and acc_months) or (core_years and acc_years) or "ONE SIZE" in acc_sizes


def _one_per_slot(fit: list, core: dict) -> list:
    """A truthful look carries one finishing piece per slot (head / socks / footwear). A girls-only garment prefers the hair piece over the hat
    and pink footwear; a garment also sold for boys prefers gender-neutral pieces (plain hat, black/neutral socks and footwear)."""
    depts = core.get("departments") or []
    girls_only = "Girls" in depts and "Boys" not in depts
    neutral = ("grey", "gray", "brown", "black", "white", "beige", "cream")
    out = []
    for slot in ("head", "legs", "feet"):
        cands = [a for a in fit if _slot(a) == slot and _fits_core_sizes(a, core)]
        if slot == "head" and cands:
            pref = [a for a in cands if ((a.get("gender") or "") == "girl") == girls_only]
            cands = pref or cands
        if slot in ("legs", "feet") and cands:
            pref = [a for a in cands if (girls_only and slot == "feet" and "pink" in (a.get("color") or "").lower()) or (not girls_only and (a.get("color") or "").lower().startswith(neutral))]
            cands = pref or cands
        if cands:
            out.append(sorted(cands, key=lambda a: (a.get("name") or ""))[0])
    return out


def _core_rows(public: dict, public_product) -> list:
    rows = []
    for h in sorted(public):
        p = public_product(h)
        if p["category"] not in CORE_CATEGORIES or not p["in_stock"] or not p.get("image_url"):
            continue
        occs = [o for o in p["occasions"] if o in CANON_OCC]
        if occs:
            rows.append(p)
    return rows


def _size_note(core_pub: dict, acc: dict) -> dict:
    """Both merchants' exact size ranges side by side; says plainly that only overlapping sizes should be combined. Never blocks a draft."""
    garment = [v["size"] for v in core_pub.get("variants") or []]
    finishing = list(acc.get("sizes") or [])
    one_size = all(s.casefold() == "one size" for s in finishing)
    return {"item_id": acc["id"], "item_name": acc.get("name"), "garment_sizes": garment, "finishing_sizes": finishing,
            "note": ("One-size piece — fits across the garment's range." if one_size else
                     f"Sizes are each merchant's own labels ({', '.join(garment[:4])}{'…' if len(garment) > 4 else ''} vs {', '.join(finishing)}); "
                     "combine only where the child's garment size and the finishing-piece size overlap in age — the builder's per-size pick decides, not this draft.")}


def draft_doc(core_doc: dict, core_pub: dict, accs: list, cur: dict) -> dict:
    occs = [o for o in core_pub["occasions"] if o in CANON_OCC]
    acc_names = ", ".join(a.get("name") or a["id"] for a in accs)
    scope = cur["scope_sizes"]
    scope_label = f"sizes {scope[0]}–{scope[-1]}" if len(scope) > 1 else f"size {scope[0]}"
    return {"id": f"siblingo-cross-{core_pub['handle']}", "ext_id": core_pub["handle"], "source": SOURCE, "name": f"{core_pub['title']} with {PATPAT} finishing pieces ({scope_label})",
            "curation": {"verdict": cur["verdict"], "rationale": cur["rationale"], "pieces": [{k: e[k] for k in ("id", "name", "color", "slot", "why")} | {"piece_sizes": e["sizes"]["piece_sizes"]} for e in cur["pieces"]],
                         "rejected": [{k: e.get(k) for k in ("id", "name", "color", "slot", "why")} for e in cur["rejected"]], "rules": "look_curation_v1"},
            "size_scope": {"garment_sizes": scope, "garment_sizes_all": cur["garment_sizes"], "note": f"Valid for garment {scope_label} only — every finishing piece has a size covering each of these; other garment sizes are not part of this draft."},
            "cross_store": True, "siblingo_combined": True, "merchant": "Siblingo (cross-store)", "main_source": LULU, "merchants": sorted({LULU, PATPAT}),
            "item_ids": [core_doc["id"], *[a["id"] for a in accs]], "main_item_id": core_doc["id"], "finishing_item_ids": [a["id"] for a in accs],
            "item_merchants": {core_doc["id"]: LULU, **{a["id"]: a.get("retailer") or PATPAT for a in accs}},
            "match_type": "coordinating", "coordination": "siblingo_cross_store_curated_v1", "result_format": "multi_product_set",
            "combination_logic": {"core": f"{LULU} garment (trusted store, published)", "finishing": f"{PATPAT} accessories approved under the accessory rule or by the owner",
                                  "audience": "Each finishing piece's audience overlaps the core garment's department (factual merchant departments).",
                                  "finishing_kinds": sorted({a.get("finishing_category") or a.get("category") or "" for a in accs}),
                                  "palette": " | ".join(cur["rationale"][1:1 + len(accs)]),
                                  "sizes": "Sizes are each merchant's own labels and are never converted; coverage is checked per child before any public display."},
            "size_notes": [_size_note(core_pub, a) for a in accs],
            "occasions": occs, "occasion": occs[0], "occasion_source": "inherited_from_core_clothing", "seasons": [core_pub["season"]] if core_pub.get("season") else ["all_seasons"],
            "whom": "baby" if "Baby" in core_pub["departments"] else "kids_only", "department": "baby" if "Baby" in core_pub["departments"] else "kids", "departments": core_pub["departments"],
            "image": core_pub["image_url"], "hidden": True, "approved": False, "content_approved": False, "status": "draft", "review_status": "needs_review",
            "notes": [f"Siblingo-combined cross-store look: core clothing from {LULU}, finishing pieces ({acc_names}) from {PATPAT}. Each item keeps its own merchant.",
                      *cur["rationale"],
                      "Occasion labels inherited from the core garment; edit labels or add a comment in the curation editor.",
                      "Stays pending until the owner approves the combination — nothing publishes automatically."],
            "updated_at": _now()}


async def build(limit: int = 6, dry_run: bool = True) -> dict:
    import lulu_catalog
    import lulu_family
    accs = [a async for a in db.products.find(ACCESSORY_Q, {"_id": 0})]
    cores = _core_rows(lulu_catalog.SHOPPABLE, lulu_catalog.public_product)
    existing = {c["id"] async for c in db.collections.find({"source": SOURCE}, {"_id": 0, "id": 1})}
    proposals, created, skipped, styles, no_fit, same_style, combo_uses = [], [], [], set(), [], [], {}
    for pub in cores:
        if len(proposals) >= max(1, min(limit, 60)):
            break
        style = lulu_family.handle_style(pub) or pub["handle"]
        if style in styles:
            same_style.append(pub["handle"])
            continue  # one draft per garment style — colourways of the same garment are variants, not separate looks
        fit = [a for a in accs if _audience_ok(pub, a) and _fits_core_sizes(a, pub)]
        cur = look_curation.curate(pub, fit, _slot)
        if cur["verdict"] != "strong":
            no_fit.append({"handle": pub["handle"], "reasons": [r["why"] for r in cur["rejected"]][:4] or ["no approved piece overlaps this garment's audience/sizes"]})
            continue
        fit = [next(a for a in fit if a["id"] == e["id"]) for e in cur["pieces"]]
        combo = tuple(sorted(a["id"] for a in fit))
        if combo_uses.get(combo, 0) >= 3:
            no_fit.append({"handle": pub["handle"], "reasons": ["same finishing combination already used on 3 garments — quality over quantity"]})
            continue
        combo_uses[combo] = combo_uses.get(combo, 0) + 1
        styles.add(style)
        core_doc = lulu_family.product_doc(pub)
        doc = draft_doc(core_doc, pub, fit, cur)
        proposals.append({"id": doc["id"], "name": doc["name"], "core": {"id": core_doc["id"], "name": core_doc["name"], "merchant": LULU, "handle": pub["handle"]},
                          "finishing": [{"id": a["id"], "name": a.get("name"), "merchant": a.get("retailer") or PATPAT, "approval": (a.get("approval_provenance") or {}).get("kind") or "approved"} for a in fit],
                          "curation": doc["curation"], "size_scope": doc["size_scope"],
                          "occasions": doc["occasions"], "merchants": doc["merchants"], "status": "draft"})
        if dry_run:
            continue
        prev = await db.collections.find_one({"id": doc["id"]}, {"_id": 0, "created_at": 1, "review_log": 1, "status": 1, "hidden": 1})
        if prev and (prev.get("review_log") or prev.get("status") != "draft" or not prev.get("hidden")):
            skipped.append(doc["id"])  # owner already acted on this draft — never overwrite a decision
            continue
        if not await db.products.find_one({"id": core_doc["id"]}, {"_id": 0, "id": 1}):
            await db.products.insert_one({**core_doc, "source": SOURCE, "created_at": _now()})
        doc["created_at"] = (prev or {}).get("created_at") or _now()
        await db.collections.update_one({"id": doc["id"]}, {"$set": doc}, upsert=True)
        created.append(doc["id"])
    withdrawn = []
    if not dry_run:
        keep = {p["id"] for p in proposals}
        async for old in db.collections.find({"source": SOURCE, "id": {"$nin": list(keep)}, "status": "draft", "hidden": True, "review_log": {"$in": [None, []]}}, {"_id": 0, "id": 1}):
            await db.collections.update_one({"id": old["id"]}, {"$set": {"status": "draft_withdrawn", "hidden": True, "withdrawn_at": _now(),
                                                                          "curation": {"verdict": "weak", "rules": "look_curation_v1", "rationale": ["Withdrawn: mechanical bundle without a credible coordinated look under the colour/formality/size rules."]}}})
            withdrawn.append(old["id"])
    gaps = look_curation.inventory_gaps(cores, accs, _slot)
    return {"dry_run": dry_run, "accessories": [{"id": a["id"], "name": a.get("name"), "merchant": a.get("retailer"), "color": a.get("color")} for a in accs], "cores_considered": len(cores),
            "proposals": proposals, "created": created, "withdrawn_weak": withdrawn, "skipped_owner_decided": skipped, "not_coordinated": no_fit[:60], "same_style_colourways": same_style[:50],
            "inventory_gaps": gaps, "truth": "Only drafts with a shared colour / coordinated accent / fitting neutral, matching formality and an honest overlapping size scope are created."}


class BuildIn(BaseModel):
    dry_run: bool = True
    limit: int = 6


@router.post("")
async def create_drafts(data: BuildIn, admin: dict = Depends(require_admin)):
    return await build(data.limit, data.dry_run)


@router.get("")
async def list_drafts(admin: dict = Depends(require_admin)):
    rows = [c async for c in db.collections.find({"source": SOURCE}, {"_id": 0, "id": 1, "name": 1, "status": 1, "hidden": 1, "approved": 1, "merchants": 1, "item_merchants": 1, "occasions": 1, "review_log": 1, "created_at": 1}).sort("created_at", -1)]
    return {"items": rows, "total": len(rows)}
