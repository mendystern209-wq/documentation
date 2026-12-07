from pathlib import Path
p=Path('/app/backend/auth.py')
s=p.read_text()
old='"trial_ends_at": (trial_end(user).isoformat() if trial_end(user) else None),'
new='"trial_ends_at": (None if FREE_FOR_ALL else (trial_end(user).isoformat() if trial_end(user) else None)),'
if old not in s: raise SystemExit('trial serialization line not found')
s=s.replace(old,new,1)
p.write_text(s)
print('trial serialization removed while free-for-all')
