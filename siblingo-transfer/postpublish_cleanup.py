import os, subprocess, time
from pathlib import Path

ROOT=Path('/app')
BACK=ROOT/'.emergent'/('backup-postpublish-cleanup-'+str(int(time.time())))
BACK.mkdir(parents=True,exist_ok=True)
changed=[]

def rep(rel, old, new, count=1):
    p=ROOT/rel
    s=p.read_text()
    if old not in s:
        raise SystemExit(f'MISSING in {rel}: {old[:180]!r}')
    if rel not in changed:
        q=BACK/rel
        q.parent.mkdir(parents=True,exist_ok=True)
        q.write_text(s)
        changed.append(rel)
    s=s.replace(old,new,count)
    p.write_text(s)
    print('patched',rel,old[:45].replace('\n',' '))

# Curated Family Sets: current inventory only supports coordinating sets, so do not default to dead exact/pajamas searches.
rep('frontend/src/components/FamilyFilterPanel.jsx',
'''return list.length ? [...new Set(list)] : ["pajamas"];''',
'''return list.length ? [...new Set(list)] : ["weekday"];''')
rep('frontend/src/components/FamilyFilterPanel.jsx',
'''export const DEFAULT_CRITERIA = { whom: "kids_only", occasion: "pajamas", occasions: ["pajamas"], season: "all_seasons", sleepwear_style: "", match_type: "exact_match", specific_brand: false, brands: [], brand_mode: "prefer", complete_the_look: false, finishing_pieces: [], color_relationship: false, colors: [], budget_type: "family", budget_amount: "", child_ids: [] };''',
'''export const DEFAULT_CRITERIA = { whom: "kids_only", occasion: "weekday", occasions: ["weekday"], season: "all_seasons", sleepwear_style: "", match_type: "coordinating", specific_brand: false, brands: [], brand_mode: "prefer", complete_the_look: false, finishing_pieces: [], color_relationship: false, colors: [], budget_type: "family", budget_amount: "", child_ids: [] };''')

# Neutral buttons confused the owner; the continuous neutral slider and labels stay, without extra buttons.
rep('frontend/src/components/FamilyFilterPanel.jsx',
'''const COLOR_SHORTCUTS = [
  { label: "Brown", position: 374, tone: 45 },
  { label: "Navy", position: 402, tone: 35 },
  { label: "Black", position: 414, tone: 15 },
  { label: "Grey", position: 437, tone: 50 },
  { label: "Cream / white", position: 474, tone: 80 },
];
''','''''')
rep('frontend/src/components/FamilyFilterPanel.jsx',
'''  const chooseShortcut = (choice) => { setHue(choice.position); setTone(choice.tone); };
  const nearestShortcut = COLOR_SHORTCUTS.reduce((best, choice) => Math.abs(choice.position - hue) < Math.abs(best.position - hue) ? choice : best, COLOR_SHORTCUTS[0]);
''','''''')
rep('frontend/src/components/FamilyFilterPanel.jsx',
'''        <div className="flex flex-wrap gap-1.5" aria-label="Quick neutral color choices">{COLOR_SHORTCUTS.map((choice) => <button key={choice.label} type="button" onClick={() => chooseShortcut(choice)} data-testid={`color-shortcut-${choice.label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`} className={`min-h-8 rounded-full border px-2.5 text-[11px] font-bold ${nearestShortcut.label === choice.label ? "border-brand bg-blush text-brand" : "border-line bg-white text-ink-soft"}`}>{choice.label}</button>)}</div>
''','''''')

# Show Exact Match only when approved exact-match inventory actually exists; otherwise coordinate is the meaningful available style.
rep('frontend/src/components/FamilyFilterPanel.jsx',
'''  const [readyTry, setReadyTry] = useState(0);
  const guestKey = user ? "" : (family?.children || []).map((c) => `${c.id}:${c.type}`).join(",");
''',
'''  const [readyTry, setReadyTry] = useState(0);
  const [exactCollectionsAvailable, setExactCollectionsAvailable] = useState(null);
  useEffect(() => {
    let active = true;
    api.get("/collections").then(({ data }) => {
      const arr = Array.isArray(data) ? data : (data?.collections || data?.results || []);
      if (active) setExactCollectionsAvailable(arr.some((c) => c?.match_type === "exact_match"));
    }).catch(() => { if (active) setExactCollectionsAvailable(false); });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    if (exactCollectionsAvailable === false && criteria.match_type === "exact_match") set({ match_type: "coordinating" });
  }, [exactCollectionsAvailable, criteria.match_type]); // eslint-disable-line react-hooks/exhaustive-deps
  const matchOptions = exactCollectionsAvailable ? MATCH : MATCH.filter((o) => o.v !== "exact_match");
  const guestKey = user ? "" : (family?.children || []).map((c) => `${c.id}:${c.type}`).join(",");
''')
rep('frontend/src/components/FamilyFilterPanel.jsx',
'''<div className="space-y-1" role="radiogroup" aria-label="Matching style">{MATCH.map((o) => <Opt key={o.v} active={criteria.match_type === o.v} onClick={() => pick("match", { match_type: o.v })} testid={`match-${o.v}`} sub={o.sub}>{o.label}</Opt>)}</div>''',
'''<div className="space-y-1" role="radiogroup" aria-label="Matching style">{matchOptions.map((o) => <Opt key={o.v} active={criteria.match_type === o.v} onClick={() => pick("match", { match_type: o.v })} testid={`match-${o.v}`} sub={o.sub}>{o.label}</Opt>)}</div>''')
rep('frontend/src/components/FamilyFilterPanel.jsx',
'''<More id="match-more">Exact Match finds one identical-looking outfit for every child. Coordinating finds different outfits designed to go together in color and style. Both always cover every selected child.</More>''',
'''<More id="match-more">{exactCollectionsAvailable ? "Exact Match finds one identical-looking outfit for every child. Coordinating finds different outfits designed to go together in color and style. Both always cover every selected child." : "Coordinating finds different outfits designed to go together in color and style while covering every selected child."}</More>''')

# Family Deals defaults and signed-in loading state.
rep('frontend/src/pages/FamilyDeals.jsx',
'''u.occasion || "pajamas"''','''u.occasion || "weekday"''')
rep('frontend/src/pages/FamilyDeals.jsx',
'''toast.info("Filters reset to the defaults: All the children · Pajamas · All seasons · Any brand · no budget.");''',
'''toast.info("Filters reset to the defaults: All the children · Weekday · All seasons · Any brand · no budget.");''')
rep('frontend/src/pages/FamilyDeals.jsx',
'''  const isGuest = !user;
  const signIn = () => { localStorage.setItem("pending_auth_return", `${location.pathname}${window.location.search}`); navigate("/auth"); };
  if (!isGuest && family === null && !famLoaded) return <div className="py-16 text-center text-ink-muted">Loading…</div>;
''',
'''  const authChecking = user === null;
  const isGuest = user === false;
  const signIn = () => { localStorage.setItem("pending_auth_return", `${location.pathname}${window.location.search}`); navigate("/auth"); };
  if (authChecking) return <div className="py-16 text-center text-ink-muted">Loading…</div>;
  if (!isGuest && family === null && !famLoaded) return <div className="py-16 text-center text-ink-muted">Loading…</div>;
''')

# Catalog color picker: no neutral shortcut buttons.
rep('frontend/src/pages/LuluCatalog.jsx',
'''const COLOR_SHORTCUTS = [
  { label: "Brown", position: 374, tone: 45 },
  { label: "Navy", position: 402, tone: 35 },
  { label: "Black", position: 414, tone: 15 },
  { label: "Gray", position: 437, tone: 50 },
  { label: "Cream / white", position: 474, tone: 80 },
];
''','''''')
rep('frontend/src/pages/LuluCatalog.jsx',
'''  const nearestShortcut = COLOR_SHORTCUTS.reduce((best, choice) => Math.abs(choice.position - hue) < Math.abs(best.position - hue) ? choice : best, COLOR_SHORTCUTS[0]);
''','''''')
rep('frontend/src/pages/LuluCatalog.jsx',
'''      <div className="flex flex-wrap gap-1.5" aria-label="Quick neutral color choices">{COLOR_SHORTCUTS.map((choice) => <button type="button" key={choice.label} onClick={() => { setHue(choice.position); setTone(choice.tone); }} data-testid={`color-shortcut-${choice.label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`} className={`min-h-8 rounded-full border px-2.5 text-[11px] font-bold ${nearestShortcut.label === choice.label ? "border-brand bg-blush text-brand" : "border-line bg-white text-ink-soft"}`}>{choice.label}</button>)}</div>
''','''''')

# Wording polish: clear but not repetitive/overbroad.
rep('frontend/src/pages/LuluCatalog.jsx',
'''Browse clothing by occasion, size, style, store and price. Check exact-size stock, save favorites, and add pieces to a head-to-toe listing.''',
'''Browse clothing by occasion, size, style, store and price. Save favorites and add pieces to a head-to-toe listing; the retailer confirms final price and availability.''')
rep('frontend/src/pages/LuluCatalog.jsx',
'''Only show pieces in stock in those sizes''','''Only show pieces marked available in those sizes''')
rep('frontend/src/pages/LuluCatalog.jsx',
'''In stock in the selected size''','''Marked available in the selected size''')
rep('frontend/src/components/ListingBuilderTray.jsx',
'''{user ? " Saved to your studio as a draft." : ""}''','''''')
rep('frontend/src/pages/FamilyProfile.jsx',
'''Save optional measurements and notes about sizes worn today. Browse official brand charts and choose each size yourself. You can tell the AI support bird any new height, weight, or brand-size information and it can update your child’s profile for you.''',
'''Save optional measurements and notes about sizes worn today. You always choose each final size yourself. You can tell the AI support bird any new height, weight, or brand-size information and it can update your child’s profile for you.''')
rep('frontend/src/pages/ItemSizeSearch.jsx',
'''Checking exact size labels and live availability where possible…''','''Checking exact merchant size labels…''')
rep('frontend/src/pages/ItemSizeSearch.jsx',
'''<div className="rounded-2xl bg-white border border-line p-4"><strong className="text-ink">3. Check before checkout.</strong><br /><span className="text-ink-soft">The merchant confirms final stock, price, and checkout details.</span></div>''',
'''<div className="rounded-2xl bg-white border border-line p-4"><strong className="text-ink">3. Check before checkout.</strong><br /><span className="text-ink-soft">The merchant confirms final availability, price, and checkout details.</span></div>''')

print('backup',BACK)
os.chdir(ROOT/'frontend')
subprocess.run(['npm','run','build'],check=True)
os.chdir(ROOT)
subprocess.run(['git','add','frontend/src'],check=True)
subprocess.run(['git','commit','-m','Polish post-publish shopping clarity'],check=True)
print('COMMIT '+subprocess.check_output(['git','rev-parse','--short','HEAD'],text=True).strip())
