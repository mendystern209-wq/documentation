from pathlib import Path
p=Path('/app/backend/item_search.py')
s=p.read_text()
old='''def color_matches(text, color):
    color = (color or "").strip().casefold()
    if not color:
        return True
    words = COLOR_FAMILY_WORDS.get(color, [color])
    haystack = (text or "").casefold()
    return any(word in haystack for word in words)
'''
new='''def same_color_family(value, color):
    value = (value or "").strip().casefold()
    color = (color or "").strip().casefold()
    if not value or not color:
        return False
    if value == color:
        return True
    return value in COLOR_FAMILY_WORDS.get(color, []) or color in COLOR_FAMILY_WORDS.get(value, [])


def color_matches(text, color, merchant_families=None, pixels=None):
    color = (color or "").strip().casefold()
    if not color:
        return True
    for family in merchant_families or []:
        if same_color_family(str(family), color):
            return True
    main_pixels = [px for px in (pixels or []) if str((px or {}).get("role") or "").casefold() == "main"]
    if not main_pixels and pixels:
        main_pixels = sorted((px for px in pixels if isinstance(px, dict)), key=lambda px: float(px.get("share") or 0), reverse=True)[:1]
    for px in main_pixels:
        if same_color_family(str((px or {}).get("family") or ""), color):
            return True
    words = COLOR_FAMILY_WORDS.get(color, [color])
    haystack = (text or "").casefold()
    return any(re.search(rf"\\b{re.escape(word)}\\b", haystack) for word in words)
'''
if old not in s: raise SystemExit('loose color matcher missing')
s=s.replace(old,new,1)
s=s.replace('            " ".join(product.get("colors") or []), str(product.get("color_details") or ""),\n        ])','            " ".join(product.get("colors") or []),\n        ])',1)
s=s.replace('        if score >= 0.3 and color_matches(text, color):','        details = product.get("color_details") or {}\n        if score >= 0.3 and color_matches(text, color, details.get("merchant_families") or [], details.get("pixels") or []):',1)
s=s.replace('        if score < 0.3 or not color_matches(text, color):\n            continue','        explicit_colors = list(p.get("colors") or []) + ([str(p.get("color"))] if p.get("color") else [])\n        if score < 0.3 or not color_matches(text, color, explicit_colors, []):\n            continue',1)
p.write_text(s)
print('strict item color evidence aligned')

p=Path('/app/frontend/src/components/FamilyFilterPanel.jsx')
s=p.read_text()
s=s.replace('export function RainbowColorPicker({ value = [], onChange, maxColors = 3 }) {','export function RainbowColorPicker({ value = [], onChange, maxColors = 3, helpText = null }) {',1)
s=s.replace('Choose up to three colors. Sets must include the color families you choose.','{helpText || `Choose up to ${maxColors} color${maxColors === 1 ? "" : "s"}. Sets must include the color families you choose.`}',1)
# The replacement above inserted JSX braces into a text node incorrectly if literal plain text; fix by converting the surrounding p line.
s=s.replace('<p className="text-xs text-ink-soft">{helpText || `Choose up to ${maxColors} color${maxColors === 1 ? "" : "s"}. Sets must include the color families you choose.`}</p>','<p className="text-xs text-ink-soft">{helpText || `Choose up to ${maxColors} color${maxColors === 1 ? "" : "s"}. Sets must include the color families you choose.`}</p>',1)
p.write_text(s)

p=Path('/app/frontend/src/pages/ItemSizeSearch.jsx')
s=p.read_text()
s=s.replace('<RainbowColorPicker value={form.color ? [form.color] : []} maxColors={1} onChange={(colors) => setForm(f => ({ ...f, color: colors[0] || "" }))} />','<RainbowColorPicker value={form.color ? [form.color] : []} maxColors={1} helpText="Optional — choose one color family to narrow this exact-size search." onChange={(colors) => setForm(f => ({ ...f, color: colors[0] || "" }))} />',1)
p.write_text(s)
print('item picker copy aligned')
