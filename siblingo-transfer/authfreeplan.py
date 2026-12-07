from pathlib import Path
p=Path('/app/backend/auth.py')
s=p.read_text()
old='''    if user.get("membership") == "premium":
        return "premium"
    if user.get("free_access"):
        return "comp"
    if FREE_FOR_ALL:
        return "free"
'''
new='''    if FREE_FOR_ALL:
        return "free"
    if user.get("membership") == "premium":
        return "premium"
    if user.get("free_access"):
        return "comp"
'''
if old not in s: raise SystemExit('free plan ordering target missing')
s=s.replace(old,new,1)
p.write_text(s)
print('free-for-all plan ordering aligned')
