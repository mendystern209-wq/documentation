from pathlib import Path
p=Path('/app/backend/item_search.py')
s=p.read_text()
old='''    for family in merchant_families or []:
        if same_color_family(str(family), color):
            return True
    main_pixels = [px for px in (pixels or []) if str((px or {}).get("role") or "").casefold() == "main"]
'''
new='''    explicit = [str(family) for family in (merchant_families or []) if str(family).strip()]
    if explicit:
        return any(same_color_family(family, color) for family in explicit)
    main_pixels = [px for px in (pixels or []) if str((px or {}).get("role") or "").casefold() == "main"]
'''
if old not in s: raise SystemExit('merchant priority target missing')
s=s.replace(old,new,1)
p.write_text(s)
print('merchant color priority aligned')
