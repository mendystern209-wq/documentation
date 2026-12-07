from pathlib import Path
p=Path('/app/backend/server.py')
s=p.read_text()
old='''    color_relationship: bool = False  # legacy "same color family" refinement
    complete_the_look: bool = False   # independent optional enhancement (finishing pieces)
'''
new='''    color_relationship: bool = False  # legacy "same color family" refinement
    colors: List[str] = []            # selected color families; every chosen family must appear in the set
    complete_the_look: bool = False   # independent optional enhancement (finishing pieces)
'''
if old not in s: raise SystemExit('MatchInput color insertion point not found')
s=s.replace(old,new,1)
anchor='''async def _collection_view(c: dict, pmap: dict, targets: list, data: "MatchInput", enforce_budget: bool = True) -> Optional[dict]:
'''
insert='''_COLOR_WORDS = {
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


def _item_color_families(item: dict) -> set:
    raw = " ".join(str(x) for x in [item.get("color"), *(item.get("colors") or []), item.get("colour_raw"), item.get("name"), item.get("retailer_title")] if x).lower()
    return {family for family, words in _COLOR_WORDS.items() if any(w in raw for w in words)}


def _view_has_selected_colors(view: dict, selected: list) -> bool:
    wanted = {str(c).strip().lower() for c in (selected or []) if str(c).strip()}
    if not wanted:
        return True
    present = set()
    for item in view.get("items") or []:
        present.update(_item_color_families(item))
    return wanted.issubset(present)


'''+anchor
if anchor not in s: raise SystemExit('collection view anchor not found')
s=s.replace(anchor,insert,1)
old2='''    view["budget_summary"] = _budget_summary(view, targets, data)
'''
new2='''    if not _view_has_selected_colors(view, data.colors):
        return None
    view["budget_summary"] = _budget_summary(view, targets, data)
'''
if old2 not in s: raise SystemExit('budget summary anchor not found')
s=s.replace(old2,new2,1)
p.write_text(s)
print('selected family colors enforced in matching')
