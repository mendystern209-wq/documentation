from pathlib import Path
p=Path('/app/frontend/src/components/FamilyFilterPanel.jsx')
s=p.read_text()
s=s.replace('function RainbowColorPicker({ value = [], onChange }) {','export function RainbowColorPicker({ value = [], onChange, maxColors = 3 }) {',1)
s=s.replace('const add = (c = family) => { if (!value.includes(c) && value.length < 3) onChange([...value, c]); };','const add = (c = family) => { if (!value.includes(c) && value.length < maxColors) onChange([...value, c]); };',1)
s=s.replace('disabled={value.includes(family) || value.length >= 3}','disabled={value.includes(family) || value.length >= maxColors}',1)
s=s.replace('Choose up to three colors. Sets must include the color families you choose.','Choose up to three colors. Sets must include the color families you choose.',1)
p.write_text(s)

p=Path('/app/frontend/src/pages/ItemSizeSearch.jsx')
s=p.read_text()
if 'import { RainbowColorPicker } from "../components/FamilyFilterPanel";' not in s:
    s=s.replace('import { Seo } from "../components/Seo";','import { Seo } from "../components/Seo";\nimport { RainbowColorPicker } from "../components/FamilyFilterPanel";',1)
s=s.replace('useState({ q: "", size: "", exclude_retailer: "" })','useState({ q: "", size: "", exclude_retailer: "", color: "" })',1)
s=s.replace('const exclude = (searchParams.get("exclude_retailer") || "").trim();\n    setForm({ q, size, exclude_retailer: exclude });','const exclude = (searchParams.get("exclude_retailer") || "").trim();\n    const color = (searchParams.get("color") || "").trim();\n    setForm({ q, size, exclude_retailer: exclude, color });',1)
s=s.replace('api.get("/item-search", { params: { q, size, exclude_retailer: exclude } })','api.get("/item-search", { params: { q, size, exclude_retailer: exclude, color } })',1)
s=s.replace('const params = { q: form.q.trim(), size: form.size.trim() };\n    if (form.exclude_retailer.trim()) params.exclude_retailer = form.exclude_retailer.trim();','const params = { q: form.q.trim(), size: form.size.trim() };\n    if (form.exclude_retailer.trim()) params.exclude_retailer = form.exclude_retailer.trim();\n    if (form.color.trim()) params.color = form.color.trim();',1)
s=s.replace('setSearchParams({ q: next.q.trim(), size: next.size.trim() });','setSearchParams({ q: next.q.trim(), size: next.size.trim(), ...(next.color.trim() ? { color: next.color.trim() } : {}) });',1)
old='''        <button disabled={loading} className="self-end min-h-11 px-6 rounded-full bg-brand text-white font-bold disabled:opacity-50 inline-flex items-center justify-center gap-2" data-testid="item-size-submit"><RefreshCw size={16} className={loading ? "animate-spin" : ""} />{loading ? "Searching…" : "Search"}</button>
      </form>
'''
new='''        <button disabled={loading} className="self-end min-h-11 px-6 rounded-full bg-brand text-white font-bold disabled:opacity-50 inline-flex items-center justify-center gap-2" data-testid="item-size-submit"><RefreshCw size={16} className={loading ? "animate-spin" : ""} />{loading ? "Searching…" : "Search"}</button>
      </form>
      <div className="mt-4 rounded-2xl border border-line bg-blush/35 p-3" data-testid="item-color-filter">
        <p className="mb-2 text-xs font-bold text-ink">Optional color</p>
        <RainbowColorPicker value={form.color ? [form.color] : []} maxColors={1} onChange={(colors) => setForm(f => ({ ...f, color: colors[0] || "" }))} />
      </div>
'''
if old not in s: raise SystemExit('item form insertion target missing')
s=s.replace(old,new,1)
s=s.replace('for “{data.query}” in size “{data.size}”','for “{data.query}” in size “{data.size}”{data.color ? ` in ${data.color}` : ""}',1)
p.write_text(s)
print('item search color picker aligned')
