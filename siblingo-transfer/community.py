"""Community looks: demo collections (shopping view), contributor identity, follows, looks + review, Q&A, admin-only
review permissions, contributor earnings mapped onto EXISTING tracking. Demo records carry is_demo=True and are excluded from
every sales/commission/payout figure. No payout, agreement, order or notification is created here."""
import os
import re
import secrets
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
import html as _html
import json
from pydantic import BaseModel, Field

import ratelimit
import stripe
from auth import get_current_user, get_optional_user, require_admin
from db import db
from listing_gate import SAFE_IMAGE_STATUSES

router = APIRouter()
NOW = lambda: datetime.now(timezone.utc).isoformat()  # noqa: E731
stripe.api_key = os.environ.get("STRIPE_SECRET_KEY") or ""
# Example/demo collections, looks and contributors are illustrative only. Real listings exist now, so they are hidden from every
# user-facing surface unless explicitly enabled (automated demo-era suites). Records are kept, never deleted.
DEMO_CONTENT = (os.environ.get("DEMO_CONTENT_ENABLED") or "false").strip().lower() == "true"
HANDLE_RE = re.compile(r"^[a-z][a-z0-9_]{2,23}$")
CONTENT_TYPES = ("looks", "questions", "answers")
RELATIONSHIPS = ("none", "gifted", "paid", "employee_owner", "other")
LOOK_CATEGORIES = ("clothing", "outerwear", "footwear", "tights_socks", "hair", "jewelry", "other", "shoes")  # "shoes" kept for existing looks
MAIN_GARMENT_CATEGORIES = ("clothing", "outerwear")
LISTING_TYPES = ("accessories", "head_to_toe")  # accessories = finishing pieces for an existing collection; head_to_toe = standalone listing
STANDALONE_LABEL = "Standalone head-to-toe listing"
AUDIENCES = ("girls", "boys", "baby", "all")

# ---------------------------------------------------------------- demo collections (illustrative; is_demo everywhere)
CHILDREN = ["Girl · oldest", "Boy · oldest", "Girl", "Boy", "Girl · youngest", "Boy · youngest", "Baby"]
SIZES = ["Example size: 10", "Example size: 10", "Example size: 7", "Example size: 8", "Example size: 4", "Example size: 5", "Example size: 6–12 M"]


def _outfits(slug, girl, boy, baby, prices):
    out = []
    for i, who in enumerate(CHILDREN):
        pieces = baby if who == "Baby" else girl if who.startswith("Girl") else boy
        out.append({"child": who, "pieces": pieces, "size": SIZES[i], "image": f"/demo/looks/{slug}-{i + 1}.jpg", "price": prices[i] if prices else None})
    return out


DEMO_COLLECTIONS = [
    {"id": "emerald-cream", "name": "Emerald & cream", "tagline": "A little festive. Beautiful together.", "occasion": "Yom Tov", "season": "Fall / Winter", "match_type": "coordinating", "merchant": "Example partner", "image": "/demo/looks/emerald-cream-row.jpg",
     "outfits": _outfits("emerald-cream", "Emerald velvet dress with bow headband, ivory tights", "Ivory shirt, emerald corduroy pants, flat cap", "Emerald velvet romper, bonnet, ivory tights", [64, 60, 58, 56, 54, 52, 48]), "outfit_total": 392},
    {"id": "navy-traditions", "name": "Navy traditions", "tagline": "Classic plaid for every child.", "occasion": "Yom Tov", "season": "Fall / Winter", "match_type": "coordinating", "merchant": "Example partner", "image": "/demo/looks/navy-traditions-row.jpg",
     "outfits": _outfits("navy-traditions", "Navy plaid dress with headband, ivory tights", "Ivory shirt, navy pants, flat cap", "Navy plaid romper, bonnet, ivory tights", [59, 59, 59, 59, 59, 59, 64]), "outfit_total": 418},
    {"id": "rose-oat", "name": "Rose & oat", "tagline": "Soft rose and warm oat tones.", "occasion": "Shabbos", "season": "Fall / Winter", "match_type": "coordinating", "merchant": "Example partner", "image": "/demo/looks/rose-oat-row.jpg",
     "outfits": _outfits("rose-oat", "Rose smocked dress with bow, ivory tights", "Ivory henley shirt, oat trousers, cap", "Rose floral romper, bonnet", [53, 53, 53, 53, 53, 53, 58]), "outfit_total": 376},
    {"id": "cinnamon-sunday", "name": "Cinnamon Sunday", "tagline": "Warm cinnamon and oat knits.", "occasion": "Weekday", "season": "Fall / Winter", "match_type": "coordinating", "merchant": "Example partner", "image": "/demo/looks/cinnamon-sunday-row.jpg",
     "outfits": _outfits("cinnamon-sunday", "Cinnamon ribbed dress with bow, ivory tights", "Oat knit shirt, cinnamon corduroy pants, cap", "Oat knit romper, bonnet", [52, 52, 52, 52, 52, 52, 52]), "outfit_total": 364},
    {"id": "shabbos-navy-gingham", "name": "Navy gingham Shabbos", "tagline": "One beautiful look for a family of seven.", "occasion": "Shabbos", "season": "All seasons", "match_type": "exact_match", "merchant": None, "image": "/demo/shabbos-collection.jpg",
     "outfits": [{"child": c, "pieces": p, "size": s, "image": None, "price": None} for c, p, s in zip(
         ["Girl · oldest", "Girl", "Girl · youngest", "Baby", "Boy · oldest", "Boy", "Boy · youngest"],
         ["Navy gingham smocked dress, high collar, long sleeves"] * 3 + ["Navy gingham cardigan over ivory footed leggings"] + ["Ivory dress shirt, navy gingham vest, navy dress pants"] * 3,
         ["Example size: 10", "Example size: 7", "Example size: 4", "Example size: 6–12 M", "Example size: 10", "Example size: 8", "Example size: 5"])], "outfit_total": None},
]
DEMO_CONTRIBUTOR = {"user_id": "demo-rivky", "handle": "rivkyslooks", "display_name": "Looks by Rivky", "preferred_name": "Rivky", "initials": "RL", "bio": "I love finding small details that make a family feel dressed together. I focus on classic colors, useful accessories and keeping the overall budget in view.", "specialties": ["Yom Tov", "Classic details", "Budget-conscious finds"], "email_verified": False, "is_demo": True}
DEMO_LOOK = {"id": "demo-look-emerald-rivky", "contributor_user_id": "demo-rivky", "collection_id": "emerald-cream", "name": "Rivky's classic touches", "why": "Classic emerald details that finish each outfit without changing the base look.",
             "items": [{"name": "Emerald velvet bow", "category": "hair", "audience": "girls", "variant": "Emerald, one size", "price": 14, "url": "https://example.com/emerald-bow", "canonical_url": "https://example.com/emerald-bow"},
                       {"name": "Ivory cable tights", "category": "tights_socks", "audience": "girls", "variant": "Ivory, by size", "price": 12, "url": "https://example.com/ivory-tights", "canonical_url": "https://example.com/ivory-tights"},
                       {"name": "Black patent shoes", "category": "shoes", "audience": "all", "variant": "Black, by size", "price": 38, "url": "https://example.com/black-shoes", "canonical_url": "https://example.com/black-shoes"}],
             "relationship": "none", "relationship_note": "", "status": "approved", "revision": 2, "blockers": [], "is_demo": True,
             "review_log": [{"action": "approved", "by": "demo", "at": "2026-09-24T00:00:00+00:00", "note": "Demo look — illustrative approval state"}]}


DEMO_CONTRIBUTOR_2 = {"user_id": "demo-leah", "handle": "leahssoftedit", "display_name": "Leah's Soft Edit", "preferred_name": "Leah", "initials": "LS", "bio": "Softer neutrals and quiet details that let the outfits speak. I note every gifted piece.", "specialties": ["Shabbos", "Everyday basics", "Baby & toddler"], "email_verified": False, "is_demo": True}
DEMO_LOOK_2 = {"id": "demo-look-emerald-leah", "contributor_user_id": "demo-leah", "collection_id": "emerald-cream", "name": "Leah's softer neutrals", "why": "Oat and satin tones soften the emerald without competing with it.",
               "items": [{"name": "Satin bow", "category": "hair", "audience": "girls", "variant": "Oat satin, one size", "price": 10, "url": "https://example.com/satin-bow", "canonical_url": "https://example.com/satin-bow"},
                         {"name": "Oatmeal socks", "category": "tights_socks", "audience": "all", "variant": "Oatmeal, by size", "price": 14, "url": "https://example.com/oatmeal-socks", "canonical_url": "https://example.com/oatmeal-socks"},
                         {"name": "Buckle shoes", "category": "shoes", "audience": "all", "variant": "Tan, by size", "price": 24, "url": "https://example.com/buckle-shoes", "canonical_url": "https://example.com/buckle-shoes"}],
               "relationship": "gifted", "relationship_note": "The satin bow was gifted by Example partner; the other pieces were independently selected.", "status": "approved", "revision": 1, "blockers": [], "is_demo": True, "published_via": "review",
               "review_log": [{"action": "approved", "by": "demo", "at": "2026-09-24T00:00:00+00:00", "note": "Demo look — illustrative approval state"}]}


async def ensure_seed():
    await db.contributor_profiles.update_one({"user_id": "demo-leah"}, {"$setOnInsert": {**DEMO_CONTRIBUTOR_2, "created_at": NOW()}}, upsert=True)
    await db.contributor_looks.update_one({"id": DEMO_LOOK_2["id"]}, {"$setOnInsert": {**DEMO_LOOK_2, "created_at": NOW(), "updated_at": NOW()}}, upsert=True)
    await db.contributor_looks.update_one({"id": DEMO_LOOK["id"]}, {"$set": {"published_via": "review"}})
    await db.contributor_profiles.update_one({"user_id": "demo-rivky"}, {"$set": {"preferred_name": "Rivky"}})
    await db.contributor_profiles.update_one({"user_id": "demo-leah"}, {"$set": {"preferred_name": "Leah"}})
    await db.ledger_events.create_index("source_event_id", unique=True)
    for c in DEMO_COLLECTIONS:
        await db.demo_collections.replace_one({"id": c["id"]}, {**c, "is_demo": True, "excluded_from_sales": True}, upsert=True)
    await db.contributor_profiles.update_one({"user_id": "demo-rivky"}, {"$setOnInsert": {**DEMO_CONTRIBUTOR, "created_at": NOW()}}, upsert=True)
    await db.contributor_looks.update_one({"id": DEMO_LOOK["id"]}, {"$setOnInsert": {**DEMO_LOOK, "created_at": NOW(), "updated_at": NOW()}}, upsert=True)
    await db.contributor_profiles.create_index("handle", unique=True)
    await db.contributor_follows.create_index([("user_id", 1), ("contributor_user_id", 1)], unique=True)


# ---------------------------------------------------------------- helpers
def _profile_public(p: dict, following: bool = False, looks: int = 0) -> dict:
    return {"handle": p["handle"], "display_name": p["display_name"], "preferred_name": p.get("preferred_name") or "", "initials": p.get("initials") or "".join(w[0] for w in p["display_name"].split()[:2]).upper(),
            "bio": p.get("bio") or "", "specialties": p.get("specialties") or [], "email_verified": bool(p.get("email_verified")), "is_demo": bool(p.get("is_demo")),
            "approved_looks": looks, "following": following}


def _public_version(l: dict) -> dict:
    """What the public sees: the approved snapshot while a newer revision is still in review."""
    snap = l.get("approved_snapshot")
    return {**l, **snap, "status": "approved", "revision": snap["revision"]} if snap and l["status"] != "approved" else l


def look_public_path(l: dict) -> str:
    """Stable public route: standalone listings live at /look/<id>; finishing-piece looks open on their collection page."""
    return f"/look/{l['id']}" if not l.get("collection_id") else f"/c/{l['collection_id']}?look={l['id']}"


def _norm_url(u: str) -> str:
    u = (u or "").strip().split("?")[0].split("#")[0].rstrip("/")
    if "://" in u:
        scheme, rest = u.split("://", 1)
        host, _, path = rest.partition("/")
        u = f"{scheme.lower()}://{host.lower()}" + (f"/{path}" if path else "")
    return u


async def resolve_item_images(items: list) -> list:
    """Attach an approved product-only image to a look item ONLY when its canonical URL exactly matches an approved catalog product:
    the reviewed catalog (photo_status reviewed_product_only) or an approved, visible db product with a verified skin-free image.
    Anything else stays image-less; nothing is fetched or guessed."""
    import lulu_catalog
    by_url = {_norm_url(p.get("canonical_url")): p for p in lulu_catalog.SHOPPABLE.values() if p.get("canonical_url") and p.get("image_url")}
    out = []
    for i in items:
        canon = _norm_url(i.get("canonical_url"))
        img, src = None, None
        hit = by_url.get(canon)
        if hit:
            img, src = hit["image_url"], "catalog"
        elif canon:
            p = await db.products.find_one({"canonical_url": {"$in": [canon, canon + "/"]}, "approved": True, "hidden": {"$ne": True}, "is_test": {"$ne": True}, "test_only": {"$ne": True},
                                            "image_approved": True, "image_status": {"$in": list(SAFE_IMAGE_STATUSES)}, "image": {"$regex": "^(https://|/)"}}, {"image": 1})  # site-hosted approved assets are relative paths
            if p:
                img, src = p["image"], "approved_product"
        out.append({**i, "image_url": img, "image_source": src})
    return out


def _look_public(l: dict, profile: Optional[dict]) -> dict:
    items = [{**{k: i.get(k) for k in ("name", "category", "audience", "variant", "price", "variant_id", "merchant")}, "index": n} for n, i in enumerate(l.get("items") or [])]
    return {"id": l["id"], "collection_id": l["collection_id"], "listing_type": l.get("listing_type") or "accessories", "public_url": look_public_path(l), "name": l["name"], "why": l.get("why") or "", "items": items, "accessory_total": sum(i.get("price") or 0 for i in l.get("items") or []),
            "relationship": l.get("relationship"), "relationship_note": l.get("relationship_note") or "", "status": l["status"], "revision": l.get("revision", 1), "is_demo": bool(l.get("is_demo")),
            "published_via": l.get("published_via"), "approved_revision": l.get("approved_revision", l.get("revision", 1) if l["status"] == "approved" else None),
            "contributor": {"handle": profile["handle"], "display_name": profile["display_name"], "preferred_name": profile.get("preferred_name") or "", "initials": _profile_public(profile)["initials"]} if profile else None}


async def _profile_of(uid: str) -> Optional[dict]:
    return await db.contributor_profiles.find_one({"user_id": uid})


async def _mode(uid: str, content_type: str) -> str:
    """ADMIN-granted per-actor, per-content-type publish mode. Default: review before publishing."""
    p = await db.moderation_permissions.find_one({"actor_user_id": uid, "content_type": content_type, "revoked": {"$ne": True}})
    return p["mode"] if p else "review"


async def _audit(actor: str, action: str, target: str, detail: dict):
    await db.audit_events.insert_one({"id": str(uuid.uuid4()), "actor": actor, "action": action, "target": target, "detail": detail, "at": NOW()})
    if action in ("look.approve", "look.request_changes", "look.reject") or action.startswith("merchant_draft."):  # owner decisions → structured curation feedback
        import curation
        note = (detail or {}).get("note") or ""
        await curation.record_feedback("look", target, action.split(".", 1)[1], {"email": actor}, comment=note,
                                       target_name=(await db.contributor_looks.find_one({"id": target}, {"name": 1}) or await db.collections.find_one({"id": target}, {"name": 1}) or {}).get("name", ""))


def _validate_items(items):
    if not items:
        raise HTTPException(400, "Add at least one retailer product link")
    seen, out = set(), []
    for it in items:
        url = (it.url or "").strip()
        if not re.match(r"^https://[^\s/]+\.[^\s/]+/", url) or "@" in url.split("/")[2]:
            raise HTTPException(400, f"Use a full https product link (no credentials): {url[:60]}")
        canon = url.split("?")[0].split("#")[0].rstrip("/")  # audit keeps the raw url; canonical strips affiliate params
        if canon in seen:
            continue
        seen.add(canon)
        if it.category not in LOOK_CATEGORIES or it.audience not in AUDIENCES:
            raise HTTPException(400, "Choose a category and audience for each product")
        out.append({"name": it.name.strip()[:80], "url": url, "canonical_url": canon, "category": it.category, "audience": it.audience, "variant": it.variant.strip()[:80], "price": it.price,
                    **({"variant_id": it.variant_id.strip()[:120]} if it.variant_id.strip() else {}), **({"merchant": it.merchant.strip()[:60]} if it.merchant.strip() else {})})
    return out


def _blockers(look: dict) -> list:
    b = []
    if not look.get("items"):
        b.append("No products")
    if look.get("relationship") in ("gifted", "paid", "employee_owner", "other") and not (look.get("relationship_note") or "").strip():
        b.append("Relationship disclosure needs an explanation")
    if any(not i.get("variant") for i in look.get("items") or []):
        b.append("Color / size / variant missing on a product")
    b.append("Retailer permission and product-only image evidence not yet on file")  # always true until a merchant supplies rights
    return b


# ---------------------------------------------------------------- public: demo collections + shopping view
LIVE_ANCHOR = {"approved": {"$ne": False}, "content_approved": True, "is_test": {"$ne": True}, "test_only": {"$ne": True}, "hidden": {"$ne": True}, "archived": {"$ne": True}, "archived_at": {"$exists": False}, "deleted": {"$ne": True}}


async def _anchor_ok(cid: str) -> bool:
    """A finishing-pieces look may attach to an example collection or to a live approved real collection — never to hidden/archived ones."""
    if not cid:
        return False
    if DEMO_CONTENT and await db.demo_collections.find_one({"id": cid}, {"_id": 1}):
        return True
    return bool(await db.collections.find_one({"id": cid, **LIVE_ANCHOR}, {"_id": 1}))


@router.get("/looks/collections")
async def list_demo_collections():
    if not DEMO_CONTENT:
        return {"collections": [], "notice": ""}
    cols = await db.demo_collections.find({}, {"_id": 0, "outfits": 0}).to_list(50)
    return {"collections": cols, "notice": "Demo collections — illustrative products and prices; nothing is for sale."}


@router.get("/looks/anchors")
async def list_look_anchors():
    """Collections a finishing-pieces look may attach to: live approved real collections first, then example collections."""
    real = [{"id": c["id"], "name": c["name"], "is_demo": False, "occasion": c.get("occasion") or ""} async for c in db.collections.find(LIVE_ANCHOR, {"_id": 0, "id": 1, "name": 1, "occasion": 1}).sort("name", 1)]
    demo = [{"id": c["id"], "name": c["name"], "is_demo": True, "occasion": c.get("occasion") or ""} async for c in db.demo_collections.find({}, {"_id": 0, "id": 1, "name": 1, "occasion": 1})] if DEMO_CONTENT else []
    return {"real": real, "demo": demo}


@router.get("/looks/collections/{cid}")
async def get_demo_collection(cid: str, user: Optional[dict] = Depends(get_optional_user)):
    c = await db.demo_collections.find_one({"id": cid}, {"_id": 0}) if DEMO_CONTENT else None
    if not c:
        raise HTTPException(404, "Collection not found")
    looks = await db.contributor_looks.find({"collection_id": cid, "legacy_unaffiliated": {"$ne": True}, "is_demo": {"$ne": True} if not DEMO_CONTENT else {"$in": [True, False, None]}, "$or": [{"status": "approved"}, {"approved_snapshot": {"$exists": True}}]}).to_list(50)
    out_looks = []
    for l in looks:
        l = _public_version(l)
        p = await _profile_of(l["contributor_user_id"])
        if p:
            out_looks.append(_look_public(l, p))
    following = set()
    if user:
        following = {f["contributor_user_id"] async for f in db.contributor_follows.find({"user_id": str(user["_id"])})}
    for ol in out_looks:
        prof = await db.contributor_profiles.find_one({"handle": ol["contributor"]["handle"]})
        ol["contributor"]["following"] = bool(prof and prof["user_id"] in following)
    return {**c, "looks": out_looks, "coverage": {"covered": len(c["outfits"]), "total": len(c["outfits"])}}


# ---------------------------------------------------------------- contributor identity
class ProfileIn(BaseModel):
    handle: str
    display_name: str = Field(min_length=2, max_length=40)
    bio: str = Field("", max_length=600)
    specialties: list[str] = []
    initials: str = Field("", max_length=3)
    preferred_name: str = Field("", max_length=20)


@router.get("/me/contributor-profile")
async def my_profile(user: dict = Depends(get_current_user)):
    p = await _profile_of(str(user["_id"]))
    return {"profile": _profile_public(p) if p else None, "email_verified": bool(user.get("email_verified") or user.get("auth_provider") == "google")}


@router.put("/me/contributor-profile")
async def save_profile(data: ProfileIn, user: dict = Depends(get_current_user)):
    handle = data.handle.strip().lower().lstrip("@")
    if not HANDLE_RE.match(handle):
        raise HTTPException(400, "Username: 3–24 lowercase letters, numbers or underscores; start with a letter")
    uid = str(user["_id"])
    clash = await db.contributor_profiles.find_one({"handle": handle, "user_id": {"$ne": uid}})
    if clash:
        raise HTTPException(409, "That username is taken")
    doc = {"user_id": uid, "handle": handle, "display_name": data.display_name.strip(), "bio": data.bio.strip(), "specialties": [s.strip()[:30] for s in data.specialties if s.strip()][:6],
           "initials": (data.initials.strip().upper() or "".join(w[0] for w in data.display_name.split()[:2]).upper()), "preferred_name": data.preferred_name.strip(), "email_verified": bool(user.get("email_verified") or user.get("auth_provider") == "google"), "updated_at": NOW()}
    await db.contributor_profiles.update_one({"user_id": uid}, {"$set": doc, "$setOnInsert": {"created_at": NOW()}}, upsert=True)
    return {"profile": _profile_public(doc)}


@router.get("/contributors/{handle}")
async def contributor_public(handle: str, user: Optional[dict] = Depends(get_optional_user)):
    p = await db.contributor_profiles.find_one({"handle": handle.lower().lstrip("@")})
    if not p or (p.get("is_demo") and not DEMO_CONTENT):
        raise HTTPException(404, "Contributor not found")
    looks = await db.contributor_looks.find({"contributor_user_id": p["user_id"], "legacy_unaffiliated": {"$ne": True}, "status": "approved", "is_demo": {"$ne": True}} if not DEMO_CONTENT else {"contributor_user_id": p["user_id"], "status": "approved"}).to_list(100)
    following = bool(user and await db.contributor_follows.find_one({"user_id": str(user["_id"]), "contributor_user_id": p["user_id"]}))
    cols = {c["id"]: c["name"] async for c in db.demo_collections.find({}, {"id": 1, "name": 1})}
    return {"profile": _profile_public(p, following, len(looks)), "looks": [{**_look_public(l, p), "collection_name": cols.get(l["collection_id"]) or await _collection_name(l["collection_id"])} for l in looks]}


@router.post("/contributors/{handle}/follow")
async def follow(handle: str, user: dict = Depends(get_current_user)):
    p = await db.contributor_profiles.find_one({"handle": handle.lower()})
    if not p:
        raise HTTPException(404, "Contributor not found")
    if p["user_id"] == str(user["_id"]):
        raise HTTPException(400, "You can't follow yourself")
    await db.contributor_follows.update_one({"user_id": str(user["_id"]), "contributor_user_id": p["user_id"]}, {"$setOnInsert": {"created_at": NOW()}}, upsert=True)
    return {"following": True, "note": "Following saves this contributor under Know Me. It does not subscribe you to email or texts."}


@router.delete("/contributors/{handle}/follow")
async def unfollow(handle: str, user: dict = Depends(get_current_user)):
    p = await db.contributor_profiles.find_one({"handle": handle.lower()})
    if p:
        await db.contributor_follows.delete_one({"user_id": str(user["_id"]), "contributor_user_id": p["user_id"]})
    return {"following": False}


@router.get("/me/following")
async def my_following(user: dict = Depends(get_current_user)):
    fl = {f["contributor_user_id"]: f async for f in db.contributor_follows.find({"user_id": str(user["_id"])})}
    out = []
    for uid, f in fl.items():
        p = await _profile_of(uid)
        if p:
            out.append({**_profile_public(p, True, await db.contributor_looks.count_documents({"contributor_user_id": uid, "status": "approved"})), "mode": f.get("mode", "all"), "ding_alerts": bool(f.get("ding_alerts"))})
    return {"following": out}


STYLIST_TERMS_VERSION = "stylist-terms-2026-12-06"

# ---------------------------------------------------------------- looks: create / edit / review
class LookItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    url: str
    category: str
    audience: str
    variant: str = ""
    price: Optional[float] = None
    variant_id: str = ""
    merchant: str = ""


class LookIn(BaseModel):
    collection_id: str = ""
    listing_type: str = "accessories"
    name: str = Field(min_length=2, max_length=60)
    items: list[LookItemIn]
    why: str = Field("", max_length=600)
    relationship: str
    relationship_note: str = Field("", max_length=400)
    honest: bool = False
    accept_stylist_terms: bool = False


@router.post("/looks")
async def create_look(data: LookIn, request: Request, user: dict = Depends(get_current_user)):
    uid = str(user["_id"])
    await ratelimit.hit("look_submit", uid, 10, 3600, "Too many submissions this hour. Please try again later.")
    prof = await _profile_of(uid)
    if not prof:
        raise HTTPException(400, "Set up your public contributor identity first")
    if data.listing_type not in LISTING_TYPES:
        raise HTTPException(400, "Choose the listing type")
    cid = (data.collection_id or "").strip()
    if data.listing_type == "head_to_toe":
        cid = ""  # standalone: never anchored to a demo or other collection
    elif not await _anchor_ok(cid):
        raise HTTPException(404, "Collection not found or not available for finishing pieces")
    if data.relationship not in RELATIONSHIPS:
        raise HTTPException(400, "Choose your relationship with the retailer")
    if not data.honest:
        raise HTTPException(400, "Please confirm the honesty statement")
    if not data.accept_stylist_terms:
        raise HTTPException(400, "Please accept the Stylist Terms before submitting a listing")
    terms_acceptance = {"version": STYLIST_TERMS_VERSION, "accepted_at": NOW(), "acceptance_text": "Stylist Terms accepted during listing submission"}
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"stylist_terms_acceptance": terms_acceptance}})
    items = _validate_items(data.items)
    if data.listing_type == "head_to_toe" and not any(i["category"] in MAIN_GARMENT_CATEGORIES for i in items):
        raise HTTPException(400, "A head-to-toe listing needs at least one main garment (clothing or outerwear)")
    look = {"id": str(uuid.uuid4()), "contributor_user_id": uid, "collection_id": cid, "listing_type": data.listing_type, "name": data.name.strip(), "items": items, "why": data.why.strip(),
            "relationship": data.relationship, "relationship_note": data.relationship_note.strip(), "revision": 1, "is_demo": False, "created_at": NOW(), "updated_at": NOW(), "review_log": []}
    look["blockers"] = _blockers(look)
    mode = await _mode(uid, "looks")
    look["status"] = "approved" if (mode == "immediate" and not look["blockers"]) else "pending"
    look["published_via"] = "immediate" if look["status"] == "approved" else None
    if look["status"] == "approved":
        look["approved_revision"] = 1
    look["review_log"].append({"action": "submitted", "by": uid, "at": NOW(), "mode": mode})
    await db.contributor_looks.insert_one(look)
    await _audit(uid, "look.submit", look["id"], {"mode": mode, "status": look["status"]})
    return {"look": _look_public(look, prof), "blockers": look["blockers"], "mode": mode}


@router.get("/me/looks")
async def my_looks(user: dict = Depends(get_current_user)):
    uid = str(user["_id"])
    prof = await _profile_of(uid)
    cols = {c["id"]: c["name"] async for c in db.demo_collections.find({}, {"id": 1, "name": 1})}
    out = []
    async for l in db.contributor_looks.find({"contributor_user_id": uid}).sort("created_at", -1):
        out.append({**_look_public(l, prof), "blockers": l.get("blockers") or [], "review_note": (l.get("review_log") or [{}])[-1].get("note"), "collection_name": cols.get(l["collection_id"]) or await _collection_name(l["collection_id"]), "listing_type": l.get("listing_type") or "accessories", "items_full": l.get("items") or [], "public_version_live": bool(l.get("approved_snapshot"))})
    return {"looks": out}


@router.get("/looks/{look_id}")
async def get_look(look_id: str, user: Optional[dict] = Depends(get_optional_user)):
    l = await db.contributor_looks.find_one({"id": look_id})
    if l and l.get("is_demo") and not DEMO_CONTENT:
        l = None
    if not l or (l["status"] != "approved" and not l.get("approved_snapshot") and not (user and (str(user["_id"]) == l["contributor_user_id"] or user.get("role") == "admin"))):
        raise HTTPException(404, "Look not found")
    owner = user and (str(user["_id"]) == l["contributor_user_id"] or user.get("role") == "admin")
    src = l if owner else _public_version(l)
    pub = _look_public(src, await _profile_of(l["contributor_user_id"]))
    resolved = await resolve_item_images(src.get("items") or [])
    pub["items"] = [{**it, "image_url": resolved[it["index"]]["image_url"], "image_source": resolved[it["index"]]["image_source"]} for it in pub["items"]]
    return {"look": pub}


@router.get("/go/look/{look_id}/{index}")
async def go_look(look_id: str, index: int, request: Request):
    """Outbound handoff for a look item. Demo looks are recorded with is_demo=True and never count toward stats/earnings."""
    l = await db.contributor_looks.find_one({"id": look_id, "hidden": {"$ne": True}, "legacy_unaffiliated": {"$ne": True}, "$or": [{"status": "approved"}, {"approved_snapshot": {"$exists": True}}]})
    l = _public_version(l) if l else None
    if not l or index < 0 or index >= len(l.get("items") or []):
        raise HTTPException(404, "Link not found")
    item = l["items"][index]
    await db.affiliate_clicks.insert_one({"id": str(uuid.uuid4()), "look_id": look_id, "item_index": index, "posted_by": l["contributor_user_id"], "is_demo": bool(l.get("is_demo")), "kind": "look_item", "at": NOW(), "ref": request.headers.get("referer", "")[:200]})
    return RedirectResponse(item["canonical_url"], status_code=302)


# ---------------------------------------------------------------- Q&A
class QuestionIn(BaseModel):
    text: str = Field(min_length=5, max_length=500)


class AnswerIn(BaseModel):
    text: str = Field(min_length=2, max_length=1000)


@router.get("/looks/{look_id}/questions")
async def list_questions(look_id: str, user: Optional[dict] = Depends(get_optional_user)):
    uid = str(user["_id"]) if user else None
    out = []
    async for q in db.look_questions.find({"look_id": look_id}).sort("created_at", 1):
        mine = uid and q["asker_user_id"] == uid
        if q["status"] != "published" and not mine:
            continue
        ans = q.get("answer")
        if ans and ans.get("status") != "published" and not mine:
            ans = None
        out.append({"id": q["id"], "text": q["text"], "status": q["status"], "mine": bool(mine), "answer": {"text": ans["text"], "status": ans["status"]} if ans else None, "created_at": q["created_at"]})
    return {"questions": out}


@router.post("/looks/{look_id}/questions")
async def ask_question(look_id: str, data: QuestionIn, user: dict = Depends(get_current_user)):
    l = await db.contributor_looks.find_one({"id": look_id, "status": "approved"})
    if not l:
        raise HTTPException(404, "Look not found")
    uid = str(user["_id"])
    await ratelimit.hit("question", uid, 10, 3600, "Too many questions this hour.")
    mode = await _mode(uid, "questions")
    q = {"id": str(uuid.uuid4()), "look_id": look_id, "contributor_user_id": l["contributor_user_id"], "asker_user_id": uid, "text": data.text.strip(), "status": "published" if mode == "immediate" else "pending", "answer": None, "created_at": NOW()}
    await db.look_questions.insert_one(q)
    await _audit(uid, "question.submit", q["id"], {"mode": mode})
    return {"id": q["id"], "status": q["status"], "note": "Questions are reviewed before appearing publicly." if q["status"] == "pending" else "Published."}


@router.post("/looks/{look_id}/questions/{qid}/answer")
async def answer_question(look_id: str, qid: str, data: AnswerIn, user: dict = Depends(get_current_user)):
    q = await db.look_questions.find_one({"id": qid, "look_id": look_id})
    uid = str(user["_id"])
    if not q or q["contributor_user_id"] != uid:
        raise HTTPException(403, "Only the look's contributor can answer")
    mode = await _mode(uid, "answers")
    ans = {"text": data.text.strip(), "status": "published" if mode == "immediate" else "pending", "by": uid, "at": NOW()}
    await db.look_questions.update_one({"id": qid}, {"$set": {"answer": ans}})
    await _audit(uid, "answer.submit", qid, {"mode": mode})
    return {"status": ans["status"]}


@router.get("/me/questions")
async def questions_for_me(user: dict = Depends(get_current_user)):
    uid = str(user["_id"])
    out = [{"id": q["id"], "look_id": q["look_id"], "text": q["text"], "status": q["status"], "answer": q.get("answer"), "created_at": q["created_at"]} async for q in db.look_questions.find({"contributor_user_id": uid, "status": {"$in": ["published", "pending"]}}).sort("created_at", -1)]
    return {"questions": out}


# ---------------------------------------------------------------- admin: approvals, moderation, permissions
MERCHANT_DRAFT_Q = {"main_item_id": {"$exists": True}, "status": "draft", "hidden": True, "content_approved": {"$ne": True}}


async def merchant_drafts() -> list:
    """Prepared merchant head-to-toe drafts (e.g. PatPat) as review cards: same basic-facts layout, image only from the exact
    approved-image product record, never auto-published — the owner approves from this card."""
    out = []
    import size_display
    async for c in db.collections.find({**MERCHANT_DRAFT_Q, "is_test": {"$ne": True}}, {"_id": 0}).sort("created_at", -1):
        prods = {p["id"]: size_display.display_product(p) async for p in db.products.find({"id": {"$in": c.get("item_ids") or []}}, {"_id": 0})}
        items = []
        for n, pid in enumerate(c.get("item_ids") or []):
            pr = prods.get(pid) or {}
            exact_img = pr.get("image") if pr.get("image_approved") and pr.get("image_status") in ("verified_skin_free", "verified", "clean") else None
            prov = (pr.get("approval_provenance") or {}).get("kind")
            approval = prov if (pr.get("approved") and prov) else "approved" if pr.get("approved") else "pending_owner_review"
            items.append({"index": n, "name": pr.get("name") or pid, "category": pr.get("category") or pr.get("clothing_type") or "", "audience": pr.get("department") or pr.get("gender") or "",
                          "variant": ", ".join(str(x) for x in (pr.get("sizes") or [])[:6]), "price": pr.get("price"), "image_url": exact_img, "image_source": "approved_product_record" if exact_img else None,
                          "main": pid == c.get("main_item_id"), "merchant": pr.get("retailer") or pr.get("merchant") or "", "url": pr.get("canonical_url") or "",
                          "approval": approval, "approval_rule": (pr.get("approval_provenance") or {}).get("rule") or "", "product_id": pid,
                          "decision_note": (pr.get("approval_provenance") or {}).get("decision_note") or "", "evidence_available": bool(pr.get("variants"))})
        merchant = (c.get("merchant") or c.get("retailer") or (next(iter(prods.values()), {}) or {}).get("retailer") or "Merchant")
        cross = bool(c.get("cross_store"))
        merchants = c.get("merchants") or sorted({i["merchant"] for i in items if i["merchant"]})
        rel_note = (f"Siblingo-combined cross-store look: core clothing from {c.get('main_source') or merchants[0]}, finishing pieces from {', '.join(m for m in merchants if m != c.get('main_source'))}. Each item keeps its own merchant."
                    if cross else f"Prepared {merchant} draft ({c.get('source') or 'manual curation'}).")
        out.append({"id": c["id"], "kind": "merchant_draft", "collection_id": "", "listing_type": "head_to_toe", "public_url": "", "name": c.get("name") or c["id"], "why": c.get("notes") or c.get("why") or "",
                    "items": items, "accessory_total": round(sum(float(i["price"] or 0) for i in items), 2), "relationship": "siblingo_cross_store" if cross else "merchant_prepared", "relationship_note": rel_note,
                    "cross_store": cross, "merchants": merchants, "curation": c.get("curation"), "size_scope": c.get("size_scope"), "occasions": c.get("occasions") or ([c["occasion"]] if c.get("occasion") else []), "occasion_source": c.get("occasion_source") or "",
                    "size_notes": c.get("size_notes") or [],
                    "status": "pending", "revision": c.get("revision", 1), "is_demo": False, "contributor": {"display_name": "Siblingo cross-store draft" if cross else f"{merchant} (prepared draft)", "handle": ""}, "merchant": merchant,
                    "blockers": [] if items and all(i["price"] for i in items) else ["Every item needs a price"], "collection_name": "", "review_log": c.get("review_log") or [], "created_at": c.get("created_at"),
                    "filter_tags": [*(m.lower() for m in merchants), "head_to_toe", "merchant_draft", *(["cross_store"] if cross else [])]})
    return out


@router.get("/admin/looks")
async def admin_looks(admin: dict = Depends(require_admin)):
    cols = {c["id"]: c["name"] async for c in db.demo_collections.find({}, {"id": 1, "name": 1})}
    out = await merchant_drafts()
    async for l in db.contributor_looks.find({"is_demo": {"$ne": True}, "is_test": {"$ne": True}, "legacy_unaffiliated": {"$ne": True}}).sort("created_at", -1):
        p = await _profile_of(l["contributor_user_id"])
        imgs = await resolve_item_images(l.get("items") or [])  # same strict rule as the public page: exact approved catalog match or nothing
        pub = _look_public(l, p)
        pub["items"] = [{**it, "image_url": imgs[it["index"]]["image_url"], "image_source": imgs[it["index"]]["image_source"]} for it in pub["items"]]
        out.append({**pub, "blockers": l.get("blockers") or [], "collection_name": cols.get(l["collection_id"]) or await _collection_name(l["collection_id"]), "listing_type": l.get("listing_type") or "accessories", "review_log": l.get("review_log") or [], "items_full": l.get("items") or []})
    return {"looks": out, "pending": sum(1 for l in out if l["status"] == "pending"), "merchant_drafts": sum(1 for l in out if l.get("kind") == "merchant_draft")}


@router.get("/admin/looks/{look_id}")
async def admin_look_detail(look_id: str, admin: dict = Depends(require_admin)):
    """One review card by id — merchant drafts (e.g. PatPat) included, so /admin/review/<draft-id> opens reliably."""
    for l in (await admin_looks(admin))["looks"]:
        if l["id"] == look_id:
            return l
    raise HTTPException(404, "Listing not found")


class ReviewIn(BaseModel):
    note: str = Field("", max_length=500)
    revision: Optional[int] = None


@router.post("/admin/looks/{look_id}/approve")
async def approve_look(look_id: str, data: ReviewIn, admin: dict = Depends(require_admin)):
    l = await db.contributor_looks.find_one({"id": look_id})
    if not l:
        c = await db.collections.find_one({"id": look_id, **MERCHANT_DRAFT_Q})
        if not c:
            raise HTTPException(404, "Look not found")
        # Owner approval of a prepared merchant draft: publish its products and the set (explicit admin action, never automatic).
        entry = {"action": "approved", "by": admin["email"], "at": NOW(), "note": data.note, "kind": "merchant_draft"}
        __import__("read_cache").invalidate_product_map()
        await db.products.update_many({"id": {"$in": c.get("item_ids") or []}}, {"$set": {"hidden": False, "approved": True, "content_approved": True, "status": "published", "review_status": "approved", "approved_by": admin["email"], "approved_at": NOW()}})
        await db.collections.update_one({"id": look_id}, {"$set": {"hidden": False, "approved": True, "content_approved": True, "collection_approved": True, "status": "published", "approved_by": admin["email"], "approved_at": NOW()}, "$push": {"review_log": entry}})
        await _audit(admin["email"], "merchant_draft.approve", look_id, entry)
        return {"status": "approved", "kind": "merchant_draft"}
    if data.revision is not None and data.revision != l.get("revision"):
        raise HTTPException(409, "Stale revision — reload the card")
    blockers = _blockers(l)
    real_blockers = [b for b in blockers if not b.startswith("Retailer permission")] or []
    if real_blockers:
        raise HTTPException(400, "Blocked: " + "; ".join(real_blockers))
    if l["status"] == "approved" and not l.get("approved_snapshot"):
        return {"status": "approved", "note": "Already approved at this revision"}
    entry = {"action": "approved", "by": admin["email"], "at": NOW(), "note": data.note, "revision": l.get("revision"), "listing_type": l.get("listing_type") or "accessories", "public_path": look_public_path(l)}
    await db.contributor_looks.update_one({"id": look_id}, {"$set": {"status": "approved", "blockers": [], "approved_revision": l.get("revision"), "published_via": "review"}, "$unset": {"approved_snapshot": ""}, "$push": {"review_log": entry}})
    await _fanout(l)
    await _audit(admin["email"], "look.approve", look_id, entry)
    return {"status": "approved"}


async def _merchant_draft_note(look_id: str, action: str, data: "ReviewIn", admin: dict):
    c = await db.collections.find_one({"id": look_id, **MERCHANT_DRAFT_Q})
    if not c:
        return None
    entry = {"action": action, "by": admin["email"], "at": NOW(), "note": data.note, "kind": "merchant_draft"}
    await db.collections.update_one({"id": look_id}, {"$set": {"review_status": action}, "$push": {"review_log": entry}})
    await _audit(admin["email"], f"merchant_draft.{action}", look_id, entry)
    return {"status": action, "kind": "merchant_draft"}


@router.post("/admin/looks/{look_id}/request-changes")
async def request_changes(look_id: str, data: ReviewIn, admin: dict = Depends(require_admin)):
    if (r := await _merchant_draft_note(look_id, "changes_requested", data, admin)):
        return r
    if not data.note.strip():
        raise HTTPException(400, "Tell the contributor what to change")
    entry = {"action": "needs_changes", "by": admin["email"], "at": NOW(), "note": data.note.strip()}
    r = await db.contributor_looks.update_one({"id": look_id}, {"$set": {"status": "needs_changes"}, "$push": {"review_log": entry}})
    if not r.matched_count:
        raise HTTPException(404, "Look not found")
    await _audit(admin["email"], "look.request_changes", look_id, entry)
    return {"status": "needs_changes"}


@router.get("/admin/questions")
async def admin_questions(admin: dict = Depends(require_admin)):
    out = [{k: q.get(k) for k in ("id", "look_id", "text", "status", "answer", "created_at")} async for q in db.look_questions.find({"$or": [{"status": "pending"}, {"answer.status": "pending"}]}).sort("created_at", 1)]
    return {"items": out}


class ModerateIn(BaseModel):
    target: str  # question | answer
    decision: str  # publish | reject


@router.post("/admin/questions/{qid}/moderate")
async def moderate_question(qid: str, data: ModerateIn, admin: dict = Depends(require_admin)):
    if data.target not in ("question", "answer") or data.decision not in ("publish", "reject"):
        raise HTTPException(400, "Bad request")
    status = "published" if data.decision == "publish" else "rejected"
    field = "status" if data.target == "question" else "answer.status"
    r = await db.look_questions.update_one({"id": qid}, {"$set": {field: status}})
    if not r.matched_count:
        raise HTTPException(404, "Question not found")
    await _audit(admin["email"], f"{data.target}.{data.decision}", qid, {})
    return {"ok": True}


class PermissionIn(BaseModel):
    actor_email: str
    content_type: str
    mode: str  # review | immediate
    reason: str = Field("", max_length=300)


@router.get("/admin/moderation-permissions")
async def list_permissions(admin: dict = Depends(require_admin)):
    out = []
    async for p in db.moderation_permissions.find({"revoked": {"$ne": True}}).sort("granted_at", -1):
        u = await db.users.find_one({"_id": _oid(p["actor_user_id"])}, {"email": 1}) if _oid(p["actor_user_id"]) else None
        out.append({"id": p["id"], "actor_email": (u or {}).get("email") or p["actor_user_id"], "content_type": p["content_type"], "mode": p["mode"], "granted_by": p["granted_by"], "granted_at": p["granted_at"], "reason": p.get("reason", "")})
    return {"permissions": out, "default_mode": "review", "content_types": list(CONTENT_TYPES)}


@router.put("/admin/moderation-permissions")
async def set_permission(data: PermissionIn, admin: dict = Depends(require_admin)):
    if data.content_type not in CONTENT_TYPES or data.mode not in ("review", "immediate"):
        raise HTTPException(400, "content_type must be looks/questions/answers; mode review/immediate")
    u = await db.users.find_one({"email": data.actor_email.lower().strip()}, {"_id": 1})
    if not u:
        raise HTTPException(404, "No account with that email")
    uid = str(u["_id"])
    await db.moderation_permissions.update_many({"actor_user_id": uid, "content_type": data.content_type, "revoked": {"$ne": True}}, {"$set": {"revoked": True, "revoked_by": admin["email"], "revoked_at": NOW()}})
    doc = {"id": str(uuid.uuid4()), "actor_user_id": uid, "content_type": data.content_type, "mode": data.mode, "granted_by": admin["email"], "granted_at": NOW(), "reason": data.reason}
    await db.moderation_permissions.insert_one(doc)
    await _audit(admin["email"], "permission.set", uid, {"content_type": data.content_type, "mode": data.mode, "reason": data.reason})
    return {"ok": True, "mode": data.mode}


def _oid(s: str):
    from bson import ObjectId
    try:
        return ObjectId(s)
    except Exception:
        return None


# ---------------------------------------------------------------- contributor earnings (mapped onto EXISTING tracking; own data only)
@router.get("/me/earnings")
async def my_earnings(user: dict = Depends(get_current_user)):
    uid = str(user["_id"])
    clicks_q = {"posted_by": uid, "is_demo": {"$ne": True}}
    clicks = await db.affiliate_clicks.count_documents(clicks_q)
    pct = float(user.get("commission_pct") or 0)
    revenue = float(user.get("affiliate_revenue") or 0)  # admin-recorded basis (existing field); no line-level merchant reporting exists yet
    paid = float(user.get("affiliate_paid") or 0)
    earned = round(revenue * pct / 100, 2) if pct and revenue else 0.0
    by_look = []
    async for l in db.contributor_looks.find({"contributor_user_id": uid, "is_demo": {"$ne": True}}):
        by_look.append({"look_id": l["id"], "name": l["name"], "status": l["status"], "clicks": await db.affiliate_clicks.count_documents({"look_id": l["id"], "is_demo": {"$ne": True}}), "reported_purchases": None, "earnings": None})
    return {
        "clicks": clicks,
        "reported_purchases": {"value": None, "available": False, "reason": "No merchant purchase reporting is connected yet. Clicks never imply orders or money."},
        "pending_earnings": {"value": None, "available": False, "reason": "Pending earnings require validated merchant line-level reports (not connected)."},
        "available_for_payout": {"value": round(earned - paid, 2) if earned else 0.0, "available": bool(earned), "reason": None if earned else "Nothing recorded yet. Amounts appear only after Siblingo receives qualifying commission and the owner records it."},
        "paid_to_you": {"value": paid, "available": True},
        "accessory_earnings": {"value": None, "available": False, "reason": "Accessory share is calculated only from received commission on your qualifying accessories (policy values not set)."},
        "outfit_reward": {"value": None, "available": False, "reason": "Outfit reward pool allocation runs only on qualifying transactions with line-level evidence (not connected)."},
        "by_look": by_look,
        "payout_history": [{"amount": paid, "note": "Recorded by owner (existing tracking)"}] if paid else [],
        "basis": {"commission_pct": pct or None, "policy": "One outfit reward pool per qualifying transaction, split by distinct qualifying accessories; rates and minimums not yet set."},
    }


def _stripe_error(e):
    msg = getattr(e, "user_message", None) or str(e)
    if "signed up for Connect" in msg or "enable Connect" in msg:
        raise HTTPException(409, "Secure payout setup is temporarily unavailable. Please contact Siblingo support.")
    raise HTTPException(502, f"Stripe payout setup could not be completed: {msg[:180]}")


def _connect_public(account):
    banks = (account.get("external_accounts", {}) or {}).get("data", []) if account else []
    bank = banks[0] if banks else None
    return {
        "connected": bool(account),
        "account_id_last4": (account.get("id") or "")[-4:] if account else "",
        "details_submitted": bool(account and account.get("details_submitted")),
        "payouts_enabled": bool(account and account.get("payouts_enabled")),
        "charges_enabled": bool(account and account.get("charges_enabled")),
        "requirements_due": ((account.get("requirements") or {}).get("currently_due") or []) if account else [],
        "bank": {"bank_name": bank.get("bank_name"), "last4": bank.get("last4"), "currency": bank.get("currency")} if bank else None,
        "storage_note": "Bank and tax details are entered and corrected directly in Stripe. Siblingo stores only the connected-account status, never the full bank account or routing number.",
    }


async def _load_connect_account(user):
    ref = user.get("stripe_connect") or {}
    acct_id = ref.get("account_id") or ""
    if not acct_id:
        return None, ref
    try:
        return stripe.Account.retrieve(acct_id), ref
    except stripe.error.StripeError as e:
        _stripe_error(e)


@router.get("/me/payout")
async def my_payout(user: dict = Depends(get_current_user)):
    account, ref = await _load_connect_account(user)
    return {"payout": _connect_public(account), "terms_accepted": bool(user.get("stylist_terms_acceptance")), "commission_pct": user.get("commission_pct") or 0, "available_recorded": round(float(user.get("affiliate_revenue") or 0) * float(user.get("commission_pct") or 0) / 100 - float(user.get("affiliate_paid") or 0), 2)}


@router.post("/me/payout/connect")
async def start_payout_connect(request: Request, user: dict = Depends(get_current_user)):
    if not stripe.api_key:
        raise HTTPException(503, "Stripe is not configured on the server yet")
    uid = str(user["_id"])
    ref = user.get("stripe_connect") or {}
    acct_id = ref.get("account_id") or ""
    try:
        if not acct_id:
            account = stripe.Account.create(type="express", country="US", email=user.get("email"), business_type="individual", capabilities={"transfers": {"requested": True}}, metadata={"siblingo_user_id": uid})
            acct_id = account["id"]
            ref = {"account_id": acct_id, "created_at": NOW()}
            await db.users.update_one({"_id": user["_id"]}, {"$set": {"stripe_connect": ref}})
        base = os.environ.get("FRONTEND_URL") or str(request.base_url).rstrip("/")
        link = stripe.AccountLink.create(account=acct_id, refresh_url=f"{base}/studio/payout?connect=refresh", return_url=f"{base}/studio/payout?connect=return", type="account_onboarding")
        await db.users.update_one({"_id": user["_id"]}, {"$set": {"stripe_connect.last_onboarding_at": NOW()}})
        return {"url": link["url"], "note": "Continue securely in Stripe. Siblingo never receives your full bank account or routing number."}
    except stripe.error.StripeError as e:
        _stripe_error(e)


@router.post("/me/payout/correction-link")
async def payout_correction_link(user: dict = Depends(get_current_user)):
    account, ref = await _load_connect_account(user)
    if not account:
        raise HTTPException(400, "Set up secure payout details first")
    try:
        link = stripe.Account.create_login_link(account["id"])
        await db.users.update_one({"_id": user["_id"]}, {"$set": {"stripe_connect.last_correction_link_at": NOW()}})
        return {"url": link["url"], "note": "Correct bank, tax, identity or payout details directly in Stripe."}
    except stripe.error.StripeError as e:
        _stripe_error(e)


@router.get("/admin/payouts")
async def admin_payouts(admin: dict = Depends(require_admin)):
    rows = []
    async for user in db.users.find({"commission_pct": {"$gt": 0}}, {"email": 1, "commission_pct": 1, "affiliate_revenue": 1, "affiliate_paid": 1, "stripe_connect": 1}):
        available = round(float(user.get("affiliate_revenue") or 0) * float(user.get("commission_pct") or 0) / 100 - float(user.get("affiliate_paid") or 0), 2)
        account = None
        acct_id = (user.get("stripe_connect") or {}).get("account_id")
        if acct_id and stripe.api_key:
            try: account = stripe.Account.retrieve(acct_id)
            except stripe.error.StripeError: account = None
        rows.append({"user_id": str(user["_id"]), "email": user.get("email"), "commission_pct": user.get("commission_pct") or 0, "available": available, "paid": float(user.get("affiliate_paid") or 0), "payout": _connect_public(account)})
    return {"payouts": rows, "process": "Verify owner-recorded commission first; only send a Stripe transfer when the stylist's Stripe account has payouts_enabled and the platform balance covers the amount. Record every payout with amount, transfer id and admin note."}


class AdminPayoutIn(BaseModel):
    amount: float = Field(gt=0)
    note: str = Field("", max_length=240)


@router.post("/admin/payouts/{user_id}/send")
async def admin_send_payout(user_id: str, data: AdminPayoutIn, admin: dict = Depends(require_admin)):
    user = await db.users.find_one({"_id": user_id}) or await db.users.find_one({"_id": __import__("bson").ObjectId(user_id) if re.fullmatch(r"[0-9a-fA-F]{24}", user_id) else None})
    if not user:
        raise HTTPException(404, "Stylist not found")
    acct_id = (user.get("stripe_connect") or {}).get("account_id")
    if not acct_id:
        raise HTTPException(400, "Stylist has not connected payout details")
    try:
        account = stripe.Account.retrieve(acct_id)
        if not account.get("payouts_enabled"):
            raise HTTPException(400, "Stripe says this stylist is not payout-enabled yet")
        transfer = stripe.Transfer.create(amount=int(round(data.amount * 100)), currency="usd", destination=acct_id, description=f"Siblingo stylist payout {user.get('email')}", metadata={"admin": admin.get("email", ""), "note": data.note[:120]})
    except stripe.error.StripeError as e:
        _stripe_error(e)
    rec = {"id": str(uuid.uuid4()), "user_id": str(user["_id"]), "amount": round(data.amount, 2), "currency": "usd", "stripe_transfer_id": transfer["id"], "admin": admin.get("email"), "note": data.note.strip(), "created_at": NOW()}
    await db.contributor_payouts.insert_one(rec)
    await db.users.update_one({"_id": user["_id"]}, {"$inc": {"affiliate_paid": round(data.amount, 2)}})
    await _audit(admin["email"], "payout.send", str(user["_id"]), {"amount": rec["amount"], "transfer": transfer["id"]})
    return {"payout": rec}


# ---------------------------------------------------------------- partner desk (role-restricted: affiliate flag or admin)
@router.get("/partner/desk")
async def partner_desk(user: dict = Depends(get_current_user)):
    if not (user.get("affiliate") or user.get("role") == "admin"):
        raise HTTPException(403, "Partner desk is for approved partners")
    uid = str(user["_id"])
    agreement = await db.merchant_agreements.find_one({"user_id": uid}, {"_id": 0})
    clicks = await db.affiliate_clicks.count_documents({"posted_by": uid, "is_demo": {"$ne": True}})
    saved = {d["step"]: d async for d in db.merchant_onboarding.find({"user_id": uid})}
    base = [(1, "Agreement & permissions", "Approved rate, attribution, returns, payment timing and permitted assets."), (2, "Catalog & official size charts", "Products, exact variants, stock and source evidence."), (3, "Tracking test", "Purchase, item reporting and refund reconciliation."), (4, "Approve collections & release", "Listing Approvals, mobile review and production check.")]
    steps = []
    for n, title, text in base:
        d = saved.get(n, {})
        status = d.get("status") or ("complete" if n == 1 and agreement and agreement.get("status") == "signed" else "not_started")
        steps.append({"n": n, "title": title, "text": text, "status": status, "evidence": d.get("evidence", ""), "updated_at": d.get("updated_at"), "next_owner": "Siblingo" if status == "awaiting" else "Done" if status == "complete" else "You"})
    led_n = await db.ledger_events.count_documents({"merchant_id": uid})
    return {"steps": steps, "reporting": {"outbound_clicks": clicks, "reported_orders": led_n or None, "commission_received": None, "pending": None, "note": "No merchant report is connected. Only outbound clicks on your listings are measured; they are not orders." if not led_n else f"{led_n} ledger events ingested by Siblingo for this merchant; commission figures appear once policy values are set."}, "is_admin_preview": user.get("role") == "admin"}


def share_token() -> str:
    return secrets.token_urlsafe(8)


# ================================================================ completion pass: edit/resubmit, feed, concerns, ledger, desk
class LookEditIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    items: list[LookItemIn]
    why: str = Field("", max_length=600)
    relationship: str
    relationship_note: str = Field("", max_length=400)
    base_revision: int


@router.put("/looks/{look_id}")
async def edit_look(look_id: str, data: LookEditIn, user: dict = Depends(get_current_user)):
    """Owner edits a pending / needs-changes / approved look → new revision goes to review. An approved version stays public
    (approved_snapshot) until the replacement is approved. base_revision guards against stale edits."""
    uid = str(user["_id"])
    l = await db.contributor_looks.find_one({"id": look_id})
    if not l or l["contributor_user_id"] != uid:
        raise HTTPException(404, "Look not found")
    if l.get("is_demo"):
        raise HTTPException(400, "Demo looks cannot be edited")
    if data.base_revision != l.get("revision"):
        raise HTTPException(409, "This look changed since you opened it — reload to see the latest revision")
    if data.relationship not in RELATIONSHIPS:
        raise HTTPException(400, "Choose your relationship with the retailer")
    upd = {"name": data.name.strip(), "items": _validate_items(data.items), "why": data.why.strip(), "relationship": data.relationship, "relationship_note": data.relationship_note.strip(), "revision": l["revision"] + 1, "updated_at": NOW()}
    upd["blockers"] = _blockers({**l, **upd})
    mode = await _mode(uid, "looks")
    auto = mode == "immediate" and not upd["blockers"]
    upd["status"] = "approved" if auto else "pending"
    sets = {**upd}
    if l["status"] == "approved" and not auto:
        sets["approved_snapshot"] = {k: l.get(k) for k in ("name", "items", "why", "relationship", "relationship_note", "revision", "published_via")}
    if auto:
        sets["approved_revision"] = upd["revision"]; sets["published_via"] = "immediate"
    ops = {"$set": sets, "$push": {"review_log": {"action": "resubmitted", "by": uid, "at": NOW(), "mode": mode, "revision": upd["revision"]}}}
    if auto:
        ops["$unset"] = {"approved_snapshot": ""}
    await db.contributor_looks.update_one({"id": look_id}, ops)
    await _audit(uid, "look.resubmit", look_id, {"revision": upd["revision"], "mode": mode})
    if auto:
        await _fanout({**l, **upd})
    return {"status": upd["status"], "revision": upd["revision"], "blockers": upd["blockers"], "public_version_kept": l["status"] == "approved" and not auto}


# ---- follow feed (in-app only; never enables email/SMS)
class FollowPrefIn(BaseModel):
    mode: Optional[str] = None  # all | matching
    ding_alerts: Optional[bool] = None  # explicit opt-in: also create an in-app Ding Me alert (never email/SMS)


async def _saved_search_match(user_id: str, look: dict) -> dict:
    """Full saved-search evaluation (same evaluator as Ding Me alerts). Never occasion-only."""
    from server import evaluate_look_for_saved_searches
    return await evaluate_look_for_saved_searches(user_id, look)


async def _collection_name(cid: str) -> str:
    if not cid:
        return STANDALONE_LABEL
    c = await db.demo_collections.find_one({"id": cid}, {"name": 1}) or await db.collections.find_one({"id": cid}, {"name": 1})
    return (c or {}).get("name") or cid


async def _fanout(look: dict):
    """One in-app feed item per (follower, look, approved revision), each carrying the saved-search evaluation. Followers who
    explicitly opted in also get ONE in-app Ding Me alert per (user, look, revision) — only when the look is eligible for their
    mode (all, or a verified saved-search match). Delivery is in-app only."""
    rev = look.get("revision")
    prof = await _profile_of(look["contributor_user_id"])
    cname = await _collection_name(look["collection_id"])
    async for f in db.contributor_follows.find({"contributor_user_id": look["contributor_user_id"]}):
        key = f"{f['user_id']}:{look['id']}:{rev}"
        match = await _saved_search_match(f["user_id"], look)
        await db.feed_items.update_one({"key": key}, {"$setOnInsert": {"key": key, "user_id": f["user_id"], "look_id": look["id"], "revision": rev, "contributor_user_id": look["contributor_user_id"], "collection_id": look["collection_id"], "created_at": NOW(), "seen": False}, "$set": {"match": match}}, upsert=True)
        eligible = f.get("mode", "all") == "all" or match["status"] == "matched"
        if f.get("ding_alerts") and eligible:
            await db.alerts.update_one({"user_id": f["user_id"], "kind": "new_look", "look_id": look["id"], "revision": rev}, {"$setOnInsert": {
                "id": str(uuid.uuid4()), "user_id": f["user_id"], "kind": "new_look", "look_id": look["id"], "revision": rev, "collection_id": look["collection_id"],
                "public_url": look_public_path(look), "listing_type": look.get("listing_type") or "accessories",
                "look_name": look["name"], "collection_name": cname, "contributor_name": (prof or {}).get("display_name"), "contributor_handle": (prof or {}).get("handle"),
                "is_demo": bool(look.get("is_demo")), "match_status": match["status"], "search_name": match.get("search_name"), "matched_children": match.get("matched_children") or [],
                "occasion": None, "opened": False, "created_at": NOW()}}, upsert=True)


@router.put("/contributors/{handle}/follow-preferences")
async def follow_prefs(handle: str, data: FollowPrefIn, user: dict = Depends(get_current_user)):
    sets = {}
    if data.mode is not None:
        if data.mode not in ("all", "matching"):
            raise HTTPException(400, "mode must be all or matching")
        sets["mode"] = data.mode
    if data.ding_alerts is not None:
        sets["ding_alerts"] = bool(data.ding_alerts)
    if not sets:
        raise HTTPException(400, "Nothing to update")
    p = await db.contributor_profiles.find_one({"handle": handle.lower()})
    r = await db.contributor_follows.update_one({"user_id": str(user["_id"]), "contributor_user_id": (p or {}).get("user_id")}, {"$set": sets})
    if not r.matched_count:
        raise HTTPException(404, "You are not following this contributor")
    f = await db.contributor_follows.find_one({"user_id": str(user["_id"]), "contributor_user_id": p["user_id"]})
    note = "Saved. Your Following feed lives under Know Me." if not f.get("ding_alerts") else "Saved. New looks also appear as in-app alerts in Ding Me — never email or texts."
    if f.get("mode") == "matching":
        note += " “Only matching” checks every rule of your saved searches (children, style, occasion, season, brands, budget) and needs product-backed collection records; demo collections cannot be verified as matches."
    return {"mode": f.get("mode", "all"), "ding_alerts": bool(f.get("ding_alerts")), "note": note}


@router.get("/me/feed")
async def my_feed(user: dict = Depends(get_current_user)):
    uid = str(user["_id"])
    follows = {f["contributor_user_id"]: f.get("mode", "all") async for f in db.contributor_follows.find({"user_id": uid})}
    cols = {c["id"]: c["name"] async for c in db.demo_collections.find({}, {"id": 1, "name": 1})}
    out, withheld = [], []
    async for it in db.feed_items.find({"user_id": uid}).sort("created_at", -1).limit(50):
        l = await db.contributor_looks.find_one({"id": it["look_id"]})
        p = await _profile_of(it["contributor_user_id"])
        if not (l and p and (l["status"] == "approved" or l.get("approved_snapshot"))):
            continue
        mode = follows.get(it["contributor_user_id"], "all")
        match = it.get("match")
        if mode == "matching":  # re-evaluated against the CURRENT saved searches / family, never occasion-only
            match = await _saved_search_match(uid, l)
            await db.feed_items.update_one({"key": it["key"]}, {"$set": {"match": match}})
        row = {"id": it["key"], "look": _look_public(_public_version(l), p), "collection_name": cols.get(it["collection_id"]) or await _collection_name(it["collection_id"]), "revision": it["revision"], "created_at": it["created_at"], "is_demo": bool(l.get("is_demo")), "match": match}
        if mode == "matching" and (match or {}).get("status") != "matched":
            withheld.append({**row, "status": (match or {}).get("status", "no_match"), "reason": (match or {}).get("reason"), "detail": (match or {}).get("detail")})
        else:
            out.append(row)
    return {"items": out, "withheld": withheld, "preferences": follows, "delivery": "in_app_only"}


# ---- private concern reports (never public)
class ConcernIn(BaseModel):
    reason: str = Field(min_length=3, max_length=60)
    details: str = Field("", max_length=1000)


@router.post("/looks/{look_id}/report")
async def report_concern(look_id: str, data: ConcernIn, request: Request, user: Optional[dict] = Depends(get_optional_user)):
    l = await db.contributor_looks.find_one({"id": look_id})
    if not l:
        raise HTTPException(404, "Look not found")
    await ratelimit.hit("concern_ip", ratelimit.client_ip(request), 5, 3600, "Too many reports from this connection.")
    pub = _public_version(l)
    doc = {"id": str(uuid.uuid4()), "look_id": look_id, "look_name": pub["name"], "revision": pub.get("revision"), "contributor_user_id": l["contributor_user_id"], "collection_id": l["collection_id"], "reason": data.reason.strip(), "details": data.details.strip(), "reporter_user_id": str(user["_id"]) if user else None, "status": "open", "created_at": NOW()}
    await db.concern_reports.insert_one(doc)
    return {"ok": True, "note": "Thanks — your report is private and goes to Siblingo's reviewers, not to the contributor."}


@router.get("/admin/concerns")
async def admin_concerns(admin: dict = Depends(require_admin)):
    return {"items": [{k: v for k, v in c.items() if k != "_id"} async for c in db.concern_reports.find({}).sort("created_at", -1).limit(100)]}


# ---- attribution ledger (structure only; rates/windows/minimums unset → allocation disabled with reason)
POLICY = {"version": "draft-0", "contributor_share_pct": None, "accessory_min_price": None, "attribution_window_days": None, "payout_minimum": None}


class LedgerEventIn(BaseModel):
    source_event_id: str = Field(min_length=6, max_length=120)
    source: str  # merchant report identifier (authenticated admin ingest only)
    merchant_id: str
    kind: str  # receipt | refund
    order_ref: str
    look_id: Optional[str] = None
    lines: list[dict]  # {canonical_url, qty, price, commission_received}
    occurred_at: Optional[str] = None


def allocate(lines: list, look: Optional[dict], policy: dict = POLICY) -> dict:
    """One outfit reward pool per transaction, split by DISTINCT qualifying purchased accessories; commission-received basis.
    Returns disabled=True with a reason while policy values are unset."""
    total_commission = round(sum(float(x.get("commission_received") or 0) for x in lines), 2)
    if policy["contributor_share_pct"] is None:
        return {"disabled": True, "reason": "Contributor share, accessory minimum and attribution window are not set by the owner yet.", "commission_received": total_commission, "qualifying_accessories": 0, "pool": 0.0}
    qualifying = set()
    if look:
        canon = {i["canonical_url"] for i in look.get("items") or []}
        for x in lines:
            if x.get("canonical_url") in canon and float(x.get("price") or 0) >= float(policy["accessory_min_price"] or 0):
                qualifying.add(x["canonical_url"])
    pool = round(total_commission * policy["contributor_share_pct"] / 100, 2) if qualifying else 0.0
    return {"disabled": False, "commission_received": total_commission, "qualifying_accessories": len(qualifying), "pool": pool, "per_accessory": round(pool / len(qualifying), 2) if qualifying else 0.0}


@router.post("/admin/ledger/events")
async def ingest_ledger_event(data: LedgerEventIn, admin: dict = Depends(require_admin)):
    if data.kind not in ("receipt", "refund"):
        raise HTTPException(400, "kind must be receipt or refund")
    if await db.ledger_events.find_one({"source_event_id": data.source_event_id}):
        return {"duplicate": True, "applied": False}
    look = await db.contributor_looks.find_one({"id": data.look_id}) if data.look_id else None
    if look and look.get("is_demo"):
        raise HTTPException(400, "Demo looks never enter the ledger")
    sign = -1 if data.kind == "refund" else 1
    alloc = allocate(data.lines, look)
    doc = {**data.model_dump(), "id": str(uuid.uuid4()), "sign": sign, "allocation": alloc, "policy_version": POLICY["version"], "contributor_user_id": (look or {}).get("contributor_user_id"), "ingested_by": admin["email"], "ingested_at": NOW(), "immutable": True}
    await db.ledger_events.insert_one(doc)
    return {"duplicate": False, "applied": True, "allocation": alloc, "sign": sign}


async def _ledger_totals(contributor_uid: str) -> dict:
    tot = {"commission_received": 0.0, "pool": 0.0, "events": 0}
    async for e in db.ledger_events.find({"contributor_user_id": contributor_uid}):
        a = e.get("allocation") or {}
        tot["commission_received"] = round(tot["commission_received"] + e["sign"] * a.get("commission_received", 0), 2)
        tot["pool"] = round(tot["pool"] + e["sign"] * a.get("pool", 0), 2)
        tot["events"] += 1
    return tot


@router.get("/me/earnings/timeline")
async def earnings_timeline(days: int = 0, user: dict = Depends(get_current_user)):
    """Dated clicks/events filtered by `days` (0 = lifetime). Legacy undated owner-recorded totals are labelled lifetime."""
    uid = str(user["_id"])
    q = {"posted_by": uid, "is_demo": {"$ne": True}}
    if days:
        from datetime import timedelta
        q["at"] = {"$gte": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()}
    clicks = await db.affiliate_clicks.count_documents(q)
    by_look = []
    async for l in db.contributor_looks.find({"contributor_user_id": uid, "is_demo": {"$ne": True}}):
        by_look.append({"look_id": l["id"], "name": l["name"], "status": l["status"], "clicks": await db.affiliate_clicks.count_documents({**q, "look_id": l["id"]})})
    led = await _ledger_totals(uid)
    return {"days": days, "clicks": clicks, "by_look": by_look, "ledger": led, "policy": POLICY, "lifetime_note": "Available for payout and Paid to you are lifetime owner-recorded totals (undated) and do not change with the period filter."}


# ---- partner desk persistence (partner supplies evidence; only admin marks complete)
class StepIn(BaseModel):
    evidence: str = Field("", max_length=600)
    status: Optional[str] = None  # admin only: not_started | in_progress | awaiting | complete


@router.put("/partner/desk/steps/{n}")
async def update_step(n: int, data: StepIn, user: dict = Depends(get_current_user)):
    if not (user.get("affiliate") or user.get("role") == "admin"):
        raise HTTPException(403, "Partner desk is for approved partners")
    if n not in (1, 2, 3, 4):
        raise HTTPException(404, "Step not found")
    uid = str(user["_id"])
    sets = {"evidence": data.evidence.strip(), "updated_at": NOW(), "updated_by": user["email"]}
    if data.status:
        if user.get("role") != "admin":
            raise HTTPException(403, "Only Siblingo can mark a step complete")
        if data.status not in ("not_started", "in_progress", "awaiting", "complete"):
            raise HTTPException(400, "Bad status")
        sets["status"] = data.status
    elif data.evidence.strip():
        sets["status"] = "awaiting"  # evidence supplied → next responsible step is Siblingo review
    await db.merchant_onboarding.update_one({"user_id": uid, "step": n}, {"$set": sets}, upsert=True)
    await _audit(user["email"], "partner.step", f"{uid}:{n}", sets)
    return {"ok": True, **sets}


# ---------------------------------------------------------------- share previews (zero-provider: server-rendered OG tags on /api)
def _origin(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host.split(',')[0].strip()}"


def _public_origin(request: Request) -> str:
    configured = (os.environ.get("PUBLIC_SITE_URL") or "").strip().rstrip("/")
    if configured and "siblingo.co" in configured.lower():
        return configured
    origin = _origin(request)
    host = origin.split("://", 1)[-1].split("/", 1)[0].lower()
    return origin if host == "siblingo.co" or host.endswith(".siblingo.co") else "https://siblingo.co"


def _share_page(title: str, description: str, image: str, target: str) -> HTMLResponse:
    """Crawler-readable preview (WhatsApp / iMessage / Facebook read no JS) that immediately sends people to the canonical SPA page.
    Contains only public collection / contributor data — never family names, sizes or measurements."""
    t, d, u = _html.escape(title), _html.escape(description), _html.escape(target)
    og_image = f'<meta property="og:image" content="{_html.escape(image)}"/><meta name="twitter:image" content="{_html.escape(image)}"/>' if image else ""
    body = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"/><meta name="viewport" content="width=device-width, initial-scale=1"/>'
            f'<title>{t} · Siblingo</title><meta name="description" content="{d}"/><meta property="og:type" content="website"/><meta property="og:site_name" content="Siblingo"/>'
            f'<meta property="og:title" content="{t}"/><meta property="og:description" content="{d}"/><meta property="og:url" content="{u}"/>{og_image}'
            f'<meta name="twitter:card" content="{"summary_large_image" if image else "summary"}"/><meta name="twitter:title" content="{t}"/><meta name="twitter:description" content="{d}"/>'
            f'<meta http-equiv="refresh" content="0; url={u}"/><link rel="canonical" href="{u}"/></head>'
            f'<body style="font-family:sans-serif;text-align:center;padding:3rem;color:#2b2b2b"><p>Taking you to Siblingo…</p><p><a href="{u}">Continue to Siblingo</a></p>'
            f'<script>window.location.replace({json.dumps(target)});</script></body></html>')
    return HTMLResponse(content=body)


@router.get("/share/c/{cid}")
async def share_collection_preview(cid: str, request: Request, look: Optional[str] = None):
    origin = _public_origin(request)
    c = await db.demo_collections.find_one({"id": cid}, {"_id": 0}) or await db.collections.find_one({"id": cid, "content_approved": True, "archived": {"$ne": True}, "archived_at": {"$exists": False}, "hidden": {"$ne": True}}, {"_id": 0})
    target = f"{origin}/c/{cid}" + (f"?look={_html.escape(look)}" if look else "")
    if not c:
        return _share_page("Siblingo", "Dressed. Matched. Done.", "", target)
    title, desc = c.get("name") or "A family collection", c.get("tagline") or "Coordinated outfits for the whole family."
    if look:
        l = await db.contributor_looks.find_one({"id": look, "collection_id": cid})
        if l and (l["status"] == "approved" or l.get("approved_snapshot")):
            pub = _public_version(l)
            p = await _profile_of(l["contributor_user_id"])
            title = f"{pub['name']} · {c.get('name')}"
            desc = f"Approved finishing touches by {(p or {}).get('display_name', 'a Siblingo contributor')}. Contributors may earn from qualifying purchases through their look."
    if c.get("is_demo"):
        desc += " Demo collection — illustrative, nothing is for sale."
    img = c.get("image") or ""
    if img.startswith("/"):
        img = origin + img
    return _share_page(title, desc, img, target)


@router.get("/share/u/{handle}")
async def share_contributor_preview(handle: str, request: Request):
    origin = _public_origin(request)
    h = handle.lower().lstrip("@")
    p = await db.contributor_profiles.find_one({"handle": h})
    target = f"{origin}/u/{h}"
    if not p:
        return _share_page("Siblingo", "Dressed. Matched. Done.", "", target)
    n = await db.contributor_looks.count_documents({"contributor_user_id": p["user_id"], "status": "approved"})
    return _share_page(f"{p['display_name']} (@{h})", (p.get("bio") or "A Siblingo contributor.")[:160] + f" · {n} approved look{'s' if n != 1 else ''}", f"{origin}/hero-wardrobe.jpg", target)


# ---- Listing builder: one private in-progress draft per signed-in contributor (never public, never auto-published) ----
DRAFT_MAX_ITEMS = 40


class DraftItemIn(BaseModel):
    key: str = Field(min_length=1, max_length=160)
    name: str = Field(min_length=1, max_length=120)
    canonical_url: str = Field(min_length=8, max_length=500)
    image_url: str = Field("", max_length=600)
    category: str = Field("", max_length=40)
    audience: str = Field("all", max_length=20)
    kind: str = Field("clothing", max_length=20)
    size: str = Field("", max_length=40)
    variant_id: str = Field("", max_length=120)
    price: Optional[float] = None
    retailer: str = Field("", max_length=80)


class DraftIn(BaseModel):
    items: list[DraftItemIn] = Field(default_factory=list, max_length=DRAFT_MAX_ITEMS)
    listing_type: str = Field("head_to_toe", max_length=20)
    collection_id: str = Field("", max_length=80)
    name: str = Field("", max_length=60)


def _draft_public(d: Optional[dict]) -> Optional[dict]:
    if not d:
        return None
    return {"items": d.get("items") or [], "collection_id": d.get("collection_id") or "", "listing_type": d.get("listing_type") or "head_to_toe", "name": d.get("name") or "", "updated_at": d.get("updated_at"), "item_count": len(d.get("items") or [])}


@router.get("/me/listing-draft")
async def get_listing_draft(user: dict = Depends(get_current_user)):
    return {"draft": _draft_public(await db.listing_drafts.find_one({"user_id": str(user["_id"])}, {"_id": 0}))}


@router.put("/me/listing-draft")
async def save_listing_draft(data: DraftIn, user: dict = Depends(get_current_user)):
    uid = str(user["_id"])
    await ratelimit.hit("listing_draft_save", uid, 120, 3600, "Too many saves this hour. Please try again later.")
    items, seen = [], set()
    for it in data.items:
        url = it.canonical_url.strip()
        if not re.match(r"^https://[^\s/]+\.[^\s/]+/", url) or "@" in url.split("/")[2]:
            raise HTTPException(400, f"Use a full https product link: {url[:60]}")
        if it.kind not in ("clothing", "accessory") or it.audience not in AUDIENCES:
            raise HTTPException(400, "Each item needs a kind (clothing or accessory) and an audience")
        if it.price is not None and not (0 <= it.price < 100000):
            raise HTTPException(400, "Price out of range")
        if it.key in seen:
            continue
        seen.add(it.key)
        items.append(it.model_dump())
    if data.listing_type not in LISTING_TYPES:
        raise HTTPException(400, "Choose the listing type")
    doc = {"user_id": uid, "items": items, "collection_id": data.collection_id.strip(), "listing_type": data.listing_type, "name": data.name.strip(), "updated_at": NOW(), "status": "draft"}
    await db.listing_drafts.update_one({"user_id": uid}, {"$set": doc, "$setOnInsert": {"id": str(uuid.uuid4()), "created_at": NOW()}}, upsert=True)
    return {"ok": True, "draft": _draft_public(doc)}


@router.delete("/me/listing-draft")
async def discard_listing_draft(user: dict = Depends(get_current_user)):
    r = await db.listing_drafts.delete_one({"user_id": str(user["_id"])})  # explicit "Discard draft" action by its owner only
    return {"ok": True, "discarded": r.deleted_count == 1}


ACCESSORY_CLASSES = ("finishing_piece", "accessory")
ACCESSORY_CATEGORIES = ("socks", "tights", "tights_socks", "hat", "hats", "cap", "caps", "shoes", "shoe socks", "footwear", "hair", "hair_accessory", "hair_accessories", "belt", "jewelry", "accessory", "accessories")
CATALOG_MAIN_GARMENT_CATEGORIES = ("tops", "bottoms", "dresses", "pajamas", "outerwear", "sweater", "sweaters", "jumper", "jumpers", "robe", "robes", "vest", "vests", "cardigan", "cardigans", "blazer", "blazers")


@router.get("/builder/accessories")
async def builder_accessories(audience: str = "", limit: int = 60):
    """Approved, public finishing pieces only: hidden/unapproved drafts (e.g. PatPat socks/hat) never appear here."""
    q = {"approved": True, "hidden": {"$ne": True}, "is_test": {"$ne": True}, "test_only": {"$ne": True}, "demo": {"$ne": True}, "status": {"$nin": ["draft", "archived", "rejected"]},
         "image_approved": True, "price_verified": True, "link_verified": True,
         "category": {"$nin": list(CATALOG_MAIN_GARMENT_CATEGORIES)}, "clothing_type": {"$nin": list(CATALOG_MAIN_GARMENT_CATEGORIES)},
         "$or": [{"listing_class": {"$in": list(ACCESSORY_CLASSES)}}, {"category": {"$in": list(ACCESSORY_CATEGORIES)}}, {"clothing_type": {"$in": list(ACCESSORY_CATEGORIES)}}]}
    if audience in ("girls", "boys", "baby"):
        q["gender"] = {"$in": {"girls": ["girl", "unisex"], "boys": ["boy", "unisex"], "baby": ["unisex", "girl", "boy"]}[audience]}
    rows = await db.products.find(q, {"_id": 0, "id": 1, "name": 1, "retailer": 1, "brand": 1, "price": 1, "image": 1, "canonical_url": 1, "sizes": 1, "category": 1, "clothing_type": 1, "gender": 1, "department": 1, "availability": 1, "affiliate_url": 1, "affiliate_urls_by_sku": 1, "variants": 1}).limit(max(1, min(limit, 100))).to_list(100)
    import size_display
    out = [{"id": p["id"], "name": p.get("name"), "retailer": p.get("retailer") or p.get("brand") or "", "price": p.get("price"), "image_url": p.get("image"), "canonical_url": p.get("canonical_url"),
            "sizes": size_display.display_sizes(p.get("sizes") or []), "merchant_size_labels": size_display.raw_map(p.get("sizes") or []), "category": (p.get("clothing_type") or p.get("category") or "other").lower(), "gender": p.get("gender") or "unisex", "department": p.get("department") or "", "in_stock": p.get("availability") == "in_stock",
            "affiliate_url": p.get("affiliate_url") or "", "affiliate_url_by_size": {v["size"]: v["affiliate_url"] for v in (p.get("variants") or []) if v.get("size") and v.get("affiliate_url")}}
           for p in rows if (p.get("canonical_url") or "").startswith("https://")]
    return {"items": out, "total": len(out)}
