from pathlib import Path
p=Path('/app/backend/color_enrichment.py')
s=p.read_text()
def rep(a,b):
    global s
    if a not in s: raise SystemExit('missing: '+a[:70])
    s=s.replace(a,b,1)
rep('import re\nfrom datetime', 'import re\nimport colorsys\nfrom datetime')
rep('FAMILIES = [\"red\", \"pink\", \"orange\", \"yellow\", \"green\", \"blue\", \"navy\", \"purple\", \"brown\", \"beige\", \"white\", \"black\", \"gray\"]', 'FAMILIES = [\"red\", \"pink\", \"orange\", \"yellow\", \"green\", \"blue\", \"navy\", \"purple\", \"brown\", \"beige\", \"white\", \"black\", \"gray\"]\nANALYZER_VERSION = \"pixel-family-v2\"')
rep('\"pink\": \"pink\", \"rose\": \"pink\", \"blush\": \"pink\", \"orange\": \"orange\", \"coral\": \"orange\",', '\"pink\": \"pink\", \"rose\": \"pink\", \"blush\": \"pink\", \"orange\": \"orange\", \"coral\": \"orange\", \"burgandy\": \"red\", \"plum\": \"purple\",')
old='''def _nearest_family(r, g, b):
    return min(CENTERS, key=lambda f: (r - CENTERS[f][0]) ** 2 + (g - CENTERS[f][1]) ** 2 + (b - CENTERS[f][2]) ** 2)
'''
new='''def _nearest_family(r, g, b):
    # Hue-led classification keeps dark burgundy red and dark navy blue; Euclidean RGB
    # distance incorrectly turns most deep garment colors black or brown.
    h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    if v < 0.16:
        return \"black\"
    if s < 0.14:
        return \"white\" if v > 0.82 else (\"gray\" if v > 0.36 else \"black\")
    if 0.035 <= h < 0.12 and v < 0.52:
        return \"brown\"
    if 0.035 <= h < 0.15 and s < 0.55 and v > 0.5:
        return \"beige\"
    if h < 0.035 or h >= 0.955:
        return \"red\"
    if 0.84 <= h < 0.955:
        return \"pink\" if s < 0.72 or v > 0.58 else \"purple\"
    if h < 0.12:
        return \"orange\"
    if h < 0.19:
        return \"yellow\"
    if h < 0.45:
        return \"green\"
    if h < 0.68:
        return \"navy\" if v < 0.48 else \"blue\"
    return \"purple\"
'''
rep(old,new)
old='''def merged_details(product, pixels):
    merchant = (product.get(\"color\") or \"\").strip()
    merchant_known = merchant_families(merchant)
    detected = [x[\"family\"] for x in pixels]
    colors = []
    for color in merchant_known + detected:
        if color not in colors:
            colors.append(color)
    details = {
        \"merchant_color\": merchant,
        \"merchant_families\": merchant_known,
        \"pixels\": pixels,
        \"source\": \"merchant color text plus product-image pixel evidence\",
    }
    return colors, details
'''
new='''def merged_details(product, pixels):
    explicit = (product.get(\"color\") or \"\").strip()
    evidence_text = \" \".join(str(x or \"\") for x in (explicit, product.get(\"title\"), str(product.get(\"handle\") or \"\").replace(\"-\", \" \"))).strip()
    merchant_known = merchant_families(evidence_text)
    detected = [x[\"family\"] for x in pixels]
    colors = []
    for color in merchant_known + detected:
        if color not in colors:
            colors.append(color)
    details = {
        \"merchant_color\": explicit,
        \"text_evidence\": evidence_text,
        \"merchant_families\": merchant_known,
        \"pixels\": pixels,
        \"source\": \"merchant/title color text plus product-image pixel evidence\",
    }
    return colors, details
'''
rep(old,new)
rep('async for doc in db.lulu_color_enrichment.find({}, {\"handle\": 1, \"image_url\": 1}):\n            existing[doc[\"handle\"]] = doc.get(\"image_url\")', 'async for doc in db.lulu_color_enrichment.find({}, {\"handle\": 1, \"image_url\": 1, \"analyzer\": 1}):\n            existing[doc[\"handle\"]] = (doc.get(\"image_url\"), doc.get(\"analyzer\"))')
rep('if url and (force or existing.get(handle) != url):', 'if url and (force or existing.get(handle) != (url, ANALYZER_VERSION)):')
rep('\"analyzer\": \"pixel-family-v1\"', '\"analyzer\": ANALYZER_VERSION')
p.write_text(s)
print('COLOR_ANALYZER_V2_OK')
