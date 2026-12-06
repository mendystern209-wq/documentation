from pathlib import Path
p = Path('frontend/src/pages/FamilyDeals.jsx')
s = p.read_text()
old = '{results && results.results.length === 0 && (results.above_budget || []).length === 0 && results.catalog_count !== 0 && ('
new = '{!(criteria.child_ids || []).length && results && results.results.length === 0 && (results.above_budget || []).length === 0 && results.catalog_count !== 0 && ('
if old not in s:
    raise SystemExit('target not found')
p.write_text(s.replace(old, new, 1))
print('patched contradictory custom-results empty banner')
