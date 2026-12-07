from pathlib import Path
p=Path('/app/backend/server.py')
s=p.read_text()
if 'VALID_CHILD_TYPES = {' not in s:
    marker='def _sizing_hash(cd: dict) -> str:\n'
    insert='''VALID_CHILD_TYPES = {"boy", "girl", "baby_boy", "baby_girl", "teen_boy", "teen_girl"}\nVALID_FIT_PREFERENCES = {"fitted", "regular", "roomy"}\n\n\ndef _child_save_errors(cd: dict) -> list:\n    errors = []\n    nick = (cd.get("nickname") or "").strip()\n    if not nick:\n        errors.append("Enter the child's nickname.")\n    elif len(nick) > 40:\n        errors.append("Keep the nickname under 40 characters.")\n    if (cd.get("type") or "") not in VALID_CHILD_TYPES:\n        errors.append("Choose a valid child type.")\n    birthday = (cd.get("birthday") or "").strip()\n    if birthday:\n        try:\n            from datetime import date as _date\n            parts = birthday.split("-")\n            if len(parts) != 3 or len(parts[0]) != 4 or len(parts[1]) != 2 or len(parts[2]) != 2:\n                raise ValueError\n            dob = _date(int(parts[0]), int(parts[1]), int(parts[2]))\n            if dob > _date.today():\n                errors.append("Birthday cannot be in the future.")\n            elif dob.year < 1990:\n                errors.append("Check the birthday year.")\n        except (TypeError, ValueError):\n            errors.append("Birthday must be a real date in YYYY-MM-DD format.")\n    for key, label, upper in (("height", "Height", 250), ("weight", "Weight", 500)):\n        raw = str(cd.get(key) or "").strip()\n        if raw:\n            try:\n                val = float(raw)\n                if val <= 0:\n                    errors.append(f"{label} must be more than zero.")\n                elif val > upper:\n                    errors.append(f"Check the {label.lower()} — the number looks too high.")\n            except (TypeError, ValueError):\n                errors.append(f"{label} must be a number, without words or symbols.")\n    if (cd.get("fit_preference") or "regular") not in VALID_FIT_PREFERENCES:\n        errors.append("Choose a valid fit preference.")\n    return errors\n\n\n'''
    if marker not in s:raise SystemExit('marker missing')
    s=s.replace(marker,insert+marker,1)
old='''    for c in data.children:\n        cd = c.model_dump()\n        bs = cd.get("brand_sizes") or []\n'''
new='''    for c in data.children:\n        cd = c.model_dump()\n        cd["nickname"] = (cd.get("nickname") or "").strip()\n        cd["birthday"] = (cd.get("birthday") or "").strip()\n        errors = _child_save_errors(cd)\n        if errors:\n            raise HTTPException(400, " ".join(errors))\n        bs = cd.get("brand_sizes") or []\n'''
if old not in s:
    if 'errors = _child_save_errors(cd)' not in s:raise SystemExit('save child anchor missing')
else:
    s=s.replace(old,new,1)
p.write_text(s)
print('child validation patched')
