"""Girls' sleepwear style preference (nightgown | pajama_set | either) — addendum SIBLINGO_01.

Separate enum on the child profile (never overloads gender/garment/occasion/fit/age/size). Product side:
`sleepwear_form` (nightgown | two_piece_pajamas | one_piece_or_footed_pajamas) derived ONLY from retailer evidence (exact retailer title
+ storefront description). A dress or one-piece sleeper is never relabelled as a nightgown."""
import re
from datetime import datetime, timezone
from typing import Optional

from db import db

SLEEPWEAR_PREFS = ("nightgown", "pajama_set", "either")
SLEEPWEAR_FORMS = ("nightgown", "two_piece_pajamas", "one_piece_or_footed_pajamas")
PAJAMA_FORMS = ("two_piece_pajamas", "one_piece_or_footed_pajamas")  # owner decision: both count as "Pajama set"
FORM_LABEL = {"nightgown": "Nightgown", "two_piece_pajamas": "Two-piece pajamas", "one_piece_or_footed_pajamas": "One-piece / footed pajamas"}
DEFAULT_PREF = "either"
MIGRATION_KEY = "migration:sleepwear_style_preference:v1"
CLASSIFY_KEY = "classification:sleepwear_form:v2"
MIN_ELIGIBLE_AGE_YEARS = 2

PREF_COPY = {
    "label": "Preferred sleepwear style",
    "help": "Choose what you would like us to find for her. You can change this anytime.",
    "options": [
        {"value": "nightgown", "label": "Nightgown only", "description": "Show nightgowns, not pajama sets."},
        {"value": "pajama_set", "label": "Pajama set only", "description": "Show retailer-verified pajamas, whether two-piece or one-piece/footed."},
        {"value": "either", "label": "Either", "description": "Show either style when the size and complete family match are verified."},
    ],
}
NIGHTGOWN_CHART_UNVERIFIED = "Brand nightgown size chart not yet verified"
NIGHTGOWN_CHART_REQUIRED = [
    "Official brand nightgown / girls' sleepwear size chart URL",
    "Retrieved date and effective date",
    "Units (in/cm, lb/kg), department (girls) and category (nightgown)",
    "Size boundaries per label (height, chest, and any required measurement)",
    "Reviewer, approval state and chart version/hash",
]

# Retailer storefront description excerpts (leveret.com /products/<handle>.json body_html, retrieved 2026-06),
# used as evidence that the non-footed Leveret "Pajamas"/"Flannel Set" listings are two-piece shirt + bottoms sets.
_LEVERET_SET_EVIDENCE = {
    "kids-matchingfamily-penguin-pajamas": "Sets come in a long-sleeved shirt with elastic bottoms",
    "kids-matchingfamily-navyhearts-pajamas": "Sets come in a long-sleeved shirt with elastic bottoms, and both have ribbed cuffs at the ankles and wrists.",
    "kids-matchingfamily-cotton-redandwhite-argyle-pajamas": "Sets come in a long-sleeved shirt with elastic bottoms",
    "kids-matchingfamily-blackredplaid-flannel-pajamas": "Sets come in a long-sleeved shirt with elastic bottoms",
    "kids-matchingfamily-topflannel-snowflake-print-pajamas": "Pajamas consist of a long-sleeved shirt with elastic bottoms for an overall light fit.",
}
_NIGHTGOWN_RE = re.compile(r"\b(night\s?gown|nightie|sleep\s?gown|nightdress)\b", re.I)
_SLEEPER_RE = re.compile(r"\b(footed|footie|sleeper|one[- ]?piece|onesie|romper|sleep\s?(?:n\s?play|and\s?play)|blanket sleeper)\b", re.I)
_SET_RE = re.compile(r"\b(pajamas?|pjs?|sleepwear|set)\b", re.I)


def _age_years(child: dict) -> Optional[float]:
    b = (child.get("birthday") or "").strip()
    if b:
        try:
            d = datetime.fromisoformat(b).date()
            t = datetime.now(timezone.utc).date()
            return t.year - d.year - ((t.month, t.day) < (d.month, d.day))  # calendar age, same rule as server
        except ValueError:
            pass
    try:
        return float(str(child.get("age") or "").strip())
    except ValueError:
        return None


def pref_eligible(child: dict) -> bool:
    """Girls from toddler age (2+) onward. Babies keep the existing sleeper logic and never see the field."""
    t = (child.get("type") or "").lower()
    if "girl" not in t or "baby" in t:
        return False
    age = _age_years(child)
    return age is None or age >= MIN_ELIGIBLE_AGE_YEARS


def child_pref(child: dict) -> str:
    v = (child.get("sleepwear_style_preference") or DEFAULT_PREF).lower()
    return v if v in SLEEPWEAR_PREFS else DEFAULT_PREF


def is_sleepwear(product: dict) -> bool:
    blob = " ".join(str(product.get(k) or "") for k in ("category", "clothing_type")).lower()
    return "pajama" in blob or "sleep" in blob or "nightgown" in blob


_CASUAL_SLEEP_CODE = re.compile(r"\b(?:(S|F))?([PL])(\d)(\d)(\d{2})\b", re.I)


def _casual_confirmed_sleepwear_form(title: str) -> tuple:
    """The Casual Place directly confirmed on 2026-12-08 that digit one is gender, digit two is
    garment type (3 tunic, 5 nightgown, 6 PJ, 7 stretchy/layette), and the final digits are print."""
    m = _CASUAL_SLEEP_CODE.search(title or "")
    if not m:
        return "", {}
    form_digit = m.group(4)
    if form_digit == "5":
        return "nightgown", {"basis": "merchant_confirmed_style_code", "code": m.group(0).upper(), "confirmed_at": "2026-12-08", "digit_meaning": "5=nightgown"}
    if form_digit == "7":
        return "one_piece_or_footed_pajamas", {"basis": "merchant_confirmed_style_code", "code": m.group(0).upper(), "confirmed_at": "2026-12-08", "digit_meaning": "7=stretchy/layette"}
    if form_digit in {"3", "6"}:
        return "two_piece_pajamas", {"basis": "merchant_confirmed_style_code_and_product_presentation", "code": m.group(0).upper(), "confirmed_at": "2026-12-08", "digit_meaning": "3=tunic; 6=PJ"}
    return "", {}


def classify_sleepwear_form(product: dict) -> tuple:
    """(form, evidence) from retailer evidence only. Returns ("", reason) when no honest classification exists."""
    if not is_sleepwear(product):
        return "", "not sleepwear"
    title = (product.get("retailer_title") or product.get("name") or "").strip()
    handle = (product.get("retailer_handle") or "").strip()
    merchant = " ".join(str(product.get(k) or "") for k in ("retailer", "brand", "merchant")).casefold()
    if "casual place" in merchant:
        form, evidence = _casual_confirmed_sleepwear_form(title)
        if form:
            return form, evidence
    if _NIGHTGOWN_RE.search(title):
        return "nightgown", {"basis": "retailer_title", "retailer_title": title}
    if _SLEEPER_RE.search(title):
        return "one_piece_or_footed_pajamas", {"basis": "retailer_title", "retailer_title": title, "match": _SLEEPER_RE.search(title).group(0)}
    if handle in _LEVERET_SET_EVIDENCE:
        return "two_piece_pajamas", {"basis": "retailer_title+storefront_description", "retailer_title": title,
                              "description_excerpt": _LEVERET_SET_EVIDENCE[handle],
                              "source": f"https://www.leveret.com/products/{handle}", "retrieved": "2026-06"}
    if _SET_RE.search(title):
        return "", "two-piece set not confirmed by retailer description"
    return "", "no retailer classification"


def product_form(product: dict) -> str:
    f = (product.get("sleepwear_form") or "").lower()
    return f if f in SLEEPWEAR_FORMS else ""


def style_of_form(form: str) -> str:
    """Product subtype -> family-facing style (nightgown | pajama_set | '')."""
    if form == "nightgown":
        return "nightgown"
    return "pajama_set" if form in PAJAMA_FORMS else ""


def product_allowed_for_child(child: dict, product: dict) -> bool:
    """Preference gate. Non-sleepwear, boys and babies are untouched. Nightgown-only ⇒ retailer-classified
    nightgowns only; pajama_set-only ⇒ verified two-piece OR one-piece/footed pajamas (owner decision) — never
    nightgowns, robes, dresses or unclassified products; either ⇒ any classified sleepwear form."""
    if not is_sleepwear(product) or not pref_eligible(child):
        return True
    form = product_form(product)
    pref = child_pref(child)
    if pref == "nightgown":
        return form == "nightgown"
    if pref == "pajama_set":
        return form in PAJAMA_FORMS
    return True


def preference_note(child: dict, products: list) -> Optional[dict]:
    """Honest per-child statement for the finder when a chosen sleepwear form is unavailable."""
    if not pref_eligible(child):
        return None
    pref = child_pref(child)
    styles = {style_of_form(product_form(p)) for p in products if is_sleepwear(p)}
    ok = (pref == "either") or (pref in styles)
    label = {"nightgown": "Nightgown only", "pajama_set": "Pajama set only", "either": "Either"}[pref]
    return {"child_id": child.get("id"), "nickname": child.get("nickname") or "Child", "preference": pref,
            "preference_label": label, "satisfiable": ok,
            "message": None if ok else f"No verified {'nightgowns' if pref == 'nightgown' else 'pajama sets'} are available for {child.get('nickname') or 'this child'} yet — we never substitute another style."}


def nightgown_chart_state(brand: str) -> dict:
    return {"state": "chart_unverified", "message": NIGHTGOWN_CHART_UNVERIFIED,
            "detail": f"Needed for {brand or 'this brand'}: " + "; ".join(NIGHTGOWN_CHART_REQUIRED) + ".", "cta": None,
            "available": False, "size": None, "alternate": None, "confidence": None, "explanation": None}


async def _meta_done(key: str) -> bool:
    return bool(await db.meta.find_one({"key": key}))


async def _meta_mark(key: str, **extra):
    await db.meta.update_one({"key": key}, {"$set": {"key": key, "at": datetime.now(timezone.utc).isoformat(), **extra}}, upsert=True)


async def ensure_sleepwear_forms() -> dict:
    """Idempotent, versioned classification of sleepwear products (evidence recorded on every doc)."""
    touched = 0
    unclassified = []
    async for p in db.products.find({"$or": [{"category": {"$regex": "pajama|sleep", "$options": "i"}},
                                             {"clothing_type": {"$regex": "pajama|sleep", "$options": "i"}}]}):
        if p.get("sleepwear_form_version") == CLASSIFY_KEY and p.get("sleepwear_form") in SLEEPWEAR_FORMS:
            continue
        form, ev = classify_sleepwear_form(p)
        patch = {"sleepwear_form": form or "", "sleepwear_form_evidence": ev if form else {"basis": "none", "reason": ev},
                 "sleepwear_form_version": CLASSIFY_KEY}
        await db.products.update_one({"_id": p["_id"]}, {"$set": patch})
        touched += 1
        if not form:
            unclassified.append(p.get("name"))
    await _meta_mark(CLASSIFY_KEY, touched=touched, unclassified=unclassified)
    return {"touched": touched, "unclassified": unclassified}


async def migrate_sleepwear_preference() -> dict:
    """Versioned + idempotent: eligible girls without a stored preference default to `either` and are flagged
    so the parent sees the migrated value the next time the profile is edited."""
    if await _meta_done(MIGRATION_KEY):
        return {"skipped": True}
    migrated = 0
    async for fam in db.families.find({}):
        kids = fam.get("children") or []
        changed = False
        for c in kids:
            if c.get("sleepwear_style_preference") in SLEEPWEAR_PREFS:
                continue
            c["sleepwear_style_preference"] = DEFAULT_PREF
            c["sleepwear_pref_migrated"] = bool(pref_eligible(c))
            c["sleepwear_pref_confirmed"] = False
            changed = True
            migrated += 1
        if changed:
            await db.families.update_one({"_id": fam["_id"]}, {"$set": {"children": kids}})
    await _meta_mark(MIGRATION_KEY, migrated=migrated)
    return {"migrated": migrated}


async def record_pref_analytics(pref: str):
    """Aggregate counter only — never a child id, nickname, age or family id."""
    if pref in SLEEPWEAR_PREFS:
        await db.analytics_counters.update_one({"key": f"sleepwear_pref:{pref}"}, {"$inc": {"count": 1}}, upsert=True)
