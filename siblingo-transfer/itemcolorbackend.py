from pathlib import Path
p=Path('/app/backend/item_search.py')
s=p.read_text()
insert='''
COLOR_FAMILY_WORDS = {
    "red": ["red", "burgundy", "maroon", "wine"],
    "orange": ["orange", "coral", "rust"],
    "yellow": ["yellow", "mustard", "gold"],
    "green": ["green", "olive", "sage", "mint", "emerald"],
    "blue": ["blue", "denim", "royal", "sky", "turquoise"],
    "navy": ["navy"],
    "purple": ["purple", "lavender", "lilac", "plum"],
    "pink": ["pink", "rose", "blush"],
    "cream": ["cream", "ivory", "beige", "ecru"],
    "white": ["white"],
    "grey": ["grey", "gray", "charcoal", "silver"],
    "black": ["black"],
    "brown": ["brown", "khaki", "camel", "tan"],
}


def color_matches(text, color):
    color = (color or "").strip().casefold()
    if not color:
        return True
    words = COLOR_FAMILY_WORDS.get(color, [color])
    haystack = (text or "").casefold()
    return any(word in haystack for word in words)
'''
if 'COLOR_FAMILY_WORDS' not in s:
    s=s.replace('COLOR_TOKENS = {',insert+'\nCOLOR_TOKENS = {',1)
s=s.replace('async def lulu_candidates(query, size, exclude_retailer, live_checks=3, limit=12):','async def lulu_candidates(query, size, exclude_retailer, color="", live_checks=3, limit=12):',1)
s=s.replace('            " ".join(product.get("departments") or []), product.get("description", ""),\n        ])','            " ".join(product.get("departments") or []), product.get("description", ""),\n            " ".join(product.get("colors") or []), str(product.get("color_details") or ""),\n        ])',1)
s=s.replace('        score = relevance(query, text)\n        if score >= 0.3:','        score = relevance(query, text)\n        if score >= 0.3 and color_matches(text, color):',1)
s=s.replace('async def catalog_product_candidates(query, size, exclude_retailer, limit=500):','async def catalog_product_candidates(query, size, exclude_retailer, color="", limit=500):',1)
s=s.replace('        score = relevance(query, text)\n        if score < 0.3:\n            continue','        score = relevance(query, text)\n        if score < 0.3 or not color_matches(text, color):\n            continue',1)
s=s.replace('    exclude_retailer: str = Query("", max_length=100),\n    limit: int = Query(24, ge=1, le=48),','    exclude_retailer: str = Query("", max_length=100),\n    color: str = Query("", max_length=30),\n    limit: int = Query(24, ge=1, le=48),',1)
s=s.replace('        lulu_candidates(q, size, exclude_retailer),\n        catalog_product_candidates(q, size, exclude_retailer),','        lulu_candidates(q, size, exclude_retailer, color),\n        catalog_product_candidates(q, size, exclude_retailer, color),',1)
s=s.replace('        "size": size,\n        "results": rows,','        "size": size,\n        "color": color,\n        "results": rows,',1)
p.write_text(s)
print('item search backend color filter aligned')
