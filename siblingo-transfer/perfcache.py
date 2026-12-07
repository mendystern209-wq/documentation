from pathlib import Path
p=Path('/app/backend/server.py')
s=p.read_text()
s=s.replace('_CHART_IDX_CACHE = {"at": 0.0, "idx": set()}','_CHART_IDX_CACHE = {"at": 0.0, "idx": set()}\n_PUBLIC_COLLECTIONS_CACHE = {}',1)
old='''    if style and style not in sleepwear.SLEEPWEAR_PREFS:
        return []  # unknown style -> honest zero results
    if occasion and occasion != "all":
'''
new='''    if style and style not in sleepwear.SLEEPWEAR_PREFS:
        return []  # unknown style -> honest zero results
    user = await get_optional_user(request)
    cache_key = ((occasion or "").lower(), (whom or "").lower(), (season or "").lower(), style)
    if user is None:
        import time as _t
        hit = _PUBLIC_COLLECTIONS_CACHE.get(cache_key)
        if hit and _t.time() - hit[0] < 15:
            return hit[1]
    if occasion and occasion != "all":
'''
if old not in s: raise SystemExit('cache entry target missing')
s=s.replace(old,new,1)
old2='''    colls = await db.collections.find(q).to_list(200)
    pmap = await product_map()
    user = await get_optional_user(request)
    targets = []
'''
new2='''    colls = await db.collections.find(q).to_list(200)
    pmap = await product_map()
    targets = []
'''
if old2 not in s: raise SystemExit('user move target missing')
s=s.replace(old2,new2,1)
old3='''        out.append(public_sanitize(view))
    return out


@api.get("/sleepwear/options")
'''
new3='''        out.append(public_sanitize(view))
    if user is None:
        import time as _t
        _PUBLIC_COLLECTIONS_CACHE[cache_key] = (_t.time(), out)
    return out


@api.get("/sleepwear/options")
'''
if old3 not in s: raise SystemExit('cache store target missing')
s=s.replace(old3,new3,1)
p.write_text(s)
print('public collections cache aligned')
