from pathlib import Path
p=Path('/app/backend/server.py')
s=p.read_text()
start=s.index('def _child_eligible_for_product(child: dict, product: dict) -> bool:')
end=s.index('\n\ndef _recommend_child_product', start)
new="""def _product_size_bands(product: dict) -> tuple:
    baby = kid = False
    for raw in product.get("sizes") or []:
        s = str(raw).strip().lower()
        if not s:
            continue
        if "month" in s or re.search(r"(^|/|\\s)\\d+m\\b", s) or re.search(r"(^|/)2(/|$)", s):
            baby = True
        if re.search(r"(^|/)([3-9]|1\\d|2\\d)(x)?(/|$)", s) or s in ("p", "xxs", "xs", "s", "m", "l", "xl"):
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
"""
s=s[:start]+new+s[end:]
p.write_text(s)
print('BAND_ELIGIBILITY_OK')
