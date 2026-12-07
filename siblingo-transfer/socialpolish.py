from pathlib import Path
p=Path('/app/backend/community.py')
s=p.read_text()
old='''def _stripe_error(e):
    msg = getattr(e, "user_message", None) or str(e)
    raise HTTPException(502, f"Stripe payout setup could not be completed: {msg[:180]}")
'''
new='''def _stripe_error(e):
    msg = getattr(e, "user_message", None) or str(e)
    if "signed up for Connect" in msg or "enable Connect" in msg:
        raise HTTPException(409, "Secure payout setup is temporarily unavailable. Please contact Siblingo support.")
    raise HTTPException(502, f"Stripe payout setup could not be completed: {msg[:180]}")
'''
if old not in s: raise SystemExit('stripe error target missing')
s=s.replace(old,new,1)
old2='''    return _share_page(f"{p['display_name']} (@{h})", (p.get("bio") or "A Siblingo contributor.")[:160] + f" · {n} approved look{'s' if n != 1 else ''}", "", target)
'''
new2='''    return _share_page(f"{p['display_name']} (@{h})", (p.get("bio") or "A Siblingo contributor.")[:160] + f" · {n} approved look{'s' if n != 1 else ''}", f"{origin}/hero-wardrobe.jpg", target)
'''
if old2 not in s: raise SystemExit('share image target missing')
s=s.replace(old2,new2,1)
p.write_text(s)
print('social share and payout polish aligned')
