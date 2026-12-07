from pathlib import Path
p=Path('/app/backend/item_search.py')
s=p.read_text()
old='''    if exclude_retailer and exclude_retailer.casefold() in "lulu kids":
        return []
'''
new='''    if exclude_retailer and "lulu kids" in exclude_retailer.casefold():
        return []
'''
if old not in s: raise SystemExit('lulu exclusion block not found')
s=s.replace(old,new,1)
s=s.replace('"merchant": "Lulu Kids",\n            "brand": "Lulu Kids",','"merchant": "Lulu Kids Clothing",\n            "brand": "Lulu Kids Clothing",',1)
p.write_text(s)
print('lulu merchant naming and exclusion corrected')
