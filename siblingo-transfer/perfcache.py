from pathlib import Path
import re
p=Path('/app/backend/server.py')
s=p.read_text()
if '_PUBLIC_COLLECTIONS_CACHE' not in s:
    s=s.replace('_CHART_IDX_CACHE = {"at": 0.0, "idx": set()}','_CHART_IDX_CACHE = {"at": 0.0, "idx": set()}\n_PUBLIC_COLLECTIONS_CACHE = {}',1)
m=re.search(r'async def list_collections\(.*?\n(?=@api\.get\("/sleepwear/options")',s,re.S)
if not m: raise SystemExit('list_collections block missing')
block=m.group(0)
block=block.replace('    user = await get_optional_user(request)\n','')
anchor='    q = {"approved": {"$ne": False}, **NOT_TEST}'
if anchor not in block: raise SystemExit('query anchor missing')
insert='''    user = await get_optional_user(request)
    cache_key = ((occasion or "").lower(), (whom or "").lower(), (season or "").lower(), style)
    if user is None:
        import time as _t
        hit = _PUBLIC_COLLECTIONS_CACHE.get(cache_key)
        if hit and _t.time() - hit[0] < 15:
            return hit[1]
'''
block=block.replace(anchor,insert+anchor,1)
newblock,n=re.subn(r'\n    return out\s*$','\n    if user is None:\n        import time as _t\n        _PUBLIC_COLLECTIONS_CACHE[cache_key] = (_t.time(), out)\n    return out\n',block)
if n!=1: raise SystemExit('return target missing')
s=s[:m.start()]+newblock+s[m.end():]
p.write_text(s)
print('public collections cache aligned')
