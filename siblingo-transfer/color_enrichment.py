"""Evidence-based product color enrichment for catalog browsing.

Merchant color text remains the primary evidence. Product-image pixel analysis is stored
separately as supporting detail so multicolor pieces can carry several shopper-friendly
color families without pretending pixel detection is exact.
"""
import asyncio
import logging
import re
import colorsys
from datetime import datetime, timezone
from io import BytesIO

import httpx
from PIL import Image

from db import db

LOG = logging.getLogger("siblingo.color-enrichment")
FAMILIES = ["red", "pink", "orange", "yellow", "green", "blue", "navy", "purple", "brown", "beige", "white", "black", "gray"]
ANALYZER_VERSION = "pixel-family-v4-shape"
CENTERS = {
    "red": (178, 34, 48), "pink": (232, 112, 160), "orange": (226, 116, 38),
    "yellow": (232, 194, 48), "green": (52, 132, 76), "blue": (52, 102, 190),
    "navy": (22, 44, 94), "purple": (122, 62, 158), "brown": (112, 68, 40),
    "beige": (205, 176, 132), "white": (242, 242, 238), "black": (24, 24, 24), "gray": (132, 132, 132),
}
ALIASES = {
    "navy blue": "navy", "navy": "navy", "red": "red", "burgundy": "red", "maroon": "red",
    "pink": "pink", "rose": "pink", "blush": "pink", "mauve": "purple", "raspberry": "pink",
    "orange": "orange", "coral": "orange", "burgandy": "red", "plum": "purple",
    "yellow": "yellow", "gold": "yellow", "mustard": "yellow", "green": "green", "mint": "green", "olive": "green",
    "hunter": "green", "hunter green": "green", "sage": "green",
    "powder blue": "blue", "dusty blue": "blue", "ice blue": "blue",
    "light blue": "blue", "royal blue": "blue", "dark blue": "blue", "blue": "blue", "denim": "blue",
    "turquoise": "blue", "teal": "blue",
    "purple": "purple", "lavender": "purple", "lilac": "purple", "dusty mauve": "purple",
    "peach": "orange", "brick": "red", "cherry": "red", "cranberry": "red", "dusty pink": "pink",
    "brown": "brown", "tan": "brown", "camel": "brown", "khaki": "brown", "coffee": "brown",
    "taupe": "brown", "mocha": "brown", "luggage": "brown", "beige": "beige", "cream": "beige", "ivory": "beige",
    "oatmeal": "beige", "sand": "beige",
    "off white": "beige", "offwhite": "beige", "charcoal": "gray",
    "white": "white", "black": "black", "gray": "gray", "grey": "gray", "silver": "gray",
}

# Merchant-facing abbreviations observed in The Casual Place catalog. These are exact
# merchant tokens, not guesses from pixels; ambiguous pattern tokens such as MULTI/LPD stay unmapped.
COLOR_TOKEN_FAMILIES = {
    "BLACK": ["black"], "WHITE": ["white"], "WWHIT": ["white"], "WINTER WHITE": ["white"],
    "NAVY": ["navy"], "SLATE": ["navy"],
    "BLUE": ["blue"], "RYBLU": ["blue"], "LTBLU": ["blue"], "DENIM": ["blue"], "LTDNM": ["blue"],
    "BLUED": ["blue"], "CMBRY": ["blue"], "PWDBL": ["blue"], "DSTBL": ["blue"], "HTBLU": ["blue"],
    "DEBLU": ["blue"], "ICEBL": ["blue"], "TRQUS": ["blue"], "TEAL": ["blue"], "DRKBL": ["blue"],
    "RED": ["red"], "BRGND": ["red"], "CHERY": ["red"], "CHERS": ["red"], "WINE": ["red"],
    "CRANB": ["red"], "BRICK": ["red"], "SPICE": ["orange"], "RUST": ["orange"], "CORAL": ["orange"], "ORG": ["orange"],
    "PINK": ["pink"], "PNK": ["pink"], "LTPNK": ["pink"], "DSPNK": ["pink"], "ROSE": ["pink"],
    "ROSEP": ["pink"], "ROSEB": ["pink"], "RASBR": ["pink"], "RSBRY": ["pink"], "STBRY": ["pink"],
    "PURPLE": ["purple"], "PRPLE": ["purple"], "PURPL": ["purple"], "PLUM": ["purple"], "MAUVE": ["purple"],
    "DSTMV": ["purple"], "MULBY": ["purple"], "LVNDR": ["purple"], "LILAC": ["purple"],
    "GREEN": ["green"], "SAGE": ["green"], "OLIVE": ["green"], "SEAGR": ["green"], "MINT": ["green"],
    "YELLOW": ["yellow"], "YELOW": ["yellow"], "GOLD": ["yellow"], "MUSTD": ["yellow"],
    "GREY": ["gray"], "GRAY": ["gray"], "DKGRY": ["gray"], "CHRCL": ["gray"],
    "BEIGE": ["beige"], "CRM": ["beige"], "CREAM": ["beige"], "OFWHT": ["beige"], "OATML": ["beige"], "SAND": ["beige"],
    "BROWN": ["brown"], "CAMEL": ["brown"], "COFEE": ["brown"], "TAUPE": ["brown"], "MOCHA": ["brown"], "LUGGE": ["brown"],
    # Combined merchant colorways.
    "WHTBL": ["white", "blue"], "WTNVY": ["white", "navy"], "WTGRN": ["white", "green"],
    "WHTPK": ["white", "pink"], "WTPNK": ["white", "pink"], "WTRED": ["white", "red"], "WTSGE": ["white", "green"],
    "WHTBK": ["white", "black"], "WTBLK": ["white", "black"], "WTBRN": ["white", "brown"], "WTBGE": ["white", "beige"],
    "BKPNK": ["black", "pink"], "BKRED": ["black", "red"], "BLKWH": ["black", "white"], "BLKWS": ["black", "white"],
    "BLKBL": ["black", "blue"], "BLKGN": ["black", "green"], "BLKWN": ["black", "brown"], "BKDNM": ["black", "blue"],
    "BLCRM": ["black", "beige"], "BLUWS": ["blue", "white"], "BLORG": ["blue", "orange"],
    "OFNVY": ["beige", "navy"], "RDNVY": ["red", "navy"], "RDBLK": ["red", "black"], "RDPNK": ["red", "pink"],
}


def _now():
    return datetime.now(timezone.utc).isoformat()


def merchant_families(text):
    """Ordered merchant color evidence, longest/non-overlapping phrases first in source order."""
    original = text or ""
    lower = original.casefold()
    upper = original.upper()
    matches = []
    for alias, family in ALIASES.items():
        pattern = r"(?<![a-z])" + re.escape(alias) + r"(?![a-z])"
        for match in re.finditer(pattern, lower):
            matches.append((match.start(), match.end(), [family]))
    for token, families in COLOR_TOKEN_FAMILIES.items():
        pattern = r"(?<![A-Z0-9])" + re.escape(token) + r"(?![A-Z0-9])"
        for match in re.finditer(pattern, upper):
            matches.append((match.start(), match.end(), list(families)))
    matches.sort(key=lambda row: (row[0], -(row[1] - row[0])))
    selected = []
    occupied = []
    for start, end, families in matches:
        if any(start < old_end and end > old_start for old_start, old_end in occupied):
            continue
        selected.append((start, end, families))
        occupied.append((start, end))
    found = []
    for _, _, families in sorted(selected, key=lambda row: row[0]):
        for family in families:
            if family not in found:
                found.append(family)
    return found


def _nearest_family(r, g, b):
    # Hue-led classification keeps dark burgundy red and dark navy blue; Euclidean RGB
    # distance incorrectly turns most deep garment colors black or brown.
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    if v < 0.16:
        return "black"
    if s < 0.14:
        return "white" if v > 0.82 else ("gray" if v > 0.36 else "black")
    if 0.035 <= h < 0.12 and v < 0.52:
        return "brown"
    if 0.035 <= h < 0.15 and s < 0.55 and v > 0.5:
        return "beige"
    if h < 0.035 or h >= 0.965:
        return "red"
    if 0.84 <= h < 0.965:
        if s < 0.55 and h < 0.92:
            return "pink" if v > 0.75 else "purple"
        return "pink" if s < 0.72 or v > 0.58 else "purple"
    if h < 0.12:
        return "orange"
    if h < 0.19:
        return "yellow"
    if h < 0.45:
        return "green"
    if h < 0.68:
        return "navy" if v < 0.48 else "blue"
    return "purple"


def _component_stats(points, width, height):
    """Shape evidence for one color family. A tiny isolated tag/logo is localized, while a thin
    stripe, piping, or repeated design line is elongated or spread across the garment."""
    remaining = set(points)
    components = []
    while remaining:
        start = remaining.pop()
        stack = [start]
        xs, ys = [start[0]], [start[1]]
        size = 0
        while stack:
            x, y = stack.pop()
            size += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    if dx == 0 and dy == 0:
                        continue
                    nxt = (x + dx, y + dy)
                    if nxt in remaining:
                        remaining.remove(nxt)
                        stack.append(nxt)
                        xs.append(nxt[0])
                        ys.append(nxt[1])
        bw, bh = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
        components.append({"size": size, "width": bw, "height": bh, "fill": size / float(bw * bh)})
    all_x = [p[0] for p in points]
    all_y = [p[1] for p in points]
    span_w = (max(all_x) - min(all_x) + 1) / float(width)
    span_h = (max(all_y) - min(all_y) + 1) / float(height)
    elongated = any(
        (c["width"] / float(width) >= 0.28 and c["height"] / float(height) <= 0.22)
        or (c["height"] / float(height) >= 0.28 and c["width"] / float(width) <= 0.22)
        or ((c["width"] / float(width) >= 0.28 or c["height"] / float(height) >= 0.28) and c["fill"] < 0.38)
        for c in components
    )
    spread_pattern = len(components) >= 2 and (span_w >= 0.28 or span_h >= 0.28)
    return {
        "components": len(components),
        "span_w": round(span_w, 3),
        "span_h": round(span_h, 3),
        "design_line": bool(elongated or spread_pattern),
    }


def analyze_image_bytes(content):
    """Return up to three color families with rough pixel shares; background is excluded conservatively.
    Small isolated tags/logos are ignored, while thin continuous/repeated design lines can count as accents."""
    try:
        img = Image.open(BytesIO(content)).convert("RGBA")
    except Exception:
        return []
    img.thumbnail((96, 96))
    width, height = img.size
    counts = {}
    sums = {}
    points_by_family = {}
    for idx, (r, g, b, a) in enumerate(img.getdata()):
        if a < 140:
            continue
        mx, mn = max(r, g, b), min(r, g, b)
        # Product photos are usually isolated on white/near-white. Dropping very light low-contrast
        # pixels avoids letting the background dominate; white garments remain merchant-tag driven.
        if mx > 232 and mx - mn < 30:
            continue
        family = _nearest_family(r, g, b)
        counts[family] = counts.get(family, 0) + 1
        x, y = idx % width, idx // width
        points_by_family.setdefault(family, []).append((x, y))
        sr, sg, sb = sums.get(family, (0, 0, 0))
        sums[family] = (sr + r, sg + g, sb + b)
    total = sum(counts.values())
    if total < 20:
        return []
    rows = []
    for family, count in sorted(counts.items(), key=lambda x: -x[1]):
        share = count / total
        shape = _component_stats(points_by_family[family], width, height)
        neutral = family in ("gray", "black", "white")
        base_threshold = 0.1 if neutral else 0.055
        line_threshold = 0.012
        significant = share >= base_threshold or ((not neutral) and share >= line_threshold and shape["design_line"])
        if not significant:
            continue
        sr, sg, sb = sums[family]
        rows.append({"family": family, "share": round(share, 3), "hex": "#%02x%02x%02x" % (sr // count, sg // count, sb // count), **shape})
        if len(rows) == 3:
            break
    for i, row in enumerate(rows):
        row["role"] = "main" if i == 0 else "accent"
    return rows


def normalized_pixels(pixels):
    out = []
    for row in pixels or []:
        if not isinstance(row, dict):
            continue
        fixed = dict(row)
        hex_value = str(fixed.get("hex") or "").lstrip("#")
        if re.fullmatch(r"[0-9a-fA-F]{6}", hex_value):
            n = int(hex_value, 16)
            fixed["family"] = _nearest_family((n >> 16) & 255, (n >> 8) & 255, n & 255)
        out.append(fixed)
    return out


def hyphen_color_evidence(text):
    """Merchant colorway usually follows the garment-name hyphen; prioritize only those first words."""
    segments = []
    for part in str(text or "").split("-")[1:]:
        segments.append(" ".join(part.split()[:5]))
    return " ".join(segments)


def merged_details(product, pixels):
    explicit = (product.get("color") or "").strip()
    variant_colors = sorted({str(v.get("color") or "").strip() for v in (product.get("variants") or []) if str(v.get("color") or "").strip()})
    title = str(product.get("title") or "")
    description = str(product.get("description") or "")
    priority = " ".join(str(x or "") for x in (explicit, *variant_colors, hyphen_color_evidence(title), hyphen_color_evidence(description))).strip()
    evidence_text = " ".join(str(x or "") for x in (priority, title, str(product.get("handle") or "").replace("-", " "), description)).strip()
    merchant_known = merchant_families(evidence_text)
    pixels = normalized_pixels(pixels)
    detected = [x["family"] for x in pixels]
    colors = []
    for color in merchant_known + detected:
        if color not in colors:
            colors.append(color)
    details = {
        "merchant_color": explicit,
        "text_evidence": evidence_text,
        "merchant_families": merchant_known,
        "pixels": pixels,
        "source": "merchant/title color text plus product-image pixel evidence",
    }
    return colors, details


async def load_into_products(products):
    """Apply stored pixel evidence, recomputing merchant text normalization with the current dictionary."""
    async for doc in db.lulu_color_enrichment.find({}, {"_id": 0, "handle": 1, "image_url": 1, "colors": 1, "details": 1}):
        p = products.get(doc.get("handle"))
        if p and p.get("image_url") == doc.get("image_url"):
            details = doc.get("details") or {}
            colors, merged = merged_details(p, details.get("pixels") or [])
            p["colors"] = colors
            p["color_details"] = merged


async def enrich_missing(products, force=False, limit=None, concurrency=6):
    """Fetch product images, analyze pixels, persist the evidence, and update the live memory copy."""
    await db.lulu_color_enrichment.create_index("handle", unique=True)
    existing = {}
    if not force:
        async for doc in db.lulu_color_enrichment.find({}, {"handle": 1, "image_url": 1, "analyzer": 1}):
            existing[doc["handle"]] = (doc.get("image_url"), doc.get("analyzer"))
    jobs = []
    for handle, product in products.items():
        url = product.get("image_url") or ""
        if url and (force or existing.get(handle) != (url, ANALYZER_VERSION)):
            jobs.append((handle, product, url))
    if limit is not None:
        jobs = jobs[:limit]
    if not jobs:
        return {"analyzed": 0, "failed": 0, "pending": 0}
    sem = asyncio.Semaphore(concurrency)
    counts = {"analyzed": 0, "failed": 0}

    async def one(client, handle, product, url):
        async with sem:
            try:
                r = await client.get(url, timeout=22, follow_redirects=True)
                r.raise_for_status()
                pixels = await asyncio.to_thread(analyze_image_bytes, r.content)
                colors, details = merged_details(product, pixels)
                doc = {"handle": handle, "image_url": url, "colors": colors, "details": details, "analyzed_at": _now(), "analyzer": ANALYZER_VERSION}
                await db.lulu_color_enrichment.replace_one({"handle": handle}, doc, upsert=True)
                product["colors"] = colors
                product["color_details"] = details
                counts["analyzed"] += 1
            except Exception as exc:  # noqa: BLE001 - one bad image must not block the catalog
                counts["failed"] += 1
                LOG.info("color enrichment skipped %s: %s", handle, type(exc).__name__)

    async with httpx.AsyncClient(headers={"User-Agent": "Siblingo catalog color evidence/1.0"}) as client:
        await asyncio.gather(*(one(client, *job) for job in jobs))
    counts["pending"] = len(jobs) - counts["analyzed"] - counts["failed"]
    LOG.info("Lulu color enrichment: analyzed=%s failed=%s", counts["analyzed"], counts["failed"])
    return counts
