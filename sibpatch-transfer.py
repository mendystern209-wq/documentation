from pathlib import Path

p=Path('/app/backend/server.py')
s=p.read_text()
dup='''    # Parent-confirmed bounds, not measurements or estimates (for example "not less than 38 in").
    height_min: Optional[str] = ""
    height_max: Optional[str] = ""
    weight_min: Optional[str] = ""
    weight_max: Optional[str] = ""
    # Parent-confirmed bounds, not measurements or estimates (for example "not less than 38 in").
    height_min: Optional[str] = ""
    height_max: Optional[str] = ""
    weight_min: Optional[str] = ""
    weight_max: Optional[str] = ""
'''
one='''    # Parent-confirmed bounds, not measurements or estimates (for example "not less than 38 in").
    height_min: Optional[str] = ""
    height_max: Optional[str] = ""
    weight_min: Optional[str] = ""
    weight_max: Optional[str] = ""
'''
if dup in s:
    p.write_text(s.replace(dup,one,1))

p=Path('/app/backend/help_support.py')
s=p.read_text()
if '_measurement_update' not in s:
    helper = r'''
def _measurement_value(q, kind):
    if kind == "height":
        pats = [r"height(?:\s+is|\s*:)?\s*(\d+(?:\.\d+)?)\s*(?:in\b|inches?\b|\")", r"(\d+(?:\.\d+)?)\s*(?:in\b|inches?\b|\")\s*(?:tall|height)"]
        unit = "in"
    else:
        pats = [r"weight(?:\s+is|\s*:)?\s*(\d+(?:\.\d+)?)\s*(?:lb\b|lbs\b|pounds?\b)", r"(\d+(?:\.\d+)?)\s*(?:lb\b|lbs\b|pounds?\b)"]
        unit = "lb"
    for pat in pats:
        m = re.search(pat, q, re.I)
        if m:
            return f"{m.group(1)} {unit}"
    return ""


async def _measurement_update(user, q):
    """Parent-initiated Know Me update through support. Deterministic, account-scoped, and never sent to the AI provider."""
    if not user or not re.search(r"\b(update|height|weight)\b", q, re.I):
        return ""
    height = _measurement_value(q, "height")
    weight = _measurement_value(q, "weight")
    if not height and not weight:
        return ""
    fam = await db.families.find_one({"user_id": str(user["_id"])})
    children = list((fam or {}).get("children") or [])
    if not children:
        return "I can update that, but I could not find a Know Me child profile on this account yet. Please add the child in Know Me first."
    ql = q.casefold()
    matches = [c for c in children if str(c.get("nickname") or "").strip() and str(c.get("nickname")).strip().casefold() in ql]
    if len(matches) != 1:
        if len(children) == 1:
            matches = children
        else:
            names = ", ".join(str(c.get("nickname") or "child") for c in children[:8])
            return f"Which child should I update? Please include one exact Know Me name: {names}."
    child = matches[0]
    name = str(child.get("nickname") or "your child")
    changed = []
    if height:
        child["height"] = height
        child["height_origin"] = "measured"
        changed.append(f"height to {height}")
    if weight:
        child["weight"] = weight
        child["weight_origin"] = "measured"
        changed.append(f"weight to {weight}")
    pm = dict(child.get("parent_measurements") or {})
    pm["updated_at"] = NOW()
    if height:
        pm["height"] = height
    if weight:
        pm["weight"] = weight
    child["parent_measurements"] = pm
    child["measurement_update_source"] = "support_chat_parent_confirmed"
    await db.families.update_one({"user_id": str(user["_id"])}, {"$set": {"children": children, "updated_at": NOW()}})
    return f"Updated {name}'s " + " and ".join(changed) + ". I saved this in Know Me as parent-provided information. Please review the child's sizing notes before relying on older saved results."

'''
    marker='@router.post("/chat")\nasync def chat(data: ChatIn, request: Request):'
    if marker not in s:
        raise SystemExit('chat marker missing')
    s=s.replace(marker,helper+marker,1)
    old='''    owner = _owner(user, request, data.session_id)
    sess = await db.help_sessions.find_one({"session_id": data.session_id})'''
    new='''    owner = _owner(user, request, data.session_id)
    measurement_answer = await _measurement_update(user, q)
    sess = await db.help_sessions.find_one({"session_id": data.session_id})'''
    if old not in s:
        raise SystemExit('owner marker missing')
    s=s.replace(old,new,1)
    old='''    if not answer:
        if acct:'''
    new='''    if not answer and measurement_answer:
        answer, mode = measurement_answer, "measurement_update"
    if not answer:
        if acct:'''
    if old not in s:
        raise SystemExit('answer marker missing')
    s=s.replace(old,new,1)
s=s.replace('"launcher": "Help"','"launcher": "Can I help?"')
p.write_text(s)
print('FEATURE_PATCH_OK')
