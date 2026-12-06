from pathlib import Path

def rep(path, old, new):
    p=Path(path); s=p.read_text()
    if old not in s:
        if new in s: return
        raise SystemExit(f'missing in {path}: {old[:80]!r}')
    p.write_text(s.replace(old,new,1))

# 1) Know Me bounded measurement inputs
p='/app/frontend/src/lib/setupAssistant.js'
rep(p,'export const emptyChild = () => ({ nickname: "", gender: "", birthday: "", age_bucket: "", knows_measurements: null, height: "", weight: "", relative_height: "", build: "", brand_sizes: [], fit_preference: "" });',
'export const emptyChild = () => ({ nickname: "", gender: "", birthday: "", age_bucket: "", knows_measurements: null, height: "", weight: "", relative_height: "", build: "", height_min: "", height_max: "", weight_min: "", weight_max: "", brand_sizes: [], fit_preference: "" });')
rep(p,'height: h, weight: w, height_origin: h ? "measured" : "", weight_origin: w ? "measured" : "",',
'height: h, weight: w, height_origin: h ? "measured" : "", weight_origin: w ? "measured" : "", height_min: c.height_min || "", height_max: c.height_max || "", weight_min: c.weight_min || "", weight_max: c.weight_max || "",')
rep(p,'if (c.relative_height) bits.push(REL_HEIGHT.find(([v]) => v === c.relative_height)?.[1]); if (c.build) bits.push(`${BUILD.find(([v]) => v === c.build)?.[1]} build`); }',
'''if (c.relative_height) bits.push(REL_HEIGHT.find(([v]) => v === c.relative_height)?.[1]); if (c.build) bits.push(`${BUILD.find(([v]) => v === c.build)?.[1]} build`); }
  const hb=[c.height_min&&`not less than ${c.height_min} in`,c.height_max&&`not more than ${c.height_max} in`].filter(Boolean).join(", ");
  const wb=[c.weight_min&&`not less than ${c.weight_min} lb`,c.weight_max&&`not more than ${c.weight_max} lb`].filter(Boolean).join(", ");
  if (hb) bits.push(`height ${hb}`); if (wb) bits.push(`weight ${wb}`);''')

p='/app/backend/server.py'
rep(p,'    relative_height: Optional[str] = ""  # average | a_little_tall | very_tall | a_little_short | very_short\n    build: Optional[str] = ""            # slender | average | sturdy | broad',
'''    relative_height: Optional[str] = ""  # average | a_little_tall | very_tall | a_little_short | very_short
    build: Optional[str] = ""            # slender | average | sturdy | broad
    # Parent-confirmed bounds, not measurements or estimates (for example "not less than 38 in").
    height_min: Optional[str] = ""
    height_max: Optional[str] = ""
    weight_min: Optional[str] = ""
    weight_max: Optional[str] = ""''')

p='/app/frontend/src/components/SetupAssistant.jsx'
rep(p,'const STEPS = ["name", "gender", "birthday", "knows", "measure", "relheight", "build", "brands", "fit"];',
'const STEPS = ["name", "gender", "birthday", "knows", "measure", "relheight", "bounds", "build", "brands", "fit"];')
rep(p,'relheight: "Height", build: "Build", brands: "Brand sizes", fit: "Fit" };',
'relheight: "Height", bounds: "Height & weight guide", build: "Build", brands: "Brand sizes", fit: "Fit" };')
rep(p,'if ((STEPS[s] === "relheight" || STEPS[s] === "build") && merged.knows_measurements) s = STEPS.indexOf("brands");',
'if ((STEPS[s] === "relheight" || STEPS[s] === "bounds" || STEPS[s] === "build") && merged.knows_measurements) s = STEPS.indexOf("brands");')
rep(p,'if ((STEPS[s] === "build" || STEPS[s] === "relheight") && kid.knows_measurements) s = STEPS.indexOf("knows"); setStep(s); }',
'if ((STEPS[s] === "build" || STEPS[s] === "bounds" || STEPS[s] === "relheight") && kid.knows_measurements) s = STEPS.indexOf("knows"); setStep(s); }')
old='''            {key === "build" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">And their build? Every answer here is a good one — it only helps pick a comfortable starting size.</p>'''
new='''            {key === "bounds" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">Optional: if you know a safe lower or upper point, tap it. Skip anything you do not know.</p>
              {[["height", "Height", "in", [30,34,38,42,46,50,54,58,62]], ["weight", "Weight", "lb", [20,30,40,50,60,75,90,110,130]]].map(([prefix,label,unit,vals]) => (
                <div key={prefix} className="rounded-2xl bg-white border border-line p-3 space-y-2" data-testid={`assistant-${prefix}-bounds`}>
                  <p className="text-xs font-bold text-ink">{label} guide <span className="font-normal text-ink-soft">optional</span></p>
                  {[["min","Not less than"],["max","Not more than"]].map(([bound,bLabel]) => (
                    <div key={bound} className="space-y-1"><p className="text-[11px] text-ink-soft">{bLabel}</p>
                      <div className="grid grid-cols-5 gap-1.5">{vals.map((v) => { const k=`${prefix}_${bound}`; const on=kid[k]===String(v); return <button type="button" key={v} onClick={() => update({ [k]: on ? "" : String(v) })} aria-pressed={on} data-testid={`assistant-${prefix}-${bound}-${v}`} className={`min-h-10 rounded-xl border text-xs font-bold ${on ? "bg-brand text-white border-brand" : "bg-cream/50 border-line text-ink"}`}>{v}<span className="block text-[9px] font-normal">{unit}</span></button>; })}</div>
                    </div>))}
                </div>))}
              <div className="flex gap-2"><button type="button" onClick={() => next()} data-testid="assistant-bounds-next" className="min-h-11 px-4 rounded-full bg-brand text-white text-sm font-bold">Continue</button><button type="button" onClick={() => next({ height_min:"", height_max:"", weight_min:"", weight_max:"" })} data-testid="assistant-bounds-skip" className="min-h-11 px-4 rounded-full border border-line text-sm font-bold">Skip</button></div>
            </>)}
            {key === "build" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">And their build? Every answer here is a good one — it only helps pick a comfortable starting size.</p>'''
rep(p,old,new)

# 2) Unified one-card builder layout (drop separate selected card)
p='/app/frontend/src/components/ListingBuilderTray.jsx'
rep(p,'import { OutfitComposition, SelectedItemsCard } from "./OutfitComposition";','import { OutfitComposition } from "./OutfitComposition";')
rep(p,'            <SelectedItemsCard items={builder.items} onRemove={(i) => setBuilder(removeItem(builder, i.key))} />\n            <OutfitComposition items={builder.items} onRemove={(i) => setBuilder(removeItem(builder, i.key))} />',
'            <OutfitComposition items={builder.items} onRemove={(i) => setBuilder(removeItem(builder, i.key))} showDetails />')

p='/app/frontend/src/components/OutfitComposition.jsx'
rep(p,'export function OutfitComposition({ items = [], onRemove, compact = false }) {','export function OutfitComposition({ items = [], onRemove, compact = false, showDetails = false }) {')
old='''        <p className="text-[11px] text-ink-soft" data-testid="outfit-composition-note">Product images only, stacked where each piece is worn.</p>'''
new='''        <p className="text-[11px] text-ink-soft" data-testid="outfit-composition-note">One product-only layout, arranged as worn — no figure.</p>'''
rep(p,old,new)
old='''    </section>
  );
}

export function SelectedItemsCard'''
new='''      {showDetails && <ul className="mt-3 pt-3 border-t border-line/70 grid sm:grid-cols-2 gap-x-4 gap-y-1 text-[11px] text-ink-soft" data-testid="outfit-details-list">{items.map((i) => <li key={i.key || i.name} className="flex justify-between gap-2"><span className="min-w-0 truncate"><b className="text-ink">{i.name}</b>{i.size ? ` · size ${i.size}` : ""}</span><span className="shrink-0">{i.price != null && i.price !== "" ? dollars(i.price) : ""}</span></li>)}</ul>}
    </section>
  );
}

export function SelectedItemsCard'''
rep(p,old,new)

# 3) Personal shopping layout in collection sidebar
p='/app/frontend/src/pages/CollectionView.jsx'
rep(p,'import { CatalogCollectionView } from "../components/CatalogCollectionView";','import { CatalogCollectionView } from "../components/CatalogCollectionView";\nimport { OutfitComposition } from "../components/OutfitComposition";')
rep(p,'          <h2 className="font-heading font-extrabold text-base text-ink">Your selected items</h2>',
'''          <h2 className="font-heading font-extrabold text-base text-ink">Your selected items</h2>
          {picked.length > 0 && <OutfitComposition compact showDetails items={picked.map((p) => ({ key: `${p.look_id || p.index}:${p.index}`, name: p.name, image_url: p.image || p.image_url || "", size: p.variant, price: p.price, category: p.category || p.name }))} />}''')

# 4) Pink bird support launcher
p='/app/frontend/src/components/HelpChat.jsx'
rep(p,'import { MessageCircleQuestion, X, Send, Trash2, LifeBuoy, Bot } from "lucide-react";','import { X, Send, Trash2, LifeBuoy, Bot } from "lucide-react";')
rep(p,'        className="fixed bottom-3 right-3 z-40 h-11 px-3 rounded-full bg-ink text-white font-bold text-xs shadow-lg inline-flex items-center gap-2 hover:bg-brand transition-colors sm:bottom-4 sm:right-4 sm:h-12 sm:px-4 sm:text-sm">',
'        className="fixed bottom-3 right-3 z-40 h-12 pl-1.5 pr-3 rounded-full bg-brand text-white font-bold text-xs shadow-lg inline-flex items-center gap-2 hover:bg-ink transition-colors sm:bottom-4 sm:right-4 sm:h-13 sm:pr-4 sm:text-sm">')
rep(p,'        {open ? <X size={18} /> : <MessageCircleQuestion size={18} />}<span>{open ? "Close help" : (cfg?.launcher || "Help")}</span>',
'        {open ? <X size={18} /> : <img src="/mascot-bird.png" alt="" className="h-10 w-10 rounded-full bg-white/90 object-contain p-0.5" data-testid="help-bird-icon" />}<span>{open ? "Close help" : (cfg?.launcher || "Can I help?")}</span>')

# 5) Backend catalog color matching
p='/app/backend/lulu_catalog.py'
rep(p,'def catalog_facets(rows):','''def _colour_text(p):
    vals = []
    if p.get("color"): vals.append(str(p["color"]))
    vals.extend(str(x) for x in (p.get("colors") or []) if x)
    return " ".join(vals).casefold()


def catalog_facets(rows):''')
rep(p,'saved: str = Query("", max_length=20000), store: str = Query("", max_length=80),\n                  page: int = Query(1, ge=1), limit: int = Query(24, ge=1, le=48), max_price: str = "", sort: str = "featured"):',
'saved: str = Query("", max_length=20000), store: str = Query("", max_length=80), colors: str = Query("", max_length=160),\n                  page: int = Query(1, ge=1), limit: int = Query(24, ge=1, le=48), max_price: str = "", sort: str = "featured"):')
rep(p,'    qf = q.casefold()','    qf = q.casefold()\n    wanted_colours = [x.strip().casefold() for x in colors.split(",") if x.strip()]')
rep(p,'            and (not category or category == p["category"]) and (not season or season == p.get("season"))\n            and (not in_stock or p["in_stock"])]',
'            and (not category or category == p["category"]) and (not season or season == p.get("season"))\n            and (not wanted_colours or any(c in _colour_text(p) for c in wanted_colours))\n            and (not in_stock or p["in_stock"])]')

# 6) Rainbow multi-color picker in catalog UI
p='/app/frontend/src/pages/LuluCatalog.jsx'
rep(p,'const compactField = "w-full rounded-lg border border-line bg-white px-2 py-1.5 text-sm text-ink focus:ring-2 focus:ring-brand focus:outline-none";',
'''const compactField = "w-full rounded-lg border border-line bg-white px-2 py-1.5 text-sm text-ink focus:ring-2 focus:ring-brand focus:outline-none";
const RAINBOW = ["red","pink","orange","yellow","green","blue","navy","purple","brown","beige","white","black","gray"];

function RainbowColorPicker({ value, onChange }) {
  const selected = (value || "").split(",").filter(Boolean);
  const [pos, setPos] = useState(1);
  const [role, setRole] = useState("main");
  const color = RAINBOW[pos];
  const add = () => { if (!selected.includes(color) && selected.length < 3) onChange([...selected, color].join(",")); };
  return <fieldset className="rounded-2xl border border-line bg-white p-3 space-y-2" data-testid="rainbow-color-picker">
    <legend className="text-xs font-semibold text-ink px-1">Color rainbow <span className="font-normal text-ink-soft">choose up to 3</span></legend>
    <div className="flex items-center gap-3">
      <input type="range" min="0" max={RAINBOW.length - 1} value={pos} onChange={(e) => setPos(Number(e.target.value))} aria-label="Slide through colors" data-testid="color-rainbow-slider" className="flex-1 h-3 rounded-full appearance-none" style={{ background: "linear-gradient(90deg,red,pink,orange,yellow,green,blue,navy,purple,brown,beige,white,black,gray)" }} />
      <span className="min-w-16 text-sm font-bold capitalize flex items-center gap-1.5" data-testid="color-current"><span className="h-4 w-4 rounded-full border border-line inline-block" style={{ background: color }} />{color}</span>
    </div>
    <div className="flex flex-wrap items-center gap-2">
      <select value={role} onChange={(e) => setRole(e.target.value)} aria-label="Color role" data-testid="color-role" className="h-9 rounded-full border border-line px-3 text-xs font-bold bg-white"><option value="main">Main color</option><option value="accent">Also in the piece</option></select>
      <button type="button" onClick={add} disabled={selected.includes(color) || selected.length >= 3} data-testid="color-add" className="min-h-9 px-3 rounded-full bg-brand text-white text-xs font-bold disabled:opacity-40">Add color</button>
      {selected.map((c) => <button type="button" key={c} onClick={() => onChange(selected.filter((x) => x !== c).join(","))} aria-label={`Remove ${c}`} data-testid={`color-chip-${c}`} className="min-h-9 px-3 rounded-full border border-line text-xs font-bold capitalize flex items-center gap-1.5"><span className="h-3 w-3 rounded-full border" style={{ background: c }} />{c} ×</button>)}
    </div>
    <p className="text-[11px] text-ink-soft">Uses merchant color evidence; multicolor pieces can carry several color tags. Main/accent roles guide ranking as the catalog learns detailed colors.</p>
  </fieldset>;
}''')
rep(p,'const [filters, setFilters] = useState({ q: "", occasion: "", department: "", category: "", season: "", store: "", size: "", in_stock: false, max_price: "", sort: "featured" });',
'const [filters, setFilters] = useState({ q: "", occasion: "", department: "", category: "", season: "", store: "", size: "", in_stock: false, max_price: "", sort: "featured", colors: "" });')
rep(p,'      {/* SizePicker (multi-size, ORed) is built and tested but intentionally not mounted: the owner is confirming whether multi-size belongs here or only in the missing-size flow. */}',
'      <RainbowColorPicker value={filters.colors || ""} onChange={(v) => update("colors", v)} />\n      {/* SizePicker (multi-size, ORed) is built and tested but intentionally not mounted: the owner is confirming whether multi-size belongs here or only in the missing-size flow. */}')
rep(p,'setFilters({ q: "", occasion: "", department: "", category: "", season: "", size: "", in_stock: false, max_price: "", sort: "featured" });',
'setFilters({ q: "", occasion: "", department: "", category: "", season: "", size: "", in_stock: false, max_price: "", sort: "featured", colors: "" });')

print('PATCH_OK')
