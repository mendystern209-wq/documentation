from pathlib import Path

def patch(path, replacements):
    p = Path(path)
    s = p.read_text()
    for old, new in replacements:
        if old not in s:
            raise SystemExit(f"MISSING in {path}: {old[:160]!r}")
        s = s.replace(old, new, 1)
    p.write_text(s)
    print(f"patched {path}")

patch("frontend/src/pages/Home.jsx", [
    ('<Editable id="home.hero.product-images-only.support.v5">Every listing shows the garment itself. You can tell the AI support bird any new height, weight, or brand-size information and it can update your child’s profile for you.</Editable>',
     '<Editable id="home.hero.product-images-only.support.v6">Every listing shows the garment itself.</Editable>'),
])

patch("frontend/src/pages/FamilyProfile.jsx", [
    ('<p className="text-ink-soft mt-1"><Editable id="profile.subtitle">Save optional measurements and notes about sizes worn today. Browse official brand charts and choose each size yourself.</Editable></p>',
     '<p className="text-ink-soft mt-1"><Editable id="profile.subtitle.v2">Save optional measurements and notes about sizes worn today. Browse official brand charts and choose each size yourself. You can tell the AI support bird any new height, weight, or brand-size information and it can update your child’s profile for you.</Editable></p>'),
])
print("COPY MOVE PATCHED")
