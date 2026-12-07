from pathlib import Path
p=Path('/app/backend/auth.py')
s=p.read_text()
old='''    if len(admin_password) < MIN_ADMIN_PASSWORD_LEN or admin_password.lower() in KNOWN_DEFAULT_PASSWORDS:
        log.error("ADMIN_PASSWORD rejected: must be at least %d characters and not a known default. Password-admin seeding skipped.", MIN_ADMIN_PASSWORD_LEN)
        return
    existing = await db.users.find_one({"email": admin_email})
'''
new='''    if len(admin_password) < MIN_ADMIN_PASSWORD_LEN or admin_password.lower() in KNOWN_DEFAULT_PASSWORDS:
        log.error("ADMIN_PASSWORD rejected: must be at least %d characters and not a known default. Password-admin seeding skipped.", MIN_ADMIN_PASSWORD_LEN)
        return
    if admin_email in legacy_emails and os.environ.get("ALLOW_LEGACY_TEST_ADMIN") != "1":
        log.warning("password-admin seeding skipped for locked legacy test admin: %s", admin_email)
        return
    existing = await db.users.find_one({"email": admin_email})
'''
if old not in s: raise SystemExit('legacy reseed guard target missing')
s=s.replace(old,new,1)
p.write_text(s)
print('legacy admin reseed guard aligned')
