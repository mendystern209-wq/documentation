from pathlib import Path
p=Path('/app/backend/server.py')
s=p.read_text()
a='''    for k in ("size", "top_size", "bottom_size", "dress_size", "shoe_size"):
        v = str(child.get(k, "")).strip().lower()
        if v:
            vals.append(v)
    return vals
'''
b='''    for k in ("size", "top_size", "bottom_size", "dress_size", "shoe_size"):
        v = str(child.get(k, "")).strip().lower()
        if v:
            vals.append(v)
    for bs in child.get("brand_sizes") or []:
        v = str((bs or {}).get("size") or "").strip().lower()
        if v and v not in vals:
            vals.append(v)
    return vals
'''
if a not in s: raise SystemExit('missing candidate block')
s=s.replace(a,b,1)
p.write_text(s)
print('SIZE_CANDIDATE_PATCH_OK')
