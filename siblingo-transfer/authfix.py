from pathlib import Path
p=Path('/app/backend/auth.py')
s=p.read_text()
old='''def plan_status(user: dict) -> str:
    """premium | comp | trial | trial_expired | free"""
    if user.get("membership") == "premium":
        return "premium"
    if user.get("free_access"):
        return "comp"
    if _trial_active(user):
        return "trial"
    if trial_end(user):
        return "trial_expired"
    return "free"
'''
new='''def plan_status(user: dict) -> str:
    """premium | comp | trial | trial_expired | free. While FREE_FOR_ALL is launch policy,
    ordinary users are simply free: trial words stay out of account state and UI copy."""
    if user.get("membership") == "premium":
        return "premium"
    if user.get("free_access"):
        return "comp"
    if FREE_FOR_ALL:
        return "free"
    if _trial_active(user):
        return "trial"
    if trial_end(user):
        return "trial_expired"
    return "free"
'''
if old not in s: raise SystemExit('plan_status block not found')
s=s.replace(old,new,1)
old='''def trial_days_remaining(user: dict) -> int:
    te = trial_end(user)
    if not te:
        return 0
    secs = (te - datetime.now(timezone.utc)).total_seconds()
    return max(0, math.ceil(secs / 86400)) if secs > 0 else 0
'''
new='''def trial_days_remaining(user: dict) -> int:
    if FREE_FOR_ALL:
        return 0
    te = trial_end(user)
    if not te:
        return 0
    secs = (te - datetime.now(timezone.utc)).total_seconds()
    return max(0, math.ceil(secs / 86400)) if secs > 0 else 0
'''
if old not in s: raise SystemExit('trial days block not found')
s=s.replace(old,new,1)
old='''def _trial_fields() -> dict:
    now = datetime.now(timezone.utc)
    return {"membership": "trial", "trial_started_at": now.isoformat(),
            "trial_ends_at": (now + timedelta(days=TRIAL_DAYS)).isoformat()}
'''
new='''def _trial_fields() -> dict:
    if FREE_FOR_ALL:
        return {"membership": "free"}
    now = datetime.now(timezone.utc)
    return {"membership": "trial", "trial_started_at": now.isoformat(),
            "trial_ends_at": (now + timedelta(days=TRIAL_DAYS)).isoformat()}
'''
if old not in s: raise SystemExit('trial fields block not found')
s=s.replace(old,new,1)
start=s.index('async def seed_admin():')
end=len(s)
replacement='''async def seed_admin():
    """Owner-admin bootstrap and legacy-test-account lockout.

    The configured password admin is refreshed only from a strong ADMIN_PASSWORD secret; no
    default password is ever written. Separately, owner Google accounts listed in
    OWNER_GOOGLE_ADMIN_EMAILS are promoted in place without touching their password/auth
    provider. Legacy test admins are locked out unless ALLOW_LEGACY_TEST_ADMIN=1 is set.
    """
    log = logging.getLogger("auth")
    now = datetime.now(timezone.utc).isoformat()
    admin_email = os.environ.get("ADMIN_EMAIL", "mendy@siblingo.co").lower()

    owner_google = [x.strip().lower() for x in (os.environ.get("OWNER_GOOGLE_ADMIN_EMAILS") or "mendystern209@gmail.com").split(",") if x.strip()]
    for email in owner_google:
        existing = await db.users.find_one({"email": email})
        if not existing:
            continue
        # Only promote an existing Google-issued owner identity. A password-only account with
        # the same address is not enough evidence because password registration is not yet
        # email-verified.
        if (existing.get("auth_provider") or "") != "google":
            log.warning("owner admin email %s exists but is not marked as a Google account; not promoting", email)
            continue
        patch = {}
        if existing.get("role") != "admin":
            patch["role"] = "admin"
        if existing.get("membership") != "premium":
            patch["membership"] = "premium"
        if patch:
            patch["owner_admin_promoted_at"] = now
            await db.users.update_one({"_id": existing["_id"]}, {"$set": patch})
            log.info("owner Google admin promoted in place")

    legacy_emails = [x.strip().lower() for x in (os.environ.get("LEGACY_TEST_ADMIN_EMAILS") or "admin@uptoo.com").split(",") if x.strip()]
    if os.environ.get("ALLOW_LEGACY_TEST_ADMIN") != "1":
        for email in legacy_emails:
            existing = await db.users.find_one({"email": email})
            if not existing:
                continue
            patch = {"role": "user", "legacy_admin_locked_at": now,
                     "legacy_admin_lock_reason": "Known test-admin credential path removed for launch security",
                     "password_hash": hash_password(os.urandom(32).hex())}
            if existing.get("membership") == "premium":
                patch["membership"] = "free"
            await db.users.update_one({"_id": existing["_id"]}, {"$set": patch})
            log.warning("legacy test admin account locked out: %s", email)

    admin_password = os.environ.get("ADMIN_PASSWORD")
    if not admin_password:
        log.warning("ADMIN_PASSWORD not set; password-admin seeding skipped (no default password is ever used)")
        return
    if len(admin_password) < MIN_ADMIN_PASSWORD_LEN or admin_password.lower() in KNOWN_DEFAULT_PASSWORDS:
        log.error("ADMIN_PASSWORD rejected: must be at least %d characters and not a known default. Password-admin seeding skipped.", MIN_ADMIN_PASSWORD_LEN)
        return
    existing = await db.users.find_one({"email": admin_email})
    if existing is None:
        await db.users.insert_one({
            "email": admin_email,
            "password_hash": hash_password(admin_password),
            "name": "SIBLINGO Admin",
            "role": "admin",
            "membership": "premium",
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        return
    patch = {}
    if existing.get("role") != "admin":
        patch["role"] = "admin"
    if existing.get("membership") != "premium":
        patch["membership"] = "premium"
    if not verify_password(admin_password, existing.get("password_hash") or ""):
        patch["password_hash"] = hash_password(admin_password)
    if patch:
        patch["admin_promoted_at"] = now
        await db.users.update_one({"_id": existing["_id"]}, {"$set": patch})
        log.info("owner admin account refreshed (%s)", ", ".join(sorted(k for k in patch if k != "admin_promoted_at")))
'''
s=s[:start]+replacement
p.write_text(s)
print('auth ownership/security patch applied')
