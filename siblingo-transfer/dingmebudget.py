from pathlib import Path
p=Path('/app/backend/server.py')
s=p.read_text()
old='''def _mk_match_input(f: dict) -> "MatchInput":
    return MatchInput(
        whom=f.get("whom") or "everyone", child_ids=f.get("child_ids") or [],
        occasion=f.get("occasion") or "weekday", occasions=f.get("occasions") or [], season=f.get("season") or "all_seasons",
        sleepwear_style=f.get("sleepwear_style") or "",
        match_type=f.get("match_type") or "exact_match", coordination_method=f.get("coordination_method") or "",
        specific_brand=bool(f.get("specific_brand")), brands=f.get("brands") or [], brand_mode=f.get("brand_mode") or "prefer",
        color_relationship=bool(f.get("color_relationship")), complete_the_look=bool(f.get("complete_the_look")),
        finishing_pieces=f.get("finishing_pieces") or [],
        budget_type=f.get("budget_type") or "family", budget_amount=f.get("budget_amount"),
    )
'''
new='''def _filter_budget_amount(f: dict):
    raw = (f or {}).get("budget_amount")
    if raw in (None, ""):
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _mk_match_input(f: dict) -> "MatchInput":
    return MatchInput(
        whom=f.get("whom") or "everyone", child_ids=f.get("child_ids") or [],
        occasion=f.get("occasion") or "weekday", occasions=f.get("occasions") or [], season=f.get("season") or "all_seasons",
        sleepwear_style=f.get("sleepwear_style") or "",
        match_type=f.get("match_type") or "exact_match", coordination_method=f.get("coordination_method") or "",
        specific_brand=bool(f.get("specific_brand")), brands=f.get("brands") or [], brand_mode=f.get("brand_mode") or "prefer",
        color_relationship=bool(f.get("color_relationship")), complete_the_look=bool(f.get("complete_the_look")),
        finishing_pieces=f.get("finishing_pieces") or [],
        budget_type=f.get("budget_type") or "family", budget_amount=_filter_budget_amount(f),
    )
'''
if old in s:s=s.replace(old,new,1)
elif '_filter_budget_amount' not in s:raise SystemExit('mk input anchor missing')
old2='''    sig = _search_signature(kind, data.filters)
    existing = await db.saved_searches.find_one({"user_id": str(user["_id"]), "signature": sig})
'''
new2='''    raw_budget = ((data.filters or {}).get("budget_amount"))
    if raw_budget not in (None, ""):
        try:
            float(raw_budget)
        except (TypeError, ValueError):
            raise HTTPException(400, "Budget must be a number.")
    sig = _search_signature(kind, data.filters)
    existing = await db.saved_searches.find_one({"user_id": str(user["_id"]), "signature": sig})
'''
if old2 in s:s=s.replace(old2,new2,1)
elif 'raw_budget = ((data.filters or {}).get("budget_amount"))' not in s:raise SystemExit('create anchor missing')
p.write_text(s)
print('ding me budget patched')
