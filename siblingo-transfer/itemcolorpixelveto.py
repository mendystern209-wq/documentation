from pathlib import Path
p=Path('/app/backend/item_search.py')
s=p.read_text()
old='''    for px in main_pixels:
        if same_color_family(str((px or {}).get("family") or ""), color):
            return True
    words = COLOR_FAMILY_WORDS.get(color, [color])
'''
new='''    if pixels:
        return any(same_color_family(str((px or {}).get("family") or ""), color) for px in main_pixels)
    words = COLOR_FAMILY_WORDS.get(color, [color])
'''
if old not in s: raise SystemExit('pixel veto target missing')
s=s.replace(old,new,1)
p.write_text(s)
print('pixel color veto aligned')
