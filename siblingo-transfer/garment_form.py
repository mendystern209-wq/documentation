"""Canonical garment-form labels derived only from explicit merchant title/category evidence.

This is not taste, occasion, modesty, or coordination labeling. It exists because merchant
product_type values are sometimes demographic buckets or incorrect catalog rows. Raw merchant
values must remain preserved separately as merchant evidence.
"""
import re

_FINAL_FORMS = [
    ("nightgown", r"\b(?:nightgown|night gown|ng)\b", "Nightgowns"),
    ("pajama", r"\b(?:pajama|pajamas|pj|pjs)\b", "Pajamas"),
    ("robe", r"\b(?:bathrobes?|robes?)\b", "Robes"),
    ("footie", r"\b(?:footie|stretchie|stretchy)\b", "One pieces"),
    ("overall", r"\boveral{1,2}s?\b", "One pieces"),
    ("romper", r"\brompers?\b", "One pieces"),
    ("dress", r"\bdress(?:es)?\b", "Dresses"),
    ("jumper", r"\bjumpers?\b", "Jumpers"),
    ("skirt", r"\bskirts?\b", "Skirts"),
    ("pants", r"\b(?:pants|trousers|shorts)\b", "Pants"),
    ("leggings", r"\bleggings?\b", "Pants"),
    ("bloomers", r"\bbloomers?\b", "Pants"),
    ("jacket", r"\b(?:jackets?|coats?)\b", "Outerwear"),
    ("blazer", r"\bblazers?\b", "Outerwear"),
    ("vest", r"\bvests?\b", "Outerwear"),
    ("cardigan", r"\bcardigans?\b", "Sweaters"),
    ("sweater", r"\bsweaters?\b", "Sweaters"),
    ("sweatshirt", r"\bsweat\s*shirts?\b", "Sweaters"),
    ("hoodie", r"\bhood(?:ie|y)\b", "Sweaters"),
    ("polo", r"\bpolos?\b", "Tops"),
    ("shirt", r"\b(?:shirts?|t[- ]?shirts?|tees?)\b", "Tops"),
    ("blouse", r"\bblouses?\b", "Tops"),
    ("rugby", r"\brugby\b", "Tops"),
    ("top", r"\b(?:tops?|mocknecks?|turtlenecks?)\b", "Tops"),
    ("set", r"\b(?:sets?|2\s*pc\.?)\b", "Sets"),
]
_ACCESSORY = re.compile(r"\b(?:socks?|tights?|headbands?|head bands?|hair bows?|bows?|hats?|beanies?|shoes?|booties?|tights?|belts?|ties?)\b", re.I)
_SWIM = re.compile(r"\b(?:swim|swimsuit|swimwear|bathing suit)\b", re.I)
DEMOGRAPHIC_CATEGORIES = {"boys", "girls", "baby", "kids", "layette", "children", "child", "product", "clothing", ""}
_CATEGORY_CANONICAL = {
    "tops": "Tops", "shirts": "Tops", "rugby": "Tops", "sweaters": "Sweaters", "cardigans": "Sweaters",
    "dresses": "Dresses", "jumpers": "Jumpers", "skirts": "Skirts", "cotton skirts": "Skirts", "cotton skirt": "Skirts",
    "pants": "Pants", "leggings": "Pants", "pajamas": "Pajamas", "pjs": "Pajamas", "nightgown": "Nightgowns", "nightgowns": "Nightgowns",
    "morning": "Robes", "at home": "At home", "one pieces": "One pieces", "sets": "Sets", "outerwear": "Outerwear", "vests": "Outerwear",
    "blazers": "Outerwear", "jackets": "Outerwear", "swim": "Swimwear", "swimwear": "Swimwear", "bloomers": "Pants",
}


def infer_from_title(title):
    base = str(title or "").split(" - ")[0].casefold()
    if re.search(r"\b(?:pajama|pajamas|pj|pjs)\b", base, re.I):
        return "Pajamas"
    best = None
    for _key, pattern, canonical in _FINAL_FORMS:
        matches = list(re.finditer(pattern, base, re.I))
        if matches and (best is None or matches[-1].start() > best[0]):
            best = (matches[-1].start(), canonical)
    if best:
        # A swim shirt/dress remains swimwear rather than ordinary daywear.
        if _SWIM.search(base) and best[1] in {"Tops", "Dresses", "Skirts", "Pants", "One pieces"}:
            return "Swimwear"
        return best[1]
    if _SWIM.search(base):
        return "Swimwear"
    if _ACCESSORY.search(base):
        return "Accessories"
    return ""


def canonical_form(title, merchant_category="", clothing_type=""):
    """Best canonical garment filter label; empty when neither title nor category gives garment evidence."""
    inferred = infer_from_title(title)
    if inferred:
        return inferred
    for value in (clothing_type, merchant_category):
        key = str(value or "").strip().casefold()
        if key in _CATEGORY_CANONICAL:
            return _CATEGORY_CANONICAL[key]
    return "Clothing"


_SUBTYPE_PATTERNS = [
    ("nightgowns", r"\b(?:nightgown|night gown|ng)\b"), ("pajamas", r"\b(?:pajama|pajamas|pj|pjs)\b"),
    ("robes", r"\b(?:bathrobes?|robes?)\b"), ("stretchies", r"\b(?:footie|stretchie|stretchy)\b"),
    ("overalls", r"\boveralls?\b"), ("rompers", r"\brompers?\b"), ("dresses", r"\bdress(?:es)?\b"),
    ("jumpers", r"\bjumpers?\b"), ("skirts", r"\bskirts?\b"), ("leggings", r"\bleggings?\b"),
    ("bloomers", r"\bbloomers?\b"), ("pants", r"\b(?:pants|trousers|shorts)\b"),
    ("jackets", r"\b(?:jackets?|coats?)\b"), ("blazers", r"\bblazers?\b"), ("vests", r"\bvests?\b"), ("cardigans", r"\bcardigans?\b"),
    ("sweaters", r"\bsweaters?\b"), ("sweatshirts", r"\bsweat\s*shirts?\b"), ("hoodies", r"\bhood(?:ie|y)\b"),
    ("polos", r"\bpolos?\b"), ("t-shirts", r"\b(?:t[- ]?shirts?|tees?)\b"), ("shirts", r"\bshirts?\b"),
    ("blouses", r"\bblouses?\b"), ("rugby tops", r"\brugby\b"), ("mockneck/turtleneck tops", r"\b(?:mocknecks?|turtlenecks?)\b"), ("sets", r"\b(?:sets?|2\s*pc\.?)\b"),
    ("socks", r"\bsocks?\b"), ("tights", r"\btights?\b"), ("shoes", r"\b(?:shoes?|booties?|boots?)\b"),
    ("hair accessories", r"\b(?:headbands?|head bands?|hair bows?|bows?|clips?|scrunchies?)\b"),
    ("hats", r"\b(?:hats?|beanies?|bonnets?)\b"), ("belts", r"\bbelts?\b"), ("ties", r"\bties?\b"),
]


def garment_subtype(title):
    """Lower-level navigation label from explicit merchant title evidence only."""
    base = str(title or "").split(" - ")[0].casefold()
    best = None
    for label, pattern in _SUBTYPE_PATTERNS:
        matches = list(re.finditer(pattern, base, re.I))
        if matches:
            m = matches[-1]
            rank = (len(m.group(0)), m.start())
            if best is None or rank > best[0]:
                best = (rank, label)
    return best[1] if best else ""


def world_for_category(canonical):
    """Broad second-level navigation world for a canonical garment form."""
    return {
        "Tops": "Tops", "Sweaters": "Sweaters & layers", "Pants": "Bottoms", "Skirts": "Bottoms",
        "Dresses": "Dresses & one-pieces", "Jumpers": "Dresses & one-pieces", "One pieces": "Dresses & one-pieces",
        "Sets": "Sets & outfits", "Pajamas": "Pajamas & at-home", "Nightgowns": "Pajamas & at-home",
        "Robes": "Pajamas & at-home", "At home": "Pajamas & at-home", "Outerwear": "Outerwear & formal layers",
        "Swimwear": "Swim", "Accessories": "Accessories",
    }.get(canonical, "Clothing")


def merchant_category_is_noisy(value):
    return str(value or "").strip().casefold() in DEMOGRAPHIC_CATEGORIES
