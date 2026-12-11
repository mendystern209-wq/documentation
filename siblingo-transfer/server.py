import os
import re
import json
import uuid
import asyncio
import hashlib
import logging
import math
import secrets
from datetime import datetime, timezone, timedelta
from typing import List, Optional

import stripe
import httpx
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse, quote
from bs4 import BeautifulSoup
from fastapi import FastAPI, APIRouter, HTTPException, Depends, Request, UploadFile, File, Form
from fastapi.responses import Response, RedirectResponse, HTMLResponse, JSONResponse
from fastapi.encoders import jsonable_encoder
from starlette.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, EmailStr
from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorGridFSBucket

from db import db, client
from auth import (auth_router, seed_admin, get_current_user, get_optional_user, require_admin, require_admin_flexible,
                  require_affiliate, has_premium_access, plan_status, trial_days_remaining, TRIAL_DAYS,
                  _parse_iso as _parse_dt, _decode_access_token)
import ai as ai_mod
import sizing as sizing_mod
import sizing_engine as size_engine
import gmail_svc
import imaging
import listing_gate
import catalog_ingest
import lulu_catalog
import item_search
from catalog_routes import catalog_router, enforce_public_catalog_validation, freshness_scheduler
from review_routes import review_router
from sizing_import import ensure_indexes as ensure_sizing_indexes
from sizing_import import router as sizing_import_router
import sizing_canonical
import sizing_gate
import sizing_estimate
import sizing_suggest
import password_reset
import email_service
import ratelimit
import community
import merchants
import help_support
import phone_setup
import email_routes
import sms_service
import sms_routes
import launch_brands
APP_STARTED_AT = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
import sizing_categories
import sizing_promotion_delta
import collections_archive
from collections_archive import LIVE_COLLECTION, is_live as _coll_live
import fit_feedback
import sizing_lookup
import test_data_quarantine
import sizing_held_review
from test_data_quarantine import NOT_TEST
from eligibility_guard import enforce_placement_eligibility, public_sanitize, collection_eligibility_errors
from leveret_chart import ensure_leveret_chart
import affiliation
from retailer_verify import verify_retailer_products
import sales_scan
import sleepwear
import merchant_sizes

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("uptoo")

pdf_bucket = AsyncIOMotorGridFSBucket(db, bucket_name="paper_pdfs")


def _passes_validity(s: dict, validity: Optional[str], today: str) -> bool:
    if validity == "today":
        return s.get("valid_from", "") <= today <= (s.get("valid_to", "") or "9999")
    if validity == "ending_soon":
        vt = s.get("valid_to", "")
        if not vt:
            return True
        try:
            days = (datetime.fromisoformat(vt).date() - datetime.now(timezone.utc).date()).days
        except Exception:
            return True
        return 0 <= days <= 3
    return True


def _within_budget(view: dict, budget_type: Optional[str], budget_amount: Optional[float],
                   has_targets: bool) -> bool:
    if not budget_amount:
        return True
    if budget_type == "family":
        return view["family_total"] <= budget_amount
    if budget_type == "per_child" and has_targets:
        return (view["family_total"] / max(view["fits_count"], 1)) <= budget_amount
    return True


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _child_selected(c: dict, whom: str, child_ids: list) -> bool:
    # Explicit per-session child selection ALWAYS wins over the audience shortcut (so an
    # explicitly-picked baby is never silently dropped by whom='kids_only').
    if child_ids:
        return c["id"] in child_ids
    t = c["type"]
    if whom == "boys":
        return "boy" in t
    if whom == "girls":
        return "girl" in t
    if whom == "kids_only":
        return "baby" not in t
    if whom == "pick":
        return c["id"] in child_ids
    return True  # everyone / include_baby / unknown -> include


def _build_sales_query(f: dict) -> dict:
    query = {"status": "approved", "is_giveaway": {"$ne": True}, "is_affiliate": {"$ne": True},
             "available": {"$ne": False}}
    for field in ("category", "department", "community"):
        val = f.get(field)
        if val and val != "all":
            query[field] = val
    areas = f.get("areas")
    if isinstance(areas, list) and areas:
        query["area"] = {"$in": areas}
    communities = f.get("communities")
    if isinstance(communities, list) and communities:
        query["community"] = {"$in": communities}
    if f.get("min_off"):
        query["percent_off"] = {"$gte": f["min_off"]}
    if f.get("max_price"):
        query["price"] = {"$lte": f["max_price"], "$gt": 0}
    q = f.get("q")
    if q:
        query["$or"] = [
            {"title": {"$regex": q, "$options": "i"}},
            {"store": {"$regex": q, "$options": "i"}},
            {"brand": {"$regex": q, "$options": "i"}},
            {"department": {"$regex": q, "$options": "i"}},
        ]
    return query


def _sort_sales(sales: list, sort) -> list:
    if sort == "discount":
        sales.sort(key=lambda s: -(s.get("percent_off") or 0))
    elif sort == "price_low":
        sales.sort(key=lambda s: (s.get("price") or 1e9))
    else:
        sales.sort(key=lambda s: s.get("created_at", ""), reverse=True)
    return sales


_CAT_TO_DEPT = {"boys": "clothing", "girls": "clothing", "teens": "clothing", "baby": "baby"}


def _dept_of(s: dict) -> str:
    dept = (s.get("department") or s.get("category") or "mixed").lower()
    dept = _CAT_TO_DEPT.get(dept, dept)
    return dept if dept in DEPT_IMG else "mixed"


def _pdf_is_processed(att: dict, processed_files: set, processed_hashes: set):
    """Return (is_duplicate, normalized_filename, content_hash). Duplicate if the file
    name or the exact content was already processed in a prior Gmail pull."""
    fname = (att.get("filename") or "").strip().lower()
    fhash = hashlib.sha256(att["content"]).hexdigest()
    dup = (fname and fname in processed_files) or fhash in processed_hashes
    return dup, fname, fhash

# Human-free, generated category images (strictly no people/skin/faces per brand rule).
_IMG_BASE = "https://static.prod-images.emergentagent.com/jobs/0f0a4054-f73a-400c-ade1-acddbcf0f487/images"
DEPT_IMG = {
    "clothing": f"{_IMG_BASE}/bfd1b0c11a1b79853bbe3e6d317b82fe7ae3bfc6bee2a9976f1009d2274aa051.jpeg",
    "groceries": f"{_IMG_BASE}/708acff608ff0d4e14b690d942ff10578feb3a4a6adad906622c49613c29e3ce.jpeg",
    "food": f"{_IMG_BASE}/3104cabff5fc3c7d3d8edfa525e14a1391041f834ba4bcf56cefbb60a264d8d5.jpeg",
    "furniture": f"{_IMG_BASE}/b6979e5816686d3b4ba89b5bd139fe52b040ccb6a5cf0a11ebf4e77e46d59b9f.jpeg",
    "appliances": f"{_IMG_BASE}/f889c6998f0009d9787f117a4242b7b8d3dbf725b3fc987f707a90fe96ebadb5.jpeg",
    "electronics": f"{_IMG_BASE}/7e639e6e762e11e78636ff232e166d8b7387f1243267ede02821e26942046f37.jpeg",
    "baby": f"{_IMG_BASE}/92d232e31730be4f2d3712bc6f17ec264481a2153ccd9bdbcffa896fe495e581.jpeg",
    "housewares": f"{_IMG_BASE}/34741825ad3ec44051e19e07503de6dd27477f8e5510fa06bd5428b0735db742.jpeg",
    "judaica": f"{_IMG_BASE}/ccb85107b62c2745882ff2d366a2ed7c7e8783c8bf142051f0ef8f0ea7429774.jpeg",
    "gifts": f"{_IMG_BASE}/2596bda280661034a6fe3c4ad9db16899246ab391d1347e736366d1cb2dfd658.jpeg",
    "services": f"{_IMG_BASE}/47fd30b4ca523f598a6ed810ca7dca42e1e8372133c8ac6be29f15110385c555.jpeg",
    "cars": f"{_IMG_BASE}/ada67cc46f61f017756e3217f88b46a1112d194a55067caa957b99893d5ca7ee.jpeg",
    "toys": f"{_IMG_BASE}/5fd3afe0598f5b9a19c10fc6cd4f939b74bdf5d012df9b474fbaea14da8e94a9.jpeg",
    "health": f"{_IMG_BASE}/ad1a8266d0773bcfbeaab22a05bced2f092beb5240002e4172899f559b278c6b.jpeg",
    "sports": f"{_IMG_BASE}/77ca44cb570e7acf5cd7625a5db31b61607de0606dd42924af979498e7e2eb9a.jpeg",
    "mixed": f"{_IMG_BASE}/ec3f6fed1051ead3e1f4257beef343692785eeb25aa7ec61093f25fd30dc5f01.jpeg",
}
CAT_IMG = {
    "boys": DEPT_IMG["clothing"], "girls": DEPT_IMG["clothing"], "teens": DEPT_IMG["clothing"],
    "baby": DEPT_IMG["baby"], "mixed": DEPT_IMG["mixed"],
}

stripe.api_key = os.environ.get("STRIPE_SECRET_KEY") or "sk_test_emergent"
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")

app = FastAPI(title="SIBLINGO API")
api = APIRouter(prefix="/api")


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def clean(doc: dict) -> dict:
    if doc and "_id" in doc:
        doc.pop("_id", None)
    return doc


async def get_optional_user(request: Request):
    """Return the logged-in user if a valid token is present, else None (never raises).
    Lets public endpoints personalize when the visitor happens to be signed in."""
    token = request.cookies.get("access_token")
    if not token:
        h = request.headers.get("Authorization", "")
        if h.startswith("Bearer "):
            token = h[7:]
    if not token:
        return None
    try:
        return await _decode_access_token(token)
    except Exception:
        return None


# ---------------- Health ----------------
@api.get("/")
async def root():
    return {"message": "SIBLINGO API running"}


# ---------------- Family ----------------
class BrandSize(BaseModel):
    brand: str = ""
    clothing_type: str = ""  # tops | bottoms | dresses | pajamas | outerwear | shoes | (admin-added)
    size: str = ""           # free text — accepts 6X, 7/8, 8 Slim, 8 Husky, etc.
    fit: str = "regular"     # brand's PUBLISHED variant (regular | slim | husky | plus)
    # kind: "wears" = parent confirms the child actually wears this size; "chart_reference" = saved from an official chart
    # (never implies fit, never feeds deal-matching sizes or recommendations).
    kind: str = "wears"
    region: Optional[str] = None
    chart_id: Optional[str] = None
    chart_version_no: Optional[int] = None
    chart_version_id: Optional[str] = None
    source_url: Optional[str] = None
    verification_status: Optional[str] = None
    saved_at: Optional[str] = None


class Child(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    nickname: str
    type: str  # boy, girl, baby_boy, baby_girl, teen_boy, teen_girl
    age: Optional[str] = ""
    birthday: Optional[str] = ""  # YYYY-MM-DD (DOB) — drives age, reminders & staleness
    # Step 2 sizing inputs
    brand_sizes: List[BrandSize] = []
    fit_preference: Optional[str] = "regular"  # fitted | regular | roomy
    height: Optional[str] = ""  # optional confirmation input
    weight: Optional[str] = ""  # optional confirmation input
    height_origin: Optional[str] = ""  # measured | ai_estimate | unknown (legacy)
    weight_origin: Optional[str] = ""
    # Parent's descriptive answers from the setup assistant — inputs/estimates only, never measurements.
    relative_height: Optional[str] = ""  # average | a_little_tall | very_tall | a_little_short | very_short
    build: Optional[str] = ""            # slender | average | sturdy | broad
    # Parent-confirmed bounds, not measurements or estimates (for example "not less than 38 in").
    height_min: Optional[str] = ""
    height_max: Optional[str] = ""
    weight_min: Optional[str] = ""
    weight_max: Optional[str] = ""
    # Optional measurements the PARENT actually measured (never AI-estimated). Labeled as parent-provided.
    parent_measurements: Optional[dict] = None
    # AI-computed / derived (persisted; not user-entered)
    measurements: Optional[dict] = None
    computed_sizes: Optional[dict] = None
    numeric_size: Optional[str] = ""
    consistent: Optional[bool] = True
    consistency_message: Optional[str] = ""
    sizing_updated_at: Optional[str] = ""
    sizing_hash: Optional[str] = ""
    # derived category sizes kept for deal-matching compatibility
    top_size: Optional[str] = ""
    bottom_size: Optional[str] = ""
    dress_size: Optional[str] = ""
    shoe_size: Optional[str] = ""
    # Parent-recorded footwear size — kept fully separate from apparel; NEVER read by the sizing
    # engine and NEVER used to estimate height/weight/chest/waist/inseam or apparel recommendations.
    footwear_size: Optional[str] = ""
    footwear_system: Optional[str] = ""  # US | UK | EU | ... — footwear never yields body dimensions
    footwear_brand: Optional[str] = ""
    # Girls' sleepwear style (separate enum; applied only to eligible girls 2+): nightgown | pajama_set | either
    sleepwear_style_preference: Optional[str] = "either"
    sleepwear_pref_migrated: Optional[bool] = False   # True until the parent saves after the v1 migration
    sleepwear_pref_confirmed: Optional[bool] = False
    # Spec v2 §1.8 — server-managed (see /api/family/children/{id}/measurements); client values are ignored on save
    measurement_profile: Optional[list] = None
    measurement_history: Optional[list] = None


class FamilyInput(BaseModel):
    family_name: Optional[str] = ""
    location: Optional[str] = "Monsey, NY"
    children: List[Child] = []


VALID_CHILD_TYPES = {"boy", "girl", "baby_boy", "baby_girl", "teen_boy", "teen_girl"}
VALID_FIT_PREFERENCES = {"fitted", "regular", "roomy"}


def _child_save_errors(cd: dict) -> list:
    errors = []
    nick = (cd.get("nickname") or "").strip()
    if not nick:
        errors.append("Enter the child's nickname.")
    elif len(nick) > 40:
        errors.append("Keep the nickname under 40 characters.")
    if (cd.get("type") or "") not in VALID_CHILD_TYPES:
        errors.append("Choose a valid child type.")
    birthday = (cd.get("birthday") or "").strip()
    if birthday:
        try:
            from datetime import date as _date
            parts = birthday.split("-")
            if len(parts) != 3 or len(parts[0]) != 4 or len(parts[1]) != 2 or len(parts[2]) != 2:
                raise ValueError
            dob = _date(int(parts[0]), int(parts[1]), int(parts[2]))
            if dob > _date.today():
                errors.append("Birthday cannot be in the future.")
            elif dob.year < 1990:
                errors.append("Check the birthday year.")
        except (TypeError, ValueError):
            errors.append("Birthday must be a real date in YYYY-MM-DD format.")
    for key, label, upper in (("height", "Height", 250), ("weight", "Weight", 500)):
        raw = str(cd.get(key) or "").strip()
        if raw:
            try:
                val = float(raw)
                if val <= 0:
                    errors.append(f"{label} must be more than zero.")
                elif val > upper:
                    errors.append(f"Check the {label.lower()} — the number looks too high.")
            except (TypeError, ValueError):
                errors.append(f"{label} must be a number, without words or symbols.")
    if (cd.get("fit_preference") or "regular") not in VALID_FIT_PREFERENCES:
        errors.append("Choose a valid fit preference.")
    return errors


def _validate_child_save(cd: dict) -> None:
    cd["nickname"] = (cd.get("nickname") or "").strip()
    cd["birthday"] = (cd.get("birthday") or "").strip()
    errors = _child_save_errors(cd)
    if errors:
        raise HTTPException(400, " ".join(errors))


def _sizing_hash(cd: dict) -> str:
    basis = {
        "brand_sizes": cd.get("brand_sizes") or [],
        "fit_preference": cd.get("fit_preference") or "regular",
        "height": cd.get("height") or "",
        "weight": cd.get("weight") or "",
    }
    return hashlib.sha1(json.dumps(basis, sort_keys=True, default=str).encode()).hexdigest()


def _apply_sizing(cd: dict, ai: dict) -> None:
    szs = ai.get("sizes") or {}
    cd["measurements"] = ai.get("measurements") or {}
    cd["computed_sizes"] = szs
    cd["numeric_size"] = str(ai.get("numeric_size") or "")
    cd["consistent"] = bool(ai.get("consistent", True))
    cd["consistency_message"] = ai.get("message") or ""
    cd["top_size"] = str(szs.get("top") or "")
    cd["bottom_size"] = str(szs.get("bottom") or "")
    cd["dress_size"] = str(szs.get("dress") or "")
    cd["shoe_size"] = str(szs.get("shoe") or "")
    cd["sizing_hash"] = _sizing_hash(cd)
    cd["sizing_updated_at"] = now_iso()


_SIZING_KEYS = ("measurements", "computed_sizes", "numeric_size", "consistent", "consistency_message",
                "top_size", "bottom_size", "dress_size", "shoe_size", "sizing_hash", "sizing_updated_at")


@api.post("/family/child/preview")
async def preview_child_sizing(child: Child, user: dict = Depends(get_current_user)):
    """Run the AI sizing computation for ONE child without saving — the parent reviews and confirms."""
    cd = child.model_dump()
    _validate_child_save(cd)
    if not (cd.get("brand_sizes")):
        raise HTTPException(400, "Add at least one brand and size first.")
    ai = await ai_mod.compute_child_sizing(cd)
    if not ai:
        raise HTTPException(502, "Could not compute sizing right now — please try again.")
    _apply_sizing(cd, ai)
    return {k: cd.get(k) for k in _SIZING_KEYS}


@api.get("/family")
async def get_family(user: dict = Depends(get_current_user)):
    fam = await db.families.find_one({"user_id": str(user["_id"])})
    if not fam:
        return None
    return clean(fam)


@api.post("/family")
async def save_family(data: FamilyInput, user: dict = Depends(get_current_user)):
    uid = str(user["_id"])
    existing = await db.families.find_one({"user_id": uid})
    prev_children = {c.get("id"): c for c in ((existing or {}).get("children") or [])}
    children_out = []
    for c in data.children:
        cd = c.model_dump()
        _validate_child_save(cd)
        bs = cd.get("brand_sizes") or []
        prev = prev_children.get(cd["id"])
        # Phase 1: NO AI. Persist the parent's per-clothing-type entries exactly as given and
        # derive the deal-matching size fields deterministically from those entries.
        def _first_size(ctype, bs=bs):
            return next((str(b.get("size")).strip() for b in bs
                         if (b.get("kind") or "wears") == "wears" and (b.get("clothing_type") or "").strip().lower() == ctype and str(b.get("size") or "").strip()), "")
        cd["top_size"] = _first_size("tops")
        cd["bottom_size"] = _first_size("bottoms")
        cd["dress_size"] = _first_size("dresses")
        cd["shoe_size"] = _first_size("shoes")
        # canonical measurement profile is written ONLY via /api/family/children/{id}/measurements (append-only history)
        cd["measurement_profile"] = (prev or {}).get("measurement_profile")
        cd["measurement_history"] = (prev or {}).get("measurement_history")
        # Provenance of the card's height/weight scalars: measured (parent typed) | ai_estimate (Auto-fill) | unknown (legacy, needs confirmation).
        for key, unit in (("height", "in"), ("weight", "lb")):
            val = str(cd.get(key) or "").strip()
            origin = (cd.get(f"{key}_origin") or "").strip().lower()
            prev_val, prev_origin = str((prev or {}).get(key) or "").strip(), (prev or {}).get(f"{key}_origin") or ""
            if not val:
                cd[f"{key}_origin"] = ""
            elif origin in ("measured", "ai_estimate", "parent_estimate"):
                cd[f"{key}_origin"] = origin
            elif val == prev_val and prev_origin:
                cd[f"{key}_origin"] = prev_origin
            else:
                cd[f"{key}_origin"] = "unknown"
            if cd[f"{key}_origin"] == "measured" and val and (val != prev_val or prev_origin != "measured"):
                try:
                    v = float(val)
                    entry = {"key": key, "value": v, "unit": unit, "value_norm": sizing_canonical.norm_value(key, v, unit), "norm_unit": "kg" if key == "weight" else "cm", "measured_at": now_iso(), "entered_by": user.get("email"), "origin": "measured", "via": "edit_sizing"}
                    prof = {m["key"]: m for m in (cd.get("measurement_profile") or [])}
                    prof[key] = entry
                    cd["measurement_profile"] = list(prof.values())
                    cd["measurement_history"] = (cd.get("measurement_history") or []) + [entry]
                except ValueError:
                    pass
        h = _sizing_hash(cd)
        if bs:
            # Only bump the "last updated" timestamp when the entries actually changed.
            if prev and prev.get("sizing_hash") == h:
                cd["sizing_updated_at"] = prev.get("sizing_updated_at") or now_iso()
            else:
                cd["sizing_updated_at"] = now_iso()
        else:
            cd["sizing_updated_at"] = (prev or {}).get("sizing_updated_at", "")
        cd["sizing_hash"] = h
        pref = (cd.get("sleepwear_style_preference") or sleepwear.DEFAULT_PREF).lower()
        if pref not in sleepwear.SLEEPWEAR_PREFS:
            raise HTTPException(400, "Preferred sleepwear style must be Nightgown only, Pajama set only or Either.")
        cd["sleepwear_style_preference"] = pref
        cd["sleepwear_pref_migrated"] = False  # parent has now seen/saved the value
        cd["sleepwear_pref_confirmed"] = True
        if not prev or (prev.get("sleepwear_style_preference") != pref):
            await sleepwear.record_pref_analytics(pref)
        children_out.append(cd)
    # Idempotency (#0): never persist two children sharing the same immutable id — guards against
    # double-submit, retries and remounts. Keeps the last occurrence for each id.
    _seen, _deduped = set(), []
    for cd in reversed(children_out):
        if cd.get("id") in _seen:
            continue
        _seen.add(cd.get("id"))
        _deduped.append(cd)
    children_out = list(reversed(_deduped))
    doc = {
        "id": str(uuid.uuid4()),
        "user_id": uid,
        "family_name": data.family_name,
        "location": data.location,
        "children": children_out,
        "updated_at": now_iso(),
    }
    if existing:
        doc["id"] = existing.get("id", doc["id"])
        doc["created_at"] = existing.get("created_at", now_iso())
        await db.families.update_one({"user_id": uid}, {"$set": doc})
    else:
        doc["created_at"] = now_iso()
        await db.families.insert_one(dict(doc))
    return clean(doc)


def _age_from_birthday(bday: str) -> Optional[int]:
    try:
        d = datetime.fromisoformat(bday).date()
    except Exception:
        return None
    today = datetime.now(timezone.utc).date()
    return today.year - d.year - ((today.month, today.day) < (d.month, d.day))


def _months_since(iso: str) -> Optional[int]:
    try:
        d = datetime.fromisoformat(iso)
    except Exception:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    return (now.year - d.year) * 12 + (now.month - d.month) - (1 if now.day < d.day else 0)


def _birthday_since(bday: str, since_iso: str) -> Optional[str]:
    """If a birthday anniversary fell between `since_iso` and now, return that anniversary's ISO date."""
    try:
        b = datetime.fromisoformat(bday).date()
        since = datetime.fromisoformat(since_iso).date()
    except Exception:
        return None
    today = datetime.now(timezone.utc).date()
    for yr in (today.year, today.year - 1):
        try:
            anniv = b.replace(year=yr)
        except ValueError:
            anniv = b.replace(year=yr, day=28)
        if since < anniv <= today:
            return anniv.isoformat()
    return None


SIZING_STALE_MONTHS = 10


@api.get("/family/sizing-reminders")
async def sizing_reminders(user: dict = Depends(get_current_user)):
    """Remind families to review sizing after 10 months or an intervening birthday."""
    fam = await db.families.find_one({"user_id": str(user["_id"])})
    out = []
    for c in ((fam or {}).get("children") or []):
        su = c.get("sizing_updated_at")
        if not su:
            continue
        months = _months_since(su)
        bday = c.get("birthday") or ""
        birthday_hit = _birthday_since(bday, su) if bday else None
        stale = months is not None and months >= SIZING_STALE_MONTHS
        if not stale and not birthday_hit:
            continue
        nick = c.get("nickname")
        out.append({
            "child_id": c.get("id"), "nickname": nick or "Your child", "current_age": _age_from_birthday(bday),
            "months_since": months, "reason": "birthday" if birthday_hit else "stale",
            "message": f"It's time to check in and verify sizing for {nick or 'your child'}.",
        })
    return out


class DealSizeInput(BaseModel):
    brand: str = ""
    category: str = ""
    deal_id: str = ""


def _child_has_sizing(c: dict) -> bool:
    """True when a child has ANY sizing input: a brand+size, a parent-measured body value, or height."""
    if c.get("brand_sizes"):
        return True
    pm = c.get("parent_measurements") or {}
    if any(str(pm.get(k) or "").strip() for k in ("chest_in", "waist_in", "inseam_in")):
        return True
    return bool(str(c.get("height") or "").strip())


@api.post("/family/deal-size")
async def deal_size_for_children(data: DealSizeInput, user: dict = Depends(get_current_user)):
    """Deterministic per-child recommendation for THIS deal's brand, using only verified size charts.
    Returns one clear, non-contradictory line per child (or 'unavailable')."""
    fam = await db.families.find_one({"user_id": str(user["_id"])})
    kids = [c for c in ((fam or {}).get("children") or []) if _child_has_sizing(c)]
    if not kids:
        return {"children": []}
    brand = (data.brand or "").strip()
    types = await db.size_clothing_types.find({"active": {"$ne": False}}).sort("order", 1).to_list(100)
    charts = await db.size_charts.find({"active": {"$ne": False}}).to_list(2000)
    out = []
    for c in kids:
        reco = sizing_mod.recommend_for_brand(c, brand, types, charts)
        out.append({
            "child_id": c.get("id"), "nickname": c.get("nickname") or "Child",
            "available": reco["available"], "recommendation": reco["recommendation"],
            "line": reco["line"], "confidence": reco["confidence"], "details": reco["details"],
        })
    return {"children": out, "brand": brand}


class GrowthInput(BaseModel):
    child_id: str


@api.post("/family/child/growth-suggestion")
async def growth_suggestion(data: GrowthInput, user: dict = Depends(get_current_user)):
    """Predict a child's likely current sizing after growth so the parent can confirm or deny it."""
    fam = await db.families.find_one({"user_id": str(user["_id"])})
    child = next((c for c in ((fam or {}).get("children") or []) if c.get("id") == data.child_id), None)
    if not child:
        raise HTTPException(404, "Child not found")
    months = _months_since(child.get("sizing_updated_at") or "") or 0
    age = _age_from_birthday(child.get("birthday") or "")
    ai = await ai_mod.suggest_growth_sizing(child, months, age)
    if not ai:
        raise HTTPException(502, "Could not estimate growth right now — please try again.")
    szs = ai.get("sizes") or {}
    return {
        "measurements": ai.get("measurements") or {},
        "computed_sizes": szs,
        "numeric_size": str(ai.get("numeric_size") or ""),
        "note": ai.get("note") or "",
        "top_size": str(szs.get("top") or ""),
        "bottom_size": str(szs.get("bottom") or ""),
        "dress_size": str(szs.get("dress") or ""),
        "shoe_size": str(szs.get("shoe") or ""),
        "fit_preference": child.get("fit_preference") or "regular",
        "consistent": True,
        "consistency_message": "",
    }


# ---------------- Siblingo Sizing Database (verified charts only) ----------------
SIZE_BRAND_SEED = ["Gap Kids", "Old Navy", "Carter's", "Children's Place", "Target (Cat & Jack)"]
SIZE_TYPE_SEED = [
    {"key": "tops", "label": "Tops", "primary": "chest", "order": 1},
    {"key": "bottoms", "label": "Bottoms", "primary": "waist", "order": 2},
    {"key": "dresses", "label": "Dresses", "primary": "chest", "order": 3},
    {"key": "pajamas", "label": "Pajamas", "primary": "height", "order": 4},
    {"key": "outerwear", "label": "Outerwear", "primary": "chest", "order": 5},
    {"key": "shoes", "label": "Shoes", "primary": "foot", "order": 6},
]


async def seed_sizing_reference():
    """Seed the initial brand list and the six clothing types (expandable later). NO chart data
    is seeded — charts must be entered/verified by an administrator."""
    if os.environ.get("LEGACY_SIZING_WRITES", "off").lower() != "on":
        return
    for name in SIZE_BRAND_SEED:
        await db.size_brands.update_one({"name": name},
                                        {"$setOnInsert": {"id": str(uuid.uuid4()), "name": name,
                                                          "active": True, "created_at": now_iso()}}, upsert=True)
    for t in SIZE_TYPE_SEED:
        await db.size_clothing_types.update_one({"key": t["key"]},
                                                {"$setOnInsert": {"id": str(uuid.uuid4()), "active": True,
                                                                  "created_at": now_iso(), **t}}, upsert=True)


class SizeBrandInput(BaseModel):
    name: str


class ClothingTypeInput(BaseModel):
    key: str
    label: str
    primary: str = "chest"  # chest | waist | height | foot
    order: Optional[int] = 100


class SizeChartInput(BaseModel):
    id: Optional[str] = ""
    level: str = "brand"  # brand | family | product
    retailer: str = ""
    brand: str
    product_name: str = ""
    style_sku: str = ""
    product_url: str = ""
    clothing_type: str
    gender_group: str = "unisex"  # boys | girls | unisex | baby
    status: str = "verified"  # verified | needs_review | retired
    source: str = ""
    screenshot_url: str = ""
    date_verified: str = ""
    rows: List[dict] = []


import re as _re_brands


def _is_test_brand(name: str) -> bool:
    n = (name or "").strip()
    if not n:
        return True
    if _re_brands.match(r"^(TESTQA|ZZQA|QA[_-]?)", n, _re_brands.I):
        return True
    return n.lower() in {"bodyonlybrand", "maplekids", "testbrand", "demo brand"}


# ---- Public reference lists (used by the family profile dropdowns) ----
@api.get("/size-brands")
async def list_size_brands():
    docs = await db.size_brands.find({"active": {"$ne": False}}).sort("name", 1).to_list(500)
    return [{"id": d["id"], "name": d["name"]} for d in docs if not _is_test_brand(d.get("name")) and launch_brands.is_launch_brand(d.get("name"))]


@api.get("/size-clothing-types")
async def list_size_types():
    docs = await db.size_clothing_types.find({"active": {"$ne": False}}).sort("order", 1).to_list(100)
    return [{"id": d["id"], "key": d["key"], "label": d["label"], "primary": d.get("primary", "chest")} for d in docs]


class RecommendInput(BaseModel):
    child_id: str
    brand: str = ""


@api.post("/family/child/recommend")
async def recommend_child_for_brand(data: RecommendInput, user: dict = Depends(get_current_user)):
    """One non-contradictory answer per clothing category for a target brand — computed ONLY from eligible rows of the
    brand's ACTIVE verified canonical charts. The frozen workbook engine is never consulted (legacy rows stay as history)."""
    fam = await db.families.find_one({"user_id": str(user["_id"])})
    child = next((c for c in ((fam or {}).get("children") or []) if c.get("id") == data.child_id), None)
    if not child:
        raise HTTPException(404, "Child not found")
    brand = (data.brand or "").strip()
    if not brand:
        return {"available": False, "line": "Pick a brand to check.", "details": [], "engine": "canonical"}
    cats = await sizing_gate.active_categories_for_brand(brand)
    if not cats:
        return {"available": False, "line": f"{brand} has no active official chart yet, so no size is recommended.", "details": [], "brand": brand, "engine": "canonical"}
    details = []
    for cat in cats:
        res = await sizing_gate.canonical_recommend(child, brand, cat)
        ok = res.get("state") in ("recommended", "between_sizes")
        details.append({"clothing_type": cat, "label": sizing_gate.CATEGORY_LABEL.get(cat, cat), "available": ok, "state": res.get("state"),
                        "size": res.get("size_label") or (" / ".join(c["size_label"] for c in res.get("candidates") or []) or None), "confidence": res.get("confidence"),
                        "source_brands": [brand], "reason": None if ok else sizing_gate.plain_reason(res), "reason_code": None if ok else res.get("reason_code"), "evidence": res.get("evidence")})
    any_ok = any(d["available"] for d in details)
    line = f"{brand} sizes from its active official chart:" if any_ok else (details[0]["reason"] if details else "Size unavailable.")
    return {"available": any_ok, "line": line, "details": details, "brand": brand, "engine": "canonical"}


class AutofillInput(BaseModel):
    nickname: str = ""
    type: str = ""
    age: str = ""
    birthday: str = ""
    brand_size: dict = {}  # {brand, size, fit}
    height: str = ""
    weight: str = ""
    body: dict = {}  # {chest_in, waist_in, inseam_in}


@api.post("/family/child/autofill")
async def autofill_child_cards(data: AutofillInput, user: dict = Depends(get_current_user)):
    """Estimate the missing sizing cards from whatever the parent entered. Values are clearly
    labeled estimates the parent can edit before saving. Uses a deterministic fallback (never a
    silent blank) so the parent always gets either editable estimates or a specific message."""
    def _n(v):
        try:
            s = str(v or "").strip()
            return float(s) if s else None
        except (TypeError, ValueError):
            return None

    payload = data.model_dump()
    filled = await ai_mod.autofill_child_profile(payload) or {}
    body_in = data.body or {}
    height = _n(filled.get("height")) or _n(data.height)
    chest_known = _n(filled.get("chest_in")) or _n(body_in.get("chest_in"))
    # Deterministic, clearly-labeled estimates of children's body measurements from stature (and
    # a reverse height estimate from chest) so the Body-measurements card is never left empty.
    if height is None and chest_known:
        height = round(chest_known / 0.43, 1)
    est = {}
    if height:
        est = {"chest_in": round(height * 0.43, 1), "waist_in": round(height * 0.37, 1),
               "inseam_in": round(height * 0.45, 1)}

    def _pick(ai_key, in_val, est_key=None):
        v = filled.get(ai_key) or in_val or (est.get(est_key) if est_key else "")
        return str(v) if v not in (None, "") else ""

    _has_brand = bool((data.brand_size or {}).get("brand"))
    # Evidence-backed published reference for the child's known brand size (verified/preview-visible chart) — shown as a REFERENCE, never written as a measurement.
    reference = None
    bsz = data.brand_size or {}
    if bsz.get("brand") and bsz.get("size"):
        cat_map = {"tops": "tops", "bottoms": "bottoms", "dresses": "dresses", "pajamas": "pajamas", "sleepwear": "pajamas", "outerwear": "outerwear", "sets": "outfit_set"}
        dept, gender = sizing_lookup.CHILD_TYPE.get((data.type or "").lower(), (None, None))
        for cat in ([cat_map.get((bsz.get("clothing_type") or "").lower())] if cat_map.get((bsz.get("clothing_type") or "").lower()) else ["tops", "bottoms", "dresses", "pajamas"]):
            try:
                r = await sizing_lookup.lookup(sizing_lookup.LookupIn(brand=bsz["brand"], category=cat, department=dept, gender=gender, fit=(bsz.get("fit") or None) if (bsz.get("fit") or "regular") != "regular" else None, size=str(bsz["size"])), user)
            except Exception:
                r = None
            if r and r.get("state") == "measurements":
                view = r["views"][r["primary_view"]]
                reference = {"brand": bsz["brand"], "category": cat, "size_label": r["size_label"], "chart_id": view["chart_id"], "verification_status": r["verification_status"], "verification_label": r["verification_label"], "source_url": (r.get("source") or {}).get("url"),
                             "measurements": [{k: m[k] for k in ("key", "label", "bound_kind", "lower", "upper", "point", "unit", "text", "kind_note")} for m in view["measurements"]], "note": r["notes"][0]}
                break
    out = {
        # A brand's labeled size is only meaningful when a brand was supplied — never emit a
        # brand-agnostic size guess from height/weight alone (#2 truthfulness).
        "brand_size": str(filled.get("brand_size") or (data.brand_size or {}).get("size") or "") if _has_brand else "",
        "height": str(filled.get("height") or data.height or (height if height else "") or ""),
        "weight": str(filled.get("weight") or data.weight or ""),
        "chest_in": _pick("chest_in", body_in.get("chest_in"), "chest_in"),
        "waist_in": _pick("waist_in", body_in.get("waist_in"), "waist_in"),
        "inseam_in": _pick("inseam_in", body_in.get("inseam_in"), "inseam_in"),
        "estimated": True,
        "provenance": "ai_estimate" if not reference else "chart_reference_shown",
        "provenance_note": "Height/weight/body values above are AI estimates from age and known sizes — not measurements and not chart values. Type what you measured to replace them.",
        "reference": reference,
    }
    if reference:
        # A published reference exists for this size: never substitute AI guesses for height/weight; keep only what the parent actually entered.
        out["height"], out["weight"] = str(data.height or ""), str(data.weight or "")
    if not reference and not any([out["height"], out["weight"], out["chest_in"], out["waist_in"],
                out["inseam_in"], out["brand_size"]]):
        raise HTTPException(422, "Not enough information to estimate yet — add a height, weight, or a known brand size first.")
    return out


# ---- Admin: brands ----
@api.get("/admin/size-brands")
async def admin_list_size_brands(admin: dict = Depends(require_admin)):
    docs = await db.size_brands.find({}).sort("name", 1).to_list(500)
    return [clean(d) for d in docs]


@api.post("/admin/size-brands")
async def admin_add_size_brand(data: SizeBrandInput, admin: dict = Depends(require_admin)):
    name = data.name.strip()
    if not name:
        raise HTTPException(400, "Brand name is required.")
    await db.size_brands.update_one({"name": name},
                                    {"$setOnInsert": {"id": str(uuid.uuid4()), "name": name, "active": True,
                                                      "created_at": now_iso()}}, upsert=True)
    return {"ok": True}


@api.delete("/admin/size-brands/{bid}")
async def admin_del_size_brand(bid: str, admin: dict = Depends(require_admin)):
    await db.size_brands.delete_one({"id": bid})
    return {"ok": True}


# ---- Admin: clothing types (expandable) ----
@api.get("/admin/size-clothing-types")
async def admin_list_types(admin: dict = Depends(require_admin)):
    docs = await db.size_clothing_types.find({}).sort("order", 1).to_list(100)
    return [clean(d) for d in docs]


@api.post("/admin/size-clothing-types")
async def admin_add_type(data: ClothingTypeInput, admin: dict = Depends(require_admin)):
    key = sizing_mod.norm_size(data.key).replace(" ", "_")
    if not key:
        raise HTTPException(400, "A clothing-type key is required.")
    await db.size_clothing_types.update_one(
        {"key": key},
        {"$set": {"label": data.label.strip() or key, "primary": data.primary, "order": data.order or 100, "active": True},
         "$setOnInsert": {"id": str(uuid.uuid4()), "created_at": now_iso()}}, upsert=True)
    return {"ok": True}


@api.delete("/admin/size-clothing-types/{tid}")
async def admin_del_type(tid: str, admin: dict = Depends(require_admin)):
    await db.size_clothing_types.delete_one({"id": tid})
    return {"ok": True}


# ---- Admin: size charts ----
@api.get("/admin/size-charts")
async def admin_list_charts(admin: dict = Depends(require_admin)):
    docs = await db.size_charts.find({}).sort("created_at", -1).to_list(2000)
    return [clean(d) for d in docs]


async def _store_chart(brand, clothing_type, gender_group, source, date_verified, rows, entered_by,
                       level="brand", retailer="", product_name="", style_sku="", product_url="",
                       screenshot_url="", status="verified"):
    brand = (brand or "").strip()
    clothing_type = (clothing_type or "").strip()
    gender_group = (gender_group or "unisex").strip() or "unisex"
    level = (level or "brand").strip().lower()
    if level not in sizing_mod.LEVELS:
        level = "brand"
    status = (status or "verified").strip().lower()
    if status not in sizing_mod.CHART_STATUSES:
        status = "verified"
    # Keep ONLY the size label + recognised measurement columns — a typo'd column is dropped
    # rather than silently stored as an unusable "verified" chart.
    def _clean_row(r):
        out = {"size": str((r or {}).get("size", "")).strip()}
        for meas in sizing_mod.MEAS_KEYS:
            for b in ("min", "max"):
                k = f"{meas}_{b}"
                if (r or {}).get(k) not in (None, ""):
                    out[k] = str(r[k]).strip()
        return out
    rows = [_clean_row(r) for r in (rows or []) if str((r or {}).get("size", "")).strip()]
    if not brand or not clothing_type or not rows:
        raise HTTPException(400, "Brand, clothing type and at least one size row are required.")
    # A chart's scope is unique per level + product (so a product chart versions independently of the
    # brand chart, and shared products can reuse one record). Updating an existing scope creates a new
    # version and retires the previous active one — verified charts are NEVER destroyed, only superseded.
    style_sku = (style_sku or "").strip()
    q = {"brand": brand, "clothing_type": clothing_type, "gender_group": gender_group,
         "level": level, "style_sku": style_sku}
    prev = await db.size_charts.find({**q}).sort("version", -1).to_list(1)
    version = ((prev[0].get("version", 1) + 1) if prev else 1)
    await db.size_charts.update_many({**q, "active": True}, {"$set": {"active": False}})
    doc = {"id": str(uuid.uuid4()), "brand": brand, "clothing_type": clothing_type,
           "gender_group": gender_group, "level": level, "retailer": (retailer or "").strip(),
           "product_name": (product_name or "").strip(), "style_sku": style_sku,
           "product_url": (product_url or "").strip(), "screenshot_url": (screenshot_url or "").strip(),
           "status": status, "source": (source or "").strip(),
           "date_verified": (date_verified or "").strip(), "entered_by": entered_by,
           "version": version, "active": True, "fit_feedback": [], "rows": rows, "created_at": now_iso()}
    await db.size_charts.insert_one(dict(doc))
    return doc


@api.post("/admin/size-charts")
async def admin_save_chart(data: SizeChartInput, admin: dict = Depends(require_admin)):
    # Verified charts feed recommendations, so they MUST carry provenance (source + date verified).
    if (data.status or "verified") == "verified" and (not (data.source or "").strip() or not (data.date_verified or "").strip()):
        raise HTTPException(400, "A verified chart requires a source and a date verified.")
    doc = await _store_chart(data.brand, data.clothing_type, data.gender_group, data.source,
                             data.date_verified, data.rows or [], admin.get("email", "admin"),
                             level=data.level, retailer=data.retailer, product_name=data.product_name,
                             style_sku=data.style_sku, product_url=data.product_url,
                             screenshot_url=data.screenshot_url, status=data.status)
    # Register any new brand automatically so it appears in the dropdown.
    await db.size_brands.update_one({"name": doc["brand"]},
                                    {"$setOnInsert": {"id": str(uuid.uuid4()), "name": doc["brand"], "active": True,
                                                      "created_at": now_iso()}}, upsert=True)
    return {"ok": True, "chart": clean(doc)}


class ChartStatusInput(BaseModel):
    status: str  # verified | needs_review | retired


@api.post("/admin/size-charts/{cid}/status")
async def admin_set_chart_status(cid: str, data: ChartStatusInput, admin: dict = Depends(require_admin)):
    status = (data.status or "").strip().lower()
    if status not in sizing_mod.CHART_STATUSES:
        raise HTTPException(400, "Invalid status.")
    # Retiring also deactivates the record so the two retire paths (DELETE + /status) stay consistent.
    patch = {"status": status}
    if status == sizing_mod.STATUS_RETIRED:
        patch["active"] = False
    res = await db.size_charts.update_one({"id": cid}, {"$set": patch})
    if not res.matched_count:
        raise HTTPException(404, "Chart not found.")
    return {"ok": True, "status": status}


class ChartFeedbackInput(BaseModel):
    note: str
    child_id: str = ""


@api.post("/admin/size-charts/{cid}/feedback")
async def admin_add_chart_feedback(cid: str, data: ChartFeedbackInput, admin: dict = Depends(require_admin)):
    note = (data.note or "").strip()
    if not note:
        raise HTTPException(400, "Feedback note is required.")
    entry = {"note": note, "child_id": (data.child_id or "").strip(),
             "by": admin.get("email", "admin"), "at": now_iso()}
    res = await db.size_charts.update_one({"id": cid}, {"$push": {"fit_feedback": entry}})
    if not res.matched_count:
        raise HTTPException(404, "Chart not found.")
    return {"ok": True, "feedback": entry}


@api.get("/admin/size-charts/export")
async def admin_export_charts(admin: dict = Depends(require_admin)):
    docs = await db.size_charts.find({}).sort("created_at", -1).to_list(5000)
    csv_text = sizing_mod.chart_export_csv([clean(d) for d in docs])
    return Response(content=csv_text, media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=siblingo_size_charts.csv"})


@api.delete("/admin/size-charts/{cid}")
async def admin_del_chart(cid: str, admin: dict = Depends(require_admin)):
    chart = await db.size_charts.find_one({"id": cid})
    if not chart:
        return {"ok": True}
    # Never destroy a verified chart — it must be retired instead (audit + history preservation).
    if chart.get("status", "verified") == sizing_mod.STATUS_VERIFIED:
        await db.size_charts.update_one({"id": cid}, {"$set": {"status": sizing_mod.STATUS_RETIRED, "active": False}})
        return {"ok": True, "retired": True}
    await db.size_charts.delete_one({"id": cid})
    return {"ok": True}


@api.post("/admin/size-charts/import")
async def admin_import_charts(file: UploadFile = File(...), admin: dict = Depends(require_admin)):
    content = (await file.read())
    if not content:
        raise HTTPException(400, "The file is empty.")
    try:
        groups = sizing_mod.parse_charts_csv(content.decode("utf-8-sig", errors="replace"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    saved = 0
    for g in groups:
        await _store_chart(g["brand"], g["clothing_type"], g["gender_group"], g["source"],
                           g["date_verified"], g["rows"], admin.get("email", "admin"),
                           level=g.get("level", "brand"), retailer=g.get("retailer", ""),
                           product_name=g.get("product_name", ""), style_sku=g.get("style_sku", ""),
                           product_url=g.get("product_url", ""), screenshot_url=g.get("screenshot_url", ""),
                           status=g.get("status", "verified"))
        await db.size_brands.update_one({"name": g["brand"].strip()},
                                        {"$setOnInsert": {"id": str(uuid.uuid4()), "name": g["brand"].strip(),
                                                          "active": True, "created_at": now_iso()}}, upsert=True)
        saved += 1
    return {"ok": True, "charts_imported": saved}


# ---------------- Collections / Family Deals ----------------
def gender_of(child_type: str) -> str:
    if "girl" in child_type:
        return "girl"
    if "boy" in child_type:
        return "boy"
    return "unisex"


async def product_map():
    import read_cache
    if not read_cache.product_map_fresh():  # short shared cache for public reads; admin writes call read_cache.invalidate_product_map()
        prods = await db.products.find({"hidden": {"$ne": True}, **affiliation.AFFILIATED_Q}).to_list(1000)
        read_cache.set_product_map({p["id"]: clean(p) for p in prods})
    return read_cache.PRODUCT_MAP["value"]


def _size_covers(child: dict, item: dict) -> bool:
    """Coverage: the set has a gender-appropriate item whose size the child wears. This does NOT
    assert a personalized recommendation — that requires Sizing Approved (see fits computation)."""
    g = gender_of(child["type"])
    ig = item.get("gender", "unisex")
    if ig not in ("unisex", g):
        return False
    sizes = [str(s).lower() for s in item.get("sizes", [])]
    if not sizes:
        return True
    for key in ("top_size", "bottom_size", "dress_size", "shoe_size"):
        v = str(child.get(key, "")).strip().lower()
        if v and v in sizes:
            return True
    return False


# Back-compat alias — coverage semantics.
child_fits_item = _size_covers


def _relevant_items(child: dict, items: list) -> list:
    g = gender_of(child["type"])
    return [it for it in items if (it.get("gender") or "unisex") in ("unisex", g)]


def _item_dead(it: dict) -> bool:
    return ((it.get("availability") or "").lower() in listing_gate.DEAD_AVAILABILITY
            or (it.get("status") or "").lower() in listing_gate.BAD_STATUSES)


def _safe_item_image(it: dict) -> str:
    """Return the item image ONLY when it is a genuine, verified skin-free PRODUCT image
    (image_status in the safe set). Generic category art or unverified images are NOT used —
    the card falls back to a distinct per-product name tile so collages never reuse one shared
    generic image across collections (spec rule 5). We never generate or substitute images."""
    img = (it.get("image") or "").strip()
    if not img:
        return ""
    if (it.get("image_status") or "").lower() in listing_gate.SAFE_IMAGE_STATUSES:
        return img
    return ""


def _is_test_collection(c: dict) -> bool:
    if c.get("is_test"):
        return True
    name = (c.get("name") or "").lower()
    return any(w in name for w in ("test", "demo", "eligibility", "sample", "example", "placeholder"))


def _brand_match_key(value: str) -> str:
    key = re.sub(r"[^a-z0-9]", "", (value or "").strip().lower())
    if key.startswith("the"):
        key = key[3:]
    if key == "lulu" or "lulukids" in key:
        return "lulukids"
    if "casualplace" in key:
        return "casualplace"
    return key


def _size_row_catalog_category(value: str) -> str:
    key = (value or "").strip().lower()
    if not key:
        return ""
    if key in sizing_categories.GARMENTS:
        return sizing_categories.GARMENTS[key][2]
    if key in sizing_categories.LEGACY:
        return key
    if key == "shoes":
        return "footwear"
    # Legacy singular keys typed or imported before canonical plurals existed.
    singular = {"top": "tops", "bottom": "bottoms", "dress": "dresses", "pajama": "pajamas", "sock": "socks", "outfit": "outfit_set"}
    if key in singular:
        return singular[key]
    return key


def _child_candidate_sizes(child: dict, item: Optional[dict] = None) -> list:
    """Parent-entered size evidence. Exact brand/category rows take precedence over universal legacy rows.
    A size saved for another brand, a chart-reference row, or a different garment family never counts."""
    vals_exact, vals_universal = [], []

    def add(lst, value):
        v = str(value or "").strip().lower()
        if v and v not in lst:
            lst.append(v)

    item_brand = _brand_match_key((item or {}).get("brand") or (item or {}).get("retailer") or (item or {}).get("merchant") or "") if item else ""
    item_cat = _size_row_catalog_category((item or {}).get("clothing_type") or (item or {}).get("category") or "") if item else ""

    for bs in child.get("brand_sizes") or []:
        if (bs or {}).get("kind", "wears") != "wears":
            continue  # chart-reference rows are comparison evidence only, never what the child wears
        size = (bs or {}).get("size")
        row_brand = _brand_match_key((bs or {}).get("brand") or "")
        if item and row_brand and (not item_brand or row_brand != item_brand):
            continue
        row_cat = _size_row_catalog_category((bs or {}).get("clothing_type") or "")
        if item and row_cat and (not item_cat or row_cat != item_cat):
            continue
        if item and row_brand and item_brand and row_brand == item_brand:
            add(vals_exact, size)
        else:
            add(vals_universal, size)

    direct_keys = [] if item_cat == "footwear" else ["size"]
    if item_cat == "tops":
        direct_keys.append("top_size")
    elif item_cat == "bottoms":
        direct_keys.append("bottom_size")
    elif item_cat == "dresses":
        direct_keys.append("dress_size")
    elif item_cat == "footwear":
        # A generic clothing size must never satisfy a numeric shoe size. Footwear uses its own domain.
        direct_keys.append("shoe_size")
    elif not item:
        direct_keys.extend(["top_size", "bottom_size", "dress_size", "shoe_size"])
    for key in direct_keys:
        add(vals_universal, child.get(key))
    return vals_exact if vals_exact else vals_universal


def _age_eligible(child: dict, item: dict) -> bool:
    amin, amax, age = item.get("age_min"), item.get("age_max"), child.get("age")
    if age is None or (amin is None and amax is None):
        return True
    try:
        age = float(age)
        if amin is not None and age < float(amin):
            return False
        if amax is not None and age > float(amax):
            return False
    except (TypeError, ValueError):
        return True
    return True


def _child_qualifies(child: dict, item: dict, require_public: bool = True):
    """Full per-child qualification for MANDATORY complete-coverage. Returns (ok, reason).
    A child qualifies only with an eligible, in-stock, priced, sizing-approved variant."""
    g = gender_of(child["type"])
    ig = item.get("gender", "unisex")
    if ig not in ("unisex", g):
        return False, "gender/department not eligible"
    if not _age_eligible(child, item):
        return False, "age not eligible"
    # HARD baby-vs-older-child guard: a baby-only SKU (month sizes / baby department) never qualifies
    # for an older child, and a baby never qualifies for a big-kid SKU — even when the retailer's
    # age-labelled sizes would otherwise "match".
    if not _child_eligible_for_product(child, item):
        return False, "age band not eligible (baby vs older child)"
    sizes = [str(s).lower() for s in (item.get("sizes") or [])]
    matched = None
    if sizes:
        for cs in _child_candidate_sizes(child, item):
            matched = next((ms for ms in sizes if merchant_sizes.matches(cs, ms)), None)
            if matched is not None:
                break
        if matched is None:
            # Age-based retailer sizing ("8 Years", "6-12 Months"): the age-eligibility check above
            # already confirmed the child's age band fits, so the age-labeled size IS their size.
            age_based = any(("year" in s or "month" in s) for s in sizes)
            if age_based and _age_eligible(child, item):
                matched = sizes[0]
        if matched is None:
            return False, "no available retailer size for this child"
    stock_by = item.get("stock_by_size") or {}
    avail = (item.get("availability") or "").lower()
    if avail in listing_gate.DEAD_AVAILABILITY and avail != "out_of_stock":
        return False, f"product {avail}"  # gone/withheld at product level (missing from feed, stale, removed): a stale per-size map never revives it
    if matched is not None and matched in {str(k).lower(): v for k, v in stock_by.items()}:
        if not {str(k).lower(): v for k, v in stock_by.items()}[matched]:
            return False, "selected variant out of stock"
    elif (item.get("availability") or "").lower() in listing_gate.DEAD_AVAILABILITY:
        return False, "out of stock"
    if not require_public:
        return True, ""
    # Personalized SIZING (sizing_approved) is intentionally DECOUPLED from main-outfit match
    # coverage: a collection is a valid family match when the item is publishable (priced, image &
    # link verified) and a retailer size exists for the child. Personalized size is shown or
    # honestly withheld separately, so browsing & buying never require withheld sizing.
    if not (isinstance(item.get("price"), (int, float)) and item["price"] > 0 and item.get("price_verified")):
        return False, "price not verified"
    if not item.get("image_approved"):
        return False, "image not approved"
    url = item.get("affiliate_url") or item.get("source_url") or item.get("url") or ""
    if not (isinstance(url, str) and url.startswith("http") and item.get("link_verified")):
        return False, "link not verified"
    return True, matched or "one-size"


def evaluate_coverage(selected: list, items: list, match_type: str = "coordinating",
                      require_public: bool = True) -> dict:
    """MANDATORY complete-coverage: a result qualifies only when EVERY selected child qualifies.
    Never returns a partial result as eligible — public_eligible is True only when
    qualified_child_count == selected_child_count."""
    per_child, eligible, ineligible = [], [], []
    total, used_products, style_groups = 0.0, set(), set()
    # Coverage must come from a MAIN garment — a robe/socks/hair piece never "covers" a child on its own.
    core_items = [it for it in items if not _is_accessory(it)] or items
    for ch in selected:
        best, best_size, reason = None, None, "no eligible in-stock qualifying product for this child"
        for it in core_items:
            ok, rz = _child_qualifies(ch, it, require_public)
            if ok:
                best, best_size = it, rz
                break
            reason = rz
        row = {"child_id": ch.get("id"), "nickname": ch.get("nickname"), "type": ch.get("type"),
               "qualified": bool(best), "reason": "" if best else reason,
               "product_id": (best or {}).get("id"), "product": (best or {}).get("name"),
               "size": best_size if best else None,
               "price": (best or {}).get("price") if best else None,
               "size_chart_source": (best or {}).get("size_chart_source") if best else None}
        per_child.append(row)
        if best:
            eligible.append(ch.get("id"))
            total += float(best.get("price") or 0)
            used_products.add(best.get("id"))
            style_groups.add(best.get("style_group") or best.get("id"))
        else:
            ineligible.append(ch.get("id"))
    n, q = len(selected), len(eligible)
    covers_all = (n > 0 and q == n)
    if len(used_products) <= 1:
        result_format = "individual_product"
    elif len(style_groups) == 1:
        result_format = "related_product_family"
    else:
        result_format = "multi_product_set"
    return {
        "selected_child_count": n, "qualified_child_count": q,
        "covers_all_selected_children": covers_all, "public_eligible": covers_all,
        "eligible_child_ids": eligible, "ineligible_child_ids": ineligible,
        "per_child_coverage": per_child, "result_format": result_format,
        "match_type": ("exact_match" if match_type in ("exact", "exact_match") else "coordinating"),
        "total_price": round(total, 2) if covers_all else None,
        "price_ready": covers_all,
    }



_CHART_IDX_CACHE = {"at": 0.0, "idx": set()}


async def _approved_chart_index() -> set:
    """{(brand_lower, department_lower, clothing_type_lower)} for APPROVED chart rows (60s cache)."""
    import time as _t
    if _t.time() - _CHART_IDX_CACHE["at"] > 60:
        idx = set()
        async for r in db.sizing_rows.find({"status": "Approved"}, {"brand": 1, "department": 1, "clothing_type": 1}):
            idx.add(((r.get("brand") or "").strip().lower(), (r.get("department") or "").strip().lower(), (r.get("clothing_type") or "").strip().lower()))
        _CHART_IDX_CACHE.update(at=_t.time(), idx=idx)
    return _CHART_IDX_CACHE["idx"]


def _chart_covers(product: dict, idx: set) -> bool:
    """True only when the EXACT product brand + department + garment category has an approved chart
    (a general Apparel chart never counts as covering a specific garment category)."""
    brand = (product.get("brand") or product.get("retailer") or "").strip().lower()
    ctype = _cat_to_wbtype(product.get("category"), product.get("clothing_type"), product.get("name")).lower()
    if not brand or not ctype:
        return False
    dept = (product.get("department") or "").strip().lower()
    gender = (product.get("gender") or "").strip().lower()
    depts = {dept, "baby", "baby & toddler", "toddler"} if dept in ("baby", "infant") else \
        {dept, "kids", "boys" if gender == "boy" else "", "girls" if gender == "girl" else "", "girls & boys", "youth"}
    return any((brand, d, ctype) in idx for d in depts if d)




def _catalog_original_price_for_collection_item(item: dict):
    """Exact compare-at evidence for a collection item, using the same merchant catalog row.
    Returns None unless the item's current price lines up with variant evidence and the compare-at
    amount is consistent. We never infer a sale percentage from unrelated sizes or stale rows."""
    try:
        from urllib.parse import urlparse
        path = urlparse(str(item.get("canonical_url") or item.get("source_url") or item.get("url") or "")).path
        if "/products/" not in path:
            return None
        handle = path.split("/products/", 1)[1].strip("/").split("/", 1)[0]
        row = lulu_catalog.catalog_row(handle)
        if not row:
            return None
        current_cents = int(round(float(item.get("price") or 0) * 100))
        if current_cents <= 0:
            return None
        variants = row.get("variants") or []
        def cents(value):
            try:
                return lulu_catalog.money_cents(value)
            except (ValueError, ArithmeticError, TypeError):
                return None
        matching = [v for v in variants if cents(v.get("price")) == current_cents]
        pool = matching or variants
        compare_values = {cents(v.get("compare_at")) for v in pool if cents(v.get("compare_at"))}
        current_values = {cents(v.get("price")) for v in pool if cents(v.get("price"))}
        if len(compare_values) != 1 or len(current_values) != 1 or current_cents not in current_values:
            return None
        original = next(iter(compare_values))
        return round(original / 100, 2) if original > current_cents else None
    except Exception:
        return None


# Owner-reviewed visual exactness gate for merchant family groups. A merchant "related" or
# family tag proves coordination, not exactness: Exact Match stays only where review shows the
# same recognizable fabric/print/color story across the required pieces without contrasting
# trims/graphics that make one piece merely coordinate. Unreviewed or visually mixed groups are
# conservatively publicized as Coordinating rather than overclaiming.
def _normalized_group_color(value: str) -> str:
    color = re.sub(r"[^a-z0-9]", "", str(value or "").casefold())
    return {"rovalblue": "royalblue", "offwhite": "offwhite"}.get(color, color)


_LULU_VISUALLY_EXACT_GROUPS = {
    ("52g35", "palebluedenim"),  # same pale-blue denim cloth across pieces
    ("52g6", "denim"),  # same striped denim cloth across boy/girl bottoms
    ("53g70", "grey"),  # same grey plaid fabric across pieces
    ("54g10", "mint"),  # same mint woven fabric across pieces
    ("55g2", "deepnavyblack"),  # same polka-dot print across pieces
    ("55g24", "beigeplaid"),  # same beige plaid fabric across pieces
    ("55g25", "brown"),  # same brown corduroy across pieces
    ("55g3", "teal"),  # same teal cloth across pieces
    ("55g51", "black"),  # same black stretch velvet across pieces
    ("55g51", "offwhite"),  # same off-white stretch velvet across pieces
    ("55g51", "royalblue"),  # same royal-blue stretch velvet across pieces
    ("55g55", "navy"),  # same navy brushed sherpa across pieces
    ("55g55", "offwhite"),  # same off-white brushed sherpa across pieces
}


def curated_collection_match_type(coll: dict) -> str:
    raw = _canon_format(coll.get("match_type"))
    if raw != "exact_match":
        return raw
    details = coll.get("evidence_detail") or []
    tags = {str(d.get("related_tag") or "").strip().casefold() for d in details if isinstance(d, dict)}
    colors = {_normalized_group_color(d.get("colour") or d.get("colour_display")) for d in details if isinstance(d, dict)}
    tags.discard("")
    colors.discard("")
    if len(tags) == 1 and len(colors) == 1 and (next(iter(tags)), next(iter(colors))) in _LULU_VISUALLY_EXACT_GROUPS:
        return "exact_match"
    return "coordinating"


def _collection_bargain_metrics(items: list, current_total: float):
    if not items or current_total is None:
        return {}
    original_total = 0.0
    for it in items:
        original = _catalog_original_price_for_collection_item(it)
        if original is None:
            return {"bargain_evidence_complete": False}
        original_total += original
    if original_total <= float(current_total or 0):
        return {"bargain_evidence_complete": False}
    return {
        "bargain_evidence_complete": True,
        "main_original_total": round(original_total, 2),
        "main_discount_amount": round(original_total - float(current_total), 2),
        "main_discount_percent": round((original_total - float(current_total)) / original_total * 100, 1),
    }

async def build_deal_view(coll: dict, pmap: dict, target_children: list):
    """Enriched collection card. Prices show only when every included item is present & priced
    (else 'Price confirmation needed'); 'Fits [child]' only when every relevant item is Sizing
    Approved; coverage states exactly who is / isn't covered. Image is a per-collection collage
    built from the set's own verified product images (never a shared generic hero)."""
    coll = clean(coll)
    coll["match_type"] = curated_collection_match_type(coll)
    coll["occasions"] = catalog_ingest.occasions_of(coll)
    item_ids = coll.get("item_ids") or []
    items = [pmap[i] for i in item_ids if i in pmap]
    product_count = len(items)
    all_present = product_count > 0 and product_count == len(item_ids)
    complete = all_present and product_count >= 2
    retailers = sorted({(it.get("retailer") or "").strip() for it in items if (it.get("retailer") or "").strip()})
    prices = [float(it.get("price") or 0) for it in items]
    price_verified = complete and all(p > 0 for p in prices) and not any(_item_dead(it) for it in items)
    total_price = round(sum(prices), 2) if price_verified else None
    sizing_ct = sum(1 for it in items if it.get("sizing_approved"))
    chart_idx = await _approved_chart_index()
    for it in items:
        it["chart_covered"] = _chart_covers(it, chart_idx)
        it["optional"] = _is_accessory(it)
        rc = it.get("retailer_check") or {}
        it["destination_ok"] = rc.get("status") != "destination_invalid" and bool(re.match(r"^https?://", str(it.get("canonical_url") or it.get("source_url") or "")))
        it["verified_at"] = rc.get("at") if rc.get("status") == "verified" else None  # honest per-piece retailer verification time
        it["monetized"] = bool(it.get("affiliate_url"))
        it["monetization_label"] = "Tracked affiliate link" if it.get("affiliate_url") else "Not monetized — direct retailer link"
    verified_ats = [it["verified_at"] for it in items if it.get("verified_at")]
    honest_last_verified = min(verified_ats) if items and len(verified_ats) == len(items) else None
    chart_ct = sum(1 for it in items if it.get("sizing_approved") and it.get("chart_covered"))
    sizing_status = "full" if (product_count and chart_ct == product_count) else ("partial" if sizing_ct else "none")
    collage = [{"name": it.get("name", ""), "image": _safe_item_image(it), "optional": _is_accessory(it)} for it in items[:4]]
    # Truthful, SEPARATE counts (never call 3 placements "3 products" when two children reuse one variant).
    mains = [it for it in items if not _is_accessory(it)]
    extras = [it for it in items if _is_accessory(it)]
    _variant = lambda it: it.get("retailer_variant_id") or f"{it.get('canonical_url') or it.get('id')}|{it.get('size') or ''}"
    _parent = lambda it: it.get("retailer_product_id") or it.get("retailer_handle") or it.get("canonical_url") or it.get("id")
    def extra_applicable(it):
        if not (isinstance(it.get("price"), (int, float)) and it.get("price") > 0 and not _item_dead(it)):
            return False
        if not target_children:
            return True
        return any(_child_qualifies(ch, it, True)[0] for ch in target_children)

    applicable_extras = [it for it in extras if extra_applicable(it)]
    counts = {
        "placement_count": product_count,
        "main_outfit_count": len(mains),
        "extras_count": len(extras),
        "extras_applicable_count": len(applicable_extras),
        "distinct_variant_count": len({_variant(it) for it in items}),
        "distinct_parent_count": len({_parent(it) for it in items}),
        "family_member_count": len({(it.get("family_member") or "").strip().lower() for it in mains if (it.get("family_member") or "").strip()}),
        "main_outfit_total": round(sum(float(it.get("price") or 0) for it in mains), 2),
        "extras_total": round(sum(float(it.get("price") or 0) for it in extras), 2),
        "extras_applicable_total": round(sum(float(it.get("price") or 0) for it in applicable_extras), 2),
        "all_items_required": len(extras) == 0,
    }
    counts.update(_collection_bargain_metrics(mains, counts["main_outfit_total"]))

    per_child, covered, missing, fits = [], [], [], []
    coverage_total = 0.0
    core_items = [it for it in items if not _is_accessory(it)] or items
    for child in (target_children or []):
        match = [it for it in core_items if _child_eligible_for_product(child, it) and not _item_dead(it)]
        relevant = match or _relevant_items(child, items)
        is_covered = len(match) > 0
        sizing_ready = is_covered and bool(relevant) and all(it.get("sizing_approved") for it in relevant)
        if is_covered:
            covered.append(child["nickname"])
            coverage_total += min(match, key=lambda x: x.get("price", 0)).get("price", 0)
        else:
            missing.append(child["nickname"])
        if sizing_ready:
            fits.append({"child_id": child["id"], "nickname": child["nickname"]})
        per_child.append({
            "child_id": child["id"], "nickname": child["nickname"], "type": child["type"],
            "covered": is_covered, "sizing_ready": sizing_ready, "size_available": is_covered,
        })
    n = len(target_children or [])
    labels = []
    if n:
        labels.append(f"Covers {len(covered)} of {n}")
    if coll.get("free_shipping"):
        labels.append("Free Shipping")
    card = {
        **coll,
        "items": items,
        "sleepwear_forms": sorted({sleepwear.product_form(it) for it in items if sleepwear.product_form(it)}),
        "sleepwear_styles": sorted({sleepwear.style_of_form(sleepwear.product_form(it)) for it in items if sleepwear.style_of_form(sleepwear.product_form(it))}),
        "product_count": product_count,
        **counts,
        "last_verified": honest_last_verified,  # oldest successful per-variant retailer check; None if any piece lacks one
        "verification_complete": honest_last_verified is not None,
        "chart_covered_count": chart_ct,
        "complete": complete,
        "retailers": retailers,
        "retailer_count": len(retailers),
        "price_verified": price_verified,
        "total_price": total_price,
        "family_total": total_price if total_price is not None else round(coverage_total, 2),
        "sizing_status": sizing_status,
        "sizing_approved_count": sizing_ct,
        "collage": collage,
        "per_child": per_child,
        "covered_children": covered,
        "missing_children": missing,
        "fits_children": fits,
        "fits_count": len(covered),
        "target_count": n,
        "all_covered": (n > 0 and len(missing) == 0),
        "labels": labels,
    }
    if target_children:
        cov = evaluate_coverage(target_children, items,
                                match_type=coll.get("match_type", "coordinating"), require_public=True)
        card.update({
            "selected_child_count": cov["selected_child_count"],
            "qualified_child_count": cov["qualified_child_count"],
            "covers_all_selected_children": cov["covers_all_selected_children"],
            "public_eligible": cov["public_eligible"],
            "eligible_child_ids": cov["eligible_child_ids"],
            "ineligible_child_ids": cov["ineligible_child_ids"],
            "per_child_coverage": cov["per_child_coverage"],
            "result_format": cov["result_format"],
            "match_type": cov["match_type"],
            "coverage_total_price": cov["total_price"],
        })
        selected_rows = [r for r in cov["per_child_coverage"] if r.get("qualified") and r.get("product_id")]
        by_id = {str(it.get("id")): it for it in items}
        selected_items = [by_id.get(str(r.get("product_id"))) for r in selected_rows]
        selected_items = [it for it in selected_items if it]
        if selected_items:
            selected_ids = {str(it.get("id")) for it in selected_items}
            visual_items = list(selected_items) + [it for it in extras if str(it.get("id")) not in selected_ids]
            card["selected_collage"] = [{"name": it.get("name", ""), "image": _safe_item_image(it), "optional": _is_accessory(it)} for it in visual_items[:4]]
            card["selected_piece_count"] = len(selected_rows)
            card["selected_total_price"] = cov["total_price"]
        if cov["total_price"] is not None:
            card["selected_optional_extras_count"] = len(applicable_extras)
            card["selected_optional_extra_ids"] = [str(it.get("id")) for it in applicable_extras]
            card["selected_optional_extras_total"] = round(sum(float(it.get("price") or 0) for it in applicable_extras), 2)
            card["selected_with_optional_total_price"] = round(cov["total_price"] + sum(float(it.get("price") or 0) for it in applicable_extras), 2)
    return card


def _season_clause(season: str) -> Optional[dict]:
    """Season is an OPTIONAL narrowing filter (never an occasion). Accepts one or more comma-separated
    seasons; collections tagged all_seasons or untagged always qualify, plus those tagged any selected season."""
    wanted = [x for x in ((season or "").lower().replace(" ", "").split(",")) if x and x != "all_seasons"]
    wanted = [x for x in wanted if x in catalog_ingest.SEASONS]
    if not wanted:
        return None
    # Only explicit tags match: the selected season(s) or an explicit year-round tag. Untagged data never matches.
    return {"seasons": {"$in": wanted + ["all_seasons"]}}


@api.get("/collections")
async def list_collections(request: Request, occasion: Optional[str] = None, whom: Optional[str] = None,
                           season: Optional[str] = None, sleepwear_style: Optional[str] = None,
                           target_audience: Optional[str] = None, child_ids: Optional[str] = None,
                           colors: Optional[str] = None):
    """Approved, COMPLETE, non-test collections only (rules 3, 4, 10, 11). Public (no auth). Occasion is a
    STRICT filter (pajamas never leak into other occasions); Season is a separate optional narrowing filter.
    `sleepwear_style` (nightgown | pajama_set | either) is a strict public style filter on classified sleepwear."""
    q = {"approved": {"$ne": False}, **NOT_TEST, **LIVE_COLLECTION}
    style = (sleepwear_style or "").lower()
    if style and style not in sleepwear.SLEEPWEAR_PREFS:
        return []  # unknown style -> honest zero results
    if occasion and occasion != "all":
        sel, bad = catalog_ingest.parse_occasions(occasion)
        if not sel or bad:
            return []  # unknown/legacy occasion (e.g. "seasonal") -> honest zero results, never a fallback
        q.update(catalog_ingest.occasion_clause(sel))  # several occasions = labelled for EVERY one of them
    if whom:
        q["whom"] = whom
    sc = _season_clause(season)
    if sc:
        q.update(sc)
    colls = await db.collections.find(q).to_list(1000)
    pmap = await product_map()
    user = await get_optional_user(request)
    targets = []
    if user:
        fam = await db.families.find_one({"user_id": str(user["_id"])})
        targets = (fam or {}).get("children") or []
        requested_ids = {x.strip() for x in (child_ids or "").split(",") if x.strip()}
        if requested_ids:
            targets = [c for c in targets if str(c.get("id")) in requested_ids]
        elif target_audience:
            targets = [c for c in targets if _child_selected(c, target_audience, [])]
    out = []
    for c in colls:
        if _is_test_collection(c) or not _coll_live(c):
            continue
        if c.get("content_approved") is not True:
            continue  # only admin-approved collections are ever public; hides all demo/placeholder data
        view = await build_deal_view(c, pmap, targets)
        if not view["complete"]:
            continue
        if targets and not view.get("covers_all_selected_children"):
            continue
        if style in ("nightgown", "pajama_set") and style not in view["sleepwear_styles"]:
            continue  # strict: never relabel or substitute another sleepwear form
        wanted_colors = [x.strip() for x in (colors or "").split(",") if x.strip()]
        if not _view_has_selected_colors(view, wanted_colors):
            continue
        if targets:
            view["family_sizing_ready"] = any(_child_has_sizing(ch) for ch in targets)
        out.append(public_sanitize(view))
    headers = {"Cache-Control": "private, no-store"} if user else {"Cache-Control": "public, max-age=10, stale-while-revalidate=20", "Vary": "Authorization, Accept-Encoding"}
    return JSONResponse(jsonable_encoder(out), headers=headers)


@api.get("/sleepwear/options")
async def sleepwear_options():
    """Exact customer wording for the girls' sleepwear preference (shared by profile + filters)."""
    return {**sleepwear.PREF_COPY, "min_age_years": sleepwear.MIN_ELIGIBLE_AGE_YEARS, "default": sleepwear.DEFAULT_PREF}


@api.get("/collections/{coll_id}")
async def get_collection(coll_id: str):
    c = await db.collections.find_one({"id": coll_id, **NOT_TEST})
    if not c or _is_test_collection(c) or not _coll_live(c) or c.get("content_approved") is not True:
        raise HTTPException(404, "Collection not found")
    c = clean(c)
    c["occasions"] = catalog_ingest.occasions_of(c)
    pmap = await product_map()
    c["items"] = [pmap[i] for i in c.get("item_ids", []) if i in pmap]
    c["family_total"] = round(sum(float(it.get("price") or 0) for it in c["items"]), 2)
    c["currency"] = (c["items"][0].get("currency") if c["items"] else None) or "USD"
    c["price_disclaimer"] = "Prices and stock are set by the retailer and may change — always confirm on their site before buying."
    return public_sanitize(c)


class MatchInput(BaseModel):
    whom: str = "everyone"  # everyone, boys, girls, kids_only, include_baby, pick
    child_ids: List[str] = []
    guest_children: List[dict] = []  # guest browsing only (build-guest); never persisted
    occasion: str = "pajamas"  # one occasion, or several comma-separated (strict: labelled for every one)
    occasions: List[str] = []  # preferred multi-occasion form; wins over `occasion` when present
    season: str = "all_seasons"  # all_seasons | spring | summer | fall | winter
    sleepwear_style: str = ""  # optional strict style narrowing (nightgown | pajama_set | either); child prefs always apply
    match_type: str = "exact_match"  # PRIMARY (mutually exclusive): exact_match | coordinating
    coordination_method: str = ""  # legacy optional Color Relationship: same_color
    specific_brand: bool = False   # independent optional selection (combines with either primary)
    brands: List[str] = []         # selected brand names for Specific Brand
    brand_mode: str = "prefer"     # prefer | only
    color_relationship: bool = False  # legacy "same color family" refinement
    colors: List[str] = []            # selected color families; every chosen family must appear as a main garment color
    complete_the_look: bool = False   # independent optional enhancement (finishing pieces)
    finishing_pieces: List[str] = []  # subset of ALL_FINISHING (socks|hair|jewelry|hats|outerwear)
    budget_type: str = "family"  # per_child, family
    budget_amount: Optional[float] = Field(default=None, gt=0)


# Accessory (finishing-piece) categories — NOT part of the mandatory core outfit.
_ACCESSORY_CATS = {"shoes", "footwear", "socks", "tights", "hair", "hair accessory", "jewelry",
                   "tie", "bow tie", "belt", "outerwear", "bag", "accessory", "accessories", "hat"}

# Complete the Look — supported finishing-piece categories. Footwear IS allowed inside curated
# collection pilots (with verified shoe sizes); Shoes stay hidden from the normal Family Profile
# sizing flow. Maps raw item categories -> the customer-facing finishing key.
ALL_FINISHING = ["socks", "hair", "jewelry", "footwear"]
_FINISHING_MAP = {
    "socks": "socks", "tights": "socks",
    "hair": "hair", "hair accessory": "hair", "hair accessories": "hair", "headband": "hair", "headbands": "hair",
    "jewelry": "jewelry", "necklace": "jewelry", "bracelet": "jewelry",
    "footwear": "footwear", "shoes": "footwear", "shoe": "footwear", "mary jane": "footwear",
    "oxford": "footwear", "dress shoes": "footwear",
}
# Applicability: jewelry & hair accessories apply only to girls age 3+ (never babies). Socks,
# footwear and outerwear apply to any child. A category not applicable to ANY selected child is
# excluded from completeness scoring so we never force an accessory onto an ineligible child.
_GIRL_ONLY_FINISHING = {"hair", "jewelry"}


def _child_is_girl_3plus(child: dict) -> bool:
    t = (child.get("type") or "").lower()
    return ("girl" in t) and not t.startswith("baby")


def _finishing_applicable(key: str, targets: list) -> bool:
    if not targets:
        return True
    if key in _GIRL_ONLY_FINISHING:
        return any(_child_is_girl_3plus(c) for c in targets)
    return True


def _canon_format(mt) -> str:
    """Canonical PRIMARY search mode. Two mutually exclusive primaries: exact_match | coordinating.
    Legacy 'exact' -> exact_match; legacy 'coordinating' and 'complete_collection' -> coordinating."""
    mt = (mt or "").strip()
    if mt in ("exact", "exact_match"):
        return "exact_match"
    return "coordinating"  # coordinating + legacy complete_collection


def _finishing_available(items: list) -> set:
    """Which supported finishing-piece categories this set genuinely includes."""
    out = set()
    for it in (items or []):
        cat = (it.get("category") or it.get("clothing_type") or "").strip().lower()
        key = _FINISHING_MAP.get(cat)
        if key:
            out.add(key)
    return out


def _finishing_analysis(items: list, data: "MatchInput", targets: list = None) -> dict:
    """Applicability-aware completeness scoring + truthful label for Complete the Look. Scores
    against the customer's selected finishing pieces (or all supported when not opened), EXCLUDING
    categories not applicable to any selected child. Coverage of every child is assumed satisfied."""
    targets = targets or []
    avail = _finishing_available(items)
    selected = [x for x in (data.finishing_pieces or []) if x in ALL_FINISHING]
    requested = selected if (data.complete_the_look and selected) else list(ALL_FINISHING)
    applicable = [x for x in requested if _finishing_applicable(x, targets)]
    have = len([x for x in applicable if x in avail])
    total = len(applicable)
    if total > 0 and have == total:
        label = "Complete Look"
    elif have > 0:
        label = f"Main Outfits + {have} of {total} Extras"
    else:
        label = "Main Outfits Only"
    return {"label": label, "have": have, "total": total, "rank": have,
            "available": sorted(avail)}


def _is_accessory(item: dict) -> bool:
    if item.get("optional"):
        return True  # merchant-coordinated extras never satisfy required main-outfit coverage
    cat = (item.get("category") or item.get("clothing_type") or "").strip().lower()
    return cat in _ACCESSORY_CATS


def _core_brands(items: list) -> set:
    """Brands used by the mandatory core (non-accessory) products."""
    core = [it for it in items if not _is_accessory(it)] or items
    return {(it.get("brand") or "").strip() for it in core if (it.get("brand") or "").strip()}


def _budget_summary(view: dict, targets: list, data: "MatchInput") -> dict:
    """Selected-family total = the exact coverage selections shown to the shopper + the accessories the family actually
    selected (Complete the Look picks present in the set). Unknown / unverified prices never count as zero:
    price_unknown=True excludes the set from BOTH budget groups."""
    items = view.get("items") or []
    core = [it for it in items if not _is_accessory(it)] or items
    per_child, unknown = [], []
    coverage_rows = view.get("per_child_coverage") or []
    for ch in targets:
        row = next((r for r in coverage_rows if r.get("child_id") == ch.get("id")), None)
        if row and row.get("qualified"):
            # Budgets must price the exact coverage selection shown to the shopper. Summing every
            # alternative garment a child could wear would overcount one-or-the-other pieces.
            per_child.append({"child_id": ch.get("id"), "nickname": ch.get("nickname"), "pieces": 1, "total": round(float(row.get("price") or 0), 2)})
        else:
            comps = [it for it in core if _child_qualifies(ch, it, True)[0]]
            per_child.append({"child_id": ch.get("id"), "nickname": ch.get("nickname"), "pieces": len(comps), "total": round(sum(float(it.get("price") or 0) for it in comps), 2)})
    selected = [x for x in (data.finishing_pieces or []) if x in ALL_FINISHING] if data.complete_the_look else []
    extras, extras_total = [], 0.0
    for it in items:
        if not _is_accessory(it):
            continue
        key = _FINISHING_MAP.get((it.get("category") or it.get("clothing_type") or "").strip().lower())
        if key in selected and _finishing_applicable(key, targets):
            priced = isinstance(it.get("price"), (int, float)) and it["price"] > 0 and it.get("price_verified") and not _item_dead(it)
            extras.append({"product_id": it.get("id"), "name": it.get("name"), "category": key, "price": it.get("price") if priced else None})
            if priced:
                extras_total += float(it["price"])
            else:
                unknown.append(it.get("name") or key)
    total = round(sum(c["total"] for c in per_child) + extras_total, 2)
    amt = data.budget_amount if data.budget_amount else None
    limit = None if amt is None else (amt if data.budget_type == "family" else amt * max(len(targets), 1))
    within = None if limit is None else (not unknown and total <= limit)
    return {"selected_total": total, "outfits_total": round(sum(c["total"] for c in per_child), 2), "extras_total": round(extras_total, 2), "per_child": per_child, "extras": extras,
            "budget_type": data.budget_type, "budget_amount": amt, "budget_limit": None if limit is None else round(limit, 2), "within": within,
            "overage": None if (limit is None or unknown or total <= limit) else round(total - limit, 2),
            "price_unknown": bool(unknown), "unknown_items": unknown, "disclosure": "Totals exclude tax and shipping."}


def _main_color_families(item: dict) -> list:
    """Dominant merchant color evidence for a product; pixel evidence is only a fallback."""
    evidence = []
    if item.get("color"):
        evidence.append(str(item["color"]))
    evidence.extend(str(x) for x in (item.get("colors") or []) if x)
    if item.get("colour_raw"):
        evidence.append(str(item["colour_raw"]))
    import color_enrichment
    families = []
    for text in evidence:
        for family in color_enrichment.merchant_families(text):
            if family not in families:
                families.append(family)
    if families:
        return families[:1]
    pixels = ((item.get("color_details") or {}).get("pixels") or [])
    main = [pix for pix in pixels if pix.get("role") == "main" and pix.get("family")]
    if not main and pixels:
        main = sorted((pix for pix in pixels if pix.get("family")), key=lambda pix: float(pix.get("share") or 0), reverse=True)[:1]
    return [str(main[0]["family"])] if main else []


_COLOR_ACCESSORY_CATS = {"shoes", "footwear", "socks", "tights", "hair", "hair accessory", "hair accessories",
                         "jewelry", "tie", "bow tie", "belt", "bag", "accessory", "accessories", "hat", "headband", "headbands"}


def _color_main_garment(item: dict) -> bool:
    """Selected family colors must be proven by the main clothing pieces, not by small finishing accessories."""
    if item.get("listing_class") == "main_outfit":
        return True
    cat = str(item.get("category") or item.get("clothing_type") or "").strip().casefold()
    return cat not in _COLOR_ACCESSORY_CATS


def _view_has_selected_colors(view: dict, selected: list) -> bool:
    wanted = []
    for raw in selected or []:
        value = str(raw).strip().casefold()
        if value and value not in wanted:
            wanted.append(value)
    if not wanted:
        return True
    present = set()
    for item in view.get("items") or []:
        if _color_main_garment(item):
            present.update(_main_color_families(item))
    return all(any(item_search.same_color_family(family, wanted_color) for family in present) for wanted_color in wanted)


async def _collection_view(c: dict, pmap: dict, targets: list, data: "MatchInput", enforce_budget: bool = True) -> Optional[dict]:
    if _is_test_collection(c) or not _coll_live(c):
        return None
    if c.get("content_approved") is not True:
        return None  # only admin-approved collections surface in the finder
    # 3. PRIMARY is a hard filter: Exact Match vs Coordinating (legacy 'complete_collection' reads as coordinating).
    want = _canon_format(data.match_type)
    coll_fmt = curated_collection_match_type(c)
    if coll_fmt != want:
        return None
    # Legacy Color Relationship refinement (coordinating only). Never weakens the primary.
    if want == "coordinating" and (data.color_relationship or data.coordination_method == "same_color"):
        if (c.get("coordination_method") or "").strip() != "same_color":
            return None
    view = await build_deal_view(clean(c), pmap, targets)
    if not view["complete"]:
        return None
    # 1-2. MANDATORY complete coverage — evaluated BEFORE any brand/finishing filtering/ranking.
    if not view.get("covers_all_selected_children"):
        return None
    if not _view_has_selected_colors(view, data.colors):
        return None
    # 4. Specific Brand — "Only these brands": every core product must use a selected brand.
    core_brands = _core_brands(view.get("items") or [])
    selected = {b.strip() for b in (data.brands or []) if b.strip()}
    brand_hit = bool(selected & core_brands)
    if data.specific_brand and selected and data.brand_mode == "only":
        # Every required core brand must be within the selected set (no unselected brand allowed).
        if not core_brands or not core_brands.issubset(selected):
            return None
    view["budget_summary"] = _budget_summary(view, targets, data)
    if enforce_budget and data.budget_amount and view["budget_summary"]["within"] is not True:
        return None  # strict callers (alerts, watches, feed): unknown prices or over budget never qualify
    # 5. Preferred-brand ranking signal (does not exclude in 'prefer' mode).
    view["_brand_rank"] = 1 if (data.specific_brand and selected and brand_hit) else 0
    # 6. Complete the Look — finishing pieces NEVER affect coverage; they only score completeness
    # (applicability-aware: e.g. jewelry/hair don't count against an all-boy family).
    fa = _finishing_analysis(view.get("items") or [], data, targets)
    view["_completeness_rank"] = fa["rank"]
    view["completeness_label"] = fa["label"]
    view["completeness_have"] = fa["have"]
    view["completeness_total"] = fa["total"]
    view["finishing_available"] = fa["available"]
    return view


@api.post("/match/build")
async def match_build(data: MatchInput, user: dict = Depends(get_current_user)):
    fam = await db.families.find_one({"user_id": str(user["_id"])})
    if not fam or not fam.get("children"):
        raise HTTPException(400, "Please create a family profile with children first")
    return await _match_core(fam["children"], data, user)


@api.post("/match/build-guest")
async def match_build_guest(data: MatchInput):
    """Guest browsing: children come with the request (age group / sizes typed temporarily) and are never stored."""
    raw_kids = [c for c in (data.guest_children or []) if isinstance(c, dict) and c.get("id") and c.get("type")]
    if not raw_kids:
        raise HTTPException(400, "Add at least one child (age group) to browse")
    if len(raw_kids) > 8:
        raise HTTPException(400, "Choose up to 8 children so every match can be checked exactly.")
    kids = raw_kids
    return await _match_core([{"id": str(c["id"])[:40], "nickname": str(c.get("nickname") or c.get("type") or "Child")[:30], "type": c["type"], "brand_sizes": c.get("brand_sizes") or [], "fit_preference": c.get("fit_preference") or "regular", "guest": True} for c in kids], data, None)


async def _match_core(children: list, data: MatchInput, user: Optional[dict]):
    targets = [c for c in children if _child_selected(c, data.whom, data.child_ids)]
    if not targets:
        raise HTTPException(400, "No children match your selection")
    # STRICT occasion match — Pajamas must NEVER surface for Weekday/School/Shabbos/Wedding/Yom Tov/
    # Family Photos (and vice-versa). Enforced here in the DB query, not just the UI. No cross-occasion
    # fallback: if no verified collection matches this occasion, return an honest zero-result state.
    # Several occasions = the set must be labelled appropriate for EVERY selected occasion (owner rule).
    sel, bad = catalog_ingest.parse_occasions(data.occasions or data.occasion)
    if not sel or bad:
        raise HTTPException(400, "Unknown occasion. Choose Weekday, School, Shabbos, Wedding/Formal, Yom Tov or Pajamas — Season is a separate filter.")
    if "pajamas" in sel and len(sel) > 1:
        raise HTTPException(400, "Pajamas is its own occasion — a pajama set is never labelled for Shabbos, school or any other occasion, so it cannot be combined.")
    if data.specific_brand and data.brands and user is not None:
        bad, _ = await brand_readiness.unavailable_brands(user, data.brands, [c["id"] for c in targets], ",".join(sel), data.brand_mode or "prefer")
        if bad:
            raise HTTPException(400, f"{', '.join(bad)}: no verified official sizing for the selected children and occasion. Remove {'it' if len(bad) == 1 else 'them'} from the brand filter or pick a listed brand.")
    occ = sel[0]
    q = {**catalog_ingest.occasion_clause(sel), "approved": {"$ne": False}, "content_approved": True, **NOT_TEST, **LIVE_COLLECTION}
    sc = _season_clause(getattr(data, "season", ""))
    if sc:
        q.update(sc)
    style = (data.sleepwear_style or "").lower()
    if style and style not in sleepwear.SLEEPWEAR_PREFS:
        raise HTTPException(400, "Sleepwear style must be nightgown, pajama_set or either.")
    colls = await db.collections.find(q).to_list(1000)
    pmap = await product_map()
    results, above, unknown = [], [], []
    for c in colls:
        view = await _collection_view(c, pmap, targets, data, enforce_budget=False)
        if view is None:
            continue
        if style in ("nightgown", "pajama_set") and style not in (view.get("sleepwear_styles") or []):
            continue
        bs = view["budget_summary"]
        if data.budget_amount and bs["price_unknown"]:
            unknown.append({"id": view["id"], "name": view.get("name"), "unknown_items": bs["unknown_items"]})
        elif data.budget_amount and bs["within"] is False:
            above.append(view)  # every other rule held; only the selected budget was exceeded
        else:
            results.append(view)
    # 5-6. Coverage already guaranteed; rank preferred brands first, then greater verified
    # completeness (Complete the Look tiers), then price. Completeness never overrides coverage/fit.
    _rank = lambda v: (-v.get("_brand_rank", 0), -v.get("_completeness_rank", 0), -v["qualified_child_count"], v["budget_summary"]["selected_total"])  # noqa: E731
    results.sort(key=_rank)
    above.sort(key=_rank)
    for v in results + above:
        v.pop("_brand_rank", None)
        v.pop("_completeness_rank", None)
    target_ids = {str(c.get("id")) for c in targets}
    for v in results + above:
        rows = [r for r in (v.get("per_child_coverage") or []) if str(r.get("child_id")) in target_ids]
        if rows:
            v["per_child_coverage"] = rows
            v["covered_children"] = [r.get("nickname") for r in rows if r.get("qualified") and r.get("nickname")]
            v["missing_children"] = [r.get("nickname") for r in rows if not r.get("qualified") and r.get("nickname")]
    resp = {"targets": targets, "results": results, "above_budget": above, "price_unknown": unknown, "price_unknown_count": len(unknown),
            "occasions": sel, "occasion_rule": "every selected occasion" if len(sel) > 1 else "",
            "budget": {"type": data.budget_type, "amount": data.budget_amount} if data.budget_amount else None, "price_disclosure": "Totals exclude tax and shipping.",
            "selected_child_count": len(targets), "catalog_count": await db.collections.count_documents({"approved": {"$ne": False}, "content_approved": True, **NOT_TEST, "is_test": {"$ne": True}, **LIVE_COLLECTION})}
    if occ == "pajamas":
        occ_products = [p for c in colls for p in (pmap.get(i) for i in (c.get("item_ids") or [])) if p]
        resp["sleepwear_notes"] = [n for n in (sleepwear.preference_note(t, occ_products) for t in targets) if n]
    if not results:
        # Zero-result state: preserve the exact audience/criteria; never auto-broaden or show partials.
        missing_sizes = [t.get("nickname") or "child" for t in targets if not _child_candidate_sizes(t)]
        resp["missing_size_children"] = missing_sizes
        resp["zero_message"] = "No complete matches are currently available for everyone selected."
        if missing_sizes:
            resp["zero_message"] += " Add each selected child's current retailer size in Know Me so coverage can be proven exactly; Siblingo never guesses a size."
        if above:
            resp["zero_message"] = f"Nothing within your budget — {len(above)} matching {'set meets' if len(above) == 1 else 'sets meet'} every other rule but cost more."
        unmet = [n for n in resp.get("sleepwear_notes") or [] if not n["satisfiable"]]
        if unmet:
            resp["zero_message"] = " ".join(n["message"] for n in unmet)
    return resp


async def _available_brands(children: list, data: MatchInput, user: Optional[dict]) -> dict:
    """Brands that can actually be chosen for THIS selection: brands of the core pieces of approved, live sets that
    cover every selected child for the selected occasion(s)/season/style right now. Size-chart coverage is reported
    separately as reference information and is never presented as product availability."""
    probe = data.model_copy(update={"specific_brand": False, "brands": [], "brand_mode": "prefer", "budget_amount": None, "complete_the_look": False, "finishing_pieces": []})
    try:
        res = await _match_core(children, probe, user)
    except HTTPException as e:
        if e.status_code == 400 and "children" in str(e.detail):
            return {"brands": [], "names": [], "chart_reference": [], "no_children": True, "message": "Choose at least one child above to see which brands currently have sets that cover them."}
        raise
    counts: dict = {}
    for v in list(res.get("results") or []) + list(res.get("above_budget") or []):
        for b in _core_brands(v.get("items") or []):
            counts[b] = counts.get(b, 0) + 1
    targets = res.get("targets") or []
    sel = res.get("occasions") or []
    charts = await brand_readiness.ready_brands(user, "family_match", [t["id"] for t in targets], ",".join(sel), None, "prefer", [{"id": t["id"], "type": t.get("type"), "nickname": t.get("nickname")} for t in targets] if user is None else None)
    chart_names = set(charts.get("names") or [])
    brands = [{"name": b, "set_count": n, "label": f"{n} approved {'set covers' if n == 1 else 'sets cover'} this selection", "covers_all_children": True,
               "chart_reference": b in chart_names} for b, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))]
    who = ", ".join(t.get("nickname") or "child" for t in targets) or "the selected children"
    occ_txt = catalog_ingest.occasion_label(sel) or "this occasion"
    msg = None if brands else f"No brand currently has an approved set that covers {who} for {occ_txt}. The brand filter stays off until one does."
    return {"brands": brands, "names": [b["name"] for b in brands], "children": [{"id": t["id"], "nickname": t.get("nickname")} for t in targets], "occasions": sel,
            "chart_reference": sorted(chart_names - set(counts)), "chart_reference_note": "Size-chart reference coverage only — not product availability.", "message": msg}


@api.post("/match/brands")
async def match_brands(data: MatchInput, request: Request):
    """Brand choices for the matching filter = brands with approved live sets eligible for the current selection (not chart-only brands)."""
    user = await get_optional_user(request)
    if user:
        fam = await db.families.find_one({"user_id": str(user["_id"])})
        children = (fam or {}).get("children") or []
    else:
        children = [{"id": str(c["id"])[:40], "nickname": str(c.get("nickname") or c.get("type") or "Child")[:30], "type": c["type"], "brand_sizes": c.get("brand_sizes") or [], "fit_preference": c.get("fit_preference") or "regular", "guest": True}
                    for c in (data.guest_children or []) if isinstance(c, dict) and c.get("id") and c.get("type")][:8]
    return await _available_brands(children, data, user)


@api.post("/deals/{coll_id}/links")
async def get_deal_links(coll_id: str, user: dict = Depends(get_current_user)):
    if not has_premium_access(user):
        raise HTTPException(403, "Premium membership required to unlock purchase links")
    c = await db.collections.find_one({"id": coll_id})
    if not c or not _coll_live(c):
        raise HTTPException(404, "Collection not found")
    c = clean(c)
    pmap = await product_map()
    items = [pmap[i] for i in c.get("item_ids", []) if i in pmap]
    for it in items:
        if not it.get("sizes"):
            return {"complete": False, "message": "This set is no longer complete, offer another set"}
    links = [{
        "product_id": it["id"], "name": it["name"], "retailer": it.get("retailer"),
        "affiliate_url": it.get("affiliate_url"),
        "url": it.get("source_url") or it.get("original_url") or it.get("url"),
        "price": it.get("price"), "link_verified": bool(it.get("link_verified")),
    } for it in items]
    return {"complete": True, "links": links}


class ClickInput(BaseModel):
    product_id: str
    collection_id: Optional[str] = None
    retailer: Optional[str] = None


@api.post("/clicks")
async def track_click(data: ClickInput, user: dict = Depends(get_current_user)):
    await db.affiliate_clicks.insert_one({
        "id": str(uuid.uuid4()), "user_id": str(user["_id"]),
        "product_id": data.product_id, "collection_id": data.collection_id,
        "retailer": data.retailer, "clicked_at": now_iso(),
    })
    return {"ok": True}


def _subid_value(value: str, fallback: str, limit: int = 80) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.:-]+", "-", str(value or "").strip()).strip("-")[:limit]
    return cleaned or fallback


def _impact_click_target(base_url: str, click_id: str, surface: str, product_id: str) -> str:
    """Attach non-PII Impact Sub IDs to the exact partner tracking URL. subId1 is only a Siblingo click/referral id;
    internal database rows are required to connect it back to a signed-in shopper. No customer or child data is sent."""
    parts = urlparse(base_url)
    host = (parts.netloc or "").lower()
    query = parse_qsl(parts.query, keep_blank_values=True)
    if not parts.path.startswith("/c/") or not any(k.lower() == "intsrc" for k, _ in query):
        raise HTTPException(400, "Stored partner URL is not a valid Impact tracking link")
    if not (host.endswith("sjv.io") or host.endswith("impact.com") or host.endswith("evyy.net") or host.endswith("pxf.io") or host.endswith("ojrq.net")):
        raise HTTPException(400, "Stored partner URL is not on a recognized Impact tracking domain")
    blocked = {"subid1", "subid2", "subid3", "sharedid"}
    query = [(k, v) for k, v in query if k.lower() not in blocked]
    query.extend([
        ("subId1", click_id),
        ("subId2", _subid_value(surface, "catalog", 40)),
        ("subId3", _subid_value(product_id, "partner-product", 80)),
    ])
    return urlunparse(parts._replace(query=urlencode(query)))


@api.get("/partner-click/{product_id}")
async def partner_click(product_id: str, request: Request, size: Optional[str] = None, surface: str = "catalog", collection_id: Optional[str] = None,
                        user: Optional[dict] = Depends(get_optional_user)):
    """First-party outbound click for exact Impact partner products. It creates a pseudonymous referral id, stores the
    internal attribution facts Siblingo is allowed to keep, then redirects with only non-PII Impact Sub IDs."""
    await ratelimit.hit("partner_click_ip", ratelimit.client_ip(request), 120, 3600, "Too many store openings from this connection. Please try again later.")
    product = await db.products.find_one({"id": product_id, "approved": True, "hidden": {"$ne": True}, "is_test": {"$ne": True}, "test_only": {"$ne": True},
                                         "image_approved": True, "price_verified": True, "link_verified": True,
                                         "status": {"$nin": ["draft", "archived", "rejected"]}, "review_status": {"$ne": "rejected"}})
    if not product or product.get("affiliate_network") != "Impact":
        raise HTTPException(404, "Partner product not found")
    variants = product.get("variants") or []
    def partner_variant_available(v):
        if "available" in v:
            return v.get("available") is True
        return v.get("availability") == "in_stock"
    wanted = str(size or "").strip().casefold()
    selected = None
    if wanted:
        selected = next((v for v in variants if str(v.get("size") or "").strip().casefold() == wanted), None)
        if not selected:
            raise HTTPException(404, "Exact partner size not found")
        if not partner_variant_available(selected):
            raise HTTPException(409, "Exact partner size is not available")
    elif len(variants) == 1:
        selected = variants[0]
        if not partner_variant_available(selected):
            raise HTTPException(409, "Exact partner size is not available")
    else:
        selected = next((v for v in variants if v.get("sku") == product.get("sku") and partner_variant_available(v)), None) or next((v for v in variants if partner_variant_available(v)), None)
        if variants and not selected:
            raise HTTPException(409, "No exact partner size is currently available")
    target = (selected or {}).get("affiliate_url") or product.get("affiliate_url")
    if not target:
        raise HTTPException(404, "Exact partner tracking link unavailable")
    click_id = f"pc{uuid.uuid4().hex[:24]}"
    session_id = request.cookies.get("siblingo_partner_session") or ""
    if not re.fullmatch(r"ps[A-Za-z0-9]{16,40}", session_id):
        session_id = f"ps{secrets.token_hex(12)}"
    final_target = _impact_click_target(target, click_id, surface, product_id)
    await db.affiliate_clicks.insert_one({
        "id": click_id, "attribution_kind": "impact_partner_click", "product_id": product_id,
        "retailer": product.get("retailer") or product.get("merchant") or "PatPat", "affiliate_network": "Impact",
        "size": (selected or {}).get("size") or size or "", "sku": (selected or {}).get("sku") or product.get("sku") or "",
        "surface": _subid_value(surface, "catalog", 40), "collection_id": collection_id or "", "partner_session_id": session_id,
        "user_id": str(user["_id"]) if user else "", "signed_in": bool(user),
        "target_url": final_target, "canonical_url": product.get("canonical_url") or product.get("source_url") or "",
        "clicked_at": now_iso(), "created_at": now_iso(),
    })
    redirect = RedirectResponse(url=final_target, status_code=302)
    redirect.set_cookie("siblingo_partner_session", session_id, max_age=30 * 24 * 3600, httponly=True, secure=True, samesite="lax")
    return redirect


@api.post("/partner-session/claim")
async def claim_partner_session(request: Request, user: dict = Depends(get_current_user)):
    """Attach the browser's pseudonymous partner-click session to the now-signed-in account. This stays internal;
    merchants still receive only the non-PII click id in subId1."""
    session_id = request.cookies.get("siblingo_partner_session") or ""
    if not re.fullmatch(r"ps[A-Za-z0-9]{16,40}", session_id):
        return {"ok": True, "claimed": 0}
    result = await db.affiliate_clicks.update_many(
        {"attribution_kind": "impact_partner_click", "partner_session_id": session_id, "user_id": ""},
        {"$set": {"user_id": str(user["_id"]), "signed_in": True, "claimed_at": now_iso()}},
    )
    return {"ok": True, "claimed": result.modified_count}


class DealViewInput(BaseModel):
    member: bool = False


@api.post("/deals/{deal_id}/view")
async def track_deal_view(deal_id: str, data: DealViewInput, request: Request):
    """Record an INTERNAL SIBLINGO deal-detail view — distinct from an external retailer click.
    Privacy: stores only the deal id, its partner owner, a coarse member/guest flag and a timestamp.
    Never stores child identities, measurements, family composition or search criteria.
    A short per-IP+deal throttle prevents refresh inflation of the metric."""
    d = await _resolve_shared_deal(deal_id)
    if not d:
        return {"ok": False}
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else "")
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    if ip:
        recent = await db.deal_views.find_one({"deal_id": deal_id, "ip": ip, "viewed_at": {"$gte": cutoff}})
        if recent:
            return {"ok": True, "throttled": True}
    await db.deal_views.insert_one({
        "id": str(uuid.uuid4()), "deal_id": deal_id,
        "posted_by": d.get("posted_by") or "", "kind": d.get("kind") or "",
        "viewer": "member" if data.member else "guest", "ip": ip, "viewed_at": now_iso(),
    })
    return {"ok": True}


# ---------------- Sales ----------------
class SalesFilters:
    def __init__(
        self,
        category: Optional[str] = None, store: Optional[str] = None,
        brand: Optional[str] = None, location: Optional[str] = None,
        min_off: Optional[int] = None, validity: Optional[str] = None,
        q: Optional[str] = None, department: Optional[str] = None,
        area: Optional[str] = None, community: Optional[str] = None,
        giveaway: Optional[bool] = None,
    ):
        self.category = category
        self.store = store
        self.brand = brand
        self.location = location
        self.min_off = min_off
        self.validity = validity
        self.q = q
        self.department = department
        self.area = area
        self.community = community
        self.giveaway = giveaway


def _csv(value: Optional[str]) -> list:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def _pipes(value: Optional[str]) -> list:
    """Split a pipe-delimited list — used for communities whose names contain commas."""
    return [v.strip() for v in (value or "").split("|") if v.strip()]


_STREET_TOKENS = {
    "rd", "road", "ave", "avenue", "av", "st", "street", "blvd", "boulevard",
    "dr", "drive", "ln", "lane", "ct", "court", "pl", "place", "way", "ter",
    "hwy", "highway", "pkwy", "parkway", "ste", "suite", "apt", "unit", "fl", "floor",
}


def _is_real_community(name) -> bool:
    """True only for genuine community names (e.g. 'Monsey, NY'), filtering out
    stray addresses like '6 N. Airmont Rd.' that leaked into the community field."""
    if not name or not isinstance(name, str):
        return False
    name = name.strip()
    if not name or len(name) > 40:
        return False
    if name in COMMUNITIES:
        return True
    if any(ch.isdigit() for ch in name) or "#" in name:
        return False
    tokens = re.split(r"[\s,.]+", name.lower())
    if any(t in _STREET_TOKENS for t in tokens):
        return False
    return True


def _giveaway_scope(f: "SalesFilters") -> dict:
    if f.giveaway:
        return {"is_giveaway": True}
    scope = {"is_giveaway": {"$ne": True}}
    if f.department and f.department != "all":
        scope["department"] = f.department
    return scope


def _sales_query_from(f: "SalesFilters") -> dict:
    query: dict = {"status": "approved", "is_affiliate": {"$ne": True},
                   "available": {"$ne": False}, **_giveaway_scope(f)}
    if f.category and f.category != "all":
        query["category"] = f.category
    for field, values in (("area", _csv(f.area)), ("community", _pipes(f.community))):
        if values:
            query[field] = {"$in": values}
    for field in ("store", "brand"):
        if getattr(f, field):
            query[field] = getattr(f, field)
    if f.location:
        query["location"] = {"$regex": f.location, "$options": "i"}
    if f.min_off:
        query["percent_off"] = {"$gte": f.min_off}
    if f.q:
        query["$or"] = [{fld: {"$regex": f.q, "$options": "i"}} for fld in ("title", "store", "brand")]
    return query


@api.get("/sales")
async def list_sales(f: SalesFilters = Depends()):
    sales = await db.sales.find(_sales_query_from(f)).to_list(500)
    today = datetime.now(timezone.utc).date().isoformat()
    return [c for c in (clean(s) for s in sales) if _passes_validity(c, f.validity, today)]


@api.get("/sales/filters/options")
async def sale_filter_options():
    sales = await db.sales.find({"status": "approved", "is_affiliate": {"$ne": True}}).to_list(500)
    cats, stores, brands, areas, comms = set(), set(), set(), set(), set()
    for s in sales:
        if s.get("category"):
            cats.add(s["category"])
        if s.get("store"):
            stores.add(s["store"])
        if s.get("brand"):
            brands.add(s["brand"])
        if s.get("area"):
            areas.add(s["area"])
        if _is_real_community(s.get("community")):
            comms.add(s["community"].strip())
    return {"categories": sorted(cats), "stores": sorted(stores), "brands": sorted(brands),
            "areas": sorted(areas), "communities": sorted(comms)}


@api.get("/sales/{sale_id}")
async def get_sale(sale_id: str):
    s = await db.sales.find_one({"id": sale_id})
    if not s:
        raise HTTPException(404, "Sale not found")
    return clean(s)


# ---------------- Marketplace (all local sales, any department) ----------------
DEPARTMENTS = ["clothing", "groceries", "furniture", "appliances", "electronics",
               "baby", "housewares", "judaica", "gifts", "services"]
COMMUNITIES = ["Monsey, NY", "Lakewood, NJ", "Boro Park, NY", "Williamsburg, NY",
               "Monroe, NY", "Passaic, NJ"]

# Keyword -> canonical community, used to auto-tag a Gmail edition from its subject/body when
# the email wasn't filed in a community subfolder. Multi-word keys first so they win.
_COMMUNITY_KEYWORDS = [
    ("borough park", "Boro Park, NY"),
    ("boro park", "Boro Park, NY"),
    ("boropark", "Boro Park, NY"),
    ("kiryas joel", "Monroe, NY"),
    ("williamsburg", "Williamsburg, NY"),
    ("lakewood", "Lakewood, NJ"),
    ("passaic", "Passaic, NJ"),
    ("monsey", "Monsey, NY"),
    ("monroe", "Monroe, NY"),
]


def _detect_community_from_text(*texts) -> str:
    """Return the canonical community name mentioned in the given text(s), or ''.
    Used to tag a Gmail sale edition by the community named in its subject/body."""
    blob = " ".join(t for t in texts if t and isinstance(t, str)).lower()
    if not blob:
        return ""
    for kw, canonical in _COMMUNITY_KEYWORDS:
        if re.search(r"\b" + re.escape(kw) + r"\b", blob):
            return canonical
    return ""


def _resolve_gmail_community(area: str, subject: str, body: str):
    """Decide a Gmail edition's community and record WHERE it came from.
    Returns (community, source) where source is 'folder' | 'subject' | 'body' | 'default'.
    Priority: the community subfolder it was filed in, then the subject line, then the body."""
    c = _detect_community_from_text(area)
    if c:
        return c, "folder"
    if _is_real_community(area):
        return area, "folder"
    c = _detect_community_from_text(subject)
    if c:
        return c, "subject"
    c = _detect_community_from_text(body)
    if c:
        return c, "body"
    return "", "default"




@api.get("/marketplace/options")
async def marketplace_options():
    sales = await db.sales.find({"status": "approved"}).to_list(1000)
    depts = set(DEPARTMENTS)
    comms = set(COMMUNITIES)
    for s in sales:
        if s.get("department"):
            depts.add(s["department"])
        if _is_real_community(s.get("community")):
            comms.add(s["community"].strip())
    return {"departments": sorted(depts), "communities": sorted(comms)}


@api.get("/marketplace/sales")
async def marketplace_sales(
    q: Optional[str] = None, department: Optional[str] = None,
    community: Optional[str] = None, min_off: Optional[int] = None,
    max_price: Optional[float] = None, sort: Optional[str] = "recent",
):
    query = _build_sales_query({"department": department,
                                "communities": _pipes(community),
                                "min_off": min_off, "max_price": max_price, "q": q})
    sales = [clean(s) for s in await db.sales.find(query).to_list(500)]
    return _sort_sales(sales, sort)


# ---------------- Public "Latest Deals" showcase (no login required) ----------------
# Sample product deals shown to every visitor. Links are live retailer search pages;
# swap `url` with exact product URLs when provided. Images stay strictly human-free.
def _showcase(sid, store, title, category, dept, price, was, sizes, url, image):
    return {
        "id": sid, "store": store, "title": title, "category": category,
        "department": dept, "price": price, "was": was,
        "price_note": f"${price:.2f}" + (f" · was ${was:.2f}" if was else ""),
        "sizes": sizes, "url": url, "image": image,
    }


_SD_IMG = "https://static.prod-images.emergentagent.com/jobs/0f0a4054-f73a-400c-ade1-acddbcf0f487/images"
SHOWCASE_DEALS = [
    _showcase("sd-1", "Old Navy", "Boys' Built-In Flex Oxford Shirt", "Boys' Clothing", "clothing",
              12.99, 24.99, "XS–XXL (4–16)", "https://oldnavy.gap.com/browse/search.do?searchText=boys+oxford+shirt",
              f"{_SD_IMG}/24e57990b705464bbd1efcfc55801a40002955d7aeb33fd959b1aa224d8bf797.jpeg"),
    _showcase("sd-2", "The Children's Place", "Girls' Pleated Uniform Dress", "Girls' Clothing", "clothing",
              19.99, 34.95, "4–16", "https://www.childrensplace.com/us/search/girls-uniform-dress",
              f"{_SD_IMG}/e3ffbf5924d0eda377a1125535b53214a9af80b7b79b9d82c5a6641d55bc3cda.jpeg"),
    _showcase("sd-3", "Target", "Kids' Everyday Sneakers (Cat & Jack)", "Kids' Shoes", "clothing",
              24.99, 0, "10 Toddler – 6 Youth", "https://www.target.com/s?searchTerm=cat+and+jack+kids+sneakers",
              f"{_SD_IMG}/d7306ec6dd5b2110506748c6c40968cd72f8d21f15522854f7f9e4f1011ce290.jpeg"),
    _showcase("sd-4", "Old Navy", "Kids' Water-Resistant Puffer Jacket", "Outerwear", "clothing",
              34.99, 49.99, "XS–XXL", "https://oldnavy.gap.com/browse/search.do?searchText=kids+puffer+jacket",
              f"{_SD_IMG}/8dd712567767c4729f32b2b83ecd882fbb0c62285e0ef01bc7e1bdc3142e95d8.jpeg"),
    _showcase("sd-5", "Walmart", "Kids' 16\" School Backpack", "School & Gifts", "gifts",
              16.99, 22.00, "One size", "https://www.walmart.com/search?q=kids+backpack",
              f"{_SD_IMG}/d64d7a33557574141426fc6dc930dce6a146dd5a34d3a25ac3b9ae820eae72a0.jpeg"),
    _showcase("sd-6", "Amazon", "Wooden Building Blocks — 100-Piece Set", "Toys", "toys",
              29.99, 39.99, "", "https://www.amazon.com/s?k=wooden+building+blocks+100+piece",
              f"{_SD_IMG}/bce1fa0a32aaa6b0168db645e296fd4fca82c1c28cc1acf5c6fb2ab1f036c9aa.jpeg"),
    _showcase("sd-7", "Amazon", "Kids' Wireless Bluetooth Headphones", "Electronics", "electronics",
              24.99, 34.99, "", "https://www.amazon.com/s?k=kids+wireless+headphones",
              f"{_SD_IMG}/67bb69713b0a3a232c75a8b3a62b333b97abe490c53097e5583c740051f13edf.jpeg"),
    _showcase("sd-8", "Walmart", "7\" Kids Tablet 32GB", "Electronics", "electronics",
              59.99, 79.00, "", "https://www.walmart.com/search?q=kids+tablet+32gb",
              f"{_SD_IMG}/1a761b93f1e2b26c1259003778365d92c616fd7b94f31e71b3696bbdc4074581.jpeg"),
    _showcase("sd-9", "Target", "10-Piece Nonstick Cookware Set", "Housewares", "housewares",
              49.99, 69.99, "", "https://www.target.com/s?searchTerm=nonstick+cookware+set",
              f"{_SD_IMG}/3d5c52b492a18d7ece7dd5ec62fdd90697be1ae0eead975a0b3402fb7637aedc.jpeg"),
    _showcase("sd-10", "Amazon", "Lightweight Compact Baby Stroller", "Baby", "baby",
              89.99, 119.99, "", "https://www.amazon.com/s?k=lightweight+baby+stroller",
              f"{_SD_IMG}/c251a81a3172326f600dc0c480fbec52331e25c9aa609b09aa10339b27ef890c.jpeg"),
    _showcase("sd-11", "Target", "Family Game Night Board Game Bundle", "Toys", "toys",
              24.99, 0, "", "https://www.target.com/s?searchTerm=family+board+game",
              f"{_SD_IMG}/5697fe93acf6c194da623777dfaf9f126a09b677a635f5c5eceace018e4b2662.jpeg"),
    _showcase("sd-12", "Amazon", "Insulated Water Bottle — 2-Pack", "Housewares", "housewares",
              18.99, 26.99, "", "https://www.amazon.com/s?k=insulated+water+bottle+2+pack",
              f"{_SD_IMG}/6e87ed07d336184bca36d4849894951022e518caff356d0a2656d260ae30df74.jpeg"),
]


async def _get_showcase_deals(dept: str = "") -> list:
    """Admin-managed 'Latest Deals' showcase, stored in DB (starts empty)."""
    q = {"department": dept} if dept else {}
    docs = await db.showcase_deals.find(q).sort("created_at", -1).to_list(100)
    return [{k: v for k, v in d.items() if k != "_id"} for d in docs]


@api.get("/public-deals")
async def public_deals():
    """Public curated Family Sets — the SAME approved, complete, non-test collections returned by
    GET /collections, served WITHOUT authentication so the signed-out storefront and every public
    endpoint expose one identical approved catalog (no second/showcase source). Personalized per-child
    coverage is only added for signed-in visitors on /collections."""
    colls = await db.collections.find({"approved": {"$ne": False}, **NOT_TEST, **LIVE_COLLECTION}).to_list(1000)
    pmap = await product_map()
    out = []
    for c in colls:
        if _is_test_collection(c) or not _coll_live(c) or c.get("content_approved") is not True:
            continue
        view = await build_deal_view(c, pmap, [])
        if not view["complete"]:
            continue
        out.append(public_sanitize(view))
    return out


@api.get("/deals/item/{deal_id}")
async def get_deal_item(deal_id: str):
    """Public single-deal lookup for shareable /deal/:id pages. Resolves showcase, affiliate and
    collection deals. The actual purchase link stays behind the paywall (opened via /deals/check)."""
    d = await _resolve_shared_deal(deal_id)
    if not d:
        raise HTTPException(404, "Deal not found")
    return d


async def _resolve_shared_deal(deal_id: str) -> Optional[dict]:
    s = await db.showcase_deals.find_one({"id": deal_id}) if SALES_DIVISION_ENABLED else None  # legacy showcase = sales division only
    if s:
        d = clean(s); d["kind"] = "showcase"; return d
    a = await db.sales.find_one({"id": deal_id, "is_affiliate": True, "status": "approved"})
    if a:
        d = clean(a); d["kind"] = "affiliate"; return d
    # Any other approved sale (e.g. a deal an alert points to) is still a valid collection page.
    ns = await db.sales.find_one({"id": deal_id, "status": "approved"})
    if ns:
        d = clean(ns); d["kind"] = "affiliate" if ns.get("is_affiliate") else "sale"; return d
    c = await db.collections.find_one({"id": deal_id})
    if not c or not _coll_live(c):
        u = await collections_archive.unavailable_view(deal_id)  # saved links keep an honest 'unavailable' state (also after manual deletion)
        if u or not c:
            return u
        return None  # hidden/draft/deleted but never archived: nothing public to show
    if c and not _is_test_collection(c) and c.get("content_approved") is True:
        pmap = await product_map()
        view = await build_deal_view(c, pmap, [])  # same truthful counts/totals/chart coverage as the card
        d = public_sanitize(view); d["kind"] = "collection"
        return d
    return None


@api.get("/share/{deal_id}")
async def share_deal_preview(deal_id: str, request: Request):
    """Server-rendered page with Open Graph / Twitter meta tags so WhatsApp, iMessage, etc. show the
    deal's image + title in link previews (crawlers don't run JS). Real users are redirected to the
    SIBLINGO deal page."""
    import html as _html
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    origin = f"{proto}://{host.split(',')[0].strip()}"
    deal_url = f"{origin}/deal/{deal_id}"

    d = await _resolve_shared_deal(deal_id)
    if d:
        title = d.get("name") if d.get("kind") == "collection" else d.get("title")
        title = title or "A family set on SIBLINGO"
        if d.get("unavailable"):
            title = f"{title} — no longer available"
        store = d.get("store") or d.get("partner_name") or ""
        image = d.get("image") or ""
        if not image and d.get("items"):
            image = (d["items"][0] or {}).get("image", "")
        price = d.get("family_total") if d.get("kind") == "collection" else d.get("price")
        desc_bits = []
        if store:
            desc_bits.append(store)
        if price:
            desc_bits.append(f"${float(price):.2f}")
        desc_bits.append("Family clothing matched & ready on SIBLINGO.")
        description = " · ".join(desc_bits)
    else:
        title, image, description = "SIBLINGO", "", "Dressed. Matched. Done."

    t, dsc = _html.escape(title), _html.escape(description)
    og_image = f'<meta property="og:image" content="{_html.escape(image)}"/><meta name="twitter:image" content="{_html.escape(image)}"/>' if image else ""
    card = "summary_large_image" if image else "summary"
    body = (
        f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"/>"
        f"<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"/>"
        f"<title>{t} · SIBLINGO</title>"
        f"<meta name=\"description\" content=\"{dsc}\"/>"
        f"<meta property=\"og:type\" content=\"product\"/>"
        f"<meta property=\"og:site_name\" content=\"SIBLINGO\"/>"
        f"<meta property=\"og:title\" content=\"{t}\"/>"
        f"<meta property=\"og:description\" content=\"{dsc}\"/>"
        f"<meta property=\"og:url\" content=\"{_html.escape(deal_url)}\"/>"
        f"{og_image}"
        f"<meta name=\"twitter:card\" content=\"{card}\"/>"
        f"<meta name=\"twitter:title\" content=\"{t}\"/>"
        f"<meta name=\"twitter:description\" content=\"{dsc}\"/>"
        f"<meta http-equiv=\"refresh\" content=\"0; url={_html.escape(deal_url)}\"/>"
        f"<link rel=\"canonical\" href=\"{_html.escape(deal_url)}\"/></head>"
        f"<body style=\"font-family:sans-serif;text-align:center;padding:3rem;color:#2b2b2b\">"
        f"<p>Taking you to the deal…</p>"
        f"<p><a href=\"{_html.escape(deal_url)}\">Continue to SIBLINGO</a></p>"
        f"<script>window.location.replace({json.dumps(deal_url)});</script>"
        f"</body></html>"
    )
    return HTMLResponse(content=body)


class ShowcaseDealInput(BaseModel):
    store: str = ""
    title: str
    category: str = ""
    department: str = "mixed"
    price: float = 0
    was: float = 0
    sizes: str = ""
    url: str
    image: str = ""


@api.get("/admin/showcase-deals")
async def admin_list_showcase(admin: dict = Depends(require_admin)):
    return await _get_showcase_deals()


@api.post("/admin/showcase-deals")
async def admin_add_showcase(data: ShowcaseDealInput, admin: dict = Depends(require_admin)):
    if not data.title.strip() or not data.url.strip().startswith("http"):
        raise HTTPException(400, "A title and a full product link (http…) are required.")
    dept = _dept_of({"department": data.department})
    price, was = float(data.price or 0), float(data.was or 0)
    doc = {
        "id": str(uuid.uuid4()), "store": data.store.strip() or "Store", "title": data.title.strip(),
        "category": data.category.strip() or dept.title(), "department": dept,
        "price": price, "was": was,
        "price_note": (f"${price:.2f}" if price else "") + (f" · was ${was:.2f}" if was else ""),
        "sizes": data.sizes.strip(), "url": data.url.strip(),
        "image": data.image.strip() or DEPT_IMG.get(dept, DEPT_IMG["mixed"]),
        "created_at": now_iso(),
    }
    await db.showcase_deals.insert_one(dict(doc))
    await log_admin("add_showcase_deal", doc["id"], admin)
    return {"ok": True, "deal": {k: v for k, v in doc.items()}}


@api.delete("/admin/showcase-deals/{did}")
async def admin_del_showcase(did: str, admin: dict = Depends(require_admin)):
    await db.showcase_deals.delete_one({"id": did})
    await log_admin("delete_showcase_deal", did, admin)
    return {"ok": True}



# ---------------- Deal availability checking ----------------
_OOS_PHRASES = [
    "currently unavailable", "out of stock", "no longer available", "sold out",
    "item is unavailable", "product not found", "page not found", "this item is not available",
    "temporarily out of stock", "not available in your area", "no longer sold",
]
_BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


async def _check_url_available(url: str) -> str:
    """Return 'available', 'unavailable', or 'unknown' (transient/blocked) for a product URL.
    Definitive 404/410 or clear out-of-stock text => unavailable. Timeouts/blocks => unknown."""
    if not url or not url.startswith("http"):
        return "unknown"
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=10, headers=_BROWSER_HEADERS) as cx:
            r = await cx.get(url)
    except Exception:
        return "unknown"
    if r.status_code in (404, 410):
        return "unavailable"
    if r.status_code >= 400:
        return "unknown"  # 403/429/5xx are usually bot-blocks, not a gone product
    text = (r.text or "")[:250000].lower()
    if any(p in text for p in _OOS_PHRASES):
        return "unavailable"
    return "available"


def _fmt_similar(s: dict) -> dict:
    """Shape a DB sale into the same card format the frontend uses for public deals."""
    url = s.get("affiliate_url") or s.get("original_url") or ""
    return {
        "id": s.get("id"), "store": s.get("store", ""), "title": s.get("title", ""),
        "category": s.get("category") or s.get("department") or "", "department": _dept_of(s),
        "price": s.get("price") or 0, "was": 0, "sizes": "",
        "image": s.get("image") or DEPT_IMG.get(_dept_of(s), DEPT_IMG["mixed"]),
        "url": url, "open_url": f"/go/{s.get('id')}" if s.get("is_affiliate") else url,
    }


async def _similar_deals(department: str, exclude_id: str, limit: int = 4) -> list:
    """Similar deals for the 'no longer available' fallback. Only deals that actually have a
    product link are suggested (live partner deals first, then curated showcase deals)."""
    dept = (department or "").lower()
    has_url = {"$or": [{"original_url": {"$nin": ["", None]}}, {"affiliate_url": {"$nin": ["", None]}}]}
    q = {"status": "approved", "available": {"$ne": False}, "id": {"$ne": exclude_id},
         "image_review.status": {"$nin": ["flagged", "review_error"]}, **has_url}
    if dept:
        q["department"] = dept
    docs = await db.sales.find(q).sort("created_at", -1).to_list(limit)
    if len(docs) < limit and dept:  # widen beyond the department if too few
        wide = {"status": "approved", "available": {"$ne": False}, "id": {"$ne": exclude_id},
                "image_review.status": {"$nin": ["flagged", "review_error"]}, **has_url}
        more = await db.sales.find(wide).sort("created_at", -1).to_list(limit)
        seen = {d["id"] for d in docs}
        docs += [m for m in more if m["id"] not in seen][: limit - len(docs)]
    out = [_fmt_similar(d) for d in docs]
    if len(out) < limit:  # fall back to curated showcase deals (always have live links)
        pool = [d for d in SHOWCASE_DEALS if d["id"] != exclude_id and (not dept or d["department"] == dept)]
        if len(pool) < limit:
            pool += [d for d in SHOWCASE_DEALS if d["id"] != exclude_id and d not in pool]
        seen = {o["id"] for o in out}
        for d in pool:
            if len(out) >= limit:
                break
            if d["id"] not in seen:
                out.append({**d, "open_url": d["url"]})
    return out[:limit]


class AvailabilityCheck(BaseModel):
    url: str
    id: str = ""
    department: str = ""


@api.post("/deals/check")
async def check_deal_availability(payload: AvailabilityCheck, user: dict = Depends(get_current_user)):
    """Real-time availability check run before redirecting a shopper to the store.
    Paywall: only members with full access (paid / trial / comp / admin) may reveal product links."""
    if not has_premium_access(user):
        raise HTTPException(403, "Premium membership required to open deals")
    status = await _check_url_available(payload.url)
    if payload.id:  # keep the DB record fresh when we can identify the deal
        upd = {"last_availability_check": now_iso(), "availability_status": status}
        if status in ("available", "unavailable"):
            upd["available"] = (status == "available")
        await db.sales.update_one({"id": payload.id}, {"$set": upd})
    available = status != "unavailable"  # 'unknown' still lets the shopper through
    result = {"available": available, "status": status}
    if not available:
        result["similar"] = await _similar_deals(payload.department, payload.id)
    return result


async def availability_loop():
    """Once a day, verify every approved deal that has a product URL and hide dead ones."""
    await asyncio.sleep(90)
    while True:
        try:
            cursor = db.sales.find({"status": "approved",
                                    "$or": [{"original_url": {"$nin": ["", None]}},
                                            {"affiliate_url": {"$nin": ["", None]}}]})
            checked = hidden = restored = 0
            async for s in cursor:
                url = s.get("affiliate_url") or s.get("original_url") or ""
                status = await _check_url_available(url)
                upd = {"last_availability_check": now_iso(), "availability_status": status}
                if status == "unavailable" and s.get("available") is not False:
                    upd["available"] = False
                    hidden += 1
                elif status == "available" and s.get("available") is False:
                    upd["available"] = True
                    restored += 1
                await db.sales.update_one({"id": s["id"]}, {"$set": upd})
                checked += 1
                await asyncio.sleep(0.5)  # be gentle on retailers
            logger.info("availability_loop: checked=%s hidden=%s restored=%s", checked, hidden, restored)
        except Exception:
            logger.exception("availability_loop error")
        await asyncio.sleep(86400)  # once per day



# ---------------- Contact form ----------------
class ContactMessage(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    message: str = Field(min_length=1, max_length=4000)


@api.post("/contact")
async def submit_contact(m: ContactMessage, request: Request):
    """Stores the message (always) and forwards it to CONTACT_INBOX via Resend when configured. The response says only
    what actually happened: received (stored, readable in Admin → Contact inbox) and whether forwarding was accepted.
    Rate-limited per connection and globally so automated submissions cannot drain the shared daily email quota."""
    await ratelimit.hit("contact_ip", ratelimit.client_ip(request), 5, 3600, "Too many messages from this connection. Please try again in an hour or email us directly.")
    await ratelimit.hit("contact_global", "all", 40, 86400, "Our contact form has reached today's limit. Please email us directly.")
    doc = {
        "id": str(uuid.uuid4()), "name": m.name.strip(), "email": m.email.strip(),
        "message": m.message.strip(), "created_at": now_iso(), "read_at": None,
    }
    await db.contact_messages.insert_one(dict(doc))  # stored FIRST — forwarding can never lose a message
    rec = await email_service.send("contact_forward", email_service.settings()["contact_inbox"], f"SIBLINGO contact form — {doc['name']}",
                                   text=f"From: {doc['name']} <{doc['email']}>\nReceived: {doc['created_at']}\n\n{doc['message']}",
                                   reply_to=doc["email"], dedupe_key=f"contact:{doc['id']}", meta={"contact_id": doc["id"]})
    doc["delivery"] = email_service.public_delivery(rec)
    await db.contact_messages.update_one({"id": doc["id"]}, {"$set": {"delivery": doc["delivery"]}})
    return {"ok": True, "received": True, "forwarded": doc["delivery"]["status"] == "accepted"}


@api.get("/admin/contact-messages")
async def admin_contact_messages(limit: int = 100, admin: dict = Depends(require_admin)):
    docs = await db.contact_messages.find({}, {"_id": 0}).sort("created_at", -1).to_list(min(limit, 500))
    return {"messages": docs, "unread": sum(1 for d in docs if not d.get("read_at"))}


@api.post("/admin/contact-messages/{mid}/read")
async def admin_contact_read(mid: str, admin: dict = Depends(require_admin)):
    r = await db.contact_messages.update_one({"id": mid}, {"$set": {"read_at": now_iso()}})
    if not r.matched_count:
        raise HTTPException(404, "Message not found")
    return {"ok": True}



# ---------------- Saved Searches + Alerts ----------------
class SavedSearchInput(BaseModel):
    name: str = ""
    filters: dict = {}
    watch_days: Optional[int] = 30      # bounded watch window in days (ignored if end_at/indefinite)
    end_at: Optional[str] = None        # explicit end date (YYYY-MM-DD) — "Choose an end date"
    indefinite: bool = False            # "Until I stop it"
    tz: str = "UTC"
    kind: str = "sales"  # "sales" | "match_builder"
    email_alerts: Optional[bool] = None      # explicit per-search choice; omitted uses the account default
    sms_alerts: bool = False             # explicit per-search daily SMS digest opt-in


class SavedSearchUpdate(BaseModel):
    name: Optional[str] = None
    filters: Optional[dict] = None
    active: Optional[bool] = None
    # Duration changes (Edit / Restart / Extend). Presence of any recomputes expires_at.
    watch_days: Optional[int] = None
    end_at: Optional[str] = None
    indefinite: Optional[bool] = None
    tz: Optional[str] = None
    restart: Optional[bool] = None      # reactivate an expired/paused search from "now"


def _search_occasions(f: dict) -> list:
    """Occasions a saved search asks for (legacy single `occasion` reads as one-item list)."""
    return catalog_ingest.parse_occasions((f or {}).get("occasions") or (f or {}).get("occasion") or "")[0]


def _search_signature(kind: str, filters: dict) -> str:
    """Stable fingerprint of a saved search so we can prevent accidental duplicates."""
    f = filters or {}
    if kind == "match_builder":
        key = {
            "whom": f.get("whom"),
            "child_ids": sorted(f.get("child_ids") or []) if f.get("whom") == "pick" else [],
            "occasion": ",".join(sorted(catalog_ingest.parse_occasions(f.get("occasions") or f.get("occasion") or "")[0])),
            "season": f.get("season") or "all_seasons",
            "sleepwear_style": f.get("sleepwear_style") or "",
            # Canonicalize legacy labels and insignificant defaults so semantically identical
            # searches cannot accumulate as duplicate active Ding Me rows.
            "match_type": ("exact_match" if str(f.get("match_type") or "").lower() in ("exact", "exact_match") else "coordinating"),
            "specific_brand": bool(f.get("specific_brand")),
            "brands": sorted(f.get("brands") or []),
            "brand_mode": f.get("brand_mode") or "prefer",
            "color_relationship": bool(f.get("color_relationship")),
            "colors": sorted([str(c).lower() for c in (f.get("colors") or [])]),
            "complete_the_look": bool(f.get("complete_the_look")),
            "finishing_pieces": sorted(f.get("finishing_pieces") or []),
            "budget_type": ("" if f.get("budget_amount") in (None, "") else ("family" if f.get("budget_type") in (None, "", "total", "family") else "per_child")),
            "budget_amount": f.get("budget_amount") or None,
            "watch_collection_id": f.get("watch_collection_id") or "",
            "sizes": sorted(f.get("sizes") or []),
            "retailers": sorted([str(r).lower() for r in (f.get("retailers") or [])]),
        }
    else:
        key = f
    return kind + "|" + json.dumps(key, sort_keys=True, default=str)


def _parse_iso(s: str):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def _compute_expiry(start: datetime, watch_days, end_at, indefinite):
    """Return (expires_at_iso | None, duration_label). None expiry == 'Until you stop it'."""
    if indefinite:
        return None, "Until you stop it"
    if end_at:
        d = _parse_iso(end_at) or _parse_iso(f"{end_at}T23:59:59+00:00")
        if d:
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
            return d.isoformat(), "Custom end date"
    days = 30
    try:
        days = int(watch_days) if watch_days else 30
    except (TypeError, ValueError):
        days = 30
    days = min(max(days, 1), 3650)
    return (start + timedelta(days=days)).isoformat(), f"{days} days"


def _search_is_live(s: dict) -> bool:
    """A saved search generates alerts only while active and not past its expiry."""
    if not s.get("active", True):
        return False
    if s.get("status") == "expired":
        return False
    exp = _parse_iso(s.get("expires_at"))
    if exp is None:
        return True  # indefinite
    now = datetime.now(timezone.utc)
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    return now <= exp


async def _expire_if_due(s: dict) -> dict:
    """Lazily mark a bounded search Expired once past its end date (never deletes it)."""
    if s.get("status") == "expired":
        return s
    exp = _parse_iso(s.get("expires_at"))
    if exp is None:
        return s
    now = datetime.now(timezone.utc)
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if now > exp:
        await db.saved_searches.update_one({"id": s["id"]}, {"$set": {"status": "expired", "active": False}})
        s["status"] = "expired"
        s["active"] = False
    return s


def _saved_search_public(s: dict) -> dict:
    """Serialize a saved search with human-friendly duration/expiry fields for the UI."""
    d = clean(s)
    d["email_alerts"] = bool(d.pop(email_service.SIBLINGO_SEARCH_OPT_IN, False))
    d["sms_alerts"] = bool(d.pop(sms_service.SIBLINGO_SMS_OPT_IN, False))
    exp = _parse_iso(s.get("expires_at"))
    # Legacy docs created before duration fields: derive an end date from created_at + watch_days
    # so they aren't mislabeled as "Until you stop it".
    if exp is None and not s.get("indefinite") and s.get("watch_days"):
        base = _parse_iso(s.get("start_at")) or _parse_iso(s.get("created_at"))
        if base:
            if base.tzinfo is None:
                base = base.replace(tzinfo=timezone.utc)
            exp = base + timedelta(days=int(s.get("watch_days")))
    if s.get("indefinite") or exp is None:
        d["duration_label"] = "Until you stop it"
        d["days_remaining"] = None
        d["end_date_display"] = None
    else:
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        remaining = (exp - now).days
        d["days_remaining"] = max(remaining, 0)
        d["end_date_display"] = exp.strftime("%B %-d, %Y")
        d["duration_label"] = d.get("duration_label") or f"Through {d['end_date_display']}"
    d["status"] = s.get("status") or "active"
    return d


@api.get("/saved-searches")
async def get_saved_searches(user: dict = Depends(get_current_user)):
    items = await db.saved_searches.find({"user_id": str(user["_id"])}).sort("created_at", -1).to_list(200)
    out = []
    for i in items:
        i = await _expire_if_due(i)
        out.append(_saved_search_public(i))
    return out


@api.post("/saved-searches")
async def create_saved_search(data: SavedSearchInput, user: dict = Depends(get_current_user)):
    # Deal alerts & saved searches are FREE for every member. Notifications stay in-app only —
    # email/SMS are NEVER auto-enabled here (require explicit opt-in elsewhere).
    kind = data.kind if data.kind in ("sales", "match_builder") else "sales"
    # Never save a zero-child match_builder search (#8).
    if kind == "match_builder":
        f = data.filters or {}
        whom = f.get("whom") or "everyone"
        if whom == "pick" and not (f.get("child_ids") or []):
            raise HTTPException(400, "Select at least one child before saving this search.")
        if f.get("specific_brand") and f.get("brands"):
            bad, _ = await brand_readiness.unavailable_brands(user, f.get("brands") or [], f.get("child_ids") or [], ",".join(_search_occasions(f)), f.get("brand_mode") or "prefer")
            if bad:
                raise HTTPException(400, f"{', '.join(bad)}: no verified official sizing for the selected children and occasion — remove {'it' if len(bad) == 1 else 'them'} before saving.")
    phone = sms_service.normalize_phone(user.get("phone") or "")
    if data.sms_alerts and not phone:
        raise HTTPException(400, "Add a mobile number in Know Me before turning on text alerts.")
    if data.sms_alerts and (not user.get("phone_verified") or user.get("phone_verified_number") != phone):
        raise HTTPException(400, "Verify this mobile number in Know Me before turning on text alerts.")
    sig = _search_signature(kind, data.filters)
    # Legacy rows may predate stored signatures; compare their normalized filters too so an old
    # equivalent watch cannot keep spawning duplicate active rows.
    existing_rows = await db.saved_searches.find({"user_id": str(user["_id"]), "kind": kind}).to_list(200)
    existing = next((s for s in existing_rows if (s.get("signature") or _search_signature(kind, s.get("filters") or {})) == sig), None)
    if existing:
        return {**_saved_search_public(existing), "duplicate": True}
    email_opt_in = bool(user.get("email_alerts_default")) if data.email_alerts is None else bool(data.email_alerts)
    start = datetime.now(timezone.utc)
    expires_at, duration_label = _compute_expiry(start, data.watch_days, data.end_at, data.indefinite)
    doc = {
        "id": str(uuid.uuid4()), "user_id": str(user["_id"]),
        "name": data.name or "My saved search", "kind": kind,
        "filters": data.filters, "signature": sig, "active": True, "status": "active",
        "indefinite": bool(data.indefinite), "tz": data.tz or "UTC",
        "start_at": start.isoformat(), "expires_at": expires_at, "duration_label": duration_label,
        "watch_days": None if (data.indefinite or data.end_at) else min(max(int(data.watch_days or 30), 1), 3650),
        "notify_channels": ["in_app"], email_service.SIBLINGO_SEARCH_OPT_IN: email_opt_in, sms_service.SIBLINGO_SMS_OPT_IN: bool(data.sms_alerts), "created_at": now_iso(),
    }
    await db.saved_searches.insert_one(dict(doc))
    user_patch = {}
    if email_opt_in:
        user_patch[email_service.SIBLINGO_USER_OPT_OUT] = False
    if data.sms_alerts:
        channels = [c for c in (user.get("notify_channels") or ["in_app"]) if c in _VALID_CHANNELS]
        if "sms" not in channels:
            channels.append("sms")
        user_patch.update({sms_service.SIBLINGO_SMS_USER_OPT_OUT: False, "phone_normalized": phone, "notify_channels": channels})
    if user_patch:
        await db.users.update_one({"_id": user["_id"]}, {"$set": user_patch})
    if kind == "match_builder":
        await generate_collection_alerts_for_search(str(user["_id"]), doc)
    else:
        await generate_alerts_for_search(str(user["_id"]), doc)
    return {**_saved_search_public(doc), "duplicate": False}


@api.put("/saved-searches/{sid}")
async def update_saved_search(sid: str, data: SavedSearchUpdate, user: dict = Depends(get_current_user)):
    """Rename, edit criteria, pause/resume, or change duration (Edit / Restart / Extend).
    Rename and Rerun never silently change the duration — only explicit duration fields do."""
    s = await db.saved_searches.find_one({"id": sid, "user_id": str(user["_id"])})
    if not s:
        raise HTTPException(404, "Saved search not found")
    patch = {}
    if data.name is not None:
        patch["name"] = data.name.strip() or s.get("name")
    if data.active is not None:
        patch["active"] = bool(data.active)
    if data.filters is not None:
        patch["filters"] = data.filters
        patch["signature"] = _search_signature(s.get("kind", "sales"), data.filters)
    # Duration change / restart — recompute expires_at explicitly.
    duration_touched = any(v is not None for v in (data.watch_days, data.end_at, data.indefinite)) or data.restart
    if duration_touched:
        start = datetime.now(timezone.utc) if data.restart else (_parse_iso(s.get("start_at")) or datetime.now(timezone.utc))
        indefinite = data.indefinite if data.indefinite is not None else bool(s.get("indefinite"))
        watch_days = data.watch_days if data.watch_days is not None else s.get("watch_days")
        expires_at, duration_label = _compute_expiry(start, watch_days, data.end_at, indefinite)
        patch.update({
            "indefinite": bool(indefinite), "expires_at": expires_at, "duration_label": duration_label,
            "watch_days": None if (indefinite or data.end_at) else (min(max(int(watch_days or 30), 1), 3650)),
            "status": "active", "active": True,
        })
        if data.restart:
            patch["start_at"] = start.isoformat()
        if data.tz:
            patch["tz"] = data.tz
    if patch:
        await db.saved_searches.update_one({"id": sid, "user_id": str(user["_id"])}, {"$set": patch})
    s = await db.saved_searches.find_one({"id": sid, "user_id": str(user["_id"])})
    return _saved_search_public(s)


@api.post("/saved-searches/{sid}/rerun")
async def rerun_saved_search(sid: str, user: dict = Depends(get_current_user)):
    """Re-scan for matches now and return the saved criteria so the finder can re-run."""
    s = await db.saved_searches.find_one({"id": sid, "user_id": str(user["_id"])})
    if not s:
        raise HTTPException(404, "Saved search not found")
    s = await _expire_if_due(s)
    if s.get("kind") == "match_builder":
        await generate_collection_alerts_for_search(str(user["_id"]), s)
    else:
        await generate_alerts_for_search(str(user["_id"]), s)
    return _saved_search_public(s)


@api.delete("/saved-searches/{sid}")
async def delete_saved_search(sid: str, user: dict = Depends(get_current_user)):
    await db.saved_searches.delete_one({"id": sid, "user_id": str(user["_id"])})
    return {"ok": True}


def _occasion_of(sale: dict) -> str:
    """Human occasion label for an alert, drawn from the sale's own fields (all labels of a multi-occasion set)."""
    multi = catalog_ingest.occasions_of(sale)
    if len(multi) > 1:
        return catalog_ingest.occasion_label(multi)
    raw = (sale.get("occasion") or sale.get("category") or sale.get("department") or "").strip()
    pretty = raw.replace("_", " ").strip().title() if raw else ""
    return pretty or "new"


def _sale_gender(sale: dict) -> str:
    """Best-effort gender target of a sale: 'boys' | 'girls' | '' (all)."""
    blob = " ".join(str(sale.get(k, "")) for k in ("department", "category", "title", "gender")).lower()
    is_boy = any(w in blob for w in ("boy", " men", "mens", "men's"))
    is_girl = any(w in blob for w in ("girl", "women", "women's", "ladies"))
    if is_boy and not is_girl:
        return "boys"
    if is_girl and not is_boy:
        return "girls"
    return ""


def _match_children_for_sale(sale: dict, children: list) -> list:
    """Nicknames of the family's children this sale could suit (by gender when determinable)."""
    g = _sale_gender(sale)
    out = []
    for c in (children or []):
        t = (c.get("type") or "").lower()
        if g == "boys" and "boy" not in t and "unisex" not in t and t != "":
            continue
        if g == "girls" and "girl" not in t and "unisex" not in t and t != "":
            continue
        nn = (c.get("nickname") or "").strip()
        if nn:
            out.append(nn)
    return out


async def generate_alerts_for_search(user_id: str, search: dict):
    if not _search_is_live(search):
        return
    query = _build_sales_query(search.get("filters", {}))
    sales = await db.sales.find(query).to_list(50)
    fam = await db.families.find_one({"user_id": user_id})
    children = (fam or {}).get("children") or []
    for s in sales:
        exists = await db.alerts.find_one({"user_id": user_id, "sale_id": s["id"], "search_id": search["id"]})
        if exists:
            continue
        occasion = _occasion_of(s)
        matched = _match_children_for_sale(s, children)
        await db.alerts.insert_one({
            "id": str(uuid.uuid4()), "user_id": user_id, "search_id": search["id"],
            "search_name": search["name"], "sale_id": s["id"],
            "sale_title": s.get("title"), "store": s.get("store"),
            "occasion": occasion, "matched_children": matched,
            "collection_id": s["id"],  # the deal/collection page to deep-link into
            "opened": False, "created_at": now_iso(),
        })


def _targets_from_criteria(children: list, f: dict) -> list:
    """Resolve the children a match_builder saved search targets from its stored criteria."""
    whom = f.get("whom") or "kids_only"
    child_ids = f.get("child_ids") or []
    if whom == "pick":
        return [c for c in children if c.get("id") in child_ids]
    if whom == "boys":
        return [c for c in children if "boy" in (c.get("type") or "")]
    if whom == "girls":
        return [c for c in children if "girl" in (c.get("type") or "")]
    return children


async def generate_collection_alerts_for_search(user_id: str, search: dict):
    """Create in-app alerts for complete, coverage-matching collections for a match_builder search.
    De-duplicated per (search, collection) so only genuinely NEW matches ever notify."""
    if not _search_is_live(search):
        return
    f = search.get("filters") or {}
    fam = await db.families.find_one({"user_id": user_id})
    children = (fam or {}).get("children") or []
    targets = _targets_from_criteria(children, f)
    pmap = await product_map()
    q = {"approved": {"$ne": False}, "content_approved": True, **NOT_TEST, **LIVE_COLLECTION}
    if _search_occasions(f):
        q.update(catalog_ingest.occasion_clause(_search_occasions(f)))
    watch = (f.get("watch_collection_id") or "").strip()
    if watch:
        q = {"id": watch, **LIVE_COLLECTION}  # price watch: this one collection only; every other rule still applies below
        if f.get("watch_child_ids"):
            targets = [c for c in children if c.get("id") in f["watch_child_ids"]]  # exact family selection saved with the watch
    colls = await db.collections.find(q).to_list(1000)
    # Alerts must satisfy the saved format, Specific-Brand mode, coverage and budget — reuse the
    # exact same evaluator as live search so a saved brand-mode is never quietly ignored.
    data = _mk_match_input(f)
    for c in colls:
        view = await _collection_view(c, pmap, targets, data)
        if view is None:
            continue  # alert only when a verified result satisfies EVERY saved rule + covers everyone (+ within budget, prices known)
        bs = view.get("budget_summary") or {}
        if watch:
            total = bs.get("selected_total")
            if bs.get("within") is not True or bs.get("price_unknown"):
                continue  # still above target or price/stock/evidence missing → no alert
            exists = await db.alerts.find_one({"user_id": user_id, "search_id": search["id"], "collection_id": c["id"], "watched_total": total})
            if exists:
                continue  # unchanged qualifying event: never repeated
            await db.alerts.insert_one({
                "id": str(uuid.uuid4()), "user_id": user_id, "search_id": search["id"], "kind": "price_watch",
                "search_name": search.get("name"), "sale_id": c["id"], "collection_id": c["id"], "sale_title": c.get("name"), "store": "",
                "occasion": _occasion_of(c), "matched_children": view.get("covered_children") or [], "watched_total": total,
                "budget_amount": bs.get("budget_amount"), "budget_limit": bs.get("budget_limit"), "opened": False, "created_at": now_iso(),
            })
            continue
        exists = await db.alerts.find_one(
            {"user_id": user_id, "search_id": search["id"], "collection_id": c["id"]})
        if exists:
            continue
        await db.alerts.insert_one({
            "id": str(uuid.uuid4()), "user_id": user_id, "search_id": search["id"],
            "search_name": search.get("name"), "sale_id": c["id"], "collection_id": c["id"],
            "sale_title": c.get("name"), "store": "", "occasion": _occasion_of(c),
            "matched_children": view.get("covered_children") or [],
            "family_total": (view.get("budget_summary") or {}).get("selected_total"),
            "merchant": c.get("merchant") or c.get("main_source") or c.get("brand") or None,
            "image": c.get("image") or None,
            "opened": False, "created_at": now_iso(),
        })


def _trend_targets(children: list, audience: str) -> list:
    if audience == "boys":
        return [c for c in children if "boy" in (c.get("type") or "").lower()]
    if audience == "girls":
        return [c for c in children if "girl" in (c.get("type") or "").lower()]
    return list(children or [])


def _trend_audience_label(audience: str) -> str:
    return {"boys": "Boys", "girls": "Girls"}.get(audience, "Whole family")


async def _trend_preference_profile(user_id: str, pmap: dict) -> dict:
    """Conservative on-site preference evidence only: loved collections and opened Ding Me alerts.
    Purchases are not inferred because checkout happens at merchants."""
    loved = await db.loved_deals.find({"user_id": user_id}).to_list(100)
    opened = await db.alerts.find({"user_id": user_id, "opened": True}).to_list(100)
    ids = []
    for x in list(loved) + list(opened):
        cid = x.get("collection_id") or x.get("sale_id")
        if cid and cid not in ids:
            ids.append(cid)
    formats, occasions = {}, {}
    head_to_toe = 0
    loved_totals = []
    for x in loved:
        snap = x.get("snapshot") or {}
        for key in ("family_total", "total_price"):
            try:
                if snap.get(key):
                    loved_totals.append(float(snap[key]))
                    break
            except (TypeError, ValueError):
                pass
    snapshots = {((x.get("snapshot") or {}).get("id") or x.get("collection_id")): (x.get("snapshot") or {}) for x in loved}
    for cid in ids:
        c = await db.collections.find_one({"id": cid}) or snapshots.get(cid) or {}
        fmt = _canon_format(c.get("match_type"))
        formats[fmt] = formats.get(fmt, 0) + 1
        occ = c.get("occasion")
        if occ:
            occasions[occ] = occasions.get(occ, 0) + 1
        items = [pmap[i] for i in (c.get("item_ids") or []) if i in pmap] or (c.get("items") or [])
        if len(_finishing_available(items)) >= 2:
            head_to_toe += 1
    preferred_format = max(formats, key=formats.get) if formats else ""
    preferred_occasion = max(occasions, key=occasions.get) if occasions else ""
    price_ceiling = sorted(loved_totals)[len(loved_totals) // 2] if len(loved_totals) >= 2 else None
    return {"preferred_format": preferred_format, "preferred_occasion": preferred_occasion, "head_to_toe_evidence": head_to_toe > 0,
            "signal_count": len(ids), "price_ceiling": price_ceiling}


def _safe_saved_budget(value) -> Optional[float]:
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(amount) or amount <= 0 or amount > 1000000:
        return None
    return amount


async def _standout_collection_view(c: dict, pmap: dict, targets: list, budget_type: str = "family", budget_amount: Optional[float] = None, finishing_pieces: Optional[List[str]] = None) -> Optional[dict]:
    data = MatchInput(
        whom="everyone", occasion=c.get("occasion") or "pajamas", match_type=curated_collection_match_type(c),
        complete_the_look=True, finishing_pieces=finishing_pieces or [], budget_type=budget_type or "family", budget_amount=budget_amount,
    )
    return await _collection_view(c, pmap, targets, data, enforce_budget=False)


_STANDOUT_AUDIENCES = ("family", "boys", "girls")
_STANDOUT_TRIGGERS = ("family_fit", "exceptional_value", "trending", "head_to_toe")


def _standout_preferences(user: dict) -> dict:
    raw = user.get("standout_notifications") or {}
    return {
        "in_app": bool(raw.get("in_app")),
        "email": bool(raw.get("email")),
        "audiences": [a for a in (raw.get("audiences") or []) if a in _STANDOUT_AUDIENCES],
        **{k: bool(raw.get(k)) for k in _STANDOUT_TRIGGERS},
    }


class StandoutPreferencesInput(BaseModel):
    in_app: bool = False
    email: bool = False
    audiences: List[str] = []
    family_fit: bool = False
    exceptional_value: bool = False
    trending: bool = False
    head_to_toe: bool = False


@api.get("/profile/standout-preferences")
async def get_standout_preferences(user: dict = Depends(get_current_user)):
    return {"configured": bool(user.get("standout_notifications")), **_standout_preferences(user)}


@api.put("/profile/standout-preferences")
async def put_standout_preferences(data: StandoutPreferencesInput, user: dict = Depends(get_current_user)):
    enabled = bool(data.in_app or data.email)
    audiences = list(dict.fromkeys(a for a in data.audiences if a in _STANDOUT_AUDIENCES))
    triggers = {k: bool(getattr(data, k)) for k in _STANDOUT_TRIGGERS}
    if enabled and not audiences:
        raise HTTPException(400, "Choose whole family, boys, girls, or any combination.")
    if enabled and not any(triggers.values()):
        raise HTTPException(400, "Choose at least one kind of standout find.")
    prefs = {"in_app": bool(data.in_app), "email": bool(data.email), "audiences": audiences, **triggers, "updated_at": now_iso()}
    patch = {"standout_notifications": prefs}
    if data.email:
        patch[email_service.SIBLINGO_USER_OPT_OUT] = False
    await db.users.update_one({"_id": user["_id"]}, {"$set": patch})
    return {"ok": True, **_standout_preferences({**user, "standout_notifications": prefs})}


async def _standout_search_signals(user_id: str) -> dict:
    """Explicit saved-search preferences used as evidence; malformed customer-controlled values are ignored."""
    formats, occasions = {}, {}
    budgets, pieces = [], []
    complete_look = False
    async for s in db.saved_searches.find({"user_id": user_id, "kind": "match_builder", "active": True}):
        if not _search_is_live(s):
            continue
        raw_filters = s.get("filters")
        if not isinstance(raw_filters, dict):
            continue
        f = raw_filters
        raw_format = f.get("match_type")
        fmt = _canon_format(raw_format if isinstance(raw_format, str) else "")
        formats[fmt] = formats.get(fmt, 0) + 1
        raw_occasion = f.get("occasion")
        for occ in (_search_occasions(f) or ([raw_occasion] if isinstance(raw_occasion, str) and raw_occasion else [])):
            occasions[occ] = occasions.get(occ, 0) + 1
        amount = _safe_saved_budget(f.get("budget_amount"))
        if amount:
            raw_child_ids = f.get("child_ids")
            child_ids = [str(x) for x in raw_child_ids if isinstance(x, (str, int))] if isinstance(raw_child_ids, list) else []
            budgets.append({"amount": amount, "type": f.get("budget_type") if f.get("budget_type") in ("family", "per_child") else "family",
                            "whom": f.get("whom") if isinstance(f.get("whom"), str) else "", "child_ids": child_ids})
        if f.get("complete_the_look"):
            complete_look = True
            raw = f.get("finishing_pieces") or []
            if isinstance(raw, list):
                for x in raw:
                    if isinstance(x, str) and x in ALL_FINISHING and x not in pieces:
                        pieces.append(x)
    return {"formats": formats, "occasions": occasions, "budgets": budgets, "finishing_pieces": pieces, "complete_the_look": complete_look}


def _standout_budget_hit(budgets: list, total: float, target_count: int, target_ids: list, audience: str) -> Optional[dict]:
    for b in budgets:
        whom = b.get("whom") or ""
        saved_ids = set(b.get("child_ids") or [])
        broad_family_budget = whom in ("", "kids_only", "everyone", "family", "all")
        same_named_audience = whom == audience
        saved_group_covers_targets = bool(saved_ids) and set(target_ids).issubset(saved_ids)
        if not (broad_family_budget or same_named_audience or saved_group_covers_targets):
            continue
        limit = b["amount"] if b["type"] == "family" else b["amount"] * max(target_count, 1)
        if total <= limit:
            return {**b, "limit": round(limit, 2)}
    return None


async def _standout_candidates_for_targets(colls: list, pmap: dict, eligibility_products: dict, targets: list, pieces: list, aware_ids: set, sent_ids: set) -> list:
    candidates = []
    for c in colls:
        cid = c.get("id")
        if not cid or cid in aware_ids or cid in sent_ids or not _coll_live(c):
            continue
        if not await email_service.eligible_collection(c, eligibility_products):
            continue
        view = await _standout_collection_view(c, pmap, targets, finishing_pieces=pieces)
        if not view:
            continue
        bs = view.get("budget_summary") or {}
        if bs.get("price_unknown"):
            continue
        total = bs.get("selected_total")
        if not total:
            continue
        finishing = {x for x in (view.get("finishing_available") or []) if _finishing_applicable(x, targets)}
        requested_finishing = {x for x in pieces if x in ALL_FINISHING and _finishing_applicable(x, targets)}
        candidates.append({"collection": c, "view": view, "total": float(total), "finishing": finishing, "requested_finishing": requested_finishing})
    values = sorted(x["total"] for x in candidates)
    if len(values) >= 4:
        q1 = values[len(values) // 4]
        median = values[len(values) // 2]
        for x in candidates:
            x["comparative_value"] = x["total"] <= q1 and x["total"] <= median * 0.85
    return candidates


def _standout_category_evidence(x: dict, prefs: dict, profile: dict, signals: dict, interest_count: int, target_count: int, target_ids: list, audience: str) -> tuple:
    c, total = x["collection"], x["total"]
    categories, reasons, fit_score = [], [], 0
    fmt = _canon_format(c.get("match_type"))
    occs = catalog_ingest.occasions_of(c) or [c.get("occasion")]
    if profile.get("preferred_format") == fmt or (signals.get("formats") or {}).get(fmt):
        fit_score += 2
    if any(profile.get("preferred_occasion") == o or (signals.get("occasions") or {}).get(o) for o in occs):
        fit_score += 1
    if c.get("featured"):
        fit_score += 1
    price_habit = bool(profile.get("price_ceiling") and total <= profile["price_ceiling"])
    if price_habit:
        fit_score += 1
    if prefs.get("family_fit") and fit_score >= 3:
        categories.append("family_fit")
        reasons.append("Matches the collection styles and occasions reflected in your Siblingo activity")
    budget_hit = _standout_budget_hit(signals.get("budgets") or [], total, target_count, target_ids, audience)
    if prefs.get("exceptional_value"):
        if budget_hit:
            categories.append("exceptional_value")
            reasons.append(f"Within your ${float(budget_hit['amount']):.2f} budget" + (" per child" if budget_hit.get("type") == "per_child" else ""))
        elif price_habit:
            categories.append("exceptional_value")
            reasons.append("Within the price range of the family looks you saved")
        elif x.get("comparative_value"):
            categories.append("exceptional_value")
            reasons.append("One of the lowest-priced complete fits currently available for this audience")
    if prefs.get("trending") and interest_count >= 2:
        categories.append("trending")
        reasons.append("Gaining attention across Siblingo")
    requested_finishing = x.get("requested_finishing") or set()
    finishing_match = requested_finishing.issubset(x.get("finishing") or set()) if requested_finishing else len(x.get("finishing") or []) >= 2
    if prefs.get("head_to_toe") and finishing_match:
        categories.append("head_to_toe")
        reasons.append("A complete head-to-toe look with the finishing pieces you chose" if requested_finishing else "A complete head-to-toe look with finishing pieces")
    return categories, reasons, fit_score


async def run_standout_find_digests(force: bool = False) -> dict:
    """Daily conservative standout recommendations. Uses family fit plus explicit/on-site evidence;
    never claims merchant-side purchase behavior. At most one recommendation per member per day."""
    cfg = email_service.settings()
    email_ready = await email_service.digest_ready(cfg)
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    state_id = "siblingo_standout_digest_run"
    if not force and (await db.email_state.find_one({"id": state_id}, {"day": 1}) or {}).get("day") == day:
        return {"sent": 0, "skipped": "already_ran"}
    out = {"sent": 0, "in_app": 0, "emails": 0, "users": 0, "no_targets": 0, "no_standout": 0, "deferred": 0}
    pmap = await product_map()
    eligibility_products = {p["id"]: p async for p in db.products.find({}, {"_id": 0, "id": 1, "status": 1, "availability": 1, "hidden": 1, "demo": 1, "test_only": 1, "approved": 1})}
    colls = await db.collections.find({"approved": {"$ne": False}, "content_approved": True, **NOT_TEST, **LIVE_COLLECTION}).to_list(1000)
    interest_users = {}
    async for x in db.loved_deals.find({}, {"collection_id": 1, "user_id": 1}):
        if x.get("collection_id") and x.get("user_id"):
            interest_users.setdefault(x["collection_id"], set()).add(x["user_id"])
    async for x in db.alerts.find({"opened": True}, {"collection_id": 1, "user_id": 1}):
        if x.get("collection_id") and x.get("user_id"):
            interest_users.setdefault(x["collection_id"], set()).add(x["user_id"])
    interest = {cid: len(users) for cid, users in interest_users.items()}
    async for user in db.users.find({"standout_notifications": {"$exists": True}}):
        uid = str(user["_id"])
        prefs = _standout_preferences(user)
        if not (prefs["in_app"] or prefs["email"]) or not prefs["audiences"]:
            continue
        if not force and await db.siblingo_standout_sent.find_one({"user_id": uid, "at": {"$gte": day}}):
            continue
        out["users"] += 1
        fam = await db.families.find_one({"user_id": uid})
        children = (fam or {}).get("children") or []
        profile = await _trend_preference_profile(uid, pmap)
        signals = await _standout_search_signals(uid)
        aware_ids = set()
        async for a in db.alerts.find({"user_id": uid}, {"collection_id": 1, "sale_id": 1}):
            if a.get("collection_id") or a.get("sale_id"):
                aware_ids.add(a.get("collection_id") or a.get("sale_id"))
        async for l in db.loved_deals.find({"user_id": uid}, {"collection_id": 1}):
            aware_ids.add(l.get("collection_id"))
        standout_history = {}
        async for sent in db.siblingo_standout_sent.find({"user_id": uid}, {"collection_id": 1, "email_accepted": 1}):
            if sent.get("collection_id"):
                standout_history[sent["collection_id"]] = sent
        sent_ids = set(standout_history)
        retry_email_ids = {cid for cid, sent in standout_history.items() if prefs["email"] and not sent.get("email_accepted")}
        aware_ids -= retry_email_ids
        sent_ids -= retry_email_ids
        pieces = signals.get("finishing_pieces") or []
        best = None
        for audience in prefs["audiences"]:
            targets = _trend_targets(children, audience)
            if not targets:
                continue
            candidates = await _standout_candidates_for_targets(colls, pmap, eligibility_products, targets, pieces, aware_ids, sent_ids)
            for x in candidates:
                c = x["collection"]
                target_ids = [str(t.get("id")) for t in targets if t.get("id")]
                categories, reasons, fit_score = _standout_category_evidence(x, prefs, profile, signals, interest.get(c.get("id"), 0), len(targets), target_ids, audience)
                if not categories:
                    continue
                key = (-len(categories), -fit_score, x["total"])
                if best is None or key < best[0]:
                    best = (key, c, x, audience, targets, categories, reasons, fit_score)
        if not best:
            out["no_standout"] += 1
            continue
        _key, c, x, audience, targets, categories, reasons, fit_score = best
        reasons.insert(0, f"Covers every child in the selected audience: {_trend_audience_label(audience)}")
        total = x["total"]
        reasons.append(f"Current estimated family total: ${total:.2f} before tax and shipping")
        delivered, email_rec, alert_id = False, None, None
        if prefs["in_app"]:
            existing_alert = await db.alerts.find_one({"user_id": uid, "kind": "standout_find", "collection_id": c["id"]}, {"id": 1})
            if existing_alert:
                alert_id = existing_alert.get("id")
            else:
                alert_id = str(uuid.uuid4())
                await db.alerts.insert_one({
                    "id": alert_id, "user_id": uid, "kind": "standout_find", "search_name": "Standout family finds",
                    "sale_id": c["id"], "collection_id": c["id"], "sale_title": c.get("name"), "store": "",
                    "occasion": _occasion_of(c), "matched_children": [t.get("nickname") for t in targets if t.get("nickname")],
                    "standout_categories": categories, "standout_reasons": reasons[:5], "opened": False, "created_at": now_iso(),
                })
                out["in_app"] += 1
                delivered = True
        if prefs["email"] and email_ready and user.get("email") and not user.get(email_service.SIBLINGO_USER_OPT_OUT):
            cid = quote(str(c["id"]), safe="")
            item = {"title": str(c.get("name") or "Standout family find"), "url": f"{cfg['public_url']}/deal/{cid}"}
            html = email_service.render_standout_digest("your family", item, _trend_audience_label(audience), reasons[:5], email_service.unsubscribe_url(uid, "standout"), email_service.unsubscribe_url(uid, "all"))
            email_rec = await email_service.send("saved_search_digest", user["email"], "SIBLINGO — standout find for your family", html=html,
                                                 dedupe_key=f"siblingo-standout:{uid}:{c['id']}",
                                                 meta={"standout_find": True, "collection_id": c["id"], "categories": categories, "audience": audience})
            if email_rec["status"] == "accepted":
                out["emails"] += 1
                delivered = True
            elif email_rec["status"] not in ("accepted", "duplicate") and not delivered:
                out["deferred"] += 1
        if delivered:
            out["sent"] += 1
            email_accepted = bool(email_rec and email_rec.get("status") in ("accepted", "duplicate"))
            await db.siblingo_standout_sent.update_one({"user_id": uid, "collection_id": c["id"]}, {"$set": {"user_id": uid, "collection_id": c["id"], "delivery_id": (email_rec or {}).get("id"), "alert_id": alert_id, "categories": categories, "audience": audience, "email_accepted": email_accepted, "email_status": (email_rec or {}).get("status"), "at": email_service._now().isoformat()}}, upsert=True)
    await db.email_state.update_one({"id": state_id}, {"$set": {"day": day, "at": email_service._now().isoformat(), "result": out}}, upsert=True)
    return out



def _match_budget_amount(v):
    """Blank/invalid saved-search budget input means no budget, never a server error."""
    if v in (None, ""):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _mk_match_input(f: dict) -> "MatchInput":
    return MatchInput(
        whom=f.get("whom") or "everyone", child_ids=f.get("child_ids") or [],
        occasion=f.get("occasion") or "weekday", occasions=f.get("occasions") or [], season=f.get("season") or "all_seasons",
        sleepwear_style=f.get("sleepwear_style") or "",
        match_type=f.get("match_type") or "exact_match", coordination_method=f.get("coordination_method") or "",
        specific_brand=bool(f.get("specific_brand")), brands=f.get("brands") or [], brand_mode=f.get("brand_mode") or "prefer",
        color_relationship=bool(f.get("color_relationship")), colors=f.get("colors") or [], complete_the_look=bool(f.get("complete_the_look")),
        finishing_pieces=f.get("finishing_pieces") or [],
        budget_type=f.get("budget_type") or "family", budget_amount=_match_budget_amount(f.get("budget_amount")),
    )


async def _why_not(coll: dict, pmap: dict, targets: list, data: "MatchInput") -> dict:
    """Plain-language reason when _collection_view rejected a collection for a saved search."""
    want, have = _canon_format(data.match_type), curated_collection_match_type(coll)
    if want != have:
        return {"reason": "style", "detail": f"This collection is a {have.replace('_', ' ')} set; the saved search asks for {want.replace('_', ' ')}."}
    view = await build_deal_view(clean(coll), pmap, targets)
    if not _view_has_selected_colors(view, data.colors):
        return {"reason": "color", "detail": "This collection does not include every selected color family as a main garment color."}
    rows = view.get("per_child_coverage") or []
    missing = [r.get("nickname") or "a child" for r in rows if not r.get("qualified")] or list(view.get("missing_children") or [])
    if not view.get("complete") or missing or not view.get("covers_all_selected_children"):
        return {"reason": "child_not_covered", "detail": (f"No eligible size for {', '.join(missing)}." if missing else "Not every selected child is covered.")}
    if data.specific_brand and data.brands and data.brand_mode == "only":
        return {"reason": "brand", "detail": "Not every main piece is from the brands this saved search is limited to."}
    bs = _budget_summary(view, targets, data)
    if bs["price_unknown"]:
        return {"reason": "price_unknown", "detail": f"Price not confirmed for {', '.join(bs['unknown_items'])} — never counted as within budget."}
    if bs["within"] is False:
        return {"reason": "over_budget", "detail": f"Selected-family total ${bs['selected_total']:.0f} exceeds the ${bs['budget_limit']:.0f} budget."}
    return {"reason": "not_eligible", "detail": "This collection does not meet every rule of the saved search."}


async def evaluate_look_for_saved_searches(user_id: str, look: dict) -> dict:
    """'Only matching my saved searches' follow mode. Reuses the EXACT Ding Me evaluator (_collection_view: every selected
    child covered, primary format, brand mode, budget) plus occasion/season/style and the look's accessory prices inside the
    budget. Needs a product-backed collections record — demo collections carry no sized/priced variants → insufficient_evidence."""
    searches = [s for s in await db.saved_searches.find({"user_id": user_id, "kind": "match_builder"}).to_list(100) if _search_is_live(s)]
    if not searches:
        return {"status": "no_match", "reason": "no_saved_search", "detail": "You have no active saved searches to match against.", "reasons": []}
    coll = await db.collections.find_one({"id": look.get("collection_id"), **LIVE_COLLECTION})
    if not coll or not coll.get("item_ids") or coll.get("content_approved") is not True:
        return {"status": "insufficient_evidence", "reason": "no_variant_evidence", "detail": "This collection has no product-backed size, stock or price records, so a fit for your children cannot be checked.", "reasons": []}
    fam = await db.families.find_one({"user_id": user_id})
    children = (fam or {}).get("children") or []
    pmap = await product_map()
    extras = round(sum(float(it.get("price") or 0) for it in (look.get("items") or [])), 2)
    coll_occs = set(catalog_ingest.occasions_of(coll) or [coll.get("occasion")])
    reasons = []
    for s in searches:
        f = s.get("filters") or {}
        name = s.get("name") or "Saved search"
        targets = _targets_from_criteria(children, f)
        if not targets:
            reasons.append({"search": name, "reason": "no_children", "detail": "No children are selected in this saved search."})
            continue
        want = set(_search_occasions(f) or [f.get("occasion")])
        if not want.issubset(coll_occs):
            reasons.append({"search": name, "reason": "occasion", "detail": f"Occasion differs ({', '.join(sorted(o for o in want if o)) or 'unset'} vs {', '.join(sorted(o for o in coll_occs if o)) or 'unset'})."})
            continue
        sc = _season_clause(f.get("season") or "")
        if sc and not (set(coll.get("seasons") or []) & set(sc["seasons"]["$in"])):
            reasons.append({"search": name, "reason": "season", "detail": "Season does not match this saved search."})
            continue
        data = _mk_match_input(f)
        view = await _collection_view(coll, pmap, targets, data)
        if view is None:
            reasons.append({"search": name, **await _why_not(coll, pmap, targets, data)})
            continue
        style = (data.sleepwear_style or "").lower()
        if style in ("nightgown", "pajama_set") and style not in (view.get("sleepwear_styles") or []):
            reasons.append({"search": name, "reason": "style", "detail": "Sleepwear style does not match this saved search."})
            continue
        if not _within_budget({"family_total": float(view["budget_summary"]["selected_total"]) + extras, "fits_count": len(targets)}, data.budget_type, data.budget_amount, True):
            reasons.append({"search": name, "reason": "over_budget", "detail": f"Outfits ${float(view['budget_summary']['selected_total']):.0f} + this look's extras ${extras:.0f} exceed the ${float(data.budget_amount):.0f} budget."})
            continue
        kids = view.get("covered_children") or [t.get("nickname") for t in targets]
        return {"status": "matched", "reason": "saved_search", "search_id": s["id"], "search_name": name, "matched_children": kids,
                "detail": f"Matches “{name}” for {', '.join(kids)}" + (" within budget." if data.budget_amount else "."), "reasons": []}
    first = reasons[0] if reasons else {"reason": "no_match", "detail": "No saved search matches."}
    return {"status": "no_match", "reason": first["reason"], "detail": first["detail"], "reasons": reasons}



async def _refresh_collection_alerts():
    """Hourly background pass: regenerate collection alerts for every active match_builder search."""
    searches = await db.saved_searches.find({"kind": "match_builder", "active": True}).to_list(500)
    for s in searches:
        try:
            await generate_collection_alerts_for_search(s["user_id"], s)
        except Exception:
            logger.exception("collection alert refresh failed for saved search %s", s.get("id"))


merchants.AFTER_SYNC_HOOK = _refresh_collection_alerts  # scheduled merchant sync → same saved-watch evaluator (in-app only)
lulu_catalog.AFTER_BULK_REFRESH_HOOK = _refresh_collection_alerts  # direct Shopify inventory/sale changes use the same evaluator


async def run_sales_scan_and_evaluate(retailers=None) -> dict:
    """Product-based sales scan (own cataloged listings only) → same saved-search watch evaluator as merchant syncs.
    PatPat facts come from the official Impact feed refresh (live API when credentials exist, else the saved snapshot)."""
    result = await sales_scan.run_sales_scan(retailers=retailers)
    if not retailers or "PatPat" in retailers:
        try:
            import impact_feed_refresh
            result["impact_feed"] = await impact_feed_refresh.refresh()
        except Exception:
            logger.exception("impact feed refresh failed")
            result["impact_feed"] = {"mode": "manual_snapshot", "fallback_reason": "api_error", "detail": "refresh raised; see server log"}
    if result.get("price_changes") or result.get("stock_changes"):
        await _refresh_collection_alerts()
        result["watch_evaluation"] = "ran"
    else:
        result["watch_evaluation"] = "skipped_no_changes"
    await db.meta.update_one({"key": sales_scan.STATUS_KEY}, {"$set": {"watch_evaluation": result["watch_evaluation"]}})
    return result


async def sales_scan_loop():
    await asyncio.sleep(180)
    while True:
        try:
            await run_sales_scan_and_evaluate()
        except Exception:
            logger.exception("daily sales scan failed")
        await asyncio.sleep(sales_scan.SCAN_INTERVAL_SECONDS)


@api.post("/admin/sales-scan/run")
async def admin_sales_scan_run(retailer: Optional[str] = None, admin: dict = Depends(require_admin)):
    out = await run_sales_scan_and_evaluate([retailer] if retailer else None)
    return {k: v for k, v in out.items()}


@api.get("/admin/sales-scan/status")
async def admin_sales_scan_status(admin: dict = Depends(require_admin)):
    return await sales_scan.status()




async def _unavailable_alert_collections(items: list) -> set:
    """Collection ids referenced by alerts that are no longer live (archived/deleted/hidden): withheld, never deleted."""
    ids = {i.get("collection_id") for i in items if i.get("collection_id")}
    if not ids:
        return set()
    gone = {c["id"] async for c in db.collections.find({"id": {"$in": list(ids)}, "$or": [{"archived": True}, {"archived_at": {"$exists": True}}, {"deleted": True}, {"hidden": True}]}, {"id": 1})}
    gone |= {s["collection_id"] async for s in db.collection_seed_suppressions.find({"collection_id": {"$in": list(ids)}}, {"collection_id": 1})}
    return gone


@api.get("/alerts")
async def get_alerts(user: dict = Depends(get_current_user)):
    items = await db.alerts.find({"user_id": str(user["_id"])}).sort("created_at", -1).to_list(200)
    gone = await _unavailable_alert_collections(items)
    out = []
    for i in items:
        if i.get("kind") == "new_look":  # eligibility recheck: a look that is no longer public is not shown
            l = await db.contributor_looks.find_one({"id": i.get("look_id")}, {"status": 1, "approved_snapshot": 1})
            if not l or not (l.get("status") == "approved" or l.get("approved_snapshot")):
                await db.alerts.delete_one({"id": i["id"]})
                continue
        if i.get("collection_id") in gone:
            continue  # the matched collection was archived since: no dead-end match rows
        out.append(clean(i))
    return out


@api.post("/alerts/{aid}/open")
async def open_alert(aid: str, user: dict = Depends(get_current_user)):
    await db.alerts.update_one({"id": aid, "user_id": str(user["_id"])}, {"$set": {"opened": True}})
    return {"ok": True}


@api.get("/alerts/unread-count")
async def alerts_unread_count(user: dict = Depends(get_current_user)):
    items = await db.alerts.find({"user_id": str(user["_id"]), "opened": {"$ne": True}}, {"collection_id": 1}).to_list(500)
    gone = await _unavailable_alert_collections(items)
    return {"count": sum(1 for i in items if i.get("collection_id") not in gone)}


@api.delete("/alerts/{aid}")
async def delete_alert(aid: str, user: dict = Depends(get_current_user)):
    await db.alerts.delete_one({"id": aid, "user_id": str(user["_id"])})
    return {"ok": True}


# ---------------- Notification preferences ----------------
_VALID_CHANNELS = {"in_app", "email", "sms"}


class NotifyPrefsInput(BaseModel):
    phone: str = ""
    notify_email: str = ""
    notify_channels: List[str] = ["in_app"]
    email_alerts_default: bool = False


@api.put("/profile/notifications")
async def update_notify_prefs(data: NotifyPrefsInput, user: dict = Depends(get_current_user)):
    channels = [c for c in data.notify_channels if c in _VALID_CHANNELS] or ["in_app"]
    normalized_phone = sms_service.normalize_phone(data.phone)
    phone_changed = normalized_phone != sms_service.normalize_phone(user.get("phone") or "")
    patch = {"phone": data.phone.strip(), "phone_normalized": normalized_phone, "notify_email": data.notify_email.strip().lower(),
             "notify_channels": channels, "email_alerts_default": bool(data.email_alerts_default) and "email" in channels}
    if phone_changed:
        patch["phone_verified"] = False
        patch["phone_verified_at"] = None
    await db.users.update_one({"_id": user["_id"]}, {"$set": patch})
    return {"ok": True, **patch}


class FavoriteBrandsInput(BaseModel):
    favorite_brands: List[str] = []
    favorite_brand_mode: str = "prefer"  # prefer | only


@api.put("/profile/favorite-brands")
async def update_favorite_brands(data: FavoriteBrandsInput, user: dict = Depends(get_current_user)):
    """Explicit save of account-level Favorite Brands. Never called implicitly by a search."""
    live = {b["name"] for b in await _live_listing_brands()}  # preferences name brands with approved live listings only
    brands = [b.strip() for b in data.favorite_brands if b.strip() and b.strip() in live]
    # de-dupe preserving order
    brands = list(dict.fromkeys(brands))
    mode = data.favorite_brand_mode if data.favorite_brand_mode in ("prefer", "only") else "prefer"
    await db.users.update_one({"_id": user["_id"]},
                              {"$set": {"favorite_brands": brands, "favorite_brand_mode": mode}})
    return {"ok": True, "favorite_brands": brands, "favorite_brand_mode": mode}


# ---------------- Loved Sales ----------------
@api.get("/loved-sales")
async def list_loved_sales(user: dict = Depends(get_current_user)):
    items = await db.loved_sales.find({"user_id": str(user["_id"])}).sort("loved_at", -1).to_list(300)
    return [clean(i) for i in items]


@api.post("/alerts/{aid}/love")
async def love_alert(aid: str, user: dict = Depends(get_current_user)):
    uid = str(user["_id"])
    alert = await db.alerts.find_one({"id": aid, "user_id": uid})
    if not alert:
        raise HTTPException(404, "Alert not found")
    sale = await db.sales.find_one({"id": alert.get("sale_id")})
    if not sale:
        raise HTTPException(404, "Sale no longer available")
    sale = clean(sale)
    existing = await db.loved_sales.find_one({"user_id": uid, "sale_id": sale["id"]})
    if existing:
        return {"ok": True, "already": True}
    await db.loved_sales.insert_one({
        "id": str(uuid.uuid4()), "user_id": uid, "sale_id": sale["id"], "sale": sale,
        "loved_at": now_iso(),
    })
    return {"ok": True}


@api.delete("/loved-sales/{lid}")
async def unlove_sale(lid: str, user: dict = Depends(get_current_user)):
    await db.loved_sales.delete_one({"id": lid, "user_id": str(user["_id"])})
    return {"ok": True}


# ---------------- Loved Deals (curated family collections) ----------------
async def _loved_deal_view(item: dict, pmap: dict) -> dict:
    """Return the current approved collection when possible; otherwise retain the saved snapshot
    with an honest unavailable status so a loved item never silently disappears."""
    coll = await db.collections.find_one({"id": item.get("collection_id")})
    if coll and not _is_test_collection(coll) and _coll_live(coll) and coll.get("content_approved") is True:
        view = await build_deal_view(coll, pmap, [])
        if view.get("complete"):
            deal = public_sanitize(view)
            deal["availability_status"] = (
                "sold_out" if any(_item_dead(p) for p in view.get("items", [])) else "available"
            )
            deal["loved_at"] = item.get("loved_at")
            return deal
    deal = dict(item.get("snapshot") or {})
    deal["id"] = deal.get("id") or item.get("collection_id")
    deal["availability_status"] = "unavailable"
    deal["loved_at"] = item.get("loved_at")
    return deal


@api.get("/loved-deals")
async def list_loved_deals(user: dict = Depends(get_current_user)):
    uid = str(user["_id"])
    items = await db.loved_deals.find({"user_id": uid}).sort("loved_at", -1).to_list(300)
    pmap = await product_map()
    return [await _loved_deal_view(item, pmap) for item in items]


@api.post("/loved-deals/{collection_id}")
async def love_deal(collection_id: str, user: dict = Depends(get_current_user)):
    coll = await db.collections.find_one({"id": collection_id})
    if not coll or _is_test_collection(coll) or not _coll_live(coll) or coll.get("content_approved") is not True:
        raise HTTPException(404, "Collection not found")
    pmap = await product_map()
    view = await build_deal_view(coll, pmap, [])
    if not view.get("complete"):
        raise HTTPException(409, "This collection is not currently complete")
    uid = str(user["_id"])
    loved_at = now_iso()
    await db.loved_deals.update_one(
        {"user_id": uid, "collection_id": collection_id},
        {"$setOnInsert": {
            "id": str(uuid.uuid4()),
            "user_id": uid,
            "collection_id": collection_id,
            "snapshot": public_sanitize(view),
            "loved_at": loved_at,
        }},
        upsert=True,
    )
    item = await db.loved_deals.find_one({"user_id": uid, "collection_id": collection_id})
    return {"ok": True, "already": item.get("loved_at") != loved_at, "collection_id": collection_id}


@api.delete("/loved-deals/{collection_id}")
async def unlove_deal(collection_id: str, user: dict = Depends(get_current_user)):
    result = await db.loved_deals.delete_one({
        "user_id": str(user["_id"]),
        "collection_id": collection_id,
    })
    return {"ok": True, "removed": result.deleted_count == 1}


# ---------------- Pricing ----------------
LAUNCH_MONTHLY_PRICE = 5.0
LAUNCH_YEARLY_PRICE = 36.0
LEGACY_MONTHLY_PRICE = 4.99
LEGACY_YEARLY_PRICE = 39.0


async def get_pricing_doc():
    doc = await db.settings.find_one({"key": "pricing"})
    if not doc:
        doc = {
            "key": "pricing", "monthly_price": LAUNCH_MONTHLY_PRICE, "yearly_price": LAUNCH_YEARLY_PRICE,
            "currency": "usd", "monthly_lookup": "uptoo_monthly", "yearly_lookup": "uptoo_yearly",
        }
        await db.settings.insert_one(dict(doc))
    else:
        try:
            legacy_seed = (
                not doc.get("pricing_configured_at")
                and float(doc.get("monthly_price")) == LEGACY_MONTHLY_PRICE
                and float(doc.get("yearly_price")) == LEGACY_YEARLY_PRICE
            )
        except (TypeError, ValueError):
            legacy_seed = False
        if legacy_seed:
            doc = {**doc, "monthly_price": LAUNCH_MONTHLY_PRICE, "yearly_price": LAUNCH_YEARLY_PRICE}
    return clean(doc)


@api.get("/pricing")
async def pricing():
    return await get_pricing_doc()


class PricingInput(BaseModel):
    monthly_price: float
    yearly_price: float


@api.put("/admin/pricing")
async def update_pricing(data: PricingInput, admin: dict = Depends(require_admin)):
    await db.settings.update_one(
        {"key": "pricing"},
        {"$set": {
            "monthly_price": data.monthly_price,
            "yearly_price": data.yearly_price,
            "pricing_configured_at": datetime.now(timezone.utc),
        }},
        upsert=True,
    )
    return await get_pricing_doc()


# ---------------- Editable Site Content (tap-to-edit copy) ----------------
@api.get("/content")
async def get_content():
    doc = await db.settings.find_one({"key": "site_content"})
    return (doc or {}).get("values", {})


class ContentInput(BaseModel):
    key: str
    value: str = ""


@api.put("/admin/content")
async def set_content(data: ContentInput, admin: dict = Depends(require_admin)):
    doc = await db.settings.find_one({"key": "site_content"})
    values = (doc or {}).get("values", {})
    if (data.value or "").strip():
        values[data.key] = data.value
    else:
        values.pop(data.key, None)  # empty -> revert to code default
    await db.settings.update_one({"key": "site_content"}, {"$set": {"values": values}}, upsert=True)
    return values


# ---------------- Editable Dropdown Options (categories) ----------------
DEFAULT_OPTIONS = {
    "sale_category": ["mixed", "boys", "girls", "baby", "teens"],
    "product_gender": ["boy", "girl", "unisex"],
    "occasion": list(catalog_ingest.OCCASIONS),
    "season": list(catalog_ingest.SEASONS),
    "collection_whom": ["whole_family", "boys", "girls", "sibling"],
    "match_type": ["exact_match", "coordinating"],
    "coordination_method": ["same_color", "same_brand", "palette", "pattern", "fabric", "formality", "occasion", "companion"],
    "department": list(DEPARTMENTS),
    "community": list(COMMUNITIES),
}


async def get_options_doc():
    doc = await db.settings.find_one({"key": "option_sets"})
    if not doc:
        groups = {k: list(v) for k, v in DEFAULT_OPTIONS.items()}
        await db.settings.insert_one({"key": "option_sets", "groups": groups})
        return groups
    groups = doc.get("groups", {})
    changed = False
    # Occasion taxonomy migration: legacy everyday/wedding/seasonal -> canonical set; Season is its own group.
    if sorted(groups.get("occasion") or []) != sorted(catalog_ingest.OCCASIONS):
        groups["occasion"] = list(catalog_ingest.OCCASIONS)
        changed = True
    for k, v in DEFAULT_OPTIONS.items():
        if k not in groups:
            groups[k] = list(v)
            changed = True
    if changed:
        await db.settings.update_one({"key": "option_sets"}, {"$set": {"groups": groups}})
    return groups


@api.get("/options")
async def get_options():
    return await get_options_doc()


class OptionsInput(BaseModel):
    group: str
    options: List[str]


@api.put("/admin/options")
async def set_options(data: OptionsInput, admin: dict = Depends(require_admin)):
    if data.group not in DEFAULT_OPTIONS:
        raise HTTPException(400, "Unknown category group")
    groups = await get_options_doc()
    cleaned = []
    for o in data.options:
        o = (o or "").strip()
        if o and o not in cleaned:
            cleaned.append(o)
    groups[data.group] = cleaned
    await db.settings.update_one({"key": "option_sets"}, {"$set": {"groups": groups}}, upsert=True)
    return groups


# ---------------- Stripe Payments ----------------
class CheckoutRequest(BaseModel):
    plan: str  # monthly | yearly
    origin_url: str


MEMBERSHIP_CHECKOUT_OPEN = False  # launch policy: everything is free; no checkout session may be created


@api.post("/payments/checkout")
async def create_checkout(req: CheckoutRequest, user: dict = Depends(get_current_user)):
    if not MEMBERSHIP_CHECKOUT_OPEN:
        raise HTTPException(403, "Membership checkout is closed. Everything on Siblingo is currently free.")
    pricing_doc = await get_pricing_doc()
    lookup_key = pricing_doc["monthly_lookup"] if req.plan == "monthly" else pricing_doc["yearly_lookup"]
    prices = stripe.Price.list(lookup_keys=[lookup_key], active=True, limit=1).data
    if not prices:
        raise HTTPException(500, f"Price not configured: {lookup_key}")
    price = prices[0]
    kwargs = dict(
        line_items=[{"price": price.id, "quantity": 1}],
        mode="subscription",
        success_url=f"{req.origin_url}/payment/success?session_id={{CHECKOUT_SESSION_ID}}",
        cancel_url=f"{req.origin_url}/payment/cancel",
        metadata={"user_id": str(user["_id"]), "plan": req.plan},
    )
    try:
        session = stripe.checkout.Session.create(**kwargs, managed_payments={"enabled": True})
    except stripe.error.InvalidRequestError as e:
        msg = (getattr(e, "user_message", "") or "").lower()
        if "managed payments" in msg or "ineligible" in msg:
            session = stripe.checkout.Session.create(
                **kwargs, automatic_tax={"enabled": True}, billing_address_collection="required"
            )
        else:
            raise
    await db.payment_transactions.insert_one({
        "session_id": session.id, "user_id": str(user["_id"]), "plan": req.plan,
        "amount": (price.unit_amount or 0) / 100.0, "currency": price.currency,
        "status": "initiated", "payment_status": "pending",
        "created_at": now_iso(), "updated_at": now_iso(),
    })
    return {"checkout_url": session.url, "session_id": session.id}


async def _mark_paid(session_id: str, subscription=None, payment_intent=None):
    rec = await db.payment_transactions.find_one({"session_id": session_id})
    if not rec or rec.get("payment_status") == "paid":
        return
    await db.payment_transactions.update_one(
        {"session_id": session_id, "payment_status": {"$ne": "paid"}},
        {"$set": {"status": "completed", "payment_status": "paid",
                  "stripe_subscription_id": subscription, "updated_at": now_iso()}},
    )
    if rec.get("user_id"):
        await db.users.update_one({"_id": ObjectId(rec["user_id"])}, {"$set": {"membership": "premium"}})


@api.get("/payments/status/{session_id}")
async def payment_status(session_id: str):
    rec = await db.payment_transactions.find_one({"session_id": session_id})
    if not rec:
        raise HTTPException(404, "Transaction not found")
    if rec.get("payment_status") != "paid":
        try:
            s = stripe.checkout.Session.retrieve(session_id)
            if s.payment_status == "paid" or s.status == "complete":
                await _mark_paid(session_id, s.subscription, s.payment_intent)
                rec = await db.payment_transactions.find_one({"session_id": session_id})
        except stripe.error.StripeError:
            pass
    return {"session_id": rec["session_id"], "status": rec["status"], "payment_status": rec["payment_status"]}


@api.post("/stripe/webhook")
async def stripe_webhook(request: Request):
    payload = await request.body()
    sig = request.headers.get("stripe-signature", "")
    try:
        event = stripe.Webhook.construct_event(payload, sig, STRIPE_WEBHOOK_SECRET)
    except Exception:
        raise HTTPException(400, "Invalid signature")
    obj, t = event["data"]["object"], event["type"]
    if t == "checkout.session.completed":
        await _mark_paid(obj["id"], obj.get("subscription"), obj.get("payment_intent"))
    elif t == "checkout.session.async_payment_succeeded":
        await _mark_paid(obj["id"], obj.get("subscription"))
    return {"status": "ok"}


# ---------------- Admin ----------------
@api.get("/admin/dashboard")
async def admin_dashboard(admin: dict = Depends(require_admin)):
    users = await db.users.count_documents(NOT_TEST)
    paid = await db.users.count_documents({"membership": "premium", **NOT_TEST})
    alerts = await db.alerts.count_documents({})
    pending_sales = await db.sales.count_documents({"status": {"$in": ["ai_pending", "pending"]}}) if SALES_DIVISION_ENABLED else 0
    from review_routes import _scope as _review_scope, _view_ok as _review_view_ok
    _i, _p, _rows, _f, _fa = await _review_scope({"view": "pending"})
    pending_products = sum(1 for r in _rows if _review_view_ok(r, "pending"))
    clicks = await db.affiliate_clicks.count_documents(NOT_TEST)
    families = await db.families.count_documents(NOT_TEST)
    # top categories by clicks
    pipeline = [{"$match": NOT_TEST}, {"$group": {"_id": "$retailer", "count": {"$sum": 1}}}, {"$sort": {"count": -1}}, {"$limit": 5}]
    top = await db.affiliate_clicks.aggregate(pipeline).to_list(5)
    return {
        "new_users": users, "paid_members": paid, "active_alerts": alerts,
        "awaiting_approval": pending_sales + pending_products, "awaiting_listings": pending_products, "awaiting_sales": pending_sales,
        "awaiting_link": "/admin?tab=approvals&view=pending", "sales_division_enabled": SALES_DIVISION_ENABLED, "link_clicks": clicks,
        "families": families, "top_retailers": [{"name": t["_id"] or "unknown", "clicks": t["count"]} for t in top],
    }


# Sale manager
class SaleInput(BaseModel):
    title: str
    store: str
    category: str = "mixed"
    brand: str = ""
    percent_off: int = 0
    price_note: str = ""
    location: str = "Monsey, NY"
    valid_from: str = ""
    valid_to: str = ""
    image: str = ""
    source_ad: str = ""
    status: str = "approved"


@api.get("/admin/sales")
async def admin_list_sales(admin: dict = Depends(require_admin)):
    sales = await db.sales.find({}).sort("created_at", -1).to_list(500)
    return [clean(s) for s in sales]


@api.post("/admin/sales")
async def admin_create_sale(data: SaleInput, admin: dict = Depends(require_admin)):
    doc = {"id": str(uuid.uuid4()), **data.model_dump(),
           "last_verified": now_iso(), "created_at": now_iso()}
    await db.sales.insert_one(dict(doc))
    await log_admin("create_sale", doc["id"], admin)
    return clean(doc)


@api.put("/admin/sales/{sid}")
async def admin_update_sale(sid: str, data: dict, admin: dict = Depends(require_admin)):
    data.pop("_id", None)
    if data.get("status") == "approved":
        data["last_verified"] = now_iso()
        existing = await db.sales.find_one({"id": sid})
        if existing and existing.get("is_affiliate") and not existing.get("affiliate_url"):
            settings = await _affiliate_settings()
            data["affiliate_url"] = _rewrite_affiliate_url(existing.get("original_url", ""), settings)
    await db.sales.update_one({"id": sid}, {"$set": data})
    await log_admin("update_sale", sid, admin)
    s = await db.sales.find_one({"id": sid})
    return clean(s)


@api.post("/admin/sales/{sid}/verify")
async def admin_verify_sale(sid: str, admin: dict = Depends(require_admin)):
    await db.sales.update_one({"id": sid}, {"$set": {"last_verified": now_iso(), "status": "approved"}})
    return {"ok": True}


@api.delete("/admin/sales/{sid}")
async def admin_delete_sale(sid: str, admin: dict = Depends(require_admin)):
    await db.sales.delete_one({"id": sid})
    await db.affiliate_clicks.delete_many({"sale_id": sid})
    return {"ok": True}


@api.post("/admin/sales/clear-queue")
async def admin_clear_queue(admin: dict = Depends(require_admin)):
    """Permanently delete pending PAPER draft sales. Approved sales and pending
    partner (affiliate) submissions are untouched."""
    res = await db.sales.delete_many({"status": "ai_pending", "is_affiliate": {"$ne": True}})
    return {"deleted": res.deleted_count}


class RejectInput(BaseModel):
    reason: str = ""


@api.post("/admin/sales/{sid}/reject")
async def admin_reject_sale(sid: str, data: RejectInput, admin: dict = Depends(require_admin)):
    s = await db.sales.find_one({"id": sid})
    if not s:
        raise HTTPException(404, "Sale not found")
    reason = (data.reason or "").strip()
    if reason:
        await db.rejection_reasons.insert_one({
            "id": str(uuid.uuid4()),
            "source_key": s.get("source_key") or s.get("paper_id") or "",
            "source_label": s.get("source_label") or "",
            "sale_title": s.get("title", ""), "store": s.get("store", ""),
            "category": s.get("category", ""), "reason": reason,
            "sale_id": sid, "admin": admin["email"], "created_at": now_iso(),
        })
    await db.sales.delete_one({"id": sid})
    await db.affiliate_clicks.delete_many({"sale_id": sid})
    await log_admin("reject_sale", sid, admin)
    return {"ok": True, "reason_saved": bool(reason)}


# ---------------- Affiliate Partner system ----------------
async def _affiliate_settings() -> dict:
    doc = await db.settings.find_one({"key": "affiliate"})
    return {"amazon_tag": (doc or {}).get("amazon_tag", ""),
            "temu_affiliate": (doc or {}).get("temu_affiliate", "")}


def _rewrite_affiliate_url(url: str, settings: dict) -> str:
    """Return the URL with the admin's affiliate tag attached. Falls back to the
    original URL when no tag is configured for that store."""
    if not url:
        return url
    host = (urlparse(url).netloc or "").lower()
    amazon_tag = (settings.get("amazon_tag") or "").strip()
    temu_aff = (settings.get("temu_affiliate") or "").strip()
    if "amazon." in host or "amzn." in host:
        if not amazon_tag:
            return url
        parts = urlparse(url)
        params = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() != "tag"]
        params.append(("tag", amazon_tag))
        return urlunparse(parts._replace(query=urlencode(params)))
    if "temu." in host:
        if not temu_aff:
            return url
        if "{url}" in temu_aff:
            return temu_aff.replace("{url}", quote(url, safe=""))
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}_x_aff={quote(temu_aff, safe='')}"
    return url


async def _fetch_product(url: str) -> dict:
    """Best-effort extraction of a product's name/price/image/store from a URL.
    Uses Open Graph meta tags first, then an AI fallback. Never raises."""
    out = {"title": "", "price": 0, "image": "", "store": "", "url": url}
    host = (urlparse(url).netloc or "").replace("www.", "")
    out["store"] = host.split(".")[0].title() if host else ""
    html = ""
    try:
        headers = {"User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
                   "Accept-Language": "en-US,en;q=0.9"}
        async with httpx.AsyncClient(follow_redirects=True, timeout=15, headers=headers) as cx:
            r = await cx.get(url)
            html = r.text or ""
    except Exception:
        logger.info("product fetch failed for %s", url)
    if html:
        soup = BeautifulSoup(html, "html.parser")

        def meta(*names):
            for n in names:
                el = soup.find("meta", property=n) or soup.find("meta", attrs={"name": n})
                if el and el.get("content"):
                    return el["content"].strip()
            return ""
        out["title"] = meta("og:title", "twitter:title") or (soup.title.string.strip() if soup.title and soup.title.string else "")
        _bad = ("page not found", "404", "robot check", "sorry", "access denied", "are you a human",
                "captcha", "not found", "error")
        if out["title"] and any(b in out["title"].lower() for b in _bad):
            out["title"] = ""
        out["image"] = meta("og:image", "twitter:image", "twitter:image:src")
        out["store"] = meta("og:site_name") or out["store"]
        price = meta("product:price:amount", "og:price:amount", "twitter:data1")
        if price:
            digits = re.sub(r"[^0-9.]", "", price)
            try:
                out["price"] = float(digits) if digits else 0
            except ValueError:
                out["price"] = 0
    if not out["title"] or not out["image"]:
        try:
            text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True) if html else url
            ai = await ai_mod.extract_product_from_html(text, url)
            out["title"] = out["title"] or ai.get("name", "")
            out["image"] = out["image"] or ai.get("image", "")
            out["store"] = ai.get("store") or out["store"]
            if not out["price"]:
                try:
                    out["price"] = float(ai.get("price") or 0)
                except (TypeError, ValueError):
                    out["price"] = 0
        except Exception:
            logger.info("AI product extraction failed for %s", url)
    return out


PRODUCT_REVIEW_NOTE = "Could not verify product details — please review manually."


def _product_verified(p: dict) -> bool:
    """A scrape is considered verified only when the core fields came back usable."""
    return bool((p.get("title") or "").strip()) and bool((p.get("image") or "").strip()) \
        and float(p.get("price") or 0) > 0


async def _fetch_product_with_retry(url: str):
    """Scrape a product and retry ONCE if the title, image or price came back empty.
    Merges anything the retry manages to fill. Returns (product, verified: bool)."""
    product = await _fetch_product(url)
    if not _product_verified(product):
        retry = await _fetch_product(url)
        for k in ("title", "image", "store"):
            product[k] = (product.get(k) or "").strip() or (retry.get(k) or "").strip()
        if not float(product.get("price") or 0):
            product["price"] = float(retry.get("price") or 0)
    return product, _product_verified(product)


class AffiliateToggleInput(BaseModel):
    affiliate: bool = False
    commission_pct: float = 0
    auto_publish: bool = False
    may_post_deals: bool = False  # separate permission: may submit deals (independent of commission)
    expected_rev: Optional[int] = None  # optimistic-concurrency guard (None = skip check)


class AffiliateSettingsInput(BaseModel):
    amazon_tag: str = ""
    temu_affiliate: str = ""


class AffiliatePreviewInput(BaseModel):
    url: str


class AffiliateDealInput(BaseModel):
    url: str
    title: str
    price: float = 0
    image: str = ""
    store: str = ""
    department: str = "mixed"
    colors: List[str] = []
    sizes: List[str] = []
    size_chart: List[dict] = []
    size_chart_text: str = ""
    style: str = ""
    screenshots: dict = {}
    from_screenshots: bool = False


class AffiliateRevenueInput(BaseModel):
    affiliate_revenue: float = 0
    affiliate_paid: float = 0


@api.get("/admin/users")
async def admin_list_users(include_test_only: bool = False, admin: dict = Depends(require_admin)):
    users = await db.users.find({} if include_test_only else NOT_TEST).sort("created_at", -1).to_list(1000)
    return [_admin_user_view(u) for u in users]


def _admin_user_view(u: dict) -> dict:
    return {
        "id": str(u["_id"]), "email": u["email"], "name": u.get("name", ""),
        "role": u.get("role", "user"), "membership": u.get("membership", "free"),
        "affiliate": bool(u.get("affiliate")), "commission_pct": u.get("commission_pct", 0),
        "auto_publish": bool(u.get("auto_publish")),
        "may_post_deals": bool(u.get("may_post_deals", u.get("affiliate"))),
        "free_access": bool(u.get("free_access")),
        "plan_status": plan_status(u), "trial_ends_at": u.get("trial_ends_at"),
        "trial_days_remaining": trial_days_remaining(u),
        "rev": int(u.get("rev", 0)),
    }


async def _load_target_user(uid: str) -> dict:
    if not ObjectId.is_valid(uid):
        raise HTTPException(404, "User not found")
    target = await db.users.find_one({"_id": ObjectId(uid)})
    if not target:
        raise HTTPException(404, "User not found")
    return target


def _stale_conflict(current: dict):
    """Raise a 409 telling the client the record moved on; include the latest view to reload."""
    raise HTTPException(409, {
        "code": "stale",
        "msg": "This partner was updated elsewhere — reloaded the latest values.",
        "latest": _admin_user_view(current),
    })


def _rev_match(cur_rev: int) -> dict:
    """Atomic-guard filter. Legacy docs have no `rev` field, so rev 0 must also match missing."""
    if cur_rev == 0:
        return {"$or": [{"rev": 0}, {"rev": {"$exists": False}}]}
    return {"rev": cur_rev}


class UserAccessInput(BaseModel):
    extend_days: int = 0          # add N days of trial (also re-activates an expired trial)
    free_access: Optional[bool] = None  # grant/revoke complimentary (beta/influencer) access
    expected_rev: Optional[int] = None  # optimistic-concurrency guard (None = skip check)


@api.put("/admin/users/{uid}/access")
async def admin_set_user_access(uid: str, data: UserAccessInput, admin: dict = Depends(require_admin)):
    """Manually extend a user's trial and/or grant complimentary (indefinite free) access."""
    target = await _load_target_user(uid)
    cur_rev = int(target.get("rev", 0))
    if data.expected_rev is not None and int(data.expected_rev) != cur_rev:
        _stale_conflict(target)
    patch = {}
    if data.free_access is not None:
        patch["free_access"] = bool(data.free_access)
    if data.extend_days and data.extend_days > 0:
        now = datetime.now(timezone.utc)
        cur_end = _parse_dt(target.get("trial_ends_at"))
        base = cur_end if (cur_end and cur_end > now) else now
        patch["trial_ends_at"] = (base + timedelta(days=int(data.extend_days))).isoformat()
        patch["trial_extended_at"] = now.isoformat()
        patch["trial_started_at"] = target.get("trial_started_at") or now.isoformat()
        # Re-open the trial only for users who aren't already paid.
        if target.get("membership") != "premium":
            patch["membership"] = "trial"
        patch.pop("trial_expired_at", None)
        patch["trial_expired_at"] = None
    if not patch:
        raise HTTPException(400, "Nothing to update.")
    patch["rev"] = cur_rev + 1
    res = await db.users.update_one({"_id": target["_id"], **_rev_match(cur_rev)}, {"$set": patch})
    if res.matched_count == 0:
        _stale_conflict(await db.users.find_one({"_id": target["_id"]}))
    await log_admin("set_user_access", uid, admin)
    updated = await db.users.find_one({"_id": target["_id"]})
    out = _admin_user_view(updated)
    out["ok"] = True
    return out


@api.put("/admin/users/{uid}/affiliate")
async def admin_set_affiliate(uid: str, data: AffiliateToggleInput, admin: dict = Depends(require_admin)):
    target = await _load_target_user(uid)
    cur_rev = int(target.get("rev", 0))
    if data.expected_rev is not None and int(data.expected_rev) != cur_rev:
        _stale_conflict(target)
    pct = max(0, min(100, float(data.commission_pct or 0)))
    patch = {"affiliate": bool(data.affiliate), "commission_pct": pct,
             "auto_publish": bool(data.auto_publish),
             "may_post_deals": bool(data.may_post_deals), "rev": cur_rev + 1}
    res = await db.users.update_one({"_id": target["_id"], **_rev_match(cur_rev)}, {"$set": patch})
    if res.matched_count == 0:
        _stale_conflict(await db.users.find_one({"_id": target["_id"]}))
    await log_admin("set_affiliate", uid, admin)
    updated = await db.users.find_one({"_id": target["_id"]})
    out = _admin_user_view(updated)
    out["ok"] = True
    return out


@api.get("/admin/affiliate/settings")
async def get_affiliate_settings(admin: dict = Depends(require_admin)):
    return await _affiliate_settings()


@api.put("/admin/affiliate/settings")
async def set_affiliate_settings(data: AffiliateSettingsInput, admin: dict = Depends(require_admin)):
    await db.settings.update_one({"key": "affiliate"},
                                 {"$set": {"key": "affiliate", "amazon_tag": data.amazon_tag.strip(),
                                           "temu_affiliate": data.temu_affiliate.strip()}}, upsert=True)
    return {"ok": True}


# ---------------- Image analysis & modesty review ----------------
_SAFE_IMAGE_STATUSES = ["clean", "auto_approved", "approved", "replaced", "regenerated"]


def _clean_review(image_url: str) -> dict:
    return {"status": "clean", "has_person": False, "gender": "", "age_category": "",
            "modesty_score": 0, "reasoning": "", "analyzed_at": now_iso(), "original_image": image_url}


async def _image_review_settings() -> dict:
    doc = await db.settings.find_one({"key": "image_review"})
    return {"auto_approve_threshold": int((doc or {}).get("auto_approve_threshold", 0) or 0)}


async def _run_image_review(image_url: str) -> dict:
    """Download and AI-analyze a product image. Returns a best-effort estimate. On any failure
    the image is flagged for manual review (safe default for a modesty-first platform)."""
    review = {"status": "flagged", "has_person": None, "gender": "", "age_category": "",
              "modesty_score": 0, "reasoning": "", "analyzed_at": now_iso(), "original_image": image_url}
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=15, headers=_BROWSER_HEADERS) as cx:
            r = await cx.get(image_url)
        if r.status_code >= 400 or not r.content:
            raise RuntimeError(f"status {r.status_code}")
        ctype = (r.headers.get("content-type") or "image/jpeg").split(";")[0].strip()
        if "image" not in ctype:
            ctype = "image/jpeg"
        data = await ai_mod.analyze_image_person_modesty(r.content, ctype)
    except Exception:
        logger.info("image review failed for %s", image_url)
        review["status"] = "review_error"
        review["reasoning"] = "Could not analyze the image automatically — please review manually."
        return review
    has_person = bool(data.get("has_person"))
    review["has_person"] = has_person
    review["reasoning"] = str(data.get("reasoning") or "")[:300]
    if not has_person:
        review["status"] = "clean"
        return review
    g = (data.get("gender") or "").lower()
    review["gender"] = g if g in ("male", "female") else ""
    ac = (data.get("age_category") or "").lower()
    review["age_category"] = ac if ac in ("baby", "toddler", "child", "teen", "adult") else ""
    try:
        score = int(round(float(data.get("modesty_score") or 0)))
    except (TypeError, ValueError):
        score = 0
    review["modesty_score"] = max(0, min(10, score))
    thr = (await _image_review_settings())["auto_approve_threshold"]
    review["status"] = "auto_approved" if (thr and review["modesty_score"] >= thr) else "flagged"
    return review


async def _publish_affiliate_if_pending(sale: dict):
    """Once an image is cleared, publish the deal if it was only waiting on review."""
    if sale.get("status") == "ai_pending":
        settings = await _affiliate_settings()
        aff = _rewrite_affiliate_url(sale.get("original_url", ""), settings)
        await db.sales.update_one({"id": sale["id"]}, {"$set": {"status": "approved", "affiliate_url": aff}})


class ImageReviewSettings(BaseModel):
    auto_approve_threshold: int = 0


@api.get("/admin/images/settings")
async def get_image_settings(admin: dict = Depends(require_admin)):
    return await _image_review_settings()


@api.post("/admin/images/settings")
async def set_image_settings(data: ImageReviewSettings, admin: dict = Depends(require_admin)):
    thr = max(0, min(10, int(data.auto_approve_threshold or 0)))
    await db.settings.update_one({"key": "image_review"},
                                 {"$set": {"key": "image_review", "auto_approve_threshold": thr}}, upsert=True)
    return {"auto_approve_threshold": thr}


@api.get("/admin/images/flagged")
async def list_flagged_images(admin: dict = Depends(require_admin)):
    docs = await db.sales.find({"is_affiliate": True,
                                "image_review.status": {"$in": ["flagged", "review_error"]}}
                               ).sort("created_at", -1).to_list(200)
    return [clean(d) for d in docs]


@api.post("/admin/images/{sid}/approve")
async def approve_image(sid: str, admin: dict = Depends(require_admin)):
    sale = await db.sales.find_one({"id": sid})
    if not sale:
        raise HTTPException(404, "Deal not found")
    await db.sales.update_one({"id": sid}, {"$set": {"image_review.status": "approved"}})
    await _publish_affiliate_if_pending(sale)
    await log_admin("approve_image", sid, admin)
    return {"ok": True}


@api.post("/admin/images/{sid}/replace")
async def replace_image(sid: str, admin: dict = Depends(require_admin)):
    sale = await db.sales.find_one({"id": sid})
    if not sale:
        raise HTTPException(404, "Deal not found")
    ph = DEPT_IMG.get(_dept_of(sale), DEPT_IMG["mixed"])
    await db.sales.update_one({"id": sid}, {"$set": {"image": ph, "image_review.status": "replaced"}})
    await _publish_affiliate_if_pending(sale)
    await log_admin("replace_image", sid, admin)
    return {"ok": True, "image": ph}


@api.post("/admin/images/{sid}/regenerate")
async def regenerate_image(sid: str, admin: dict = Depends(require_admin)):
    sale = await db.sales.find_one({"id": sid})
    if not sale:
        raise HTTPException(404, "Deal not found")
    try:
        img_bytes = await ai_mod.generate_product_image(sale.get("title", ""), _dept_of(sale))
        path = f"{imaging.APP_NAME}/generated/{uuid.uuid4()}.png"
        await asyncio.to_thread(imaging.put_object, path, img_bytes, "image/png")
    except Exception:
        logger.exception("image regeneration failed for %s", sid)
        raise HTTPException(502, "Could not generate a replacement image. Please try again.")
    await db.image_assets.insert_one({"id": str(uuid.uuid4()), "sale_id": sid, "storage_path": path,
                                      "content_type": "image/png", "is_deleted": False, "created_at": now_iso()})
    url = f"/api/images/serve/{path}"
    await db.sales.update_one({"id": sid}, {"$set": {"image": url, "image_review.status": "regenerated"}})
    await _publish_affiliate_if_pending(sale)
    await log_admin("regenerate_image", sid, admin)
    return {"ok": True, "image": url}


@api.get("/images/serve/{path:path}")
async def serve_image(path: str):
    try:
        data, ctype = await asyncio.to_thread(imaging.get_object, path)
    except Exception:
        raise HTTPException(404, "Image not found")
    return Response(content=data, media_type=ctype, headers={"Cache-Control": "public, max-age=86400"})


@api.post("/affiliate/preview")
async def affiliate_preview(data: AffiliatePreviewInput, user: dict = Depends(require_affiliate)):
    url = (data.url or "").strip()
    if not url.startswith("http"):
        raise HTTPException(400, "Please paste a full product link (starting with http).")
    product, verified = await _fetch_product_with_retry(url)
    product["verified"] = verified
    if not verified:
        product["review_note"] = PRODUCT_REVIEW_NOTE
    return product


@api.post("/affiliate/upload-image")
async def affiliate_upload_image(file: UploadFile = File(...), user: dict = Depends(require_affiliate)):
    """Partner uploads a product image manually (used when a link can't be read automatically)."""
    content = await file.read()
    if not content:
        raise HTTPException(400, "The image file is empty.")
    if len(content) > 8 * 1024 * 1024:
        raise HTTPException(400, "Image too large — please keep it under 8MB.")
    ctype = (file.content_type or "").lower().split(";")[0].strip()
    if "image" not in ctype:
        raise HTTPException(400, "Please upload an image file (JPG, PNG or WEBP).")
    ext = (ctype.split("/")[-1] or "png").replace("jpeg", "jpg")
    path = f"{imaging.APP_NAME}/partner_uploads/{uuid.uuid4()}.{ext}"
    try:
        await asyncio.to_thread(imaging.put_object, path, content, ctype)
    except Exception:
        logger.exception("partner image upload failed")
        raise HTTPException(502, "Could not upload the image. Please try again.")
    return {"ok": True, "image": f"/api/images/serve/{path}"}


async def _store_partner_image(file: UploadFile) -> tuple:
    """Validate + store a partner-uploaded image in object storage. Returns (bytes, mime, serve_url)."""
    content = await file.read()
    if not content:
        raise HTTPException(400, "One of the screenshots is empty.")
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(400, "Each screenshot must be under 10MB.")
    ctype = (file.content_type or "").lower().split(";")[0].strip()
    if "image" not in ctype:
        raise HTTPException(400, "Please upload image screenshots (JPG, PNG or WEBP).")
    ext = (ctype.split("/")[-1] or "png").replace("jpeg", "jpg")
    path = f"{imaging.APP_NAME}/partner_uploads/{uuid.uuid4()}.{ext}"
    try:
        await asyncio.to_thread(imaging.put_object, path, content, ctype)
    except Exception:
        logger.exception("partner screenshot upload failed")
        raise HTTPException(502, "Could not upload a screenshot. Please try again.")
    return content, ctype, f"/api/images/serve/{path}"


@api.post("/affiliate/extract-screenshots")
async def affiliate_extract_screenshots(
    product: UploadFile = File(...),
    variants: UploadFile = File(...),
    sizechart: UploadFile = File(...),
    url: str = Form(""),
    user: dict = Depends(require_affiliate),
):
    """Partner uploads 3 screenshots (product, colors+sizes, size chart) when a link can't be
    scraped. The AI extracts structured product info for the partner to confirm before submitting."""
    pc, pm, purl = await _store_partner_image(product)
    vc, vm, vurl = await _store_partner_image(variants)
    sc, sm, surl = await _store_partner_image(sizechart)
    images = [
        {"bytes": pc, "mime": pm, "kind": "product (shows image, title and price)"},
        {"bytes": vc, "mime": vm, "kind": "available colors and sizes"},
        {"bytes": sc, "mime": sm, "kind": "retailer size chart / measurements"},
    ]
    try:
        extracted = await ai_mod.extract_product_from_screenshots(images)
    except Exception:
        logger.exception("screenshot extraction failed")
        extracted = {}
    host = (urlparse(url).netloc or "").replace("www.", "")
    store_guess = host.split(".")[0].title() if host else ""
    name = str(extracted.get("name") or "")
    colors = extracted.get("colors") if isinstance(extracted.get("colors"), list) else []
    sizes = extracted.get("sizes") if isinstance(extracted.get("sizes"), list) else []
    price = _safe_float(extracted.get("price"))
    extracted_ok = bool(name.strip()) or bool(colors) or bool(sizes) or price > 0
    return {
        "extracted_ok": extracted_ok,
        "extracted": {
            "name": name,
            "price": price,
            "colors": colors,
            "sizes": sizes,
            "size_chart": extracted.get("size_chart") if isinstance(extracted.get("size_chart"), list) else [],
            "category": str(extracted.get("category") or "mixed"),
            "style": str(extracted.get("style") or ""),
            "store": str(extracted.get("store") or store_guess),
        },
        "screenshots": {"product": purl, "variants": vurl, "sizechart": surl},
    }


def _rows_from_screenshot_chart(items: list) -> list:
    """Convert AI-extracted screenshot size-chart items (e.g. {'size':'4','chest':'23in'}) into
    normalized chart rows with *_min/*_max keys (both set to the single value present)."""
    rows = []
    for it in (items or []):
        if not isinstance(it, dict):
            continue
        size = str(it.get("size") or it.get("Size") or "").strip()
        if not size:
            continue
        row = {"size": size}
        for k, v in it.items():
            meas = str(k).strip().lower()
            if meas in sizing_mod.MEAS_KEYS and str(v).strip():
                digits = re.sub(r"[^0-9.]", "", str(v).split("-")[0])
                if digits:
                    row[f"{meas}_min"] = digits
                    row[f"{meas}_max"] = re.sub(r"[^0-9.]", "", str(v).split("-")[-1]) or digits
        if len(row) > 1:
            rows.append(row)
    return rows


async def _ensure_deal_chart(brand: str, title: str, url: str, gender_group: str,
                             screenshot_chart: list, screenshot_url: str, entered_by: str) -> dict:
    """On deal submission: identify the brand + clothing type, reuse an existing chart if one exists,
    otherwise scrape/parse the official chart and save it (as 'needs_review'). If nothing can be
    obtained, return status 'missing' so the deal is held for manual chart entry.
    Returns {status: reused|created|missing, brand, clothing_type, chart_id}."""
    types = await db.size_clothing_types.find({"active": {"$ne": False}}).sort("order", 1).to_list(100)
    type_keys = [t.get("key") for t in types] or ["tops"]
    try:
        ident = await ai_mod.identify_brand_and_type(title, url, brand, type_keys)
    except Exception:
        ident = {}
    real_brand = (ident.get("brand") or brand or "").strip()
    ctype = (ident.get("clothing_type") or "").strip().lower()
    if ctype not in type_keys:
        ctype = type_keys[0]
    gg = (ident.get("gender_group") or gender_group or "unisex").strip().lower() or "unisex"
    if not real_brand:
        return {"status": "missing", "brand": brand or "this brand", "clothing_type": ctype, "chart_id": ""}
    # Reuse: if a chart for this brand + clothing type already exists, link to it — never re-research.
    existing = await db.size_charts.find_one({"brand": real_brand, "clothing_type": ctype, "active": True})
    if existing:
        return {"status": "reused", "brand": real_brand, "clothing_type": ctype, "chart_id": existing["id"]}
    # Obtain a chart: prefer the uploaded size-chart screenshot, else scrape the product page.
    rows = _rows_from_screenshot_chart(screenshot_chart) if screenshot_chart else []
    level = "product" if rows else "brand"
    if not rows and url:
        try:
            async with httpx.AsyncClient(follow_redirects=True, timeout=15, headers=_BROWSER_HEADERS) as cx:
                r = await cx.get(url)
                html = r.text or ""
            text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True) if html else ""
            if text:
                rows = await ai_mod.parse_size_chart_text(text, real_brand)
        except Exception:
            logger.info("size-chart scrape failed for %s", url)
            rows = []
    if rows:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        try:
            doc = await _store_chart(real_brand, ctype, gg, url or "auto-scraped", today, rows, entered_by,
                                     level=level, retailer=brand, product_name=title, product_url=url,
                                     screenshot_url=screenshot_url, status="needs_review")
            await db.size_brands.update_one({"name": real_brand},
                                            {"$setOnInsert": {"id": str(uuid.uuid4()), "name": real_brand,
                                                              "active": True, "created_at": now_iso()}}, upsert=True)
            return {"status": "created", "brand": real_brand, "clothing_type": ctype, "chart_id": doc["id"]}
        except Exception:
            logger.exception("could not store auto-scraped chart")
    return {"status": "missing", "brand": real_brand, "clothing_type": ctype, "chart_id": ""}


@api.post("/affiliate/deals")
async def affiliate_submit_deal(data: AffiliateDealInput, user: dict = Depends(require_affiliate)):
    # "May Post Deals" is a separate permission from Affiliate Partner. Admins always may.
    if not (user.get("role") == "admin" or user.get("may_post_deals", user.get("affiliate"))):
        raise HTTPException(403, "Your account is not permitted to post deals. Ask an admin to enable 'May Post Deals'.")
    url = (data.url or "").strip()
    if not url.startswith("http") or not data.title.strip():
        raise HTTPException(400, "A product link and a product name are required.")
    dept = _dept_of({"department": data.department})
    img = (data.image or "").strip()
    if data.from_screenshots:
        # Partner already confirmed details from screenshots — don't re-scrape (the link is unreadable).
        needs_manual = False
    else:
        # Re-scrape (with one retry) to verify the product details; flag for manual review if we still can't.
        _, scrape_ok = await _fetch_product_with_retry(url)
        needs_manual = not scrape_ok
    # Analyze the real supplied image for people/skin. Placeholders are never used as product images.
    review = await _run_image_review(img) if img else _clean_review("")
    # Partner "auto_publish" trust is intentionally NOT honoured: every curated product needs the human Approve click.
    # Ensure a size chart exists for this deal (reuse / auto-scrape / flag). A missing chart holds
    # the deal not-live until an admin adds the official chart manually.
    sc_screenshot_url = (data.screenshots or {}).get("sizechart", "") if isinstance(data.screenshots, dict) else ""
    chart_res = await _ensure_deal_chart(data.store.strip(), data.title.strip(), url, "unisex",
                                         (data.size_chart or []) if isinstance(data.size_chart, list) else [],
                                         sc_screenshot_url, user.get("email", "partner"))
    chart_missing = chart_res["status"] == "missing"
    colors = [str(c).strip() for c in (data.colors or []) if str(c).strip()]
    sizes = [str(s).strip() for s in (data.sizes or []) if str(s).strip()]
    size_chart = (data.size_chart or [])[:60] if isinstance(data.size_chart, list) else []
    ai_flagged = review["status"] in ("flagged", "review_error") or review.get("has_person") is True
    blocks = []
    if ai_flagged:
        blocks.append({"code": "IMAGE_AI_FLAGGED", "detail": "Automatic image screening flagged a person / visible skin or could not analyze the image. Must be replaced, rejected, or cleared by a full human image review in Details."})
    if not img:
        blocks.append({"code": "IMAGE_MISSING", "detail": "Partner did not supply a product image; a category placeholder is never published as a product image."})
    if needs_manual:
        blocks.append({"code": "PRODUCT_DETAILS_UNVERIFIED", "detail": PRODUCT_REVIEW_NOTE})
    if chart_missing:
        blocks.append({"code": "NO_APPROVED_SIZE_CHART", "detail": f"Size chart missing for {chart_res['brand']} — add the official chart before this listing can be approved."})
    review_note = blocks[0]["detail"] if blocks else ""
    # Curated online product submitted by an active affiliate partner → hidden draft in the SAME Listing Approvals queue as every other source.
    doc = {
        "id": str(uuid.uuid4()), "source": "affiliate_partner", "submitted_by": user.get("email", ""), "partner_id": str(user["_id"]),
        "partner_name": user.get("name") or user["email"], "submitted_at": now_iso(), "created_at": now_iso(),
        "name": data.title.strip(), "retailer_title": data.title.strip(), "retailer": data.store.strip() or "Partner store", "seller": data.store.strip() or "",
        "brand": (chart_res.get("brand") or "").strip(), "department": dept, "gender": "", "category": chart_res.get("clothing_type") or "",
        "clothing_type": chart_res.get("clothing_type") or "", "style": (data.style or "").strip(), "occasion": "", "seasons": [],
        "price": float(data.price or 0), "currency": "USD", "original_price": None, "availability": "unknown",
        "colors": colors, "color": colors[0] if colors else "", "sizes": sizes, "stock_by_size": {},
        "source_url": url, "canonical_url": url, "affiliate_url": "", "affiliate_url_status": "not_generated", "is_affiliate": True,
        "image": img, "image_status": "flagged_person" if ai_flagged else ("IMAGE_REVIEW_REQUIRED" if img else ""), "image_ai_review": review,
        "image_provenance": "retailer_product_page" if img else "", "image_source": "retailer_product_page" if img else "", "image_rights_basis": "",
        "size_chart": size_chart, "size_chart_text": (data.size_chart_text or "").strip()[:4000],
        "size_chart_status": chart_res["status"], "size_chart_id": chart_res["chart_id"], "size_chart_brand": chart_res["brand"], "size_chart_type": chart_res["clothing_type"],
        "screenshots": data.screenshots or {}, "from_screenshots": bool(data.from_screenshots), "confirmed_on": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "verification_status": "needs_review", "review_flags": "", "review_note": review_note, "review_status": "",
        "approved": False, "hidden": True, "status": "draft", "content_approved": False, "sizing_approved": False, "modest": True,
        "content_verified": False, "price_verified": False, "stock_verified": False, "link_verified": False, "image_approved": False,
        "import_blocks": blocks, "import_ready": not blocks, "candidate_state": "blocked" if blocks else "needs_review",
        "last_verified": "", "price_verified_at": "", "stock_verified_at": "", "link_verified_at": "",
    }
    await db.products.insert_one(dict(doc))
    await db.admin_reviews.insert_one({"id": str(uuid.uuid4()), "action": "partner_submission_received", "target_type": "product", "target_id": doc["id"],
                                       "admin": user.get("email", "partner"), "reviewer": user.get("email", "partner"), "created_at": now_iso(),
                                       "previous": {}, "new": {"status": "draft", "hidden": True, "approved": False, "import_blocks": [b["code"] for b in blocks]},
                                       "reason": review_note, "queue": "listing_approvals"})
    return {"ok": True, "product": clean(doc), "queue": "listing_approvals", "needs_review": True,
            "review_note": review_note, "blocks": [b["code"] for b in blocks]}


_PARTNER_PRIVATE_KEYS = {"posted_by", "clicks", "cost", "commission", "commission_pct",
                         "affiliate_revenue", "affiliate_paid", "image_review", "internal_notes",
                         "amazon_tag", "temu_affiliate", "rev", "review", "moderation"}


def _public_affiliate_view(d: dict) -> dict:
    """Sanitized public projection of an approved partner deal — never exposes partner ownership,
    click/earnings stats, moderation state, or affiliate tags."""
    c = clean(d)
    for k in list(c.keys()):
        if k in _PARTNER_PRIVATE_KEYS:
            c.pop(k, None)
    return c


@api.get("/affiliate/deals")
async def list_affiliate_deals():
    """INTENTIONALLY PUBLIC (documented decision, Phase 1): returns ONLY approved, available,
    modesty-passed partner deals in a sanitized public schema (no drafts, no ownership, no stats,
    no earnings, no affiliate tags). Anonymous shoppers see partner deals on the public storefront,
    so this endpoint stays public rather than 401 — but it exposes the same safe fields as the rest
    of the public catalog. Partner drafts/statistics live behind require_affiliate/require_admin.
    Sales-division data: returns [] while SALES_DIVISION_ENABLED=false (curated partner products live in `products`)."""
    if not SALES_DIVISION_ENABLED:
        return []
    docs = await db.sales.find({"status": "approved", "is_affiliate": True,
                                "available": {"$ne": False},
                                "image_review.status": {"$nin": ["flagged", "review_error"]}}
                               ).sort("created_at", -1).to_list(200)
    # Only family clothing / matching-set / head-to-toe items are shown publicly.
    return [_public_affiliate_view(d) for d in docs if _dept_of(d) == "clothing"]


@api.get("/admin/affiliate/pending")
async def admin_pending_affiliate(admin: dict = Depends(require_admin)):
    """Active affiliate-partner curated-product submissions live in `products` (source affiliate_partner*) and are
    reviewed in Listing Approvals. Legacy sales-based partner deals (`sales`) are only counted while the sales division is enabled."""
    from review_routes import _scope as _review_scope
    _i, _p, rows, _f, _fa = await _review_scope({"view": ""})
    products = [r for r in rows if (r.get("source") or "").startswith("affiliate_partner")]
    pending = [r for r in products if r["review_state"] in ("needs_review", "blocked", "needs_changes")]
    legacy_sales = await db.sales.count_documents({"is_affiliate": True, "status": "ai_pending"}) if SALES_DIVISION_ENABLED else 0
    return {"queue": "listing_approvals", "link": "/admin?tab=approvals&view=all&source=affiliate_partner", "pending": pending, "pending_count": len(pending),
            "total_partner_products": len(products), "legacy_sales_pending": legacy_sales, "sales_division_enabled": SALES_DIVISION_ENABLED}


@api.get("/go/{sid}")
async def affiliate_redirect(sid: str, request: Request):
    sale = await db.sales.find_one({"id": sid})
    if not sale:
        raise HTTPException(404, "Deal not found")
    target = sale.get("affiliate_url") or sale.get("original_url") or "/"
    await db.affiliate_clicks.insert_one({
        "id": str(uuid.uuid4()), "sale_id": sid, "posted_by": sale.get("posted_by", ""),
        "partner_name": sale.get("partner_name", ""), "url": target,
        "ip": request.client.host if request.client else "", "created_at": now_iso(),
    })
    await db.sales.update_one({"id": sid}, {"$inc": {"clicks": 1}})
    return RedirectResponse(url=target, status_code=302)


def _impact_reporting_credentials() -> tuple:
    raw = (os.environ.get("IMPACT_PATPAT_REPORTING_BASIC") or "").strip()
    if ":" not in raw:
        raise HTTPException(503, "Impact reporting credential is not configured")
    sid, token = raw.split(":", 1)
    if not sid.strip() or not token.strip():
        raise HTTPException(503, "Impact reporting credential is incomplete")
    return sid.strip(), token.strip()


def _impact_report_date(value: str, name: str) -> str:
    try:
        return datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d")
    except (TypeError, ValueError):
        raise HTTPException(422, f"{name} must use YYYY-MM-DD")


def _decimal_or_zero(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


@api.post("/admin/impact/reconcile")
async def reconcile_impact_actions(start: str, end: str, admin: dict = Depends(require_admin)):
    """Admin-only Impact/PatPat action reconciliation. The API credential stays in server env; only non-secret action
    facts are stored. subId1 is the pseudonymous first-party click id created by /partner-click and is joined internally."""
    start = _impact_report_date(start, "start")
    end = _impact_report_date(end, "end")
    if start > end:
        raise HTTPException(422, "start must be on or before end")
    if (datetime.strptime(end, "%Y-%m-%d") - datetime.strptime(start, "%Y-%m-%d")).days > 45:
        raise HTTPException(422, "Impact reporting ranges cannot exceed 45 days")
    sid, token = _impact_reporting_credentials()
    url = f"https://api.impact.com/Mediapartners/{sid}/Reports/mp_action_listing_fast"
    records = []
    async with httpx.AsyncClient(timeout=45) as client_http:
        page = 1
        while page <= 20:
            resp = await client_http.get(url, params={"START_DATE": start, "END_DATE": end, "Page": page}, auth=(sid, token), headers={"Accept": "application/json"})
            if resp.status_code >= 400:
                raise HTTPException(502, f"Impact report request failed with status {resp.status_code}")
            payload = resp.json() or {}
            records.extend(payload.get("Records") or [])
            try:
                num_pages = int(payload.get("@numpages") or 1)
            except (TypeError, ValueError):
                num_pages = 1
            if page >= max(1, num_pages):
                break
            page += 1
    now = now_iso()
    matched = missing_click = missing_subid = 0
    payout_pending = payout_approved = payout_reversed = sale_total = 0.0
    action_ids = []
    for rec in records:
        action_id = str(rec.get("action_id") or "").strip()
        if not action_id:
            continue
        action_ids.append(action_id)
        click_id = str(rec.get("Subid1") or "").strip()
        click = await db.affiliate_clicks.find_one({"id": click_id, "attribution_kind": "impact_partner_click"}) if click_id else None
        if click:
            matched += 1
        elif click_id:
            missing_click += 1
        else:
            missing_subid += 1
        status = str(rec.get("Status") or "").upper()
        payout = _decimal_or_zero(rec.get("Payout"))
        sale_amount = _decimal_or_zero(rec.get("sale_amount"))
        sale_total += sale_amount
        if status == "APPROVED":
            payout_approved += payout
        elif status == "REVERSED":
            payout_reversed += payout
        else:
            payout_pending += payout
        doc = {
            "action_id": action_id, "network": "Impact", "retailer": rec.get("Campaign") or "PatPat",
            "action_date": rec.get("action_date") or "", "status": status, "status_detail": rec.get("status_detail") or "",
            "sale_amount": sale_amount, "payout": payout, "tax": _decimal_or_zero(rec.get("Tax")),
            "subid1": click_id, "subid2": rec.get("Subid2") or "", "subid3": rec.get("Subid3") or "",
            "sharedid": rec.get("Sharedid") or "", "action_tracker": rec.get("action_tracker") or "",
            "click_matched": bool(click), "click_missing": bool(click_id and not click), "subid_missing": not bool(click_id),
            "last_reconciled_at": now,
        }
        if click:
            doc.update({"click_id": click["id"], "product_id": click.get("product_id"), "sku": click.get("sku"), "size": click.get("size"),
                        "surface": click.get("surface"), "collection_id": click.get("collection_id"), "partner_session_id": click.get("partner_session_id") or "",
                        "user_id": click.get("user_id") or ""})
        await db.affiliate_network_actions.update_one({"network": "Impact", "action_id": action_id}, {"$set": doc}, upsert=True)
    return {"ok": True, "start": start, "end": end, "actions": len(action_ids), "matched_clicks": matched,
            "missing_click_rows": missing_click, "missing_subid_rows": missing_subid, "sale_amount_total": round(sale_total, 2),
            "payout_pending": round(payout_pending, 2), "payout_approved": round(payout_approved, 2), "payout_reversed": round(payout_reversed, 2),
            "reconciled_at": now}


async def _purchase_feedback_items(action: dict) -> list:
    clicks = []
    session_id = action.get("partner_session_id") or ""
    if session_id:
        clicks = await db.affiliate_clicks.find({"attribution_kind": "impact_partner_click", "partner_session_id": session_id}).sort("clicked_at", 1).to_list(20)
    if not clicks and action.get("click_id"):
        click = await db.affiliate_clicks.find_one({"id": action["click_id"]})
        clicks = [click] if click else []
    rows = []
    seen = set()
    for click in clicks:
        key = (click.get("product_id"), click.get("size"))
        if key in seen:
            continue
        seen.add(key)
        product = await db.products.find_one({"id": click.get("product_id")}, {"_id": 0, "name": 1, "retailer_title": 1})
        title = (product or {}).get("name") or (product or {}).get("retailer_title") or "Partner item"
        size = click.get("size") or "exact size chosen at the store"
        rows.append(f"- {title} — {size}")
        if len(rows) >= 4:
            break
    return rows or ["- Partner item — exact size chosen at the store"]


@api.get("/admin/impact/summary")
async def impact_reconciliation_summary(admin: dict = Depends(require_admin)):
    rows = await db.affiliate_network_actions.find({"network": "Impact"}, {"_id": 0}).sort("action_date", -1).to_list(500)
    def total_status(status):
        return round(sum((r.get("payout") or 0) for r in rows if (r.get("status") or "").upper() == status), 2)
    return {"actions": len(rows), "matched_clicks": sum(1 for r in rows if r.get("click_matched")),
            "missing_click_rows": sum(1 for r in rows if r.get("click_missing")), "missing_subid_rows": sum(1 for r in rows if r.get("subid_missing")),
            "sale_amount_total": round(sum((r.get("sale_amount") or 0) for r in rows), 2),
            "payout_pending": total_status("PENDING"), "payout_approved": total_status("APPROVED"), "payout_reversed": total_status("REVERSED"),
            "feedback_sent": sum(1 for r in rows if r.get("feedback_sent_at")),
            "recent": rows[:50]}


@api.post("/admin/impact/send-feedback")
async def send_impact_purchase_feedback(limit: int = 20, admin: dict = Depends(require_admin)):
    """Send one deduplicated transactional sizing-feedback request for matched Impact purchases. This is deliberately
    reply-based v0: no child data is included, and replies stay inside Siblingo's own inbox."""
    limit = max(1, min(int(limit or 20), 100))
    query = {"network": "Impact", "click_matched": True, "user_id": {"$ne": ""}, "status": {"$in": ["PENDING", "APPROVED"]},
             "$or": [{"feedback_sent_at": {"$exists": False}}, {"feedback_sent_at": None}]}
    actions = await db.affiliate_network_actions.find(query).sort("action_date", 1).to_list(limit)
    sent = duplicates = skipped = failed = 0
    details = []
    for action in actions:
        uid = action.get("user_id") or ""
        user = None
        try:
            user = await db.users.find_one({"_id": ObjectId(uid)})
        except Exception:
            user = None
        if not user or not user.get("email"):
            skipped += 1
            details.append({"action_id": action.get("action_id"), "status": "missing_user_email"})
            continue
        items = "\n".join(await _purchase_feedback_items(action))
        text = ("Hi,\n\n"
                "Thank you for shopping through Siblingo. We would love to know how the sizing worked out.\n\n"
                "Could you reply with one line for each item?\n"
                f"{items}\n\n"
                "Please include: too small / true to size / too large, and whether the quality was better than expected, as expected, or disappointing. "
                "You can reply directly to this email.\n\n"
                "Your answer helps Siblingo make size guidance more accurate. We never send children's measurements or private customer details to retailers.\n\n"
                "Thank you,\nSiblingo")
        rec = await email_service.send("purchase_feedback", user["email"], "How did the sizing work out?", text=text,
                                       dedupe_key=f"impact-feedback-{action.get('action_id')}",
                                       meta={"network": "Impact", "action_id": action.get("action_id"), "click_id": action.get("click_id")})
        status = rec.get("status")
        await db.affiliate_network_actions.update_one({"network": "Impact", "action_id": action.get("action_id")},
                                                      {"$set": {"feedback_email_status": status, "feedback_email_attempted_at": now_iso(),
                                                                **({"feedback_sent_at": now_iso()} if status in {"accepted", "duplicate"} else {})}})
        if status == "accepted":
            sent += 1
        elif status == "duplicate":
            duplicates += 1
        elif status in {"disabled", "not_configured", "deferred"}:
            skipped += 1
        else:
            failed += 1
        details.append({"action_id": action.get("action_id"), "status": status})
    return {"ok": True, "eligible": len(actions), "sent": sent, "duplicates": duplicates, "skipped": skipped, "failed": failed, "details": details}


@api.get("/admin/affiliate/earnings")
async def affiliate_earnings(admin: dict = Depends(require_admin)):
    users = await db.users.find({"affiliate": True, **NOT_TEST}).to_list(1000)
    rows = []
    total_owed = 0.0
    for u in users:
        uid = str(u["_id"])
        deals = await db.sales.count_documents({"is_affiliate": True, "posted_by": uid, "status": "approved"})
        clicks = await db.affiliate_clicks.count_documents({"posted_by": uid})
        pct = float(u.get("commission_pct") or 0)
        revenue = float(u.get("affiliate_revenue") or 0)
        paid = float(u.get("affiliate_paid") or 0)
        earned = round(revenue * pct / 100, 2)
        owed = round(earned - paid, 2)
        total_owed += owed
        rows.append({
            "id": uid, "name": u.get("name") or u["email"], "email": u["email"],
            "commission_pct": pct, "deals": deals, "clicks": clicks,
            "affiliate_revenue": revenue, "commission_earned": earned,
            "affiliate_paid": paid, "owed": owed,
        })
    rows.sort(key=lambda r: r["owed"], reverse=True)
    return {"partners": rows, "total_owed": round(total_owed, 2)}


@api.put("/admin/affiliate/earnings/{uid}")
async def set_affiliate_earnings(uid: str, data: AffiliateRevenueInput, admin: dict = Depends(require_admin)):
    await db.users.update_one({"_id": ObjectId(uid)},
                              {"$set": {"affiliate_revenue": max(0, float(data.affiliate_revenue or 0)),
                                        "affiliate_paid": max(0, float(data.affiliate_paid or 0))}})
    return {"ok": True}


async def _merchant_stats_row(u: dict) -> dict:
    """Per-partner statistics (§12.1). Distinguishes internal SIBLINGO detail views from external
    retailer clicks. Attribution that SIBLINGO cannot genuinely measure is flagged unavailable,
    never fabricated. Exposes NO child identity, measurement, family or search data."""
    uid = str(u["_id"])
    deal_docs = await db.sales.find({"is_affiliate": True, "posted_by": uid}).to_list(500)
    deal_ids = [d.get("id") for d in deal_docs if d.get("id")]
    live = [d for d in deal_docs if d.get("status") == "approved"]

    detail_views = await db.deal_views.count_documents({"posted_by": uid}) if uid else 0
    # External retailer clicks scoped to THIS partner's current listings, so the headline reconciles
    # with the per-deal table (legacy clicks on removed deals are not attributed to phantom listings).
    retailer_clicks = await db.affiliate_clicks.count_documents({"sale_id": {"$in": deal_ids}}) if deal_ids else 0
    saves = await db.loved_sales.count_documents({"sale_id": {"$in": deal_ids}}) if deal_ids else 0
    # Qualified-audience impressions are only real once the matching pipeline serves a partner
    # listing as a complete covering result. Until then we report 0 with availability=false.
    qualified_impressions = await db.deal_impressions.count_documents({"posted_by": uid}) if uid else 0

    per_deal = []
    for d in deal_docs:
        did = d.get("id")
        dv = await db.deal_views.count_documents({"deal_id": did})
        rc = await db.affiliate_clicks.count_documents({"sale_id": did})
        sv = await db.loved_sales.count_documents({"sale_id": did})
        # Show live deals plus any deal with real activity; skip zero-activity drafts to keep the
        # dashboard meaningful (drafts aren't public anyway).
        if d.get("status") == "approved" or (dv + rc + sv) > 0:
            per_deal.append({
                "id": did, "title": d.get("title") or d.get("name") or "Untitled",
                "status": d.get("status"), "detail_views": dv, "retailer_clicks": rc, "saves": sv,
            })
    per_deal.sort(key=lambda r: (r["detail_views"], r["retailer_clicks"], r["saves"]), reverse=True)
    per_deal = per_deal[:50]

    ctr = round(retailer_clicks / detail_views * 100, 1) if detail_views > 0 else None
    # If clicks exceed tracked views (e.g. clicks predate view tracking), the rate isn't reliable —
    # report it as unavailable rather than showing a misleading >100% figure.
    if ctr is not None and ctr > 100:
        ctr = None
    # Private earnings (partner-only). SIBLINGO does not yet integrate a real affiliate network, so
    # attributable revenue is genuinely NOT tracked — we surface the assigned percentage and mark
    # revenue/earned/owed unavailable rather than fabricating a number. Any finalized ledger rows are
    # summed from db.earnings_ledger for this partner without recalculating historical periods.
    pct = u.get("commission_pct")
    ledger = await db.earnings_ledger.find({"partner_id": uid}).to_list(500) if uid else []
    gross = round(sum(float(r.get("gross_revenue") or 0) for r in ledger), 2)
    earned = round(sum(float(r.get("earned") or 0) for r in ledger), 2)
    paid = round(sum(float(r.get("paid") or 0) for r in ledger), 2)
    earnings = {
        "commission_pct": pct,
        "commission_basis": "Your percentage of the affiliate commission revenue SIBLINGO actually receives — not a share of product price, retailer sales or clicks.",
        "revenue_available": bool(ledger),
        "gross_affiliate_revenue": gross if ledger else None,
        "earned": earned if ledger else None,
        "paid": paid if ledger else None,
        "owed": round(earned - paid, 2) if ledger else None,
        "period": "All time",
        "last_updated": now_iso(),
    }
    return {
        "id": uid, "name": u.get("name") or u.get("email"), "email": u.get("email"),
        "deals_total": len(deal_docs), "deals_live": len(live),
        "detail_views": detail_views,
        "retailer_clicks": retailer_clicks,
        "saves": saves,
        "qualified_impressions": qualified_impressions,
        "qualified_impressions_available": False,
        "click_through_rate": ctr,
        "conversion_signals_available": False,
        "commission_pct": pct,
        "earnings": earnings,
        "per_deal": per_deal,
    }


@api.get("/merchant/stats")
async def merchant_stats(user: dict = Depends(require_affiliate)):
    """Self-service statistics for the signed-in affiliate partner (or admin previewing their own)."""
    return {"partner": await _merchant_stats_row(user), "generated_at": now_iso()}


@api.get("/admin/merchant-stats")
async def admin_merchant_stats(admin: dict = Depends(require_admin)):
    """Admin oversight across every affiliate partner."""
    users = await db.users.find({"affiliate": True}).to_list(1000)
    partners = [await _merchant_stats_row(u) for u in users]
    partners.sort(key=lambda r: (r["detail_views"], r["retailer_clicks"]), reverse=True)
    totals = {
        "partners": len(partners),
        "detail_views": sum(p["detail_views"] for p in partners),
        "retailer_clicks": sum(p["retailer_clicks"] for p in partners),
        "saves": sum(p["saves"] for p in partners),
    }
    return {"partners": partners, "totals": totals, "generated_at": now_iso()}



@api.get("/admin/rejection-reasons")
async def list_rejection_reasons(admin: dict = Depends(require_admin)):
    docs = await db.rejection_reasons.find({}).sort("created_at", -1).to_list(500)
    return [clean(d) for d in docs]


@api.delete("/admin/rejection-reasons/{rid}")
async def delete_rejection_reason(rid: str, admin: dict = Depends(require_admin)):
    await db.rejection_reasons.delete_one({"id": rid})
    return {"ok": True}


# Clothing deal / product manager
class ProductInput(BaseModel):
    name: str
    gender: str = "unisex"  # boy, girl, unisex
    category: str = "top"
    brand: str = ""
    color: str = ""
    price: float = 0
    original_price: Optional[float] = None
    sizes: List[str] = []
    image: str = ""
    retailer: str = ""
    affiliate_url: str = ""
    occasion: str = "weekday"
    modest: bool = True
    approved: bool = True
    hidden: bool = False


@api.get("/admin/products")
async def admin_list_products(include_test_only: bool = False, include_legacy: bool = False, admin: dict = Depends(require_admin)):
    q = {} if include_test_only else {**NOT_TEST, "is_test": {"$ne": True}}
    if not include_legacy:
        q = {**q, **affiliation.AFFILIATED_Q}  # unaffiliated-brand legacy records stay out of the ordinary queue
    prods = await db.products.find(q).sort("name", 1).to_list(2000)
    return [clean(p) for p in prods]


async def _chart_ok_for_product(p: dict):
    """True + detail when an Approved (verified, active) size chart exists whose brand,
    clothing type and gender group match this product without crossing. No guessing."""
    brand = (p.get("brand") or "").strip()
    ct = (p.get("clothing_type") or p.get("category") or "").strip().lower()
    gender = (p.get("gender") or p.get("department") or "").strip().lower()
    if not brand or not ct:
        return False, "Product is missing brand or clothing type."
    gender_groups = ["unisex"]
    if "girl" in gender:
        gender_groups.append("girls")
    elif "boy" in gender:
        gender_groups.append("boys")
    elif "baby" in gender:
        gender_groups.append("baby")
    q = {"status": "verified", "active": {"$ne": False},
         "brand": {"$regex": f"^{re.escape(brand)}$", "$options": "i"},
         "clothing_type": {"$regex": f"^{re.escape(ct)}$", "$options": "i"},
         "gender_group": {"$in": gender_groups}}
    chart = await db.size_charts.find_one(q)
    if chart:
        return True, f"Approved chart '{chart.get('brand')}/{chart.get('clothing_type')}' matched."
    return False, f"No Approved {brand}/{ct} chart for gender '{gender or 'unknown'}'."


def _approval_flags(p: dict) -> dict:
    return {
        "content_approved": bool(p.get("content_approved")),
        "sizing_approved": bool(p.get("sizing_approved")),
        "content_approved_by": p.get("content_approved_by", ""),
        "content_approved_at": p.get("content_approved_at", ""),
        "sizing_approved_by": p.get("sizing_approved_by", ""),
        "sizing_approved_at": p.get("sizing_approved_at", ""),
        "last_verified": p.get("last_verified", ""),
    }


@api.get("/admin/products/{pid}/approval-checklist")
async def admin_product_checklist(pid: str, admin: dict = Depends(require_admin)):
    p = await db.products.find_one({"id": pid})
    if not p:
        raise HTTPException(404, "Product not found")
    content = listing_gate.content_checklist(p)
    chart_ok, chart_detail = await _chart_ok_for_product(p)
    sizing = listing_gate.sizing_checklist(p, chart_ok, chart_detail)
    return {
        "product_id": pid, "name": p.get("name"),
        "content_checklist": content, "sizing_checklist": sizing,
        "content_ready": all(c["status"] == "passed" for c in content),
        "sizing_ready": all(c["status"] == "passed" for c in sizing),
        **_approval_flags(p),
    }


def _gate_error(scope: str, failed: list):
    return {"error": f"{scope}_approval_blocked",
            "message": f"{scope.title()} approval blocked — resolve every failed rule first.",
            "failed_rules": [{"code": f["code"], "label": f["label"],
                              "status": f["status"], "detail": f["detail"]} for f in failed]}


@api.post("/admin/products")
async def admin_create_product(data: ProductInput, admin: dict = Depends(require_admin)):
    """Create a product. A new listing can NEVER be born approved/public — the gate must run
    via the explicit approve endpoints. So creates are forced to hidden Draft."""
    doc = {"id": str(uuid.uuid4()), **data.model_dump(),
           "approved": False, "hidden": True, "status": "draft",
           "content_approved": False, "sizing_approved": False,
           "last_verified": now_iso(), "created_at": now_iso()}
    await db.products.insert_one(dict(doc))
    await log_admin("create_product", doc["id"], admin, extra={"source": "manual"}, new={"status": "draft", "hidden": True, "approved": False, "name": doc.get("name")}, target_type="product")
    return clean(doc)


@api.put("/admin/products/{pid}")
async def admin_update_product(pid: str, data: dict, admin: dict = Depends(require_admin)):
    """Field edits. Any attempt to flip a listing public (approved/hidden/status/content_approved/
    sizing_approved) through a raw PUT is re-validated by the gate — the frontend cannot bypass it."""
    data.pop("_id", None)
    edit_reason = str(data.pop("edit_reason", "") or "")
    existing = await db.products.find_one({"id": pid})
    if not existing:
        raise HTTPException(404, "Product not found")
    merged = {**existing, **data}
    wants_public = (data.get("content_approved") is True or data.get("approved") is True
                    or data.get("hidden") is False or str(data.get("status", "")).lower() == "approved")
    if wants_public:
        ok, _checks, failed = listing_gate.is_content_approvable(merged)
        if not ok:
            raise HTTPException(400, _gate_error("content", failed))
    if data.get("sizing_approved") is True:
        chart_ok, chart_detail = await _chart_ok_for_product(merged)
        ok, _checks, failed = listing_gate.is_sizing_approvable(merged, chart_ok, chart_detail)
        if not ok:
            raise HTTPException(400, _gate_error("sizing", failed))
    await db.products.update_one({"id": pid}, {"$set": data})
    changes = {k: {"previous": existing.get(k), "new": v} for k, v in data.items() if existing.get(k) != v}
    await log_admin("update_product", pid, admin, extra={"changed_fields": sorted(changes), "changes": changes, "edited_via": "details_edit"},
                    previous={k: c["previous"] for k, c in changes.items()}, new={k: c["new"] for k, c in changes.items()},
                    reason=edit_reason, target_type="product")
    p = await db.products.find_one({"id": pid})
    return clean(p)


@api.post("/admin/products/{pid}/approve-content")
async def admin_approve_content(pid: str, admin: dict = Depends(require_admin)):
    p = await db.products.find_one({"id": pid})
    if not p:
        raise HTTPException(404, "Product not found")
    ok, _checks, failed = listing_gate.is_content_approvable(p)
    if not ok:
        raise HTTPException(400, _gate_error("content", failed))
    patch = {"content_approved": True, "approved": True, "hidden": False, "status": "approved",
             "content_approved_by": admin.get("email", "admin"), "content_approved_at": now_iso()}
    await db.products.update_one({"id": pid}, {"$set": patch})
    await log_admin("approve_content_product", pid, admin)
    return {"ok": True, **patch}


@api.post("/admin/products/{pid}/approve-sizing")
async def admin_approve_sizing(pid: str, admin: dict = Depends(require_admin)):
    p = await db.products.find_one({"id": pid})
    if not p:
        raise HTTPException(404, "Product not found")
    chart_ok, chart_detail = await _chart_ok_for_product(p)
    ok, _checks, failed = listing_gate.is_sizing_approvable(p, chart_ok, chart_detail)
    if not ok:
        raise HTTPException(400, _gate_error("sizing", failed))
    patch = {"sizing_approved": True, "sizing_approved_by": admin.get("email", "admin"),
             "sizing_approved_at": now_iso()}
    await db.products.update_one({"id": pid}, {"$set": patch})
    await log_admin("approve_sizing_product", pid, admin)
    return {"ok": True, **patch}


class ProductIntakeInput(BaseModel):
    """Manual structured intake — staff paste VERIFIED fields when scraping is blocked.
    Always lands as a hidden Draft/Needs-Review; nothing is auto-approved."""
    name: str
    retailer_title: str = ""
    brand: str
    retailer: str
    source_url: str
    gender: str = ""
    department: str = ""
    category: str = ""
    clothing_type: str = ""
    price: float = 0
    currency: str = "USD"
    original_price: Optional[float] = None
    discount_percent: int = 0
    colors: List[str] = []
    sizes: List[str] = []
    material: str = ""
    availability: str = "unknown"
    image: str = ""
    image_status: str = "IMAGE_REVIEW_REQUIRED"
    image_source: str = ""
    image_provenance: str = ""
    verification_status: str = "needs_review"
    occasion: str = "weekday"
    review_flags: str = ""


@api.post("/admin/products/intake")
async def admin_product_intake(data: ProductIntakeInput, admin: dict = Depends(require_admin)):
    d = data.model_dump()
    color = (d.get("colors") or [""])[0]
    doc = {"id": str(uuid.uuid4()), **d, "color": color,
           "approved": False, "hidden": True, "status": "draft",
           "content_approved": False, "sizing_approved": False, "modest": True,
           "source": "manual_intake", "entered_by": admin.get("email", "admin"),
           "last_verified": now_iso(), "created_at": now_iso()}
    await db.products.insert_one(dict(doc))
    await log_admin("intake_product", doc["id"], admin, extra={"source": "manual_intake"}, new={"status": "draft", "hidden": True, "approved": False, "name": doc.get("name")}, target_type="product")
    content = listing_gate.content_checklist(doc)
    return {"ok": True, "product": clean(doc),
            "content_checklist": content,
            "content_ready": all(c["status"] == "passed" for c in content)}


@api.post("/admin/products/{pid}/verify")
async def admin_verify_product(pid: str, admin: dict = Depends(require_admin)):
    await db.products.update_one({"id": pid}, {"$set": {"last_verified": now_iso()}})
    return {"ok": True}


@api.delete("/admin/products/{pid}")
async def admin_delete_product(pid: str, admin: dict = Depends(require_admin)):
    await db.products.delete_one({"id": pid})
    return {"ok": True}


def _product_review_row(p: dict) -> dict:
    """One draft's verification snapshot for the combined admin review queue."""
    flags = ["content_verified", "price_verified", "stock_verified", "link_verified",
             "image_approved", "sizing_approved"]
    missing = []
    if not p.get("content_verified"):
        missing.append("content")
    if not p.get("price_verified"):
        missing.append("price")
    if not p.get("stock_verified"):
        missing.append("stock")
    if not p.get("link_verified"):
        missing.append("link")
    if not p.get("image_approved"):
        missing.append("image")
    if not p.get("sizing_approved"):
        missing.append("size_chart (SIZING_REVIEW_REQUIRED)")
    url = p.get("affiliate_url") or p.get("source_url") or ""
    if not (isinstance(url, str) and url.startswith("http")):
        missing.append("valid_retailer_url (MANUAL_SOURCE_REQUIRED)")
    return {
        "id": p.get("id"), "kind": "product", "name": p.get("name"),
        "retailer": p.get("retailer"), "seller": p.get("seller") or p.get("store"),
        "brand": p.get("brand"), "sku": p.get("retailer_product_id"),
        "match_type": p.get("match_type") or "individual",
        "result_format": p.get("result_format") or "individual_product",
        "price": p.get("price"), "currency": p.get("currency") or "USD",
        "statuses": {f: bool(p.get(f)) for f in flags},
        "image_status": p.get("image_status"), "sizing_status": p.get("sizing_engine_status"),
        "missing_fields": missing, "blocking_reasons": missing,
        "hidden": bool(p.get("hidden", True)), "approved": bool(p.get("approved", False)),
    }


@api.get("/admin/review-queue")
async def admin_review_queue(admin: dict = Depends(require_admin)):
    """One COMBINED queue for every result format. Products + collections with per-field verification
    statuses, missing evidence and blocking reasons. Collections include one row per selected/target
    child; a collection stays blocked (INCOMPLETE_SELECTED_AUDIENCE) unless every child row passes.
    No bulk-approve is provided — each record must be approved individually via its own endpoint."""
    prods = await db.products.find({"hidden": True}).sort("created_at", -1).to_list(1000)
    product_rows = [_product_review_row(p) for p in prods]

    pmap = await product_map()
    coll_rows = []
    colls = await db.collections.find({"content_approved": {"$ne": True}}).to_list(500)
    for c in colls:
        if _is_test_collection(c):
            continue
        # Resolve members INCLUDING hidden drafts (admin-only view) so a draft collection shows its
        # real products for review. Falls back to the public pmap for any already-visible items.
        item_ids = c.get("item_ids") or []
        items = []
        for i in item_ids:
            it = pmap.get(i) or await db.products.find_one({"id": i})
            if it:
                items.append(clean(it))
        # Coverage is evaluated against the collection's intended audience (its member products' genders).
        child_rows, blocking = [], []
        for it in items:
            miss = []
            if not it.get("sizing_approved"):
                miss.append("size_chart")
            if not it.get("image_approved"):
                miss.append("image")
            if not (isinstance(it.get("price"), (int, float)) and it.get("price_verified")):
                miss.append("price")
            url = it.get("affiliate_url") or it.get("source_url") or ""
            if not (isinstance(url, str) and url.startswith("http") and it.get("link_verified")):
                miss.append("link")
            child_rows.append({"product_id": it.get("id"), "product": it.get("name"),
                               "gender": it.get("gender"), "sizes": it.get("sizes"),
                               "price": it.get("price"), "image_status": it.get("image_status"),
                               "blocking_reason": miss})
            if miss:
                blocking.extend(miss)
        overall = "READY" if (items and not blocking) else ("INCOMPLETE_SELECTED_AUDIENCE" if not items else "BLOCKED")
        coll_rows.append({
            "id": c.get("id"), "kind": "collection", "name": c.get("name"),
            "match_type": "exact_match" if c.get("match_type") in ("exact", "exact_match") else "coordinating",
            "coordination_method": c.get("coordination_method", ""),
            "result_format": c.get("result_format") or "multi_product_set",
            "occasion": c.get("occasion"), "product_count": len(items),
            "per_child_or_item": child_rows, "blocking_reasons": sorted(set(blocking)),
            "overall_status": overall,
            "collection_approved": bool(c.get("collection_approved")),
            "hidden": bool(c.get("hidden", True)),
        })
    return {
        "products": product_rows, "collections": coll_rows,
        "counts": {"product_drafts": len(product_rows), "collection_drafts": len(coll_rows)},
        "note": "No bulk approval. Approve each record individually; nothing is public until explicitly approved.",
    }




# Collection builder
class CollectionInput(BaseModel):
    name: str
    whom: str = "whole_family"  # boys, girls, sibling, whole_family
    occasion: str = "weekday"
    occasions: List[str] = []  # every occasion the set is appropriate for; `occasion` mirrors the first
    match_type: str = "coordinating"  # primary: exact_match | coordinating
    coordination_method: str = ""  # secondary method: same_color | same_brand | palette | pattern | ...
    result_format: str = "multi_product_set"  # individual_product | related_product_family | multi_product_set
    image: str = ""
    item_ids: List[str] = []
    free_shipping: bool = True
    verified_today: bool = True
    best_family_price: bool = False
    approved: bool = True
    featured: bool = False
    is_test: bool = False
    content_approved: bool = False
    collection_approved: bool = False


@api.get("/admin/collections")
async def admin_list_collections(include_test_only: bool = False, include_legacy: bool = False, admin: dict = Depends(require_admin)):
    q = {} if include_test_only else dict(NOT_TEST)
    if not include_legacy:
        q = {**q, **affiliation.AFFILIATED_Q, "stale_at": {"$exists": False}}  # unaffiliated-brand legacy (Leveret) and retired catalog mirrors stay out of the ordinary list
    colls = await db.collections.find(q).to_list(1000)
    return [clean(c) for c in colls if include_test_only or not _is_test_collection(c)]  # QA/demo fixtures never sit in the real admin list


def _collection_occasions_patch(data: dict) -> dict:
    """Normalise admin input: `occasions` (list) or legacy `occasion` -> canonical list + mirrored first label. Pajamas stays alone."""
    if "occasions" not in data and "occasion" not in data:
        return {}
    sel, bad = catalog_ingest.parse_occasions(data.get("occasions") or data.get("occasion") or "")
    if bad or not sel:
        raise HTTPException(400, f"Occasions must be chosen from {', '.join(catalog_ingest.OCCASIONS)}" + (f" (not: {', '.join(bad)})" if bad else "") + ".")
    if "pajamas" in sel and len(sel) > 1:
        raise HTTPException(400, "Pajamas may only carry the Pajamas occasion.")
    return {"occasions": sel, "occasion": sel[0]}


@api.post("/admin/collections")
async def admin_create_collection(data: CollectionInput, admin: dict = Depends(require_admin)):
    doc = {"id": str(uuid.uuid4()), **data.model_dump(), **_collection_occasions_patch(data.model_dump()), "created_at": now_iso()}
    await db.collections.insert_one(dict(doc))
    await log_admin("create_collection", doc["id"], admin)
    return clean(doc)


@api.put("/admin/collections/{cid}")
async def admin_update_collection(cid: str, data: dict, admin: dict = Depends(require_admin)):
    data.pop("_id", None)
    data.update(_collection_occasions_patch(data))
    await db.collections.update_one({"id": cid}, {"$set": data})
    return clean(await db.collections.find_one({"id": cid}))


@api.delete("/admin/collections/{cid}")
async def admin_delete_collection(cid: str, admin: dict = Depends(require_admin)):
    await db.collections.delete_one({"id": cid})
    return {"ok": True}


# AI seed library
class SeedInput(BaseModel):
    title: str
    description: str = ""
    gender: str = "unisex"
    category: str = "top"
    brand: str = ""
    color: str = ""
    price: float = 0
    image: str = ""
    modest: bool = True


@api.get("/admin/seeds")
async def admin_list_seeds(admin: dict = Depends(require_admin)):
    seeds = await db.ai_seed_deals.find({}).to_list(200)
    return [clean(s) for s in seeds]


@api.post("/admin/seeds")
async def admin_create_seed(data: SeedInput, admin: dict = Depends(require_admin)):
    doc = {"id": str(uuid.uuid4()), **data.model_dump(), "created_at": now_iso()}
    await db.ai_seed_deals.insert_one(dict(doc))
    return clean(doc)


@api.delete("/admin/seeds/{sid}")
async def admin_delete_seed(sid: str, admin: dict = Depends(require_admin)):
    await db.ai_seed_deals.delete_one({"id": sid})
    return {"ok": True}


# AI actions
@api.post("/admin/ai/ocr")
async def ai_ocr(file: UploadFile = File(...), admin: dict = Depends(require_admin)):
    content = await file.read()
    mime = file.content_type or "image/png"
    extracted = {}
    try:
        extracted = await ai_mod.ocr_extract_sale(content, mime)
    except Exception as e:
        logger.exception("ocr failed")
        raise HTTPException(500, f"AI OCR failed: {e}")
    draft = {
        "id": str(uuid.uuid4()),
        "title": extracted.get("title") or f"{extracted.get('store','Store')} Sale",
        "store": extracted.get("store", ""),
        "category": extracted.get("category", "mixed"),
        "brand": extracted.get("brand", ""),
        "percent_off": int(extracted.get("percent_off") or 0),
        "price_note": extracted.get("price_note", ""),
        "location": extracted.get("location", "Monsey, NY"),
        "valid_from": extracted.get("valid_from", ""),
        "valid_to": extracted.get("valid_to", ""),
        "modest": extracted.get("modest", True),
        "notes": extracted.get("notes", ""),
        "status": "ai_pending",
        "source": "ai_ocr",
        "last_verified": now_iso(),
        "created_at": now_iso(),
    }
    await db.sales.insert_one(dict(draft))
    await db.ai_logs.insert_one({
        "id": str(uuid.uuid4()), "action": "ocr_extract", "admin": admin["email"],
        "result": extracted, "sale_id": draft["id"], "created_at": now_iso(),
    })
    return {"draft": clean(draft), "extracted": extracted}


@api.post("/admin/ai/match")
async def ai_match(body: dict, admin: dict = Depends(require_admin)):
    seed_id = body.get("seed_id")
    seed = await db.ai_seed_deals.find_one({"id": seed_id}) if seed_id else None
    if not seed:
        raise HTTPException(400, "Seed deal not found")
    seed = clean(seed)
    candidates = [clean(p) for p in await db.products.find({}).to_list(200)]
    try:
        ranked = await ai_mod.rank_similar_products(seed, candidates)
    except Exception as e:
        logger.exception("match failed")
        raise HTTPException(500, f"AI matching failed: {e}")
    cmap = {c["id"]: c for c in candidates}
    enriched = [{**r, "product": cmap.get(r.get("id"))} for r in ranked if cmap.get(r.get("id"))]
    await db.ai_logs.insert_one({
        "id": str(uuid.uuid4()), "action": "match_rank", "admin": admin["email"],
        "seed_id": seed_id, "count": len(enriched), "created_at": now_iso(),
    })
    return {"ranked": enriched}


@api.get("/admin/ai/logs")
async def ai_logs(admin: dict = Depends(require_admin)):
    logs = await db.ai_logs.find({}).sort("created_at", -1).to_list(100)
    return [clean(l) for l in logs]


# ---------------- Email Papers (daily paper PDFs -> draft sales) ----------------
async def get_papers_settings():
    doc = await db.settings.find_one({"key": "papers"})
    if not doc:
        doc = {"key": "papers", "autopost": False}
        await db.settings.insert_one(dict(doc))
    return {"autopost": doc.get("autopost", False)}


@api.get("/admin/papers/settings")
async def papers_settings(admin: dict = Depends(require_admin)):
    return await get_papers_settings()


class AutopostInput(BaseModel):
    autopost: bool


@api.put("/admin/papers/settings")
async def set_papers_settings(data: AutopostInput, admin: dict = Depends(require_admin)):
    await db.settings.update_one({"key": "papers"}, {"$set": {"autopost": data.autopost}}, upsert=True)
    return await get_papers_settings()


async def _paper_extract_task(paper_id: str, content: bytes, mime: str, autopost: bool, admin_email: str):
    """Background: OCR/extract a PDF paper and create draft sales, updating the paper status."""
    try:
        extracted = await ai_mod.extract_sales_from_paper(content, mime)
    except Exception as e:
        logger.exception("paper extraction failed")
        await db.email_papers.update_one({"id": paper_id}, {"$set": {"status": "error", "error": str(e)}})
        return
    created, skipped = 0, 0
    for s in extracted:
        draft = await _make_draft_sale(s, paper_id, autopost, "email_paper")
        if draft is None:
            skipped += 1
        else:
            created += 1
    await db.email_papers.update_one({"id": paper_id}, {"$set": {"status": "done", "sale_count": created, "skipped": skipped}})
    await db.ai_logs.insert_one({
        "id": str(uuid.uuid4()), "action": "paper_extract", "admin": admin_email,
        "paper_id": paper_id, "count": created, "skipped": skipped, "autopost": autopost,
        "created_at": now_iso(),
    })


@api.post("/admin/papers/upload", status_code=202)
async def upload_paper(file: UploadFile = File(...), admin: dict = Depends(require_admin)):
    content = await file.read()
    mime = file.content_type or "application/pdf"
    filename = file.filename or "daily-paper.pdf"
    gid = await pdf_bucket.upload_from_stream(filename, content, metadata={"content_type": mime})
    paper_id = str(uuid.uuid4())
    settings = await get_papers_settings()
    autopost = settings["autopost"]
    paper = {
        "id": paper_id, "filename": filename, "gridfs_id": str(gid), "content_type": mime,
        "source": "upload", "status": "processing", "sale_count": 0,
        "autopost": autopost, "uploaded_by": admin["email"], "created_at": now_iso(),
    }
    await db.email_papers.insert_one(dict(paper))
    # Extraction can take a while — run it in the background and let the Admin Console poll /admin/papers.
    asyncio.create_task(_paper_extract_task(paper_id, content, mime, autopost, admin["email"]))
    return {
        "paper": paper, "sales": [], "autopost": autopost, "background": True,
        "message": f"Reading “{filename}” in the background — its sales will appear here shortly.",
    }


@api.get("/admin/papers")
async def list_papers(admin: dict = Depends(require_admin)):
    papers = await db.email_papers.find({}).sort("created_at", -1).to_list(200)
    return [clean(p) for p in papers]


@api.get("/admin/papers/{paper_id}/sales")
async def paper_sales(paper_id: str, admin: dict = Depends(require_admin)):
    sales = await db.sales.find({"paper_id": paper_id}).sort("created_at", -1).to_list(200)
    return [clean(s) for s in sales]


@api.get("/admin/papers/{paper_id}/pdf")
async def paper_pdf(paper_id: str, admin: dict = Depends(require_admin_flexible)):
    paper = await db.email_papers.find_one({"id": paper_id})
    if not paper or not paper.get("gridfs_id"):
        raise HTTPException(404, "PDF not found")
    grid_out = await pdf_bucket.open_download_stream(ObjectId(paper["gridfs_id"]))
    data = await grid_out.read()
    return Response(content=data, media_type=paper.get("content_type", "application/pdf"),
                    headers={"Content-Disposition": f"inline; filename={paper.get('filename','paper.pdf')}"})


@api.delete("/admin/papers/{paper_id}")
async def delete_paper(paper_id: str, admin: dict = Depends(require_admin)):
    paper = await db.email_papers.find_one({"id": paper_id})
    if paper and paper.get("gridfs_id"):
        try:
            await pdf_bucket.delete(ObjectId(paper["gridfs_id"]))
        except Exception:
            pass
    await db.sales.delete_many({"paper_id": paper_id})
    await db.email_papers.delete_one({"id": paper_id})
    return {"ok": True}


async def log_admin(action: str, target_id: str, admin: dict, extra: Optional[dict] = None, previous: Optional[dict] = None,
                    new: Optional[dict] = None, reason: str = "", target_type: str = ""):
    await db.admin_reviews.insert_one({
        "id": str(uuid.uuid4()), "action": action, "target_id": target_id, "target_type": target_type,
        "admin": admin["email"], "reviewer": admin["email"], "created_at": now_iso(),
        "previous": previous if previous is not None else {}, "new": new if new is not None else {}, "reason": reason or "", **(extra or {}),
    })


# ---------------- Web publications (magazine / website links -> draft sales) ----------------
def _dedupe_key(store: str, bucket: str, percent_off) -> str:
    base = f"{(store or '').strip().lower()}|{(bucket or '').strip().lower()}|{int(percent_off or 0)}"
    return re.sub(r"\s+", " ", base).strip()


def _local_tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/New_York")
    except Exception:
        return timezone(timedelta(hours=-4))  # fallback (EDT)


def _next_scan_date(weekday, hour=6, after_today: bool = True) -> str:
    """UTC ISO of the next date matching weekday (Mon=0..Sun=6) at `hour` US-Eastern time."""
    tz = _local_tz()
    now_local = datetime.now(tz)
    today = now_local.date()
    if weekday is None:
        target = today
    else:
        days_ahead = (int(weekday) - today.weekday()) % 7
        if days_ahead == 0 and after_today:
            days_ahead = 7
        target = today + timedelta(days=days_ahead)
    local_dt = datetime(target.year, target.month, target.day, int(hour or 0), 0, tzinfo=tz)
    return local_dt.astimezone(timezone.utc).isoformat()


def _next_scan_date_multi(weekdays, hour=6, after_today: bool = True) -> str:
    """Soonest next occurrence (UTC ISO) among several weekdays at `hour` ET."""
    days = [int(w) for w in (weekdays or []) if w is not None]
    if not days:
        return _next_scan_date(None, hour, after_today)
    return min(_next_scan_date(w, hour, after_today) for w in days)


async def _clean_bad_communities() -> int:
    """Repair sales where a raw address leaked into the community field so only
    genuine community names appear in filters (fixes '6 N. Airmont Rd.' issue)."""
    fixed = 0
    async for s in db.sales.find({"community": {"$exists": True, "$ne": ""}}):
        c = s.get("community")
        if _is_real_community(c):
            continue
        area = s.get("area") or ""
        new = area if _is_real_community(area) else "Monsey, NY"
        await db.sales.update_one({"_id": s["_id"]}, {"$set": {"community": new}})
        fixed += 1
    return fixed


def _expire_sales_query() -> dict:
    """Scope of the manual expiry cleanup: ONLY truly-expired storefront sale rows.
    Never affiliate deals, giveaways, or drafts — and it only ever touches db.sales, so
    collections, users, families, saved searches, sizing rows and affiliate records are untouched."""
    today = datetime.now(timezone.utc).date().isoformat()
    return {
        "valid_to": {"$ne": "", "$lt": today},
        "is_affiliate": {"$ne": True},
        "is_giveaway": {"$ne": True},
        "status": {"$nin": ["draft"]},
    }


@api.get("/admin/sales/expire-preview")
async def expire_preview(admin: dict = Depends(require_admin)):
    """Dry run — show exactly how many rows a cleanup would delete, plus a sample. Deletes nothing."""
    q = _expire_sales_query()
    n = await db.sales.count_documents(q)
    sample = await db.sales.find(q, {"title": 1, "store": 1, "valid_to": 1}).limit(10).to_list(10)
    return {"count": n, "sample": [clean(s) for s in sample]}


@api.post("/admin/sales/expire-now")
async def expire_now(admin: dict = Depends(require_admin), confirm: bool = False):
    """Protected, manual, audited expiry cleanup. Requires ?confirm=true after previewing the count.
    Removed from every startup/deploy path so deployments never delete data automatically."""
    q = _expire_sales_query()
    n = await db.sales.count_documents(q)
    if not confirm:
        raise HTTPException(status_code=400, detail={
            "error": "confirmation_required",
            "message": f"{n} expired storefront sale(s) will be permanently deleted. Re-send with confirm=true to proceed.",
            "count": n,
        })
    res = await db.sales.delete_many(q)
    await db.admin_audit.insert_one({
        "id": str(uuid.uuid4()), "action": "expire_sales",
        "admin_email": admin.get("email", "admin"), "admin_id": str(admin.get("_id", "")),
        "deleted_count": res.deleted_count, "scope": "expired storefront sales (non-affiliate, non-giveaway, non-draft)",
        "at": now_iso(),
    })
    return {"expired": res.deleted_count, "audited": True}


def _build_sale_doc(s: dict, dept: str, price: float, page, src: dict, key: str, autopost: bool) -> dict:
    paper_id = src["paper_id"]
    loc = s.get("location") or ""
    area = s.get("area") or ""
    explicit = s.get("community") or ""
    community = (explicit if _is_real_community(explicit)
                 else loc if _is_real_community(loc)
                 else area if _is_real_community(area)
                 else "Monsey, NY")
    return {
        "id": str(uuid.uuid4()),
        "title": s.get("title") or f"{s.get('store', 'Store')} Sale",
        "store": s.get("store", ""),
        "category": dept, "department": dept,
        "community": community,
        "brand": s.get("brand", ""),
        "percent_off": int(s.get("percent_off") or 0),
        "up_to": bool(s.get("up_to")),
        "price_note": s.get("price_note", ""), "price": price,
        "location": s.get("location") or "Monsey, NY",
        "valid_from": s.get("valid_from", ""), "valid_to": s.get("valid_to", ""),
        "image": DEPT_IMG.get(dept, DEPT_IMG["mixed"]), "source": src["source"], "paper_id": paper_id,
        "page": page, "source_key": src.get("source_key") or paper_id,
        "source_label": src.get("source_label", ""),
        "phone": s.get("phone", ""), "email": s.get("email", ""), "address": s.get("address", ""),
        "area": s.get("area", ""),
        "is_giveaway": bool(s.get("is_giveaway")),
        "dedupe_key": key,
        "status": "approved" if autopost else "ai_pending",
        "last_verified": now_iso(), "created_at": now_iso(),
    }


async def _make_draft_sale(s: dict, paper_id: str, autopost: bool, source: str,
                           source_key: str = "", source_label: str = ""):
    dept = _dept_of(s)
    price = _safe_float(s.get("price") or 0)
    page = _safe_int(s.get("page") or 0) or None
    key = _dedupe_key(s.get("store", ""), dept, s.get("percent_off"))
    if await db.sales.find_one({"dedupe_key": key}):
        return None  # duplicate guard
    src = {"source": source, "paper_id": paper_id, "source_key": source_key, "source_label": source_label}
    sale = _build_sale_doc(s, dept, price, page, src, key, autopost)
    await db.sales.insert_one(dict(sale))
    return clean(sale)


async def _ingest_extracted_sales(extracted, paper_id: str, autopost: bool, source: str,
                                  source_key: str, source_label: str):
    """Turn AI-extracted rows into draft sales; return (created, skipped_dupes)."""
    created, skipped = [], 0
    for s in extracted:
        draft = await _make_draft_sale(s, paper_id, autopost, source,
                                       source_key=source_key, source_label=source_label)
        if draft is None:
            skipped += 1
        else:
            created.append(draft)
    return created, skipped


async def _reasons_for_source(source_key: str, limit: int = 20) -> str:
    """Build an AI feedback block from the admin's past rejections for this source."""
    if not source_key:
        return ""
    docs = await db.rejection_reasons.find({"source_key": source_key}).sort("created_at", -1).to_list(limit)
    lines, seen = [], set()
    for d in docs:
        r = (d.get("reason") or "").strip()
        if not r:
            continue
        t = d.get("sale_title") or ""
        k = (t.lower(), r.lower())
        if k in seen:
            continue
        seen.add(k)
        lines.append(f'- "{t}" ({d.get("store", "")}): {r}')
    if not lines:
        return ""
    return ("\n\nADMIN REJECTION FEEDBACK — the admin previously REJECTED the following extracted items from this "
            "same source. Do NOT extract sales similar to these; skip anything matching these reasons:\n"
            + "\n".join(lines))


class WebSourceInput(BaseModel):
    url: str
    label: str = ""
    instructions: str = ""
    trusted: bool = False
    auto_scan: bool = False
    scan_interval_days: int = 7
    scan_weekday: Optional[int] = None  # 0=Mon .. 6=Sun
    scan_hour: Optional[int] = 6  # hour of day in US-Eastern


class WebSourceUpdate(BaseModel):
    label: Optional[str] = None
    instructions: Optional[str] = None
    trusted: Optional[bool] = None
    auto_scan: Optional[bool] = None
    scan_interval_days: Optional[int] = None
    scan_weekday: Optional[int] = None
    scan_hour: Optional[int] = None


@api.get("/admin/web-sources")
async def list_web_sources(admin: dict = Depends(require_admin)):
    srcs = await db.web_sources.find({}).sort("created_at", -1).to_list(100)
    return [clean(s) for s in srcs]


@api.post("/admin/web-sources")
async def add_web_source(data: WebSourceInput, admin: dict = Depends(require_admin)):
    domain = urlparse(data.url).netloc or data.url
    next_scan_at = None
    if data.auto_scan:
        next_scan_at = _next_scan_date(data.scan_weekday, data.scan_hour, after_today=False)
    doc = {
        "id": str(uuid.uuid4()), "url": data.url, "label": data.label or domain,
        "instructions": data.instructions, "trusted": data.trusted,
        "auto_scan": data.auto_scan, "scan_interval_days": max(1, data.scan_interval_days),
        "scan_weekday": data.scan_weekday, "scan_hour": data.scan_hour if data.scan_hour is not None else 6,
        "next_scan_at": next_scan_at,
        "last_scanned": None, "last_count": 0, "created_at": now_iso(),
    }
    await db.web_sources.insert_one(dict(doc))
    return clean(doc)


@api.put("/admin/web-sources/{sid}")
async def update_web_source(sid: str, data: WebSourceUpdate, admin: dict = Depends(require_admin)):
    patch = {k: v for k, v in data.model_dump().items() if v is not None}
    existing = await db.web_sources.find_one({"id": sid})
    if not existing:
        raise HTTPException(404, "Source not found")
    auto_on = patch.get("auto_scan", existing.get("auto_scan"))
    if auto_on and ("auto_scan" in patch or "scan_weekday" in patch or "scan_hour" in patch or not existing.get("next_scan_at")):
        weekday = patch.get("scan_weekday", existing.get("scan_weekday"))
        hour = patch.get("scan_hour", existing.get("scan_hour", 6))
        patch["next_scan_at"] = _next_scan_date(weekday, hour, after_today=False)
    await db.web_sources.update_one({"id": sid}, {"$set": patch})
    return clean(await db.web_sources.find_one({"id": sid}))


@api.delete("/admin/web-sources/{sid}")
async def delete_web_source(sid: str, admin: dict = Depends(require_admin)):
    await db.web_sources.delete_one({"id": sid})
    return {"ok": True}


class ScanInput(BaseModel):
    url: Optional[str] = None
    label: Optional[str] = ""
    instructions: Optional[str] = ""
    source_id: Optional[str] = None


FLIPBOOK_HOST_HINTS = ("issue.", "read.", "flip.", "digital.")
_AD_SIGNAL = re.compile(r"\$\s?\d|\d+\s?%|\b\d{3}[.\-]\d{3,4}\b|\bsale\b|\bstore\b|\bnew arrivals?\b|\bspecial\b|\bclearance\b", re.I)


def _resolve_flipbook(url: str, soup) -> Optional[str]:
    """If `url` is (or links to) a flipbook issue viewer, return the issue base url
    (e.g. https://issue.example.com/3145), else None."""
    parsed = urlparse(url)
    host, path = parsed.netloc, parsed.path
    m = re.match(r"^/(\d{2,})(?:/(\d+))?/?$", path)
    if host.startswith(FLIPBOOK_HOST_HINTS) and m:
        return f"{parsed.scheme}://{host}/{m.group(1)}"
    if soup is not None:
        for a in soup.find_all("a"):
            hm = re.match(r"^(https?://(?:issue|read|flip|digital)\.[^/]+/\d{2,})/?", a.get("href") or "")
            if hm:
                return hm.group(1)
    return None


def _flipbook_total_pages(marker_text: str) -> int:
    ints = [int(x) for x in re.findall(r"\d+", (marker_text or "")[:120])]
    small = [i for i in ints if 1 < i < 2000]
    return max(small) if small else 0


def _clean_flipbook_page(text: str) -> str:
    t = re.sub(r"^\ufeff?\s*\d+\s*[–\-]\s*Page\s+\d+[\d\s]*", "", text or "")  # leading "3145 – Page N 1 2 388"
    t = re.sub(r"[A-Za-z0-9+/]{20,}={0,2}\s*$", "", t)  # trailing relay/base64 cursor token
    return t.strip()


async def _crawl_flipbook(issue_url: str, max_pages: int = 400, concurrency: int = 24) -> list:
    """Fetch every page's text layer from a flipbook issue and keep ad-bearing pages."""
    async with httpx.AsyncClient(follow_redirects=True, timeout=20,
                                 headers={"User-Agent": "Mozilla/5.0 (SIBLINGO Reader)"}) as cx:
        async def page_text(pg: int) -> str:
            try:
                r = await cx.get(f"{issue_url}/{pg}/")
                soup = BeautifulSoup(r.text, "html.parser")
                for tag in soup(["script", "style", "noscript", "svg"]):
                    tag.decompose()
                return soup.get_text(separator=" ", strip=True)
            except Exception:
                return ""

        total = _flipbook_total_pages(await page_text(2)) or 40
        total = min(total, max_pages)
        sem = asyncio.Semaphore(concurrency)

        async def one(pg: int) -> str:
            async with sem:
                return await page_text(pg)

        texts = await asyncio.gather(*[one(p) for p in range(1, total + 1)])
    cleaned = [(pg, _clean_flipbook_page(t)) for pg, t in enumerate(texts, start=1)]
    return [(pg, c) for pg, c in cleaned if len(c) > 40 and _AD_SIGNAL.search(c)]


def _chunk_texts(pages: list, size: int = 18000) -> list:
    """`pages` is a list of (page_number, text). Prefix each page's text with a page marker
    so the AI can attribute each extracted sale to its flipbook page number."""
    chunks, buf = [], ""
    for pg, t in pages:
        marked = f"\n\n===== PAGE {pg} =====\n{t}"
        if buf and len(buf) + len(marked) > size:
            chunks.append(buf)
            buf = ""
        buf += marked
    if buf.strip():
        chunks.append(buf)
    return chunks


async def _flipbook_extract_task(issue_url: str, paper_id: str, source_id: Optional[str],
                                 instructions: str, autopost: bool, admin_email: str,
                                 max_chunks: int = 30):
    """Background: crawl a flipbook issue, read every ad page in chunks, create draft sales."""
    created, skipped = 0, 0
    try:
        instructions = (instructions or "") + await _reasons_for_source(issue_url)
        pages = await _crawl_flipbook(issue_url)
        chunks = _chunk_texts(pages)[:max_chunks]
        for ch in chunks:
            try:
                extracted = await ai_mod.extract_sales_from_text(ch, issue_url, instructions)
            except Exception:
                logger.exception("flipbook chunk extraction failed")
                continue
            for s in extracted:
                draft = await _make_draft_sale(s, paper_id, autopost, "web_paper",
                                               source_key=issue_url, source_label=issue_url)
                if draft is None:
                    skipped += 1
                else:
                    created += 1
            await db.email_papers.update_one({"id": paper_id}, {"$set": {"sale_count": created}})
        await db.email_papers.update_one({"id": paper_id}, {"$set": {"status": "done", "sale_count": created}})
        if source_id:
            await db.web_sources.update_one(
                {"id": source_id}, {"$set": {"last_scanned": now_iso(), "last_count": created}})
        await db.ai_logs.insert_one({
            "id": str(uuid.uuid4()), "action": "flipbook_scan", "admin": admin_email,
            "url": issue_url, "count": created, "skipped": skipped, "autopost": autopost,
            "created_at": now_iso(),
        })
    except Exception:
        logger.exception("flipbook task failed: %s", issue_url)
        await db.email_papers.update_one({"id": paper_id}, {"$set": {"status": "error"}})


async def _fetch_scan_url(url: str):
    """Normalise + GET a URL for scanning; raise HTTP 400 if it can't be fetched."""
    if not url.startswith("http"):
        url = "https://" + url
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=30,
                                     headers={"User-Agent": "Mozilla/5.0 (SIBLINGO Reader)"}) as cx:
            r = await cx.get(url)
            r.raise_for_status()
    except Exception as e:
        raise HTTPException(400, f"Could not fetch that link: {e}")
    return url, r


async def _extract_paper_or_flipbook(r, url: str, domain: str, inst_with_reasons: str):
    """Return (extracted, gridfs_id, issue_url). If issue_url is set, the caller should
    start background flipbook extraction instead of using `extracted`."""
    ctype = (r.headers.get("content-type") or "").lower()
    if "pdf" in ctype or url.lower().split("?")[0].endswith(".pdf"):
        content = r.content
        gid = await pdf_bucket.upload_from_stream(f"{domain}.pdf", content,
                                                  metadata={"content_type": "application/pdf"})
        extracted = await ai_mod.extract_sales_from_paper(content, "application/pdf", inst_with_reasons)
        return extracted, str(gid), None
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg"]):
        tag.decompose()
    # Flipbook / online-viewer publications: a single fetched page has almost no ads.
    # Detect, resolve the whole issue, then crawl + read every page in the background.
    issue_url = _resolve_flipbook(url, soup)
    if issue_url:
        return [], None, issue_url
    text = soup.get_text(separator=" ", strip=True)
    extracted = await ai_mod.extract_sales_from_text(text, url, inst_with_reasons)
    return extracted, None, None


async def _start_flipbook_scan(ctx: dict, issue_url: str) -> dict:
    paper = {
        "id": ctx["paper_id"], "filename": ctx["label"] or ctx["domain"], "source": "web",
        "source_url": issue_url, "gridfs_id": None, "content_type": "text/html",
        "trusted": ctx["trusted"], "status": "scanning", "sale_count": 0, "autopost": ctx["autopost"],
        "uploaded_by": ctx["admin_email"], "created_at": now_iso(),
    }
    await db.email_papers.insert_one(dict(paper))
    asyncio.create_task(_flipbook_extract_task(
        issue_url, ctx["paper_id"], ctx["source_id"], ctx["instructions"], ctx["autopost"], ctx["admin_email"]))
    return {
        "paper": paper, "sales": [], "skipped": 0, "autopost": ctx["autopost"],
        "background": True,
        "message": (f"Reading “{ctx['label'] or ctx['domain']}” in the background — a full magazine can take "
                    "a minute or two. Its sales will appear in the paper below as they're found; "
                    "use “Scan now” or refresh to see progress."),
    }


async def _finish_direct_scan(ctx: dict, extracted: list, gridfs_id: Optional[str]) -> dict:
    label_or_domain = ctx["label"] or ctx["domain"]
    paper = {
        "id": ctx["paper_id"], "filename": label_or_domain, "source": "web", "source_url": ctx["url"],
        "gridfs_id": gridfs_id, "content_type": "application/pdf" if gridfs_id else "text/html",
        "trusted": ctx["trusted"], "status": "done", "sale_count": 0, "autopost": ctx["autopost"],
        "uploaded_by": ctx["admin_email"], "created_at": now_iso(),
    }
    await db.email_papers.insert_one(dict(paper))
    created, skipped = await _ingest_extracted_sales(
        extracted, ctx["paper_id"], ctx["autopost"], "web_paper", ctx["url"], label_or_domain)
    await db.email_papers.update_one({"id": ctx["paper_id"]}, {"$set": {"sale_count": len(created)}})
    if ctx["source_id"]:
        await db.web_sources.update_one({"id": ctx["source_id"]},
                                        {"$set": {"last_scanned": now_iso(), "last_count": len(created)}})
    await db.ai_logs.insert_one({
        "id": str(uuid.uuid4()), "action": "web_scan", "admin": ctx["admin_email"],
        "url": ctx["url"], "count": len(created), "skipped": skipped,
        "autopost": ctx["autopost"], "created_at": now_iso(),
    })
    result = {"paper": {**paper, "sale_count": len(created)}, "sales": created,
              "skipped": skipped, "autopost": ctx["autopost"]}
    if not created:
        result["message"] = ("No new sales read from that page"
                             + (f" ({skipped} duplicates skipped)" if skipped else "")
                             + ". If it's an online flipbook magazine, paste its issue link "
                               "(e.g. issue.sitename.com/1234) or a direct PDF/flyer link.")
    return result


async def perform_scan(url: str, label: str, instructions: str, trusted: bool,
                       source_id: Optional[str], admin_email: str):
    url, r = await _fetch_scan_url(url)
    domain = urlparse(url).netloc or url
    settings = await get_papers_settings()
    autopost = bool(settings["autopost"]) or bool(trusted)
    reasons = await _reasons_for_source(url)
    ctx = {
        "paper_id": str(uuid.uuid4()), "url": url, "label": label, "domain": domain,
        "trusted": trusted, "autopost": autopost, "admin_email": admin_email,
        "source_id": source_id, "instructions": instructions,
    }
    try:
        extracted, gridfs_id, issue_url = await _extract_paper_or_flipbook(
            r, url, domain, (instructions or "") + reasons)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("web extraction failed")
        raise HTTPException(500, f"AI could not read that publication: {e}")

    if issue_url:
        return await _start_flipbook_scan(ctx, issue_url)
    return await _finish_direct_scan(ctx, extracted, gridfs_id)


@api.post("/admin/web-sources/scan")
async def scan_web_source(data: ScanInput, admin: dict = Depends(require_admin)):
    url, label, instructions, trusted, source_id = data.url, data.label, data.instructions, False, data.source_id
    if source_id:
        src = await db.web_sources.find_one({"id": source_id})
        if not src:
            raise HTTPException(404, "Source not found")
        url = src["url"]
        label = src.get("label", "")
        instructions = src.get("instructions", "")
        trusted = src.get("trusted", False)
    if not url:
        raise HTTPException(400, "A url is required")
    return await perform_scan(url, label, instructions, trusted, source_id, admin["email"])


# ---------------- Gmail: auto-pull paper PDFs from the inbox ----------------
async def _get_gmail_doc() -> dict:
    doc = await db.settings.find_one({"key": "gmail"})
    return doc or {"key": "gmail", "connected": False, "senders": [], "auto_pull": False,
                   "scan_weekday": None, "scan_hour": 6, "processed_ids": []}


async def _save_gmail(patch: dict):
    await db.settings.update_one({"key": "gmail"}, {"$set": patch}, upsert=True)


async def _ingest_pdf_bytes(content: bytes, mime: str, filename: str, uploaded_by: str,
                            opts: dict = None):
    """Store a PDF, run the AI extractor and create draft sales — mirrors a manual upload.
    opts: {extra: dict, instructions: str, source_key: str, area: str}."""
    opts = opts or {}
    extra, instructions = opts.get("extra"), opts.get("instructions", "")
    source_key, area = opts.get("source_key", ""), opts.get("area", "")
    community = opts.get("community", "")
    settings = await get_papers_settings()
    autopost = settings["autopost"]
    gid = await pdf_bucket.upload_from_stream(filename, content, metadata={"content_type": mime})
    paper_id = str(uuid.uuid4())
    paper = {
        "id": paper_id, "filename": filename, "gridfs_id": str(gid), "content_type": mime,
        "source": "gmail", "status": "processing", "sale_count": 0, "autopost": autopost,
        "uploaded_by": uploaded_by, "created_at": now_iso(), **(extra or {}),
    }
    await db.email_papers.insert_one(dict(paper))
    try:
        extracted = await ai_mod.extract_sales_from_paper(content, mime, instructions)
    except Exception as e:
        logger.exception("gmail paper extraction failed")
        await db.email_papers.update_one({"id": paper_id}, {"$set": {"status": "error", "error": str(e)}})
        return paper_id, 0, 0
    created, skipped = 0, 0
    for s in extracted:
        if area:
            s.setdefault("area", area)
        if community:
            s.setdefault("community", community)
        draft = await _make_draft_sale(s, paper_id, autopost, "email_paper",
                                       source_key=source_key or uploaded_by, source_label=uploaded_by)
        if draft is None:
            skipped += 1
        else:
            created += 1
    await db.email_papers.update_one({"id": paper_id}, {"$set": {"status": "done", "sale_count": created, "skipped": skipped}})
    return paper_id, created, skipped


async def _ingest_gmail_attachment(att: dict, doc: dict, source_key: str, reasons: str,
                                   force_reingest: bool, tracking: dict):
    """Dedup + ingest one Gmail PDF attachment, updating `tracking` (files/hashes seen and new).
    Returns (papers, created, skipped, skipped_dupes)."""
    dup, fname, fhash = _pdf_is_processed(att, tracking["files"], tracking["hashes"])
    if dup and not force_reingest:
        return 0, 0, 0, 1
    area = att.get("area", "")
    # Community edition: prefer the community subfolder it was filed in, otherwise auto-detect
    # from the subject/body (handles many editions sent from the SAME sender address).
    community, community_source = _resolve_gmail_community(
        area, att.get("subject", ""), att.get("body", ""))
    _, created, skipped = await _ingest_pdf_bytes(
        att["content"], att["mime"], att["filename"], f"gmail:{doc.get('email','')}",
        opts={"extra": {"gmail_subject": att.get("subject", ""), "gmail_from": att.get("sender", ""),
                        "area": area, "community": community or "Monsey, NY",
                        "community_detected": community, "community_source": community_source},
              "instructions": reasons, "source_key": source_key, "area": area,
              "community": community})
    if fname:
        tracking["files"].add(fname)
        tracking["new_files"].append(fname)
    tracking["hashes"].add(fhash)
    tracking["new_hashes"].append(fhash)
    return 1, created, skipped, 0


async def _gmail_pull(triggered_by: str, query: str = None, ignore_processed: bool = False,
                      force_reingest: bool = False) -> dict:
    doc = await _get_gmail_doc()
    if not gmail_svc.is_configured():
        raise HTTPException(400, "Gmail is not set up yet — add Google credentials first.")
    if not doc.get("connected") or not doc.get("token"):
        raise HTTPException(400, "Gmail is not connected yet.")
    processed = set(doc.get("processed_ids", []))
    processed_files = set(doc.get("processed_files", []))
    processed_hashes = set(doc.get("processed_hashes", []))
    attachments, refreshed, checked = [], None, 0
    label_parent = doc.get("label_parent") or "uptoo"
    try:
        attachments, refreshed, checked = await asyncio.to_thread(
            gmail_svc.fetch_pdf_attachments, doc["token"], doc.get("senders", []),
            processed, 40, query, ignore_processed, label_parent)
    except Exception as e:
        logger.exception("gmail fetch failed")
        raise HTTPException(502, f"Could not read Gmail: {e}")
    if refreshed:
        await _save_gmail({"token": refreshed})
    papers, created_total, skipped_total, skipped_dupes = 0, 0, 0, 0
    new_ids = list(processed)
    new_files = list(processed_files)
    new_hashes = list(processed_hashes)
    source_key = f"gmail:{doc.get('email','')}"
    reasons = await _reasons_for_source(source_key)
    tracking = {"files": processed_files, "new_files": new_files,
                "hashes": processed_hashes, "new_hashes": new_hashes}
    for att in attachments:
        new_ids.append(att["msg_id"])
        if att.get("empty"):
            continue
        p, c, sk, sd = await _ingest_gmail_attachment(
            att, doc, source_key, reasons, force_reingest, tracking)
        papers += p
        created_total += c
        skipped_total += sk
        skipped_dupes += sd
    await _save_gmail({
        "processed_ids": new_ids[-500:], "processed_files": new_files[-500:],
        "processed_hashes": new_hashes[-500:], "last_pull_at": now_iso(),
        "last_count": created_total, "last_papers": papers, "last_checked": checked,
        "last_skipped_dupes": skipped_dupes, "last_trigger": triggered_by,
    })
    return {"papers": papers, "sales": created_total, "skipped": skipped_total,
            "skipped_dupes": skipped_dupes, "checked": checked}


@api.get("/admin/gmail/status")
async def gmail_status(admin: dict = Depends(require_admin)):
    doc = await _get_gmail_doc()
    return {
        "configured": gmail_svc.is_configured(),
        "connected": bool(doc.get("connected")),
        "email": doc.get("email", ""),
        "senders": doc.get("senders", []),
        "label_parent": doc.get("label_parent") or "uptoo",
        "auto_pull": bool(doc.get("auto_pull")),
        "scan_weekday": doc.get("scan_weekday"),
        "scan_weekdays": doc.get("scan_weekdays")
        or ([doc["scan_weekday"]] if doc.get("scan_weekday") is not None else []),
        "scan_hour": doc.get("scan_hour", 6),
        "last_pull_at": doc.get("last_pull_at"),
        "last_count": doc.get("last_count", 0),
        "next_pull_at": doc.get("next_pull_at"),
    }


def _gmail_redirect() -> str:
    uri = os.environ.get("GMAIL_REDIRECT_URI")
    if not uri:
        raise HTTPException(500, "GMAIL_REDIRECT_URI is not configured")
    return uri


def _gmail_frontend_base() -> str:
    return _gmail_redirect().split("/api/")[0]


@api.post("/admin/gmail/authorize")
async def gmail_authorize(admin: dict = Depends(require_admin)):
    if not gmail_svc.is_configured():
        raise HTTPException(400, "Gmail is not set up yet — add Google credentials first.")
    redirect = _gmail_redirect()
    state = secrets.token_urlsafe(24)
    url, verifier = gmail_svc.authorization_url(state, redirect)
    await db.gmail_oauth_states.insert_one(
        {"state": state, "code_verifier": verifier, "created_at": now_iso()})
    return {"url": url}


@api.get("/oauth/gmail/callback")
async def gmail_callback(state: str = "", code: str = "", error: str = ""):
    base = _gmail_frontend_base()
    if error or not code:
        return RedirectResponse(gmail_svc.frontend_url(base, "/admin?gmail=error"))
    st = await db.gmail_oauth_states.find_one({"state": state})
    if not st:
        return RedirectResponse(gmail_svc.frontend_url(base, "/admin?gmail=error"))
    await db.gmail_oauth_states.delete_one({"state": state})
    verifier = st.get("code_verifier")
    try:
        result = await asyncio.to_thread(gmail_svc.exchange_code, code, _gmail_redirect(), verifier)
    except Exception:
        logger.exception("gmail token exchange failed")
        return RedirectResponse(gmail_svc.frontend_url(base, "/admin?gmail=error"))
    await _save_gmail({"connected": True, "email": result["email"], "token": result["token"],
                       "connected_at": now_iso()})
    return RedirectResponse(gmail_svc.frontend_url(base, "/admin?gmail=connected"))


class GmailSendersInput(BaseModel):
    senders: List[str] = []


@api.post("/admin/gmail/senders")
async def gmail_set_senders(data: GmailSendersInput, admin: dict = Depends(require_admin)):
    cleaned = []
    for s in data.senders:
        s = (s or "").strip().lower()
        if s and "@" in s and s not in cleaned:
            cleaned.append(s)
    await _save_gmail({"senders": cleaned})
    return {"senders": cleaned}


class GmailSettingsInput(BaseModel):
    auto_pull: bool = False
    scan_weekday: Optional[int] = None  # legacy single-day (kept for back-compat)
    scan_weekdays: Optional[List[int]] = None  # multi-day selection (Mon=0..Sun=6)
    scan_hour: Optional[int] = 6


@api.post("/admin/gmail/settings")
async def gmail_set_settings(data: GmailSettingsInput, admin: dict = Depends(require_admin)):
    weekdays = data.scan_weekdays
    if weekdays is None and data.scan_weekday is not None:
        weekdays = [data.scan_weekday]
    weekdays = sorted({int(w) for w in (weekdays or []) if 0 <= int(w) <= 6})
    if data.auto_pull and not weekdays:
        weekdays = [6]  # default to Sunday so auto-pull stays scheduled, not daily
    hour = data.scan_hour if data.scan_hour is not None else 6
    patch = {
        "auto_pull": data.auto_pull,
        "scan_weekdays": weekdays,
        "scan_weekday": weekdays[0] if weekdays else None,  # keep legacy field in sync
        "scan_hour": hour,
    }
    if data.auto_pull:
        patch["next_pull_at"] = _next_scan_date_multi(weekdays, hour, after_today=False)
    await _save_gmail(patch)
    return await gmail_status(admin)


@api.post("/admin/gmail/pull")
async def gmail_pull_now(admin: dict = Depends(require_admin)):
    result = await _gmail_pull(admin["email"])
    return result


class RepullBody(BaseModel):
    date: str  # YYYY-MM-DD
    mode: str = "since"  # "since" = from date onwards, "day" = just that single day
    sender: Optional[str] = None


@api.post("/admin/gmail/repull")
async def gmail_repull(body: RepullBody, admin: dict = Depends(require_admin)):
    """Re-read past emails (ignoring the 'already seen' memory) from a date; still skips
    duplicate deals. mode='since' pulls from the date onwards, mode='day' just that day."""
    try:
        day = datetime.fromisoformat(body.date).date()
    except ValueError:
        raise HTTPException(400, "Please provide a valid date.")
    after = day.isoformat().replace("-", "/")
    before = None
    if body.mode == "day":
        before = (day + timedelta(days=1)).isoformat().replace("-", "/")
    doc = await _get_gmail_doc()
    query = gmail_svc._gmail_query(doc.get("senders", []), after=after, before=before,
                                   sender=(body.sender or "").strip() or None)
    return await _gmail_pull(admin["email"], query=query, ignore_processed=True, force_reingest=True)


@api.post("/admin/gmail/disconnect")
async def gmail_disconnect(admin: dict = Depends(require_admin)):
    await _save_gmail({"connected": False, "token": None, "email": ""})
    return {"ok": True}


def _compute_source_next_scan(src: dict) -> str:
    weekday = src.get("scan_weekday")
    if weekday is not None:
        return _next_scan_date(weekday, src.get("scan_hour", 6), after_today=True)
    interval = int(src.get("scan_interval_days", 7))
    return (datetime.now(timezone.utc) + timedelta(days=interval)).isoformat()


async def _run_due_web_scans(now: str):
    for src in await db.web_sources.find({"auto_scan": True}).to_list(200):
        nxt = src.get("next_scan_at")
        if nxt and nxt > now:
            continue
        try:
            await perform_scan(src["url"], src.get("label", ""), src.get("instructions", ""),
                               src.get("trusted", False), src["id"], "auto-scan")
        except Exception:
            logger.exception("auto scan failed: %s", src.get("url"))
        await db.web_sources.update_one(
            {"id": src["id"]}, {"$set": {"next_scan_at": _compute_source_next_scan(src)}})


async def _maybe_run_gmail_autopull(now: str):
    gdoc = await _get_gmail_doc()
    if not (gdoc.get("connected") and gdoc.get("auto_pull") and gmail_svc.is_configured()
            and (not gdoc.get("next_pull_at") or gdoc["next_pull_at"] <= now)):
        return
    try:
        await _gmail_pull("auto")
    except Exception:
        logger.exception("gmail auto-pull failed")
    wds = gdoc.get("scan_weekdays") or ([gdoc["scan_weekday"]] if gdoc.get("scan_weekday") is not None else [])
    await _save_gmail({"next_pull_at": _next_scan_date_multi(wds, gdoc.get("scan_hour", 6), after_today=True)})


async def collection_alerts_loop():
    """Curated-collection alerts only (sales division disabled)."""
    await asyncio.sleep(20)
    while True:
        try:
            await _refresh_collection_alerts()
        except Exception:
            logger.exception("collection_alerts_loop error")
        await asyncio.sleep(3600)


async def email_digest_loop():
    """Daily saved-search email digest: runs once per UTC day at/after DIGEST_HOUR_UTC (default 13:00). Silent when nothing new."""
    await asyncio.sleep(60)
    hour = int(os.environ.get("DIGEST_HOUR_UTC") or 13)
    while True:
        try:
            if datetime.now(timezone.utc).hour >= hour:
                await email_service.run_daily_digests()
                await run_standout_find_digests()
        except Exception:
            logger.exception("email_digest_loop error")
        await asyncio.sleep(1800)


async def sms_digest_loop():
    """Daily saved-search SMS digest alongside the email digest; inactive until verified and enabled."""
    await asyncio.sleep(75)
    hour = int(os.environ.get("DIGEST_HOUR_UTC") or 13)
    while True:
        try:
            if datetime.now(timezone.utc).hour >= hour:
                await sms_service.run_daily_sms_digests()
        except Exception:
            logger.exception("sms_digest_loop error")
        await asyncio.sleep(1800)


async def auto_scan_loop():
    await asyncio.sleep(20)
    while True:
        try:
            now = datetime.now(timezone.utc).isoformat()
            await _run_due_web_scans(now)
            await _maybe_run_gmail_autopull(now)
            await _refresh_collection_alerts()
        except Exception:
            logger.exception("auto_scan_loop error")
        await asyncio.sleep(3600)


# ==================== Siblingo Sizing Intelligence Engine ====================
WORKBOOK_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "sizing_workbook.xlsx")
# Bump this whenever the parse/normalization changes so deployed envs auto-refresh stale imports.
SIZING_DATA_VERSION = 6
MANUAL_ROWS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "manual_sizing_rows.json")


async def import_sizing_workbook(force: bool = False) -> dict:
    """Load the workbook into editable DB collections. Self-healing: re-imports when the stored data
    is stale (older data version) or unhealthy (approved rows missing their Standard Band, which
    silently breaks all cross-brand conversion). Otherwise idempotent.
    Guarded by LEGACY_SIZING_WRITES (spec v2): when not 'on', legacy stores are frozen — no delete/re-import ever runs."""
    if os.environ.get("LEGACY_SIZING_WRITES", "off").lower() != "on":
        logger.info("LEGACY_SIZING_WRITES=off — legacy sizing import skipped (stores frozen)")
        return {"ok": True, "skipped": True, "frozen": True, "rows": await db.sizing_rows.count_documents({})}
    have = await db.sizing_rows.count_documents({})
    if have and not force:
        ver_doc = await db.settings.find_one({"key": "sizing_data_version"})
        stored_ver = (ver_doc or {}).get("value")
        banded = await db.sizing_rows.count_documents({"status": "Approved", "std_band": {"$nin": ["", None]}})
        if stored_ver == SIZING_DATA_VERSION and banded > 0:
            return {"ok": True, "skipped": True, "rows": have}
        logger.warning("sizing data stale/unhealthy (version=%s, approved-with-band=%s) — forcing re-import",
                       stored_ver, banded)
        force = True
    if not os.path.exists(WORKBOOK_PATH):
        logger.warning("sizing workbook not found at %s", WORKBOOK_PATH)
        return {"ok": False, "error": "workbook missing"}
    data = size_engine.parse_workbook(WORKBOOK_PATH)
    manual, manual_reg, replace_charts = size_engine.load_manual_rows(MANUAL_ROWS_PATH, data["scale"])
    for coll in ("sizing_rows", "std_scale", "brand_registry", "product_intake_rules"):
        await db[coll].delete_many({})
    for i, r in enumerate(data["rows"]):
        r["id"] = r["record_id"] or f"SZ-AUTO-{i}"
    all_rows = size_engine.merge_manual(data["rows"], manual, replace_charts)
    if all_rows:
        await db.sizing_rows.insert_many([dict(r) for r in all_rows])
    if data["scale"]:
        await db.std_scale.insert_many([dict(s) for s in data["scale"]])
    # registry = workbook registry + documented manual entries (Carter's, OshKosh) not already listed
    registry = list(data["registry"])
    have_brands = {size_engine._bn(s.get("brand")) for s in registry}
    for m in manual_reg:
        if size_engine._bn(m.get("brand")) not in have_brands:
            registry.append(dict(m))
            have_brands.add(size_engine._bn(m.get("brand")))
    if registry:
        await db.brand_registry.insert_many([dict(s) for s in registry])
    if data["intake"]:
        await db.product_intake_rules.insert_many([dict(s) for s in data["intake"]])
    await db.settings.update_one({"key": "sizing_sources"},
                                 {"$set": {"key": "sizing_sources", "map": data["sources"]}}, upsert=True)
    await db.settings.update_one({"key": "sizing_data_version"},
                                 {"$set": {"key": "sizing_data_version", "value": SIZING_DATA_VERSION}}, upsert=True)
    banded = sum(1 for r in all_rows if r.get("std_band"))
    logger.info("sizing workbook imported: %s rows (%s manual, %s with Standard Band)",
                len(all_rows), len(manual), banded)
    return {"ok": True, "rows": len(all_rows), "manual_rows": len(manual), "scale": len(data["scale"]),
            "brands": len(registry), "intake_rules": len(data["intake"]), "with_band": banded}


async def _load_engine_data() -> dict:
    rows = await db.sizing_rows.find({}).to_list(5000)
    scale = await db.std_scale.find({}).sort("height_min", 1).to_list(100)
    src = await db.settings.find_one({"key": "sizing_sources"})
    return {"rows": [clean(r) for r in rows], "scale": [clean(s) for s in scale],
            "sources": (src or {}).get("map", {})}


class EngineRecommendInput(BaseModel):
    target_brand: str
    department: str = ""
    clothing_type: str = ""
    fit: str = "Regular"
    source_brand: str = ""
    source_department: str = ""
    source_clothing_type: str = ""
    source_fit: str = ""
    source_size: str = ""
    height: Optional[float] = None
    preferred_fit: Optional[str] = "regular"  # parent preference: fitted | regular | roomy
    child_id: Optional[str] = None  # required for any answer: recommendations come only from the child's measured values


def _size_num(s):
    m = re.search(r"\d+\.?\d*", str(s or ""))
    return float(m.group()) if m else None


def _apply_chart_boundary_guard(res: dict, rows: list, height_in) -> dict:
    """C5 post-processor (engine FROZEN): when the child's measured height lies outside the approved height
    range of the chart that produced the recommendation, abstain instead of extrapolating from the
    open-ended top/bottom band. Tolerance 0.5 in for rounding. Source-size conversions (no height) untouched."""
    if height_in is None or not res or not res.get("available"):
        return res
    rec = res.get("recommended") or {}
    brand = rec.get("brand") or res.get("brand")
    ct, dept, fit = rec.get("clothing_type") or res.get("clothing_type"), rec.get("department"), rec.get("fit") or res.get("fit") or "Regular"
    hs = [(float(r["height_min"]), float(r["height_max"])) for r in rows
          if (r.get("brand") or "") == brand and (r.get("clothing_type") or "") == ct
          and (not dept or (r.get("department") or "") == dept) and (r.get("fit") or "Regular") == fit
          and (r.get("status") or "").strip().lower() == "approved"
          and r.get("height_min") is not None and r.get("height_max") is not None]
    if not hs:
        return res
    lo, hi = min(h[0] for h in hs), max(h[1] for h in hs)
    try:
        h = float(height_in)
    except (TypeError, ValueError):
        return res
    if lo - 0.5 <= h <= hi + 0.5:
        return res
    out = dict(res)
    out.update({"available": False, "recommended": None, "alternate": None, "confidence": None,
                "reason": "outside_chart_boundary", "chart_height_range_in": [lo, hi],
                "explanation": f"Height {h:g} in is outside the approved {brand} {ct} chart ({lo:g}–{hi:g} in). "
                               "We don't extrapolate beyond the retailer's chart — please check the retailer's size chart directly."})
    return out


def _apply_conflict_guard(res: dict, d: dict, *, target_brand, department, clothing_type, fit, height_in, source) -> dict:
    """C2/C5 post-processor (engine FROZEN): when a known brand+size AND a measured height are both supplied,
    they are independent signals. If the height-only answer on the same target chart lands 2+ sizes away
    from the size-conversion answer, the inputs conflict -> abstain with both readings shown (no silent
    guess). A one-size difference keeps the conversion but is disclosed as the alternate reading."""
    if not (source and height_in is not None and res and res.get("available")):
        return res
    alt = size_engine.recommend(d["rows"], d["scale"], sources=d["sources"], target_brand=target_brand,
                                department=department, clothing_type=clothing_type, fit=fit, source=None, height=height_in)
    alt = _apply_chart_boundary_guard(alt, d["rows"], height_in)
    rec = res.get("recommended") or {}
    conv_size, h_size = rec.get("size"), ((alt.get("recommended") or {}).get("size") if alt.get("available") else None)
    if not conv_size:
        return res
    brand = rec.get("brand") or res.get("brand")
    ct = rec.get("clothing_type") or res.get("clothing_type")
    order = sorted({(float(r["height_min"]), str(r["retailer_size"])) for r in d["rows"]
                    if (r.get("brand") or "") == brand and (r.get("clothing_type") or "") == ct
                    and (r.get("fit") or "Regular") == (rec.get("fit") or fit or "Regular")
                    and (r.get("status") or "").strip().lower() == "approved" and r.get("height_min") is not None})
    sizes = []
    for _, sz in order:
        if sz not in sizes:
            sizes.append(sz)
    if h_size is None:
        gap = None if alt.get("reason") != "outside_chart_boundary" else 99
    else:
        gap = abs(sizes.index(conv_size) - sizes.index(h_size)) if conv_size in sizes and h_size in sizes else None
    out = dict(res)
    out["height_reading"] = {"size": h_size, "reason": alt.get("reason"), "confidence": alt.get("confidence")}
    if gap is None:
        return out
    if gap >= 2:
        out.update({"available": False, "recommended": None, "alternate": None, "confidence": None, "reason": "conflicting_inputs",
                    "explanation": (f"Your known {source.get('brand')} size {source.get('size')} converts to {brand} {conv_size}, but a height of "
                                    f"{float(height_in):g} in points to {('size ' + h_size) if h_size else 'outside this chart'}. These inputs conflict, "
                                    "so we won't guess — please re-check the measurement or the current size.")})
    elif gap == 1:
        out["explanation"] = (out.get("explanation") or "") + f" Height reading on the same chart: size {h_size} (shown as alternate)."
        out["alternate"] = {"size": h_size}
        if out.get("confidence") == "High":
            out["confidence"] = "Medium"
    return out


def _apply_preferred_fit(rec: dict, preferred_fit: str) -> dict:
    """Parent PREFERRED FIT (fitted/regular/roomy) may ONLY break a genuine tie when the engine
    returned BOTH a primary size and a chart-supported adjacent alternate. It never invents a size,
    never overrides snug-fit sleepwear/fire-safety, and never changes a single-supported result."""
    pf = (preferred_fit or "regular").strip().lower()
    rec["preferred_fit"] = pf
    rec["preferred_fit_applied"] = False
    if not rec.get("available") or pf == "regular":
        return rec
    primary = rec.get("recommended") or {}
    alt = rec.get("alternate") or {}
    if not primary or not alt or not alt.get("size"):
        return rec  # only one chart-supported size -> preference cannot change it
    ps, asz = _size_num(primary.get("size")), _size_num(alt.get("size"))
    if ps is None or asz is None or ps == asz:
        return rec
    smaller, larger = (primary, alt) if ps < asz else (alt, primary)
    ct = (primary.get("clothing_type") or rec.get("clothing_type") or "").lower()
    if pf == "fitted":
        if "pajama" in ct or "sleep" in ct:  # fire-safety: never size down snug sleepwear
            rec["preferred_fit_note"] = "Snug-fit sleepwear safety: not sized down despite Fitted preference."
            return rec
        chosen = smaller
    elif pf == "roomy":
        chosen = larger
    else:
        return rec
    if chosen is not primary:
        rec["recommended"] = chosen
        rec["alternate"] = primary
        rec["preferred_fit_applied"] = True
        rec["explanation"] = (f"Both {smaller.get('size')} and {larger.get('size')} are chart-supported; "
                              f"{pf.capitalize()} preference selected size {chosen.get('size')}. "
                              + (rec.get("explanation") or ""))
    return rec


@api.post("/sizing/recommend")
async def sizing_recommend(data: EngineRecommendInput, user: dict = Depends(get_current_user)):
    """Retired label-to-label finder. With `child_id` the answer is computed from eligible canonical rows of the target
    brand's ACTIVE verified chart against the child's measured values; without one nothing is recommended. Workbook rows
    are never used for a recommendation (kept as history only)."""
    brand = data.target_brand.strip()
    category = sizing_gate.category_for(data.clothing_type)
    if not data.child_id:
        return {"available": False, "engine": "retired_legacy", "retired": True, "brand": brand, "clothing_type": data.clothing_type, "fit": data.fit, "recommended": None, "alternate": None, "confidence": None,
                "explanation": sizing_gate.RETIRED_NOTE, "source_url": None}
    fam = await db.families.find_one({"user_id": str(user["_id"])})
    child = next((c for c in ((fam or {}).get("children") or []) if c.get("id") == data.child_id), None)
    if not child:
        raise HTTPException(404, "Child not found")
    dept = (data.department or "").strip().lower() or None
    res = await sizing_gate.canonical_recommend(child, brand, category, department=dept if dept in ("baby", "toddler", "kids", "teen") else None, fit=(data.fit or "regular").strip().lower(), garment=sizing_gate.garment_for(data.clothing_type))
    return sizing_gate.as_legacy_shape(res, brand, category)


class SizingTestProfile(BaseModel):
    """Anonymous, read-only sizing-test profile. NOTHING here is persisted."""
    dob: Optional[str] = None
    age_years: Optional[float] = None
    gender: Optional[str] = None          # boy/girl/unisex OR department (boys/girls/baby/toddler)
    department: Optional[str] = None
    height: Optional[float] = None
    height_unit: Optional[str] = "in"     # in | cm
    weight: Optional[float] = None
    weight_unit: Optional[str] = "lb"     # lb | kg
    chest: Optional[float] = None
    waist: Optional[float] = None
    hip: Optional[float] = None
    inseam: Optional[float] = None
    known_brand: Optional[str] = None
    known_size: Optional[str] = None
    known_clothing_type: Optional[str] = None
    retailer_fit: Optional[str] = None    # official garment cut: Regular/Slim/Husky/Plus
    target_brand: str = ""
    clothing_type: str = ""
    desired_fit: Optional[str] = "regular"  # parent preference: fitted/regular/roomy


def _to_inches(v, unit):
    if v is None:
        return None
    return round(float(v) / 2.54, 2) if (unit or "in").lower() == "cm" else float(v)


@api.post("/sizing/test-harness")
async def sizing_test_harness(p: SizingTestProfile, user: dict = Depends(get_current_user)):
    """READ-ONLY sizing validation harness. Accepts an anonymous test profile and returns a full,
    explainable recommendation WITHOUT creating/saving any child, search, alert or customer record
    (no DB writes at all). Used to validate the FROZEN deterministic engine against real-person data."""
    d = await _load_engine_data()
    height_in = _to_inches(p.height, p.height_unit)
    department = (p.department or p.gender or "").strip()
    # unit conversions are EXACT (not estimates); body measures (chest/waist/hip/inseam) and weight
    # are NOT consumed by the frozen apparel engine and are never fabricated into a chart lookup.
    derived, missing = [], []
    if p.height and (p.height_unit or "in").lower() == "cm":
        derived.append({"field": "height_in", "value": height_in, "basis": "exact cm->in conversion", "estimate": False})
    source = None
    if p.known_size and p.known_brand:
        source = {"brand": p.known_brand.strip(), "department": department,
                  "clothing_type": (p.known_clothing_type or p.clothing_type or "").strip(),
                  "fit": (p.retailer_fit or "Regular").strip(), "size": str(p.known_size).strip()}
    if not source and height_in is None:
        missing.append("a known brand+size OR a verified height")
    res = size_engine.recommend(
        d["rows"], d["scale"], sources=d["sources"],
        target_brand=(p.target_brand or "").strip(), department=department,
        clothing_type=(p.clothing_type or "").strip(), fit=(p.retailer_fit or "Regular").strip(),
        source=source, height=height_in)
    res = _apply_chart_boundary_guard(res, d["rows"], height_in)
    res = _apply_conflict_guard(res, d, target_brand=(p.target_brand or "").strip(), department=department,
                                clothing_type=(p.clothing_type or "").strip(), fit=(p.retailer_fit or "Regular").strip(),
                                height_in=height_in, source=source)
    res = _apply_ct_fallback_label(res, (p.clothing_type or "").strip())
    res = _apply_preferred_fit(res, p.desired_fit)
    if not res.get("available") and not missing:
        missing.append(res.get("reason") or "additional measurements")
    rec = res.get("recommended") or {}
    return {
        "recommendation_label": "Recommended size",  # never "exact"/"perfect"/"guaranteed"
        "recommended_size": rec.get("size"),
        "alternate_size": (res.get("alternate") or {}).get("size"),
        "confidence": res.get("confidence"),
        "available": res.get("available"),
        "reason": res.get("reason"),
        "category_fallback": res.get("category_fallback", False),
        "requested_clothing_type": res.get("requested_clothing_type") or p.clothing_type,
        "resolved_clothing_type": rec.get("clothing_type"),
        "department": rec.get("department") or department,
        "retailer_fit_used": (p.retailer_fit or "Regular"),
        "desired_fit": res.get("preferred_fit"),
        "desired_fit_applied": res.get("preferred_fit_applied", False),
        "chart": {"source_url": res.get("source_url"), "brand": rec.get("brand") or p.target_brand,
                  "std_band": rec.get("std_band")},
        "inputs_used": {"target_brand": p.target_brand, "department": department,
                        "clothing_type": p.clothing_type, "height_in": height_in,
                        "known_brand": p.known_brand, "known_size": p.known_size,
                        "retailer_fit": p.retailer_fit, "desired_fit": p.desired_fit},
        "derived": derived,
        "unused_inputs_not_fabricated": [k for k in ("weight", "chest", "waist", "hip", "inseam")
                                         if getattr(p, k) is not None],
        "missing": missing,
        "explanation": res.get("explanation") or res.get("reason"),
        "height_reading": res.get("height_reading"),
        "chart_height_range_in": res.get("chart_height_range_in"),
        "persisted": False,
    }



@api.get("/sizing/options")
async def sizing_options(user: dict = Depends(get_current_user)):
    """Values for the size finder. `brands` = every brand that can PRODUCE a recommendation
    (has >=1 Approved row) — used for the target. `source_brands` = every imported brand — used for
    the "already wears" source, so a parent can enter any brand they know."""
    rows = await db.sizing_rows.find({}).to_list(10000)
    reg = await db.brand_registry.find({}).to_list(1000)
    approved = [r for r in rows if (r.get("status") or "").strip().lower() == "approved"]
    brands = sorted({r["brand"] for r in approved if r.get("brand") and not _is_test_brand(r["brand"])}, key=str.lower)
    reg_brands = {r.get("brand") for r in reg if r.get("brand")}
    source_all = sorted({b for b in ({r["brand"] for r in rows if r.get("brand")} | reg_brands)
                         if b and not _is_test_brand(b)}, key=str.lower)
    approved_set = set(brands)
    # Every source brand is a possible destination; unavailable ones are flagged (never implied supported).
    destinations = [{"name": b, "available": b in approved_set,
                     "reason": "" if b in approved_set else "Approved conversion chart not yet available"}
                    for b in source_all]
    depts = sorted({r["department"] for r in approved if r.get("department")})
    # #6 Canonical taxonomy: collapse Shoes -> Footwear and de-duplicate so the list never shows
    # overlapping Footwear/Shoes. Footwear is the single canonical label for the controlled pilot.
    _CT_CANON = {"shoes": "Footwear", "footwear": "Footwear"}
    _seen, types = set(), []
    for t in sorted({r["clothing_type"] for r in approved if r.get("clothing_type")}, key=str.lower):
        canon = _CT_CANON.get(t.strip().lower(), t)
        if canon.lower() not in _seen:
            _seen.add(canon.lower())
            types.append(canon)
    fits = sorted({r["fit"] for r in approved if r.get("fit")})
    return {"brands": brands, "source_brands": source_all, "all_brands": source_all,
            "destinations": destinations,
            "departments": depts, "clothing_types": types, "fits": fits}


async def _supported_brands() -> list:
    """Every brand a parent may name as a preference (legacy list ∪ canonical registry, de-duplicated by normalised name),
    each with ONE scoped capability from the canonical sizing store: suggested_fit (verified + ACTIVE chart → Find fit
    suggestions/recommendations), size_guide (verified chart, reference lookup only) or none. Preferences never assert sizing."""
    import re as _re
    norm = lambda b: _re.sub(r"[^a-z0-9]+", " ", (b or "").lower()).strip()  # noqa: E731
    rows = await db.sizing_rows.find({}, {"brand": 1}).to_list(10000)
    reg = await db.brand_registry.find({}, {"brand": 1}).to_list(1000)
    canon = {norm(e.get("requested_name")): e["requested_name"] for e in await db.sizing_registry_entries.find({}, {"_id": 0, "requested_name": 1}).to_list(500) if e.get("requested_name")}
    names = {}
    for b in ({r.get("brand") for r in rows} | {r.get("brand") for r in reg}):
        if b and not _is_test_brand(b):
            names.setdefault(norm(b), b)
    for k, v in canon.items():
        if not _is_test_brand(v):
            names[k] = v  # canonical spelling wins over legacy variants
    cap = {}
    async for v in db.sizing_chart_versions.find({"status": "verified", "quarantine_reason": None, "fixture": {"$ne": True}}, {"_id": 0, "brand": 1, "scope": 1, "active": 1, "recommendation_eligible": 1}):
        sc = v.get("scope") or {}
        c = cap.setdefault(norm(v.get("brand")), {"lookup": set(), "recommend": set()})
        cell = f"{sc.get('department')} {sc.get('gender')} {sc.get('category')}"
        c["lookup"].add(cell)
        if v.get("active") and v.get("recommendation_eligible"):
            c["recommend"].add(cell)
    out = []
    for k in sorted(names, key=lambda x: names[x].lower()):
        if not launch_brands.is_launch_brand(names[k]):
            continue  # public surface: launch brands only (all other research/preferences preserved, admin surfaces unchanged)
        c = cap.get(k) or {"lookup": set(), "recommend": set()}
        capability = "suggested_fit" if c["recommend"] else "size_guide" if c["lookup"] else "none"
        label = {"suggested_fit": "Suggested fit available", "size_guide": "Size guide only", "none": "Sizing coming"}[capability]
        out.append({"name": names[k], "selectable": True, "sizing_available": capability == "suggested_fit", "listings_available": False, "capability": capability, "capability_label": label,
                    "scopes": sorted(c["recommend"] or c["lookup"]), "coverage_text": _coverage_text(capability, c["recommend"] or c["lookup"]), "reason": ""})
    return out


def _coverage_text(capability: str, cells: set) -> str:
    """Short, accurate per-brand wording: which departments/categories the active official charts actually cover."""
    if capability == "none" or not cells:
        return "Sizing not available yet"
    groups = {}
    for cell in sorted(cells):
        dept, gender, cat = (cell.split(" ") + ["", "", ""])[:3]
        if dept in ("None", "") or cat in ("None", ""):
            continue
        who = f"{dept} {gender}" if gender not in ("unisex", "None", "") else dept
        who = {"any": "all ages", "any girls": "girls, all ages", "any boys": "boys, all ages"}.get(who, who)
        groups.setdefault(who, set()).add(cat)
    parts = [f"{who} {', '.join(sorted(cats))}" for who, cats in groups.items()]
    return ("Suggested fit · " if capability == "suggested_fit" else "Size guide · ") + " · ".join(parts)


@api.get("/version")
async def app_version():
    """Build identity for release checks (T01): code version + git commit when available. Public, read-only."""
    import subprocess
    try:
        sha = subprocess.run(["git", "-C", "/app", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=3).stdout.strip() or None
    except Exception:  # noqa: BLE001
        sha = None
    import sizing_promotion
    return {"code_version": sizing_promotion.CODE_VERSION, "git_commit": sha, "started_at": APP_STARTED_AT}


async def _live_listing_brands() -> list:
    """Brands a parent can actually shop on Siblingo right now: core brands of approved LIVE family sets plus the
    trusted-store catalog merchant. Size-chart coverage is attached only as secondary factual text (never availability)."""
    import re as _re
    norm = lambda b: _re.sub(r"[^a-z0-9]+", " ", (b or "").lower()).strip()  # noqa: E731
    pmap = await product_map()
    counts: dict = {}
    async for c in db.collections.find({"approved": {"$ne": False}, "content_approved": True, **NOT_TEST, **LIVE_COLLECTION}, {"_id": 0, "item_ids": 1, "is_test": 1, "name": 1, "id": 1}):
        if _is_test_collection(c):
            continue
        for b in _core_brands([pmap[i] for i in (c.get("item_ids") or []) if i in pmap]):
            counts.setdefault(b, {"sets": 0, "catalog_products": 0})["sets"] += 1
    lulu_n = len([p for p in lulu_catalog.catalog_rows() if p.get("variants")])
    if lulu_n:
        counts.setdefault(lulu_catalog.MERCHANT_BRAND, {"sets": 0, "catalog_products": 0})["catalog_products"] = lulu_n
    charts = {norm(b["name"]) for b in await _supported_brands() if b.get("capability") in ("suggested_fit", "size_guide")}
    out = []
    for name in sorted(counts, key=lambda x: x.lower()):
        v = counts[name]
        parts = ([f"{v['sets']} approved family {'set' if v['sets'] == 1 else 'sets'}"] if v["sets"] else []) + ([f"{v['catalog_products']} catalog styles"] if v["catalog_products"] else [])
        out.append({"name": name, "selectable": True, "listings_available": True, "sets": v["sets"], "catalog_products": v["catalog_products"],
                    "listing_count": v["sets"] + v["catalog_products"], "label": " · ".join(parts), "chart_reference": norm(name) in charts})
    return out


@api.get("/brands/live")
async def list_live_brands():
    """Preferred-brand choices = brands with approved live listings (family sets or trusted-store catalog). Chart coverage is secondary text only."""
    brands = await _live_listing_brands()
    return {"brands": brands, "total": len(brands), "names": [b["name"] for b in brands],
            "chart_reference_note": "Size-chart reference coverage only — not product availability.",
            "message": None if brands else "No brand has approved live listings on Siblingo right now, so there is nothing to prefer yet."}


@api.get("/brands")
async def list_brands():
    """Public brand list for the Specific Brand and Favorite Brands pickers. Distinguishes
    'Sizing available' (selectable) from 'Verified listings currently available'."""
    brands = await _supported_brands()
    return {"brands": brands, "total": len(brands), "selectable": len(brands),
            "suggested_fit": sum(1 for b in brands if b["capability"] == "suggested_fit"), "size_guide": sum(1 for b in brands if b["capability"] == "size_guide"),
            "note": "Launch brands. A favourite brand is a preference; sizing help is shown per brand: suggested fit (verified, active chart) or size guide only (verified chart, reference lookup)."}


@api.get("/sizing/health")
async def sizing_health(admin: dict = Depends(require_admin)):
    """Admin-only diagnostic counts so an admin can confirm the production DB retained the imported
    sizing data after deployment/republishing. Not publicly accessible (read-only)."""
    rows = await db.sizing_rows.find({}).to_list(20000)
    approved = [r for r in rows if (r.get("status") or "").strip().lower() == "approved"]
    with_band = [r for r in approved if r.get("std_band")]
    ver = await db.settings.find_one({"key": "sizing_data_version"})
    return {
        "sizing_rows_total": len(rows),
        "approved_rows": len(approved),
        "approved_rows_with_band": len(with_band),
        "approved_rows_without_band": len(approved) - len(with_band),
        "brand_registry_records": await db.brand_registry.count_documents({}),
        "std_scale_bands": await db.std_scale.count_documents({}),
        "sizing_data_version": (ver or {}).get("value"),
    }


@api.get("/sizing/brand-inventory")
async def sizing_brand_inventory():
    """C4: complete inventory of every configured brand — enabled/disabled per department × clothing type × fit,
    with chart provenance (source URL, verified date, units, size range, row count) and the precise missing
    evidence for every disabled entry. Read-only; nothing here turns a brand on."""
    brands = await _supported_brands()
    rows = await db.sizing_rows.find({}).to_list(20000)
    by_brand = {}
    for r in rows:
        by_brand.setdefault((r.get("brand") or "").strip(), []).append(r)
    inventory, enabled_count = [], 0
    for b in brands:
        brs = by_brand.get(b["name"], [])
        combos = {}
        for r in brs:
            k = (r.get("department") or "", r.get("clothing_type") or "", r.get("fit") or "Regular")
            g = combos.setdefault(k, {"approved": 0, "review_required": 0, "sources": set(), "verified": set(), "sizes": [], "units": "in"})
            if (r.get("status") or "").strip().lower() == "approved":
                g["approved"] += 1
                g["sizes"].append(str(r.get("retailer_size")))
            else:
                g["review_required"] += 1
            if r.get("source_url"):
                g["sources"].add(r["source_url"])
            if r.get("verified_date"):
                g["verified"].add(str(r["verified_date"]))
        cats = []
        for (dept, ct, fit), g in sorted(combos.items()):
            enabled = g["approved"] > 0
            cats.append({"department": dept, "clothing_type": ct, "fit": fit, "enabled": enabled, "approved_rows": g["approved"],
                         "review_required_rows": g["review_required"], "size_range": (g["sizes"][0] + " – " + g["sizes"][-1]) if g["sizes"] else "",
                         "units": g["units"], "market": "US", "source_urls": sorted(g["sources"]), "verified_dates": sorted(g["verified"]),
                         "chart_version": (sorted(g["verified"])[-1] if g["verified"] else ""),
                         "missing_evidence": "" if enabled else ("Rows exist but none approved (review required: source verification, units, effective date)." if g["review_required"] else "No chart rows.")})
        any_enabled = any(c["enabled"] for c in cats)
        enabled_count += 1 if any_enabled else 0
        inventory.append({"brand": b["name"], "enabled": any_enabled, "listings_available": b.get("listings_available", False),
                          "categories": cats,
                          "missing_evidence": "" if any_enabled else ("No reviewed, attributable size chart: need official source URL/document, market/region, units, categories, size ranges, effective date, last-verified date and approval." if not cats else "All chart rows still require review/approval.")})
    return {"total_brands": len(inventory), "enabled_brands": enabled_count, "disabled_brands": len(inventory) - enabled_count,
            "engine": "FROZEN sizing_engine.py", "generated_at": datetime.now(timezone.utc).isoformat(), "brands": inventory}


@api.get("/sizing/brands")
async def sizing_brands(user: dict = Depends(get_current_user)):
    """The COMPLETE supported brand universe (workbook chart rows ∪ brand registry), so the child
    known-size selector exposes the full database. `approved` = brands that can generate a recommendation."""
    rows = await db.sizing_rows.find({}).to_list(10000)
    reg = await db.brand_registry.find({}).to_list(1000)
    approved_set = {r["brand"] for r in rows
                    if r.get("brand") and (r.get("status") or "").strip().lower() == "approved"}
    names = {r["brand"] for r in rows if r.get("brand")}
    names |= {r.get("brand") for r in reg if r.get("brand")}
    names = {n for n in names if n and not _is_test_brand(n)}
    approved_set = {b for b in approved_set if not _is_test_brand(b)}
    return {"brands": sorted(names, key=str.lower),
            "approved": sorted(approved_set, key=str.lower)}


_CAT_TO_WBTYPE = {
    "romper": "Bodysuits", "onesie": "Bodysuits", "bodysuit": "Bodysuits",
    "pajama": "Pajamas", "pjs": "Pajamas", "sleep": "Pajamas",
    "shoe": "Shoes", "sneaker": "Shoes", "boot": "Shoes", "footwear": "Footwear",
    "top": "Tops", "shirt": "Tops", "blouse": "Tops", "sweater": "Tops", "polo": "Tops", "tee": "Tops", "button": "Tops",
    "pant": "Bottoms", "short": "Bottoms", "slack": "Bottoms", "skirt": "Bottoms", "legging": "Bottoms", "bottom": "Bottoms",
    "dress": "Apparel", "set": "Apparel", "outfit": "Apparel", "jumpsuit": "Apparel",
}
_CHILD_CT_TO_WBTYPE = {"tops": "Tops", "bottoms": "Bottoms", "outerwear": "Tops", "dresses": "Apparel",
                       "pajamas": "Pajamas", "shoes": "Shoes", "footwear": "Footwear", "bodysuits": "Bodysuits"}
_FIT_TO_WB = {"regular": "Regular", "slim": "Slim", "husky": "Husky", "plus": "Plus",
              "standard": "Standard", "snug": "Snug fit", "relaxed": "Regular"}


def _lower_conf(conf: str) -> str:
    return {"high": "Medium", "medium": "Low", "low": "Low"}.get((conf or "").lower(), conf)


_GARMENT_SPECIFIC = {"tops", "bottoms", "pajamas", "sleepwear", "outerwear", "dresses", "swim", "swimwear"}


def _apply_ct_fallback_label(rec: dict, requested_ct: str) -> dict:
    """Truthfully flag when a specific-garment request (Tops/Bottoms/…) could only be answered from a
    brand's general Apparel chart. Rewrites the explanation, lowers confidence, and NEVER claims the
    requested clothing type was preserved."""
    req = (requested_ct or "").strip()
    got = (rec.get("clothing_type") or "").strip()
    if rec.get("available") and req and req.lower() in _GARMENT_SPECIFIC and got.lower() == "apparel":
        rec["category_fallback"] = True
        rec["requested_clothing_type"] = req
        if rec.get("confidence"):
            rec["confidence"] = _lower_conf(rec["confidence"])
        rec["explanation"] = (
            f"Category fallback: {req} → Apparel. No approved {rec.get('brand', 'this brand')} {req} "
            f"chart exists yet, so we matched the brand's general Apparel chart. Confidence lowered "
            f"because the exact {req} chart was unavailable — compare the retailer's {req} chart before buying.")
    else:
        rec["category_fallback"] = False
    return rec


def _cat_to_wbtype(*texts) -> str:
    blob = " ".join(str(t or "") for t in texts).lower()
    for k, v in _CAT_TO_WBTYPE.items():
        if k in blob:
            return v
    return ""  # unknown -> match any clothing type


def _child_ct_to_wb(ct: str) -> str:
    return _CHILD_CT_TO_WBTYPE.get((ct or "").lower(), (ct or "").title())


def _fit_to_wb(fit: str) -> str:
    f = (fit or "").lower()
    for k, v in _FIT_TO_WB.items():
        if k in f:
            return v
    return "Regular"


def _child_gender(child: dict) -> str:
    t = (child.get("type") or "").lower()
    if "girl" in t:
        return "girl"
    if "boy" in t:
        return "boy"
    return ""


def _product_gender(product: dict) -> str:
    g = (product.get("gender") or "").lower()
    if "girl" in g:
        return "girl"
    if "boy" in g:
        return "boy"
    return ""  # unisex / kids / unset -> fits any gender


_BABY_WORDS = ("baby", "bodysuit", "onesie", "romper", "layette", "newborn", "infant")


def _is_baby_product(product: dict) -> bool:
    dept = (product.get("department") or "").lower()
    fm = (product.get("family_member") or "").lower()
    if dept == "baby" or fm == "baby":
        return True
    # A kids-size member is never a baby product even if the retailer's LISTING TITLE says "Baby"
    # (Leveret footed styles share one baby-named listing across baby+kid sizes).
    if dept in ("kids", "boys", "girls", "teens") or fm in ("boy", "girl"):
        return False
    sizes = " ".join(str(s) for s in (product.get("sizes") or [])).lower()
    if "month" in sizes:
        return True
    blob = " ".join(str(product.get(k) or "") for k in ("category", "name", "gender")).lower()
    return any(w in blob for w in _BABY_WORDS)


def _child_is_baby(child: dict) -> bool:
    if "baby" in (child.get("type") or "").lower():
        return True
    age = _age_from_birthday(child.get("birthday") or "")
    if age is not None:
        return age <= 2
    # Guests carry no birthday: a child entered in month sizes (3-6M, 18M, ...) is a baby.
    for key in ("top_size", "bottom_size", "dress_size"):
        v = str(child.get(key) or "").strip().lower()
        if v and re.search(r"\d+m\b", v):
            return True
    for bs in child.get("brand_sizes") or []:
        v = str(bs.get("size") or "").strip().lower()
        if v and re.search(r"\d+m\b", v):
            return True
    return False


def _product_size_bands(product: dict) -> tuple:
    baby = kid = False
    for raw in product.get("sizes") or []:
        s = str(raw).strip().lower()
        if not s:
            continue
        if "month" in s or re.search(r"\d+m\b", s) or re.search(r"(^|/)2(/|$)", s):
            baby = True
        if re.search(r"(^|/)([3-9]|1\d|2\d)(x)?(/|$)", s) or s in ("p", "xxs", "xs", "s", "m", "l", "xl"):
            kid = True
    return baby, kid


def _child_eligible_for_product(child: dict, product: dict) -> bool:
    # Exact retailer size labels decide shared baby/kid styles: a style spanning baby and
    # kid sizes can serve both audiences, while pure month-size or pure big-kid styles cannot.
    cg, pg = _child_gender(child), _product_gender(product)
    if cg and pg and cg != pg:
        return False
    baby_child = _child_is_baby(child)
    has_baby_sizes, has_kid_sizes = _product_size_bands(product)
    if product.get("sizes") and (has_baby_sizes or has_kid_sizes):
        if baby_child and not has_baby_sizes:
            return False
        if not baby_child and has_baby_sizes and not has_kid_sizes:
            return False
    elif _is_baby_product(product) != baby_child:
        return False
    if not sleepwear.product_allowed_for_child(child, product):
        return False
    return True


def _recommend_child_product(engine_data: dict, child: dict, product: dict) -> dict:
    """One deterministic recommendation for a child + a specific collection product,
    keyed on the product's brand + clothing type and the child's fit. Approved data only."""
    ctype = _cat_to_wbtype(product.get("category"), product.get("name"))
    bss = child.get("brand_sizes") or []
    src_bs = next((b for b in bss if ctype and _child_ct_to_wb(b.get("clothing_type")) == ctype), None)
    if not src_bs and bss:
        src_bs = bss[0]
    source = None
    target_fit = "Regular"
    if src_bs and str(src_bs.get("size") or "").strip():
        # Child sizes may be free text like "8 Husky" — match on the leading size token; the fit
        # comes from the fit field so the workbook fit is still respected.
        src_size = str(src_bs.get("size")).strip().split()[0]
        source = {"brand": src_bs.get("brand"), "department": "",
                  "clothing_type": _child_ct_to_wb(src_bs.get("clothing_type")),
                  "fit": _fit_to_wb(src_bs.get("fit")), "size": src_size}
        if ctype and _child_ct_to_wb(src_bs.get("clothing_type")) == ctype:
            target_fit = _fit_to_wb(src_bs.get("fit"))
    height = None
    try:
        height = float(child.get("height")) if str(child.get("height") or "").strip() else None
    except (TypeError, ValueError):
        height = None
    rec = size_engine.recommend(
        engine_data["rows"], engine_data["scale"], sources=engine_data["sources"],
        target_brand=(product.get("brand") or "").strip(), department="",
        clothing_type=ctype, fit=target_fit, source=source, height=height)
    rec = _apply_chart_boundary_guard(rec, engine_data["rows"], height)
    actual_ct = (rec.get("clothing_type") or ctype or "")
    fallback = bool(rec.get("available") and ctype and actual_ct.lower() == "apparel"
                    and ctype.lower() != "apparel")
    if fallback and rec.get("confidence"):
        rec["confidence"] = _lower_conf(rec["confidence"])
    requested_label = ctype or (product.get("category") or "item")
    rec["clothing_type_label"] = (actual_ct or requested_label) + (" (Apparel category fallback)" if fallback else "")
    rec["category_fallback"] = fallback
    return rec


async def _has_nightgown_chart(brand: str) -> bool:
    """Nightgowns size from an APPROVED brand nightgown/girls' sleepwear chart only — never dresses/general apparel."""
    b = (brand or "").strip()
    if not b:
        return False
    return bool(await db.sizing_rows.find_one({"brand": {"$regex": f"^{re.escape(b)}$", "$options": "i"}, "status": "Approved",
                                               "clothing_type": {"$regex": "nightgown", "$options": "i"}}))


@api.get("/admin/sleepwear/readiness")
async def admin_sleepwear_readiness(admin: dict = Depends(require_admin)):
    """Evidence tables for the girls' sleepwear addendum: product-source table (sleepwear form + evidence), chart-source
    table (nightgown chart state per brand), aggregate preference analytics (no child identity)."""
    prods = await db.products.find({"$or": [{"category": {"$regex": "pajama|sleep", "$options": "i"}},
                                            {"clothing_type": {"$regex": "pajama|sleep", "$options": "i"}}]}).to_list(2000)
    seen, rows = {}, []
    for p in prods:
        key = (p.get("retailer_handle") or p.get("canonical_url") or p.get("id"), p.get("sleepwear_form"))
        is_public = (not p.get("hidden")) and p.get("content_approved") is True
        if key in seen:
            seen[key]["public"] = seen[key]["public"] or is_public
            continue
        row = {"name": p.get("retailer_title") or p.get("name"), "brand": p.get("brand"), "retailer": p.get("retailer"),
               "canonical_url": p.get("canonical_url"), "public": is_public,
               "sleepwear_form": p.get("sleepwear_form") or "", "evidence": p.get("sleepwear_form_evidence"),
               "department": p.get("department"), "gender": p.get("gender")}
        seen[key] = row
        rows.append(row)
    brands = sorted({r["brand"] for r in rows if r["brand"]})
    charts = [{"brand": b, "nightgown_chart_approved": await _has_nightgown_chart(b),
               "state": None if await _has_nightgown_chart(b) else sleepwear.NIGHTGOWN_CHART_UNVERIFIED,
               "required": sleepwear.NIGHTGOWN_CHART_REQUIRED} for b in brands]
    counters = {c["key"].split(":", 1)[1]: c.get("count", 0) async for c in db.analytics_counters.find({"key": {"$regex": "^sleepwear_pref:"}})}
    forms = {f: sum(1 for r in rows if r["public"] and r["sleepwear_form"] == f) for f in sleepwear.SLEEPWEAR_FORMS}
    forms["pajama_set_total"] = sum(v for k, v in forms.items() if k in sleepwear.PAJAMA_FORMS)
    migration = await db.meta.find_one({"key": sleepwear.MIGRATION_KEY}, {"_id": 0})
    classification = await db.meta.find_one({"key": sleepwear.CLASSIFY_KEY}, {"_id": 0})
    return {"status": "PARTIAL" if forms["nightgown"] == 0 or not all(c["nightgown_chart_approved"] for c in charts) else "PASS",
            "public_by_form": forms, "products": rows, "chart_sources": charts,
            "preference_counts": counters, "migration": migration, "classification": classification,
            "blockers": ([] if forms["nightgown"] else ["No retailer-classified nightgown inventory from an approved feed yet."]) +
                        ([] if all(c["nightgown_chart_approved"] for c in charts) else ["No approved girls' nightgown size chart for any listed brand."])}


async def ensure_chart_provenance() -> int:
    """FIX 5.7 — every chart row records parser method, automated source-verification state and reviewer status.
    No human reviewer is ever invented: reviewer_status is 'not_reviewed' unless approved_by is recorded."""
    n = 0
    async for r in db.sizing_rows.find({"provenance_version": {"$ne": "v1"}}):
        leveret = (r.get("brand") or "").lower() == "leveret"
        patch = {"provenance_version": "v1",
                 "parser_method": r.get("parser_method") or ("leveret_chart.py: constants transcribed from the official Leveret size-chart page (retrieved 2026-09-03)" if leveret else "sizing workbook import (2026-06), row-per-size, inches/lb"),
                 "source_verification": r.get("source_verification") or ("automated: source_url recorded; live re-fetch not yet automated" if r.get("source_url") else "none: source_url missing"),
                 "reviewer_status": r.get("reviewer_status") or ("human_approved" if r.get("approved_by") or r.get("reviewer") else "not_reviewed (status field set by import, no named reviewer)"),
                 "units": r.get("units") or "in/lb", "market": r.get("market") or "US"}
        await db.sizing_rows.update_one({"_id": r["_id"]}, {"$set": patch})
        n += 1
    return n


@api.get("/admin/sizing/chart-inventory")
async def admin_chart_inventory(admin: dict = Depends(require_admin)):
    """Enabled/disabled size charts by brand × department × garment category (never summarised per brand),
    with the required-provenance field checklist from the completion prompt (item 15)."""
    required = ["brand", "market", "department", "clothing_type", "retailer_size", "height_min", "height_max", "source_url",
                "verified_date|retrieved_date", "status", "fit", "units", "chart_version", "captured_at|created_at|_captured_from_oid", "reviewer|approved_by"]
    groups = {}
    async for r in db.sizing_rows.find({}):
        oid = r.pop("_id", None)
        if oid is not None and hasattr(oid, "generation_time"):
            r["_captured_from_oid"] = oid.generation_time.isoformat()  # DB insert time — truthful capture timestamp, never typed by hand
        k = (r.get("brand") or "", r.get("department") or "", r.get("clothing_type") or "")
        g = groups.setdefault(k, {"brand": k[0], "department": k[1], "clothing_type": k[2], "rows": 0, "approved_rows": 0,
                                  "statuses": set(), "source_urls": set(), "versions": set(), "missing_fields": set(),
                                  "has_weight": False, "has_chest": False, "has_waist": False, "has_hip": False, "has_inseam": False, "has_foot": False})
        g["rows"] += 1
        if r.get("height_min") in (None, "", "None"):
            g["rows_without_height_band"] = g.get("rows_without_height_band", 0) + 1
        g["statuses"].add(r.get("status") or "")
        if r.get("status") == "Approved":
            g["approved_rows"] += 1
        if r.get("source_url"):
            g["source_urls"].add(r["source_url"])
        g["versions"].add(r.get("chart_version") or r.get("verified_date") or r.get("retrieved_date") or "unversioned")
        for f in required:
            if not any(r.get(alt) not in (None, "", "None") for alt in f.split("|")):
                g["missing_fields"].add(f)
        for m in ("weight", "chest", "waist", "hip", "inseam"):
            if r.get(f"{m}_min") not in (None, "", "None"):
                g[f"has_{m}"] = True
        if r.get("foot_length") not in (None, "", "None"):
            g["has_foot"] = True
    out = []
    for g in groups.values():
        enabled = g["approved_rows"] > 0 and g["approved_rows"] == g["rows"] and not g.get("rows_without_height_band")
        out.append({**g, "rows_without_height_band": g.get("rows_without_height_band", 0), "statuses": sorted(g["statuses"]), "source_urls": sorted(g["source_urls"]), "versions": sorted(g["versions"]),
                    "missing_fields": sorted(g["missing_fields"]), "enabled": enabled,
                    "provenance_complete": not g["missing_fields"],
                    "strict_enabled": enabled and not g["missing_fields"],
                    "state": "enabled" if enabled else ("review_required" if g["approved_rows"] == 0 else ("no_height_bands" if g.get("rows_without_height_band") and g["approved_rows"] == g["rows"] else "partially_approved"))})
    out.sort(key=lambda x: (x["brand"], x["department"], x["clothing_type"]))
    return {"required_fields": required, "groups": out,
            "note": "`enabled` = every row Approved with height bands (engine-operational). `strict_enabled` additionally requires the full item-15 provenance set; reviewer identity is not recorded on any chart today, so strict_enabled is false everywhere until sign-off is supplied.",
            "summary": {"enabled": sum(1 for g in out if g["enabled"]), "disabled": sum(1 for g in out if not g["enabled"]),
                        "strict_enabled": sum(1 for g in out if g["strict_enabled"]),
                        "provenance_incomplete": sum(1 for g in out if not g["provenance_complete"])}}


@api.get("/sizing/collection/{coll_id}")
async def sizing_for_collection(coll_id: str, user: dict = Depends(get_current_user)):
    """For each product in a collection, the recommended size for every saved child —
    separated by brand + clothing type + fit, with confidence + explanation. Approved data only."""
    coll = await db.collections.find_one({"id": coll_id})
    if not coll:
        raise HTTPException(404, "Collection not found.")
    fam = await db.families.find_one({"user_id": str(user["_id"])})
    children = list((fam or {}).get("children") or [])  # every eligible child gets an actionable state (STEP 7A)
    item_ids = coll.get("item_ids") or []
    products = await db.products.find({"id": {"$in": item_ids}}).to_list(100)
    pmap = {p["id"]: clean(p) for p in products}
    engine_data = await _load_engine_data()
    out_products = []
    for pid in item_ids:
        p = pmap.get(pid)
        if not p:
            continue
        recs = []
        for c in children:
            if not _child_eligible_for_product(c, p):
                continue  # skip gender/age-inappropriate matches (boy≠girls' dress, kid≠baby item)
            if sleepwear.product_form(p) == "nightgown" and not await _has_nightgown_chart(p.get("brand")):
                recs.append({"child_id": c.get("id"), "nickname": c.get("nickname") or "Child", "brand": p.get("brand"),
                             "chart_version": None, **sleepwear.nightgown_chart_state(p.get("brand"))})
                continue
            if not _child_has_sizing(c) and not (sizing_canonical._flag_on() and sizing_canonical.child_measurements(c)):
                recs.append({"child_id": c.get("id"), "nickname": c.get("nickname") or "Child", "brand": p.get("brand"),
                             "state": "needs_input", "message": "Add this child's height to get this size recommendation.",
                             "detail": None, "cta": "/family-profile", "chart_version": p.get("size_chart_version"),
                             "available": False, "size": None, "alternate": None, "confidence": None, "explanation": None, "engine": "legacy",
                             "canonical_unavailable": {"reason_code": "MEASUREMENTS_MISSING", "reason": "No measured values on this child's profile yet."} if sizing_canonical._flag_on() else None})
                continue
            # Legacy workbook engine is consulted for its clothing-type label only; it can never make a size "available".
            r = _recommend_child_product(engine_data, c, p) if _child_has_sizing(c) else {"available": False, "recommended": None, "alternate": None, "clothing_type_label": None, "reason": "no legacy sizing inputs"}
            r = {**r, "available": False, "recommended": None, "alternate": None, "confidence": None}
            st = {"state": "needs_input", "message": "Add this child's measurements to get this size from the brand's official chart.", "detail": None, "cta": "/family-profile"}
            canon = await sizing_canonical.recommend_for_child_product(c, p) if sizing_canonical._flag_on() else None
            if canon and canon["state"] in ("recommended", "between_sizes"):
                ev = canon.get("evidence") or {}
                lbl = canon.get("size_label") or " / ".join(x["size_label"] for x in canon.get("candidates", []))
                recs.append({"child_id": c.get("id"), "nickname": c.get("nickname") or "Child", "brand": p.get("brand"), "clothing_type": (canon.get("policy") or {}).get("category"),
                             "state": canon["state"], "message": f"Official {ev.get('brand') or p.get('brand')} chart: size {lbl}" if canon["state"] == "recommended" else f"Between sizes on the official {ev.get('brand') or p.get('brand')} chart: {lbl}",
                             "detail": f"Verified official chart version {ev.get('chart_version_no')} ({ev.get('chart_id')}), row {canon.get('selected_row_id') or ', '.join(x['row_id'] for x in canon.get('candidates', []))}; compared {', '.join(m['key'] for m in canon.get('measurements_used') or (canon.get('candidates') or [{}])[0].get('measurements_used', []))}.",
                             "cta": None, "chart_version": ev.get("chart_id"), "fit": c.get("fit_preference"), "available": True, "size": canon.get("size_label"), "alternate": None, "confidence": canon.get("confidence"), "explanation": canon.get("reason"),
                             "source_url": ev.get("source_url"), "engine": "canonical", "canonical": canon})
                continue
            if canon:
                st = {**st, "state": "needs_input" if canon.get("reason_code") == "MEASUREMENTS_MISSING" else "unavailable", "message": sizing_gate.plain_reason(canon), "canonical_unavailable": {"reason_code": canon.get("reason_code"), "reason": canon.get("reason")}}
                if canon.get("reason_code") != "MEASUREMENTS_MISSING":
                    st = {**st, "cta": None}
            recs.append({"child_id": c.get("id"), "nickname": c.get("nickname") or "Child",
                         "brand": p.get("brand"), "clothing_type": r.get("clothing_type_label"),
                         "state": st["state"], "message": st.get("message"), "detail": st.get("detail"), "cta": st.get("cta"),
                         "chart_version": p.get("size_chart_version"),
                         "fit": r.get("fit"), "available": r["available"] and st["state"] in ("recommended", "between_sizes"),
                         "size": (r["recommended"] or {}).get("size") if r["available"] else None,
                         "alternate": (r["alternate"] or {}).get("size") if r.get("alternate") else None,
                         "confidence": r.get("confidence"), "explanation": r.get("explanation"),
                         "source_url": None, "engine": "legacy_gated", "canonical_unavailable": st.get("canonical_unavailable")})
        out_products.append({"id": pid, "name": p.get("name"), "brand": p.get("brand"),
                             "category": p.get("category"), "recommendations": recs})
    return {"children": [{"id": c.get("id"), "nickname": c.get("nickname") or "Child"} for c in children],
            "products": out_products}


def _qualifies_high_fit(confidences: list) -> bool:
    """True when a child earns a "Fits" badge for a set: at least one High-confidence available
    recommendation and NO Medium/Low available one. `None` entries (missing/Review-required charts)
    are neutral — they neither grant nor block the badge."""
    seen_high = False
    for conf in confidences:
        c = (conf or "").lower()
        if c == "high":
            seen_high = True
        elif c in ("medium", "low"):
            return False
    return seen_high


@api.get("/sizing/collections/fits")
async def sizing_collections_fits(user: dict = Depends(get_current_user)):
    """Per collection, the children who fit with HIGH confidence — powers the "Fits [child]" badge.
    A child qualifies only when they have at least one High-confidence Approved recommendation among
    the set's products AND no ambiguous (Medium/Low) available recommendation. Review-required data
    and missing product charts never grant a badge."""
    fam = await db.families.find_one({"user_id": str(user["_id"])})
    children = [c for c in ((fam or {}).get("children") or []) if _child_has_sizing(c)]
    if not children:
        return {"fits": {}}
    engine_data = await _load_engine_data()
    colls = await db.collections.find({}).to_list(500)
    all_ids = sorted({pid for c in colls for pid in (c.get("item_ids") or [])})
    products = await db.products.find({"id": {"$in": all_ids}}).to_list(1000)
    pmap = {p["id"]: clean(p) for p in products}
    fits: dict = {}
    for coll in colls:
        if _is_test_collection(coll):
            continue
        qualifying = []
        for c in children:
            eligible = [pmap.get(pid) for pid in (coll.get("item_ids") or [])]
            eligible = [p for p in eligible if p and _child_eligible_for_product(c, p)]
            if not eligible:
                continue
            # Rule 8: personalized "Fits [child]" only when EVERY relevant product is Sizing Approved.
            if not all(p.get("sizing_approved") for p in eligible):
                continue
            confs = []
            for p in eligible:
                r = _recommend_child_product(engine_data, c, p)
                confs.append(r.get("confidence") if r.get("available") else None)
            if _qualifies_high_fit(confs):
                qualifying.append({"child_id": c.get("id"), "nickname": c.get("nickname") or "Child"})
        if qualifying:
            fits[coll["id"]] = qualifying
    return {"fits": fits}


@api.get("/admin/sizing/rows")
async def admin_sizing_rows(q: str = "", status: str = "", brand: str = "",
                            admin: dict = Depends(require_admin)):
    query = {}
    if status:
        query["status"] = status
    if brand:
        query["brand"] = brand
    rows = await db.sizing_rows.find(query).sort("record_id", 1).to_list(5000)
    rows = [clean(r) for r in rows]
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in " ".join(str(r.get(k, "")) for k in
                ("record_id", "brand", "department", "clothing_type", "fit", "retailer_size")).lower()]
    total = await db.sizing_rows.count_documents({})
    approved = await db.sizing_rows.count_documents({"status": "Approved"})
    return {"rows": rows[:500], "total": total, "approved": approved, "showing": min(len(rows), 500)}


class SizingRowEdit(BaseModel):
    brand: Optional[str] = None
    department: Optional[str] = None
    clothing_type: Optional[str] = None
    fit: Optional[str] = None
    retailer_size: Optional[str] = None
    height_min: Optional[float] = None
    height_max: Optional[float] = None
    std_band: Optional[str] = None
    confidence: Optional[str] = None
    source_url: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None


@api.put("/admin/sizing/rows/{rid}")
async def admin_edit_sizing_row(rid: str, data: SizingRowEdit, admin: dict = Depends(require_admin)):
    patch = {k: v for k, v in data.model_dump().items() if v is not None}
    if not patch:
        raise HTTPException(400, "Nothing to update.")
    res = await db.sizing_rows.update_one({"id": rid}, {"$set": patch})
    if not res.matched_count:
        res = await db.sizing_rows.update_one({"record_id": rid}, {"$set": patch})
    if not res.matched_count:
        raise HTTPException(404, "Row not found.")
    return {"ok": True, **patch}


@api.post("/admin/sizing/rows/{rid}/status")
async def admin_sizing_row_status(rid: str, data: ChartStatusInput, admin: dict = Depends(require_admin)):
    # Workbook statuses: Approved | Review required | Retired
    status = (data.status or "").strip()
    if status.lower() not in ("approved", "review required", "retired"):
        raise HTTPException(400, "Status must be Approved, Review required, or Retired.")
    res = await db.sizing_rows.update_one({"id": rid}, {"$set": {"status": status}})
    if not res.matched_count:
        res = await db.sizing_rows.update_one({"record_id": rid}, {"$set": {"status": status}})
    if not res.matched_count:
        raise HTTPException(404, "Row not found.")
    return {"ok": True, "status": status}


@api.post("/admin/sizing/reimport")
async def admin_sizing_reimport(admin: dict = Depends(require_admin)):
    return await import_sizing_workbook(force=True)


@api.get("/admin/sizing/export")
async def admin_sizing_export(admin: dict = Depends(require_admin)):
    import csv
    import io
    rows = await db.sizing_rows.find({}).sort("record_id", 1).to_list(5000)
    cols = ["record_id", "brand", "department", "clothing_type", "fit", "retailer_size",
            "height_min", "height_max", "weight_min", "weight_max", "chest_min", "chest_max",
            "waist_min", "waist_max", "hip_min", "hip_max", "inseam_min", "inseam_max",
            "foot_length", "std_band", "height_mid", "confidence", "source_url",
            "verified_date", "status", "notes"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in cols})
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=siblingo_sizing_rows.csv"})


app.include_router(auth_router)
app.include_router(password_reset.router)
app.include_router(email_routes.router, prefix="/api")
app.include_router(email_routes.build(get_current_user, require_admin), prefix="/api")
app.include_router(sms_routes.router, prefix="/api")
app.include_router(sms_routes.build(get_current_user, require_admin), prefix="/api")
app.include_router(community.router, prefix="/api")
app.include_router(merchants.router, prefix="/api")
app.include_router(merchants.sim, prefix="/api")
app.include_router(help_support.router, prefix="/api")
app.include_router(help_support.admin_router, prefix="/api")
app.include_router(phone_setup.router, prefix="/api")
app.include_router(api)
app.include_router(catalog_router)
app.include_router(lulu_catalog.router)
app.include_router(lulu_catalog.admin_router)
import lulu_ingest  # noqa: E402
import casual_ingest  # noqa: E402
import chambray_ingest  # noqa: E402
app.include_router(lulu_ingest.admin_router)
app.include_router(casual_ingest.admin_router)
app.include_router(chambray_ingest.admin_router)
app.include_router(item_search.router)

@app.on_event("startup")
async def start_lulu_catalog():
    await lulu_catalog.start()

app.include_router(review_router)
import curation as _curation
app.include_router(_curation.router)
import accessory_autoapproval as _acc_auto
import cross_store_drafts as _cross_drafts
import impact_feed_import as _impact_feed
import impact_feed_refresh as _impact_refresh
app.include_router(_impact_refresh.router)
app.include_router(_impact_feed.router)
import sales_browse as _sales_browse
app.include_router(_sales_browse.router)
import setup_assistant as _setup_assistant
app.include_router(_setup_assistant.router)
app.include_router(_cross_drafts.router)  # fixed-prefix sub-route before the /{pid}/revert catch-all
app.include_router(_acc_auto.router)
app.include_router(sizing_import_router)
app.include_router(sizing_canonical.router)
import sizing_recovery  # noqa: E402
app.include_router(sizing_recovery.router)
import sizing_recovery_staging  # noqa: E402
app.include_router(sizing_recovery_staging.router)
app.include_router(sizing_lookup.router)
app.include_router(sizing_estimate.router)
app.include_router(sizing_suggest.router)
app.include_router(sizing_categories.router)
app.include_router(sizing_promotion_delta.router)
app.include_router(collections_archive.router)
app.include_router(fit_feedback.router)
import brand_readiness  # noqa: E402
app.include_router(brand_readiness.router)
import sizing_promotion  # noqa: E402
app.include_router(sizing_promotion.router)
app.include_router(test_data_quarantine.router)
app.include_router(sizing_held_review.router)

SALES_DIVISION_ENABLED = os.environ.get("SALES_DIVISION_ENABLED", "false").lower() == "true"
SALES_PUBLIC_PREFIXES = ("/api/sales", "/api/marketplace", "/api/merchant", "/api/loved-sales", "/api/public-deals", "/api/share/sale")


@app.get("/api/features")
async def public_features():
    return {"sales_division_enabled": SALES_DIVISION_ENABLED}


@app.middleware("http")
async def chart_guidance_only(request, call_next):
    from chart_guidance_policy import retired_response
    result = retired_response(request.url.path)
    if request.method != "OPTIONS" and result is not None:
        status, body = result
        return JSONResponse(status_code=status, content=body)
    return await call_next(request)


@app.middleware("http")
async def sales_division_gate(request, call_next):
    if not SALES_DIVISION_ENABLED and request.method != "OPTIONS" and request.url.path.startswith(SALES_PUBLIC_PREFIXES) and not request.url.path.startswith("/api/admin"):
        return JSONResponse(status_code=404, content={"detail": "Feature not available"})
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


REAL_LAUNCH_SOURCE = "real_launch_2026_09_03"


def _det_id(ext: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "siblingo:" + ext))


def _truthful_seasons(name: str, product_titles: list) -> list:
    """Fleece / 'Winter' sets are Fall + Winter; cotton footed pajamas are sold year-round (explicit all_seasons tag)."""
    if "winter" in (name or "").lower() or any("fleece" in (t or "").lower() for t in product_titles):
        return ["fall", "winter"]
    return ["all_seasons"]


async def _seed_suppressed(cid: str, source: str = "", ext_id: str = "") -> bool:
    """True when the owner archived this seeded collection (registry survives manual deletion of the document).
    Matched by id AND by source+ext_id, so a doc created under an older id can never be re-approved by a re-seed."""
    reg = {"$or": [{"collection_id": cid}] + ([{"source": source, "ext_id": ext_id}] if source and ext_id else [])}
    if await db.collection_seed_suppressions.find_one(reg):
        return True
    doc_q = {"$or": [{"id": cid}] + ([{"source": source, "ext_id": ext_id}] if source and ext_id else [])}
    cur = await db.collections.find_one(doc_q, {"archived": 1, "archived_at": 1, "deleted": 1})
    return bool(cur and (cur.get("archived") or cur.get("archived_at") or cur.get("deleted")))


# Facts the retailer verification / sales scan / chart mapping keep current must never be reset to the seed-day snapshot
# on a later boot: for EXISTING records they are written only on insert.
_SEED_VOLATILE = ("price", "observed_price", "availability", "last_verified", "source_captured_at", "created_at", "sizing_status", "sizing_notice")


async def _seed_upsert(coll, flt: dict, doc: dict):
    stable = {k: v for k, v in doc.items() if k not in _SEED_VOLATILE}
    volatile = {k: v for k, v in doc.items() if k in _SEED_VOLATILE}
    await coll.update_one(flt, {"$set": stable, "$setOnInsert": volatile}, upsert=True)


async def ensure_real_launch_inventory():
    if affiliation.brand_unaffiliated("Leveret"):
        logger.info("real_launch seeding disabled: Leveret is not an affiliated brand (records stay archived)")
        return
    """Idempotently publish the real, evidence-backed launch storefront into whatever DB the
    backend is connected to (so a single production republish populates production). Every record
    is a real Leveret variant captured 2026-09-03 with a self-hosted, verified product-only image.
    Two-gate: public on the canonical retailer URL, affiliate_url blank, personalized sizing withheld.
    Deterministic ids keep /deal URLs stable across environments (used by sitemap.xml)."""
    U = "https://www.leveret.com/products/"
    CHK = "2026-09-03 (retailer details checked; prices/availability may change at the retailer)"
    CAT = {
        "penguin_baby": ("Baby Footed Fleece Penguin Pajamas", "baby-footed-fleece-animalprint-pajamas", "/products/penguin-baby.jpg", "Penguin (light blue)"),
        "penguin_kids": ("Kids Penguin Cotton Pajamas", "kids-matchingfamily-penguin-pajamas", "/products/penguin-kids.jpg", "Penguin (light blue)"),
        "navy_baby": ("Kid's Footed Dark Navy Hearts Pajamas", "kids-footed-matchingfamily-navyhearts-pajamas", "/products/navyheart-baby.jpg", "Red with navy hearts"),
        "navy_kids": ("Kids Dark Navy Hearts Pajamas", "kids-matchingfamily-navyhearts-pajamas", "/products/navyheart-kids.jpg", "Red with navy hearts"),
        "argyle_baby": ("Kids Footed Red & White Argyle Pajamas", "kids-matchingfamily-footed-cotton-redandwhite-argyle-pajamas", "/products/argyle-baby.jpg", "Red & white argyle"),
        "argyle_kids": ("Kids Cotton Red & White Argyle Pajamas", "kids-matchingfamily-cotton-redandwhite-argyle-pajamas", "/products/argyle-kids.jpg", "Red & white argyle"),
    }
    B = "6-12 Months"
    COLLS = [
        ("RLC-PENGUIN", "Penguin Family Pajamas — Baby, Boys & Girls", "exact_match",
         "Same recognizable penguin design in matching baby, boy and girl sizes.",
         [("penguin_baby", "Baby", B, 24.99, "FSL-Penguin1"), ("penguin_kids", "Boy", "8 Years", 27.99, "X-PJ-Penguin8"), ("penguin_kids", "Girl", "4 Years", 23.99, "X-PJ-Penguin4")]),
        ("RLC-NAVYHEART", "Navy Hearts Family Pajamas — Baby, Boys & Girls", "exact_match",
         "Same red-with-navy-hearts design in matching baby, boy and girl sizes.",
         [("navy_baby", "Baby", B, 24.99, "X-SL-NHearts1"), ("navy_kids", "Boy", "8 Years", 29.99, "X-PJ-NHearts8"), ("navy_kids", "Girl", "4 Years", 24.99, "X-PJ-NHearts4")]),
        ("RLC-ARGYLE", "Red & White Argyle Family Pajamas — Baby, Boys & Girls", "exact_match",
         "Same red & white argyle design in matching baby, boy and girl sizes.",
         [("argyle_baby", "Baby", B, 19.99, "X-SL-ARGLRedWhite1"), ("argyle_kids", "Boy", "8 Years", 29.99, "X-PJ-ARGLRedWhite8"), ("argyle_kids", "Girl", "4 Years", 24.99, "X-PJ-ARGLRedWhite4")]),
        ("RLC-REDWHITE-COORD", "Red & White Holiday — Coordinated Family", "coordinating",
         "Coordinating red-and-white holiday palette: classic argyle paired with the hearts print across the family.",
         [("argyle_baby", "Baby", B, 19.99, "X-SL-ARGLRedWhite1"), ("navy_kids", "Boy", "8 Years", 29.99, "X-PJ-NHearts8"), ("argyle_kids", "Girl", "4 Years", 24.99, "X-PJ-ARGLRedWhite4")]),
        ("RLC-FESTIVE-COORD", "Festive Red Family — Coordinated", "coordinating",
         "Coordinating festive red palette mixing the hearts print with red & white argyle for a put-together family look.",
         [("navy_baby", "Baby", B, 24.99, "X-SL-NHearts1"), ("argyle_kids", "Boy", "8 Years", 29.99, "X-PJ-ARGLRedWhite8"), ("navy_kids", "Girl", "4 Years", 24.99, "X-PJ-NHearts4")]),
        ("RLC-NAVYBLUE-COORD", "Cozy Navy & Blue Winter — Coordinated", "coordinating",
         "Coordinating cool-tone winter palette: light-blue penguins paired with navy hearts across the family.",
         [("penguin_baby", "Baby", B, 24.99, "FSL-Penguin1"), ("navy_kids", "Boy", "8 Years", 29.99, "X-PJ-NHearts8"), ("penguin_kids", "Girl", "4 Years", 23.99, "X-PJ-Penguin4")]),
    ]
    now = datetime.now(timezone.utc).isoformat()
    for ext, name, mt, note, members in COLLS:
        item_ids, meta = [], []
        for catkey, child, size, price, sku in members:
            cname, handle, img, color = CAT[catkey]
            url = U + handle
            mext = f"{ext}-{child.upper()}"
            mid = _det_id(mext)
            doc = {
                "id": mid, "ext_id": mext, "source": REAL_LAUNCH_SOURCE,
                "status": "published", "approved": True, "hidden": False,
                "content_approved": True, "content_verified": True, "sizing_approved": False,
                "price_verified": True, "stock_verified": True, "link_verified": True, "image_approved": True,
                "name": cname, "retailer": "Leveret", "seller": "Leveret", "merchant": "Leveret", "brand": "Leveret",
                "retailer_title": cname, "retailer_handle": handle, "sku": sku, "style_sku": sku, "internal_placement_id": sku,
                "family_member": child,
                "gender": ("boy" if child == "Boy" else "girl" if child == "Girl" else "unisex"),
                "department": ("baby" if child == "Baby" else "kids"),
                "category": "pajamas", "clothing_type": "pajamas", "listing_class": "main_outfit", "role": "main outfit",
                "price": price, "observed_price": price, "currency": "USD",
                "sizes": [size], "size": size, "colors": [color], "color": color, "availability": "in_stock",
                "canonical_url": url, "source_url": url, "original_url": url, "affiliate_url": "",
                "image": img, "image_status": "verified_skin_free",
                "image_rights_basis": "Retailer (Leveret) product image shown for affiliate-review; reviewed local copy of the exact product/color. No AI/model image.",
                "sizing_status": "not_available",
                "sizing_notice": "Personalized sizing is not yet available for this item.",
                "single_source": True, "source_notice": f"Retailer details checked {CHK}",
                "last_verified": now, "source_captured_at": now, "created_at": now,
            }
            await _seed_upsert(db.products, {"source": REAL_LAUNCH_SOURCE, "ext_id": mext}, doc)
            item_ids.append(mid)
            meta.append({"member": child, "product": cname, "size": size, "price": price, "sku": sku, "url": url})
        cdoc = {
            "id": _det_id(ext), "ext_id": ext, "source": REAL_LAUNCH_SOURCE, "name": name,
            "match_type": mt, "result_format": ("related_product_family" if mt == "exact_match" else "multi_product_set"),
            "coordination_method": ("shared palette / coordinating prints" if mt == "coordinating" else ""),
            "whom": "kids_only", "occasion": "pajamas", "seasons": _truthful_seasons(name, [CAT[m[0]][0] for m in members]),
            "approved": True, "content_approved": True, "collection_approved": True,
            "hidden": False, "status": "published", "is_test": False, "featured": True,
            "item_ids": item_ids, "members": meta,
            "intended_coverage": "Baby, boys and girls.", "covered_members": ["Baby", "Boy", "Girl"], "uncovered_members": [],
            "coverage_note": note,
            "sizing_status": "not_available", "sizing_notice": "Personalized sizing is not yet available for these items.",
            "single_source": True, "main_source": "Leveret", "last_verified": now, "created_at": now,
        }
        if await _seed_suppressed(cdoc["id"], REAL_LAUNCH_SOURCE, ext):
            continue  # owner archived this collection: startup seeding must never republish or recreate it
        await _seed_upsert(db.collections, {"source": REAL_LAUNCH_SOURCE, "ext_id": ext}, cdoc)

    # Ensure the known launch/test partner has the required state (idempotent; only writes when different).
    u = await db.users.find_one({"email": "chetgpttester@siblingo.co"})
    if u:
        want = {"affiliate": True, "commission_pct": 2, "auto_publish": False, "may_post_deals": True}
        if any(u.get(k) != v for k, v in want.items()):
            want["rev"] = int(u.get("rev", 0)) + 1
            await db.users.update_one({"_id": u["_id"]}, {"$set": want})
    logger.info("ensure_real_launch_inventory: 6 collections / 18 members ensured")


EXP_SOURCE = "real_launch_expansion_2026_06"


async def ensure_expanded_launch_inventory():
    if affiliation.brand_unaffiliated("Leveret"):
        return  # disabled while Leveret is unaffiliated: never recreate or unhide launch records
    """Idempotently add the DEPTH inventory required by the master prompt: 12 more DISTINCT, real,
    live-verified Leveret products (each with a self-hosted, individually reviewed skin-free flat-lay
    image) across 3 more Exact Match collections, 3 more Coordinating collections, and one real
    Complete the Look flagship (penguin pajamas main outfits + a coordinating penguin robe as an
    Outerwear finishing piece). Prices/variants/SKUs verified live 2026-06 from Leveret Shopify .js.
    Deterministic ids keep /deal URLs stable. Additive + upsert = duplicate-safe on re-run."""
    U = "https://www.leveret.com/products/"
    now = datetime.now(timezone.utc).isoformat()
    CHK = "2026-06 (retailer prices/variants/stock verified live from Leveret; may change at retailer)"
    # catkey -> (title, handle, image, color, clothing_type, listing_class, finishing_category)
    CAT = {
        "reindeer": ("Kid's Footed Cotton Red & White Reindeer Pajamas", "kids-matchingfamily-footed-redwhitereindeer-pajamas", "/products/reindeer.jpg", "Reindeer white & red", "pajamas", "main_outfit", ""),
        "dino": ("Baby Footed Dinosaur Pajamas", "footed-pajamas-kids-dino", "/products/dino.jpg", "Dinosaur & volcano", "pajamas", "main_outfit", ""),
        # Kids-titled dinosaur listing (separate Leveret product page, verified 2026-09-03: $24.99 sale / $43.99 list,
        # color dinosaur-volcano-pink, 0-3 Months..5 Years all in stock; flat-lay image reviewed skin-free).
        "kidsdino_pink": ("Kids Footed Pink Dinosaur Pajamas", "kids-matchingfamily-footed-pinkdino-animalprint-pajamas", "/products/kids-dino-pink.jpg", "Dinosaur volcano pink", "pajamas", "main_outfit", ""),
        "whale": ("Baby Footed Ocean Animal Pajamas", "kids-footed-ocean-animals-pajamas", "/products/whale.jpg", "Whale & narwhal blue", "pajamas", "main_outfit", ""),
        "camo": ("Baby Footed Camouflage Print Pajamas", "kids-footed-cotton-camouflage-print-pajamas", "/products/camo.jpg", "Camo green", "pajamas", "main_outfit", ""),
        "tiedye": ("Baby Footed Mix Tie-Dye Cotton Pajamas", "kids-footed-mix-tiedye-cotton-pajamas", "/products/tiedye.jpg", "Navy mix tie-dye", "pajamas", "main_outfit", ""),
        "bwplaid": ("Kid's Footed Black & White Plaid Cotton Pajamas", "kids-matchingfamily-footed-blackwhiteplaid-cotton-pajamas", "/products/blackwhite-plaid.jpg", "Black & white plaid", "pajamas", "main_outfit", ""),
        "fleeceplaid": ("Baby Footed Fleece Plaid Pajamas", "footed-fleece-plaid-pajamas", "/products/fleece-plaid.jpg", "Green & black plaid", "pajamas", "main_outfit", ""),
        "argylerg": ("Baby Footed Argyle Print Pajamas", "kids-footed-argyleprint-pajamas", "/products/argyle-redgreen.jpg", "Red & green argyle", "pajamas", "main_outfit", ""),
        "rainbow": ("Kid's Footed Retro Rainbow Pajamas", "kids-matchingfamily-footed-retrorainbow-pajamas", "/products/retro-rainbow.jpg", "Retro rainbow pink", "pajamas", "main_outfit", ""),
        "brflannel": ("Kids Flannel Black & Red Plaid Pajamas", "kids-matchingfamily-blackredplaid-flannel-pajamas", "/products/blackred-flannel.jpg", "Red & black plaid", "pajamas", "main_outfit", ""),
        "snowflake": ("Kids Snowflake Flannel Set", "kids-matchingfamily-topflannel-snowflake-print-pajamas", "/products/snowflake.jpg", "Snowflake royal blue", "pajamas", "main_outfit", ""),
        "penguinrobe": ("Kids Fleece Hooded Penguin Robe", "kids-matchingfamily-fleece-hooded-penguin-animalprint-robe", "/products/penguin-robe.jpg", "Penguin light blue", "outerwear", "finishing_piece", "outerwear"),
        # reuse of the original launch penguin pajamas for the flagship main outfits (distinct products already counted)
        "penguin_baby": ("Baby Footed Fleece Penguin Pajamas", "baby-footed-fleece-animalprint-pajamas", "/products/penguin-baby.jpg", "Penguin light blue", "pajamas", "main_outfit", ""),
        "penguin_kids": ("Kids Penguin Cotton Pajamas", "kids-matchingfamily-penguin-pajamas", "/products/penguin-kids.jpg", "Penguin light blue", "pajamas", "main_outfit", ""),
    }
    B = "6-12 Months"
    # (ext, name, match_type, note, complete_the_look, members[(catkey,child,size,price,sku)])
    COLLS = [
        ("EXP-REINDEER", "Reindeer Family Pajamas — Baby, Boys & Girls", "exact_match",
         "Same red-and-white reindeer footed design in matching baby, boy and girl sizes.", False,
         [("reindeer", "Baby", B, 24.99, "X-SL-Reindeer1"), ("reindeer", "Boy", "4 Years", 24.99, "X-SL-Reindeer6"), ("reindeer", "Girl", "4 Years", 24.99, "X-SL-Reindeer6")]),
        ("EXP-DINO", "Dinosaur Family Pajamas — Baby, Boys & Girls", "coordinating",
         "Coordinating dinosaur prints: the baby wears the dinosaur & volcano footed design, the boy and girl share the pink dinosaur footed design — not one identical variant for all three, so this is a Coordinating set.", False,
         [("dino", "Baby", B, 19.99, "SL-Dino1"), ("kidsdino_pink", "Boy", "4 Years", 24.99, "SL-DinosaurP"), ("kidsdino_pink", "Girl", "4 Years", 24.99, "SL-DinosaurP")]),
        ("EXP-OCEAN", "Ocean Animals Family Pajamas — Baby, Boys & Girls", "exact_match",
         "Same ocean-animal (whale & narwhal) footed design in matching baby, boy and girl sizes.", False,
         # A2: the retailer listing is titled "Baby ..." -> baby-only. Boy/Girl 4 Years placements removed; with only the
         # baby placement left the collection lacks eligible main garments for Boy/Girl and stays BLOCKED (not public).
         [("whale", "Baby", B, 24.99, "SL-Whale1")]),
        ("EXP-WINTERPLAID", "Winter Plaid — Coordinated Family", "coordinating",
         "Coordinating winter-plaid palette: green fleece plaid, black & red flannel and black & white plaid across the family.", False,
         [("fleeceplaid", "Baby", B, 24.99, "FSL-PlaidBG1"), ("brflannel", "Boy", "8 Years", 34.99, "X-FLKIDSBlack/Red6"), ("bwplaid", "Girl", "4 Years", 24.99, "X-SL-PLD-BlackWhite6")]),
        ("EXP-COZYPRINTS", "Cozy Prints — Coordinated Family", "coordinating",
         "Coordinating cool-tone prints: camo, snowflake flannel and navy tie-dye across the family.", False,
         # A2: "Baby Footed ... Tie-Dye" is baby-only -> Girl 4 Years placement removed; Girl now uncovered -> BLOCKED.
         [("camo", "Baby", B, 24.99, "SL-Camouflage1"), ("snowflake", "Boy", "8 Years", 34.99, "X-PJ-FLNLCTN-Snowflake6")]),
        ("EXP-RAINBOWARGYLE", "Rainbow & Argyle — Coordinated Family", "coordinating",
         "Coordinating bright palette: red & green argyle paired with retro rainbow across the family.", False,
         [("argylerg", "Baby", B, 19.99, "SL-ARGLRedGreen1"), ("rainbow", "Boy", "4 Years", 24.99, "XX-SL-RainbowP6"), ("rainbow", "Girl", "4 Years", 24.99, "XX-SL-RainbowP6")]),
        ("EXP-PENGUIN-LOOK", "Penguin Family — Complete the Look Flagship", "exact_match",
         "The penguin family pajamas main outfit for every child, completed with the matching penguin hooded robe (Outerwear).", True,
         [("penguin_baby", "Baby", B, 24.99, "FSL-Penguin1"), ("penguin_kids", "Boy", "8 Years", 27.99, "X-PJ-Penguin8"), ("penguin_kids", "Girl", "4 Years", 23.99, "X-PJ-Penguin4"),
          ("penguinrobe", "Boy", "8 Years", 32.99, "X-FR-Penguin6"), ("penguinrobe", "Girl", "4 Years", 32.99, "X-FR-Penguin3")]),
    ]
    for ext, name, mt, note, ctl, members in COLLS:
        item_ids, meta, midx = [], [], {}
        for catkey, child, size, price, sku in members:
            cname, handle, img, color, ctype, lclass, fcat = CAT[catkey]
            url = U + handle
            role_tag = "FIN" if lclass == "finishing_piece" else ""
            mext = f"{ext}-{child.upper()}-{catkey}{('-' + role_tag) if role_tag else ''}"
            midx[mext] = midx.get(mext, 0) + 1
            mid = _det_id(mext)
            doc = {
                "id": mid, "ext_id": mext, "source": EXP_SOURCE,
                "status": "published", "approved": True, "hidden": False,
                "content_approved": True, "content_verified": True, "sizing_approved": False,
                "price_verified": True, "stock_verified": True, "link_verified": True, "image_approved": True,
                "name": cname, "retailer": "Leveret", "seller": "Leveret", "merchant": "Leveret", "brand": "Leveret",
                "retailer_title": cname, "retailer_handle": handle, "sku": sku, "style_sku": sku, "internal_placement_id": sku,
                "family_member": child,
                "gender": ("boy" if child == "Boy" else "girl" if child == "Girl" else "unisex"),
                "department": ("baby" if child == "Baby" else "kids"),
                "category": ctype, "clothing_type": ctype, "listing_class": lclass,
                "role": ("outerwear finishing piece" if lclass == "finishing_piece" else "main outfit"),
                "finishing_category": fcat,
                "price": price, "observed_price": price, "currency": "USD",
                "sizes": [size], "size": size, "colors": [color], "color": color, "availability": "in_stock",
                "canonical_url": url, "source_url": url, "original_url": url, "affiliate_url": "",
                "image": img, "image_status": "verified_skin_free",
                "image_rights_basis": "Retailer (Leveret) product-only flat-lay image; each image individually reviewed as skin-free (no person/face/skin) for affiliate review. No AI/model image.",
                "sizing_status": "not_available",
                "sizing_notice": "Personalized sizing is not yet available for this item.",
                "single_source": True, "source_notice": f"Retailer details checked {CHK}",
                "last_verified": now, "source_captured_at": now, "created_at": now,
            }
            await _seed_upsert(db.products, {"source": EXP_SOURCE, "ext_id": mext}, doc)
            item_ids.append(mid)
            meta.append({"member": child, "product": cname, "size": size, "price": price, "sku": sku, "url": url,
                         "role": doc["role"], "finishing_category": fcat})
        cdoc = {
            "id": _det_id(ext), "ext_id": ext, "source": EXP_SOURCE, "name": name,
            "match_type": mt, "result_format": ("related_product_family" if mt == "exact_match" else "multi_product_set"),
            "coordination_method": ("shared palette / coordinating prints" if mt == "coordinating" else ""),
            "exact_match_evidence": ("" if mt != "exact_match" else "Every covered child uses the same retailer product (identical pattern/color); only the size differs."),
            "whom": "kids_only", "occasion": "pajamas", "seasons": _truthful_seasons(name, [CAT[m[0]][0] for m in members]),
            "complete_the_look": ctl, "finishing_pieces": (["outerwear"] if ctl else []),
            "approved": True, "content_approved": True, "collection_approved": True,
            "hidden": False, "status": "published", "is_test": False, "featured": True,
            "item_ids": item_ids, "members": meta,
            "intended_coverage": "Baby, boys and girls.", "covered_members": ["Baby", "Boy", "Girl"], "uncovered_members": [],
            "coverage_note": note,
            "sizing_status": "not_available", "sizing_notice": "Personalized sizing is not yet available for these items.",
            "single_source": True, "main_source": "Leveret", "last_verified": now, "created_at": now,
        }
        # A2 server-side rule: every intended member needs an eligible MAIN garment and >= 3 placements,
        # otherwise the collection is blocked at the source (never public).
        # Truthful season tags: fleece / "Winter" sets are Fall+Winter; cotton footed sets are sold year-round.
        covered = sorted({ch for (ck, ch, *_r) in members if CAT[ck][5] == "main_outfit"})
        uncovered = [m for m in ("Baby", "Boy", "Girl") if m not in covered]
        cdoc["covered_members"], cdoc["uncovered_members"] = covered, uncovered
        if uncovered or len(members) < 3:
            cdoc.update({"approved": False, "content_approved": False, "hidden": True, "status": "blocked_eligibility", "featured": False,
                         "block_reason": ("Missing an eligible main garment for: " + ", ".join(uncovered)) if uncovered else "Fewer than three eligible placements."})
        if await _seed_suppressed(cdoc["id"], EXP_SOURCE, ext):
            continue  # owner archived this collection: startup seeding must never republish or recreate it
        await _seed_upsert(db.collections, {"source": EXP_SOURCE, "ext_id": ext}, cdoc)
    logger.info("ensure_expanded_launch_inventory: +7 collections / 12 new distinct products ensured")



# Editable copy keys whose wording the owner replaced: a stored override must never resurrect the old paragraph (preview and production).
RETIRED_CONTENT_KEYS = ["home.hero.honest-images", "home.hero.honest-images.v2"]


BANNED_HOME_COPY = re.compile(r"available now|official (size )?charts?", re.I)


async def retire_content_overrides():
    doc = await db.settings.find_one({"key": "site_content"}, {"values": 1})
    values = dict((doc or {}).get("values") or {})  # flat map keyed by dotted Editable ids — rewritten whole, never via dotted $unset paths
    stale = [k for k in RETIRED_CONTENT_KEYS if k in values]
    # Owner copy direction for the homepage: no availability announcements ("available now") and no official-size-chart selling point.
    stale += [k for k, v in values.items() if k not in stale and k.startswith("home.") and isinstance(v, str) and BANNED_HOME_COPY.search(v)]
    if stale:
        archived = [{"key": k, "value": values.pop(k), "retired_at": now_iso()} for k in stale]
        await db.settings.update_one({"key": "site_content"}, {"$set": {"values": values}, "$push": {"retired_overrides": {"$each": archived}}})
        logging.getLogger("uvicorn.error").info("retire_content_overrides: removed stale copy overrides %s (kept under retired_overrides)", stale)


@app.on_event("startup")
async def startup():
    await retire_content_overrides()
    if os.environ.get("STARTUP_WRITES", "1").lower() in ("0", "off", "false", "readonly"):
        # Cutover safety: connect read-only. Only idempotent index creation; every seeder/backfill/guard/loop is skipped.
        await db.users.create_index("email", unique=True)
        await db.loved_deals.create_index([("user_id", 1), ("collection_id", 1)], unique=True)
        logger.warning("STARTUP_WRITES=%s — startup seeders, backfills, guards and background loops SKIPPED (read-only boot)", os.environ.get("STARTUP_WRITES"))
        return
    await seed_admin()
    await ratelimit.ensure_indexes()
    await community.ensure_seed()
    await db.users.create_index("email", unique=True)
    await db.loved_deals.create_index([("user_id", 1), ("collection_id", 1)], unique=True)
    for coll, keys in ((db.products, [("hidden", 1), ("approved", 1), ("retailer", 1)]), (db.products, [("id", 1)]), (db.collections, [("approved", 1), ("content_approved", 1), ("hidden", 1), ("is_test", 1)]),
                       (db.collections, [("id", 1)]), (db.products, [("source", 1), ("approved", 1), ("hidden", 1)]), (db.sales_index, [("active", 1)]), (db.curation_feedback, [("target_id", 1), ("at", -1)])):
        try:
            await coll.create_index(keys)
        except Exception as e:  # index creation must never block startup
            logging.getLogger("startup").warning("index skipped %s: %s", keys, e)
    await seed_sizing_reference()
    await import_sizing_workbook()  # foundation Siblingo sizing workbook (idempotent; frozen when LEGACY_SIZING_WRITES=off)
    await ensure_sizing_indexes()
    await sizing_canonical.ensure_indexes()
    await password_reset.ensure_indexes()
    if os.environ.get("LEGACY_SIZING_WRITES", "off").lower() == "on":
        # One-time backfill: legacy size-chart docs predate the library fields — default them so any
        # consumer reading status/level/version never hits a missing key.
        await db.size_charts.update_many({"status": {"$exists": False}}, {"$set": {"status": "verified"}})
        await db.size_charts.update_many({"level": {"$exists": False}}, {"$set": {"level": "brand"}})
        await db.size_charts.update_many({"version": {"$exists": False}}, {"$set": {"version": 1}})
    # One-time: grant existing free users (who never had a trial) a 30-day trial starting now.
    _now = datetime.now(timezone.utc)
    await db.users.update_many(
        {"role": {"$ne": "admin"}, "membership": "free",
         "trial_ends_at": {"$exists": False}, "trial_expired_at": {"$exists": False},
         "trial_backfilled": {"$exists": False}},
        {"$set": {"membership": "trial", "trial_started_at": _now.isoformat(),
                  "trial_ends_at": (_now + timedelta(days=TRIAL_DAYS)).isoformat(),
                  "trial_backfilled": True}})
    await get_pricing_doc()
    await _clean_bad_communities()
    await ensure_real_launch_inventory()  # publish real launch storefront (idempotent) so republish populates prod
    await ensure_expanded_launch_inventory()  # depth inventory: +12 distinct products, +7 collections incl. Complete the Look flagship
    await ensure_leveret_chart()  # STEP 7A: official Leveret Baby & Kids chart (versioned, approved) + product mapping
    await affiliation.enforce_unaffiliated_brands()  # owner: unaffiliated brands (Leveret) are never live public inventory
    try:
        await ai_mod.refresh_curation_context()  # owner curation feedback → AI prompt context
    except Exception as e:
        logger.warning("curation context not loaded: %s", e)
    await enforce_public_catalog_validation()  # rule 6: hide any public product failing SKU/price/stock/variant/image/eligibility/link checks
    asyncio.get_event_loop().create_task(freshness_scheduler())  # STEP 3: scheduled price/stock/URL freshness flags (no auto-publish)
    try:
        if os.environ.get("SKIP_RETAILER_VERIFY") != "1" and not affiliation.brand_unaffiliated("Leveret"):
            await verify_retailer_products("Leveret", min_interval_minutes=360)  # PHASE 2: true retailer product/variant IDs, price, stock (read-only)
    except Exception as e:
        logging.getLogger("uptoo").warning("retailer verification skipped: %s", e)
    await enforce_placement_eligibility()  # A2: baby-only SKU never serves an older child; incomplete collections are blocked
    await sleepwear.ensure_sleepwear_forms()  # addendum: retailer-evidence sleepwear_form on every sleepwear product (idempotent)
    await sleepwear.migrate_sleepwear_preference()  # addendum: versioned child preference migration (idempotent)
    await ensure_chart_provenance()  # FIX 5.7: parser/verification/reviewer provenance on every chart row (idempotent)
    # Any flipbook/upload extraction interrupted by a restart is marked done so it never stays stuck on "Reading…"
    await db.email_papers.update_many({"status": {"$in": ["scanning", "processing"]}}, {"$set": {"status": "done"}})
    if SALES_DIVISION_ENABLED:
        asyncio.create_task(auto_scan_loop())
        asyncio.create_task(availability_loop())
    else:
        asyncio.create_task(collection_alerts_loop())
        logger.info("SALES_DIVISION_ENABLED=false — sales scans, gmail autopull and sales availability loop disabled")
    await email_service.ensure_indexes()
    await sms_service.ensure_indexes()
    await help_support.ensure_indexes()
    await phone_setup.ensure_indexes()
    asyncio.create_task(email_digest_loop())
    asyncio.create_task(sms_digest_loop())
    asyncio.create_task(merchants.merchant_sync_loop())  # per-connection agreed cadence; idle until an owner enables one
    asyncio.create_task(sales_scan_loop())  # daily product-based sales scan of our own cataloged listings (read-only)
    try:
        imaging.init_storage()
        logger.info("object storage initialized")
    except Exception as e:
        logger.warning("object storage init failed (AI image replacement will retry lazily): %s", e)


@app.on_event("shutdown")
async def shutdown():
    client.close()
