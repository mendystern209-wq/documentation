import React, { useEffect, useRef, useState } from "react";
import { ArrowLeft, Sparkles, X } from "lucide-react";
import { toast } from "sonner";
import api from "../lib/apiClient";
import { AGE_BUCKETS, BUILD, CLOTHING_TYPES, COUNT_CHOICES, FIT, REL_HEIGHT, ageMonths, emptyChild, parseCount, sortOldestFirst, summaryLine, toFamilyChild } from "../lib/setupAssistant";

const STEPS = ["name", "gender", "birthday", "knows", "measure", "bounds", "build", "brands", "fit"];

function MascotBird({ fluttering, className, width, height, testid }) {
  if (fluttering) {
    return <video src="https://cdn.jsdelivr.net/gh/mendystern209-wq/documentation@ec7800967f9ffd069e02b431351ec57e5a2b0249/siblingo-transfer/mascot-flutter.mp4" autoPlay loop muted playsInline aria-hidden="true" width={width} height={height} className={`rounded-full object-cover ${className || ""}`} data-testid={testid} />;
  }
  return <img src="/mascot-bird.png" alt="" width={width} height={height} className={`rounded-full object-contain ${className || ""}`} data-testid={testid} />;
}
const LABEL = { name: "Name", gender: "Boy or girl", birthday: "Birthday", knows: "Measurements", measure: "Height & weight", relheight: "Height", bounds: "Height & weight guide", build: "Build", brands: "Brand sizes", fit: "Fit" };

export function MascotInvite({ onStart, hasFamily }) {
  return (
    <section className="rounded-3xl border border-line bg-white shadow-card p-5 flex flex-col sm:flex-row sm:items-center gap-4" data-testid="assistant-invite" aria-labelledby="assistant-invite-title">
      <div className="flex items-center gap-4 flex-1 min-w-0"><img src="/mascot-bird.png" alt="" width={72} height={72} className="w-[72px] h-[72px] shrink-0 drop-shadow-sm" data-testid="assistant-mascot" />
      <div className="flex-1 min-w-0">
        <p id="assistant-invite-title" className="font-heading font-extrabold text-lg text-ink flex items-center gap-1.5">Should I do it for you? <Sparkles size={16} className="text-brand" aria-hidden="true" /></p>
        <p className="text-sm text-ink-soft mt-0.5">{hasFamily ? "Add another child in a quick, guided chat — a few taps per child." : "Set up your children's profiles in a quick, guided chat — a few taps per child, no long forms."}</p>
      </div></div>
      <button type="button" onClick={onStart} data-testid="assistant-start" className="shrink-0 w-full sm:w-auto min-h-11 px-5 rounded-full bg-brand text-white font-bold text-sm hover:-translate-y-0.5 transition-transform">Yes, help me</button>
    </section>
  );
}

const GROWTH_GUIDE = [
  [0, 20, 8], [6, 26.5, 17], [12, 30, 21], [18, 32.5, 25], [24, 34, 28],
  [36, 37.5, 32], [48, 40.5, 37], [60, 43, 42], [72, 45.5, 47], [84, 48, 53],
  [96, 50.5, 60], [108, 52.5, 66], [120, 54.5, 74], [132, 56.5, 84], [144, 59, 95],
  [156, 61, 105], [168, 62.5, 115], [192, 64, 130],
];

function growthGuide(kid) {
  let months = ageMonths(kid.birthday || "");
  if (months == null) months = { baby: 18, little: 48, big: 108, teen: 168 }[kid.age_bucket] ?? 72;
  months = Math.max(0, Math.min(192, months));
  let lower = GROWTH_GUIDE[0], upper = GROWTH_GUIDE[GROWTH_GUIDE.length - 1];
  for (let i = 0; i < GROWTH_GUIDE.length - 1; i += 1) {
    if (months >= GROWTH_GUIDE[i][0] && months <= GROWTH_GUIDE[i + 1][0]) { lower = GROWTH_GUIDE[i]; upper = GROWTH_GUIDE[i + 1]; break; }
  }
  const span = upper[0] - lower[0] || 1;
  const ratio = (months - lower[0]) / span;
  return {
    height: lower[1] + (upper[1] - lower[1]) * ratio,
    weight: lower[2] + (upper[2] - lower[2]) * ratio,
  };
}

function adjustedGuide(kid, prefix) {
  const base = growthGuide(kid);
  const typedHeight = parseFloat(kid.height), typedWeight = parseFloat(kid.weight);
  if (prefix === "weight" && Number.isFinite(typedHeight) && base.height) {
    const ratio = Math.max(0.85, Math.min(1.15, typedHeight / base.height));
    return { value: base.weight * ratio, adjusted: true };
  }
  if (prefix === "height" && Number.isFinite(typedWeight) && base.weight) {
    const ratio = Math.max(0.85, Math.min(1.15, typedWeight / base.weight));
    return { value: base.height * ratio, adjusted: true };
  }
  return { value: base[prefix], adjusted: false };
}

function BoundLine({ kid, update, prefix, label, unit, min, max }) {
  const guide = adjustedGuide(kid, prefix);
  const avg = Math.round(guide.value * 2) / 2;
  const outerSpan = Math.max(1, max - min);
  const baseHalfSpan = Math.max(10, Math.ceil((outerSpan / 4) / 5) * 5);
  const entered = [kid[`${prefix}_min`], kid[`${prefix}_max`]].map((v) => parseFloat(v)).filter((v) => Number.isFinite(v));
  const neededHalfSpan = entered.reduce((widest, v) => Math.max(widest, Math.abs(v - avg)), baseHalfSpan);
  const halfSpan = Math.ceil(neededHalfSpan * 2) / 2;
  const viewMin = avg - halfSpan;
  const viewMax = avg + halfSpan;
  const ticks = [];
  for (let t = Math.ceil(viewMin / 5) * 5; t <= viewMax; t += 5) ticks.push(t);
  const pos = (v) => `${Math.max(0, Math.min(100, ((v - viewMin) / (viewMax - viewMin)) * 100))}%`;
  const cleanNumber = (v) => v.replace(/[^\d.]/g, "").replace(/(\..*)\./g, "$1");
  return (
    <div className="rounded-2xl bg-white border border-line p-3 space-y-3" data-testid={`assistant-${prefix}-bounds`}>
      <div>
        <p className="text-xs font-bold text-ink">{label} guide <span className="font-normal text-ink-soft">optional</span></p>
        <p className="text-[11px] text-ink-soft" data-testid={`assistant-${prefix}-average`}>Approximate guide for this age: <b className="text-ink">{avg} {unit}</b>{guide.adjusted ? " · adjusted from the measurement you entered" : ""}. Move either line or type an exact point.</p>
      </div>
      {[["min", "Not less than"], ["max", "Not more than"]].map(([bound, bLabel]) => {
        const keyName = `${prefix}_${bound}`;
        const current = kid[keyName];
        const numeric = parseFloat(current);
        const sliderValue = Number.isFinite(numeric) ? numeric : avg;
        return (
          <div key={bound} className="space-y-1.5" data-testid={`assistant-${prefix}-${bound}-line`}>
            <div className="flex items-center justify-between gap-3">
              <p className="text-[11px] font-semibold text-ink-soft">{bLabel}</p>
              <p className="text-[11px] font-bold text-ink">{current ? `${current} ${unit}` : "not set"}</p>
            </div>
            <input
              type="range" min={viewMin} max={viewMax} step="0.5" value={sliderValue}
              onChange={(e) => update({ [keyName]: e.target.value })}
              aria-label={`${label} ${bLabel}`} data-testid={`assistant-${prefix}-${bound}-slider`}
              className="w-full h-2 accent-brand cursor-pointer"
            />
            <div className="relative h-7" aria-hidden="true">
              {ticks.map((t) => { const labelStep = viewMax - viewMin > 80 ? 20 : 5; return <span key={t} className="absolute top-0 -translate-x-1/2 text-[9px] text-ink-muted" style={{ left: pos(t) }}><span className="block h-2 w-px bg-line mx-auto" />{t % labelStep === 0 ? t : ""}</span>; })}
              <span className="absolute top-0 -translate-x-1/2" style={{ left: pos(avg) }}><span className="block h-3 w-0.5 bg-brand mx-auto" /><span className="block text-[9px] font-bold text-brand mt-2">avg</span></span>
            </div>
            <div className="flex items-center gap-2">
              <input
                inputMode="decimal" value={current} placeholder={`Type exact ${unit}`}
                onChange={(e) => update({ [keyName]: cleanNumber(e.target.value) })}
                aria-label={`Type exact ${label} ${bLabel}`} data-testid={`assistant-${prefix}-${bound}-input`}
                className="ainput h-10 flex-1 rounded-xl border border-line bg-cream px-3 text-sm"
              />
              {current && <button type="button" onClick={() => update({ [keyName]: "" })} className="text-xs text-ink-soft underline" data-testid={`assistant-${prefix}-${bound}-clear`}>Clear</button>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function Quick({ options, onPick, testid }) {
  return (
    <div className="grid grid-cols-2 gap-2" role="group" data-testid={testid}>
      {options.map(([v, l]) => <button key={v} type="button" onClick={() => onPick(v)} data-testid={`${testid}-${v}`} className="min-h-12 rounded-2xl border border-line bg-white px-3 text-sm font-bold text-ink hover:border-brand hover:bg-brand/5 active:scale-[0.98] transition-all">{l}</button>)}
    </div>
  );
}

export function SetupAssistant({ onClose, onSaved, existingChildren = [] }) {
  const [phase, setPhase] = useState("count"); // count | child | review | saving
  const [kids, setKids] = useState([]);
  const [idx, setIdx] = useState(0);
  const [step, setStep] = useState(0);
  const [typed, setTyped] = useState("");
  const [brandDraft, setBrandDraft] = useState({ brand: "", clothing_type: "general", size: "" });
  const [editingOne, setEditingOne] = useState(false);
  const [aiNote, setAiNote] = useState("");
  const [flutter, setFlutter] = useState(false);
  const flutterTimer = useRef(null);
  const sessionId = useRef(`setup-${Date.now()}`);
  const kid = kids[idx];
  const key = STEPS[step];
  useEffect(() => {
    setTyped(""); setAiNote("");
    setFlutter(true);
    clearTimeout(flutterTimer.current);
    flutterTimer.current = setTimeout(() => setFlutter(false), 3500);
  }, [phase, idx, step]);

  const update = (patch) => setKids((ks) => ks.map((k, i) => (i === idx ? { ...k, ...patch } : k)));
  const next = (patch = {}) => {
    const merged = { ...kid, ...patch };
    update(patch);
    let s = step + 1;
    if (STEPS[s] === "measure" && !merged.knows_measurements) s += 1;
    if (STEPS[s] === "relheight" && merged.knows_measurements) s = STEPS.indexOf("bounds");
    if (STEPS[s] === "build" && merged.knows_measurements) s = STEPS.indexOf("brands");
    if (s >= STEPS.length) { if (!editingOne && idx + 1 < kids.length) { setIdx(idx + 1); setStep(0); } else { setEditingOne(false); setPhase("review"); } } else setStep(s);
  };
  const back = () => {
    if (phase === "review") { setPhase("child"); setIdx(kids.length - 1); setStep(STEPS.length - 1); return; }
    if (step > 0) {
      let s = step - 1;
      if (STEPS[s] === "build" && kid.knows_measurements) s = STEPS.indexOf("bounds");
      if (STEPS[s] === "relheight" && kid.knows_measurements) s = STEPS.indexOf("measure");
      if (STEPS[s] === "measure" && !kid.knows_measurements) s -= 1;
      setStep(s);
    }
    else if (idx > 0) { setIdx(idx - 1); setStep(STEPS.length - 1); } else setPhase("count");
  };
  const startKids = (n) => { setKids(Array.from({ length: n }, emptyChild)); setEditingOne(false); setIdx(0); setStep(0); setPhase("child"); };

  // Optional AI: interpret a free-typed answer for the current quick-reply step. Never blocks — falls back to "tap a choice".
  const interpret = async (field, allowed) => {
    if (!typed.trim()) return;
    try {
      const { data } = await api.post("/assistant/interpret", { field, text: typed, session_id: sessionId.current });
      if (data.available && data.value != null && (!allowed || allowed.includes(String(data.value)))) return data.value;
      setAiNote(data.available ? "I couldn't match that — please tap a choice." : "Quick choices are ready below.");
    } catch (_) { setAiNote("Quick choices are ready below."); }
    return null;
  };

  const save = async () => {
    setPhase("saving");
    try {
      const ordered = sortOldestFirst(kids);
      const children = [...existingChildren, ...ordered.map((c, i) => toFamilyChild(c, existingChildren.length + i))];
      const { data } = await api.post("/family", { children });
      toast.success(`Saved ${ordered.length} ${ordered.length === 1 ? "child" : "children"} to your family profile`);
      onSaved(data);
    } catch (e) { setPhase("review"); toast.error(e?.response?.data?.detail?.error || e?.response?.data?.detail || "Could not save — please try again"); }
  };

  const total = kids.length;
  const progress = phase === "count" ? 0 : phase === "review" || phase === "saving" ? 100 : Math.round((step / STEPS.length) * 100);
  return (
    <div className="fixed inset-0 z-50 bg-ink/40 flex items-end sm:items-center justify-center" role="dialog" aria-modal="true" aria-labelledby="assistant-title" data-testid="assistant-dialog">
      <div className="w-full sm:max-w-lg max-h-[92vh] overflow-y-auto rounded-t-3xl sm:rounded-3xl bg-cream shadow-lift p-4 sm:p-6 space-y-4">
        <header className="flex items-center gap-3">
          <MascotBird fluttering={flutter} width={44} height={44} className="w-11 h-11" testid="assistant-header-mascot" />
          <div className="flex-1 min-w-0">
            <h2 id="assistant-title" className="font-heading font-extrabold text-base text-ink">Family setup</h2>
            <p className="text-xs text-ink-soft" data-testid="assistant-progress-label">{phase === "count" ? "First question" : phase === "child" ? `Child ${idx + 1} of ${total} · ${LABEL[key]}` : "Review & save"}</p>
          </div>
          {phase !== "count" && <button type="button" onClick={back} aria-label="Back" data-testid="assistant-back" className="h-10 w-10 rounded-full border border-line bg-white flex items-center justify-center"><ArrowLeft size={16} /></button>}
          <button type="button" onClick={onClose} aria-label="Close" data-testid="assistant-close" className="h-10 w-10 rounded-full border border-line bg-white flex items-center justify-center"><X size={16} /></button>
        </header>
        <div className="h-1.5 rounded-full bg-white overflow-hidden" aria-hidden="true"><div className="h-full bg-brand transition-[width] duration-300" style={{ width: `${progress}%` }} data-testid="assistant-progress" /></div>

        {phase === "count" && (
          <div className="space-y-3">
            <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">How many children am I setting up today?</p>
            <Quick options={COUNT_CHOICES.map((c) => [c, c])} testid="assistant-count" onPick={(v) => { if (v === "6+") setTyped("6"); else startKids(parseInt(v, 10)); }} />
            <form className="flex gap-2" onSubmit={async (e) => { e.preventDefault(); const n = parseCount(typed) ?? (await interpret("count")); if (parseCount(n)) startKids(parseCount(n)); }}>
              <input value={typed} onChange={(e) => setTyped(e.target.value)} inputMode="numeric" placeholder="or type a number" aria-label="Number of children" data-testid="assistant-count-input" className="ainput h-11 flex-1" />
              <button type="submit" className="h-11 px-4 rounded-full bg-ink text-white text-sm font-bold" data-testid="assistant-count-submit">Go</button>
            </form>
          </div>
        )}

        {phase === "child" && kid && (
          <div className="space-y-3">
            {key === "name" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">{idx === 0 ? "What's the name of the oldest child?" : "Next child — what's their name or nickname?"}</p>
              <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); next({ nickname: typed.trim() || kid.nickname }); }}>
                <input autoFocus value={typed || kid.nickname} onChange={(e) => setTyped(e.target.value)} maxLength={30} placeholder="Name or nickname" aria-label="Child name" data-testid="assistant-name-input" className="ainput h-12 flex-1 text-base" />
                <button type="submit" className="h-12 px-4 rounded-full bg-brand text-white text-sm font-bold" data-testid="assistant-name-submit">Next</button>
              </form>
              <button type="button" onClick={() => next({ nickname: `Child ${idx + 1}` })} className="text-xs text-ink-soft underline" data-testid="assistant-name-skip">Skip — call them Child {idx + 1}</button>
            </>)}
            {key === "gender" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">Is {kid.nickname || "this child"} a boy or a girl?</p>
              <Quick options={[["boy", "Boy"], ["girl", "Girl"]]} testid="assistant-gender" onPick={(v) => next({ gender: v })} />
            </>)}
            {key === "birthday" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">When is {kid.nickname}'s birthday? Pick it on the calendar — it keeps sizes current as they grow.</p>
              <input type="date" max={new Date().toISOString().slice(0, 10)} value={kid.birthday} onChange={(e) => update({ birthday: e.target.value })} aria-label="Birthday" data-testid="assistant-birthday-input" className="ainput h-12 w-full text-base" />
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={!kid.birthday} onClick={() => next({ age_bucket: "" })} data-testid="assistant-birthday-next" className="min-h-11 px-4 rounded-full bg-brand text-white text-sm font-bold disabled:opacity-40">Next</button>
                <button type="button" onClick={() => update({ birthday: "", age_bucket: kid.age_bucket || "pick" })} className="min-h-11 px-3 text-xs text-ink-soft underline" data-testid="assistant-birthday-unknown">I'd rather give a rough age</button>
              </div>
              {kid.age_bucket && !kid.birthday && <Quick options={AGE_BUCKETS} testid="assistant-age" onPick={(v) => next({ age_bucket: v, birthday: "" })} />}
            </>)}
            {key === "knows" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">Do you know {kid.nickname}'s height or weight? These details help us give you a much better sizing guide. If you do not know them right now, you can continue and add them later.</p>
              <Quick options={[["yes", "Yes, I know them"], ["no", "Not right now"]]} testid="assistant-knows" onPick={(v) => next({ knows_measurements: v === "yes" })} />
            </>)}
            {key === "measure" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">Great — enter what you know. Either one is fine; I'll record it as measured by you.</p>
              <div className="grid grid-cols-2 gap-2">
                <label className="text-xs font-semibold text-ink-soft">Height (inches)<input inputMode="decimal" value={kid.height} onChange={(e) => update({ height: e.target.value.replace(/[^\d.]/g, "") })} data-testid="assistant-height-input" className="ainput h-12 w-full text-base mt-1" placeholder="e.g. 42" /></label>
                <label className="text-xs font-semibold text-ink-soft">Weight (lb)<input inputMode="decimal" value={kid.weight} onChange={(e) => update({ weight: e.target.value.replace(/[^\d.]/g, "") })} data-testid="assistant-weight-input" className="ainput h-12 w-full text-base mt-1" placeholder="e.g. 40" /></label>
              </div>
              <button type="button" onClick={() => next()} data-testid="assistant-measure-next" className="min-h-11 px-4 rounded-full bg-brand text-white text-sm font-bold">Next</button>
            </>)}
            {key === "relheight" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">Compared with other children their age, how tall is {kid.nickname}?</p>
              <Quick options={REL_HEIGHT} testid="assistant-relheight" onPick={(v) => next({ relative_height: v })} />
            </>)}
            {key === "bounds" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">Optional: if you know a safe lower or upper point, move the line or type it exactly. Skip anything you do not know.</p>
              <BoundLine kid={kid} update={update} prefix="height" label="Height" unit="in" min={20} max={75} />
              <BoundLine kid={kid} update={update} prefix="weight" label="Weight" unit="lb" min={5} max={160} />
              <div className="flex gap-2"><button type="button" onClick={() => { const bad = [["height","in"],["weight","lb"]].find(([p]) => kid[`${p}_min`] && kid[`${p}_max`] && parseFloat(kid[`${p}_min`]) > parseFloat(kid[`${p}_max`])); if (bad) toast.error(`The ${bad[0]} lower point cannot be higher than the upper point.`); else next(); }} data-testid="assistant-bounds-next" className="min-h-11 px-4 rounded-full bg-brand text-white text-sm font-bold">Continue</button><button type="button" onClick={() => next({ height_min:"", height_max:"", weight_min:"", weight_max:"" })} data-testid="assistant-bounds-skip" className="min-h-11 px-4 rounded-full border border-line text-sm font-bold">Skip</button></div>
            </>)}
            {key === "build" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">And their build? Every answer here is a good one — it only helps pick a comfortable starting size.</p>
              <Quick options={BUILD} testid="assistant-build" onPick={(v) => next({ build: v })} />
            </>)}
            {key === "brands" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">Is there a brand size that fits {kid.nickname} especially well? We can use it as a reference when comparing sizing charts. Add what you know, or skip.</p>
              {kid.brand_sizes.length > 0 && <ul className="text-xs text-ink space-y-1" data-testid="assistant-brands-list">{kid.brand_sizes.map((b, i) => <li key={i} className="flex justify-between gap-2 rounded-xl bg-white border border-line px-3 py-2"><span>{b.brand || "Brand not stated"} · {CLOTHING_TYPES.find(([v]) => v === b.clothing_type)?.[1]} · <b>{b.size}</b></span><button type="button" onClick={() => update({ brand_sizes: kid.brand_sizes.filter((_, j) => j !== i) })} className="underline" data-testid={`assistant-brand-remove-${i}`}>Remove</button></li>)}</ul>}
              <div className="grid grid-cols-3 gap-2">
                <input value={brandDraft.brand} onChange={(e) => setBrandDraft({ ...brandDraft, brand: e.target.value })} placeholder="Brand" aria-label="Brand" data-testid="assistant-brand-input" className="ainput h-11" />
                <select value={brandDraft.clothing_type} onChange={(e) => setBrandDraft({ ...brandDraft, clothing_type: e.target.value })} aria-label="Clothing type" data-testid="assistant-brand-type" className="ainput h-11">{CLOTHING_TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
                <input value={brandDraft.size} onChange={(e) => setBrandDraft({ ...brandDraft, size: e.target.value })} placeholder="Size (e.g. 4T)" aria-label="Size" data-testid="assistant-brand-size" className="ainput h-11" />
              </div>
              <div className="flex flex-wrap gap-2">
                <button type="button" disabled={!brandDraft.size.trim()} onClick={() => { const entry = { ...brandDraft, brand: brandDraft.brand.trim(), clothing_type: brandDraft.clothing_type || "general", size: brandDraft.size.trim() }; update({ brand_sizes: [...kid.brand_sizes, entry] }); setBrandDraft({ brand: "", clothing_type: "general", size: "" }); }} data-testid="assistant-brand-add" className="min-h-11 px-4 rounded-full border border-line bg-white text-sm font-bold disabled:opacity-40">Add this size</button>
                <button type="button" onClick={() => next()} data-testid="assistant-brands-next" className="min-h-11 px-4 rounded-full bg-brand text-white text-sm font-bold">{kid.brand_sizes.length ? "Done with sizes" : "Skip"}</button>
              </div>
            </>)}
            {key === "fit" && (<>
              <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">Last one for {kid.nickname}: how do they like clothes to fit?</p>
              <Quick options={[...FIT, ["", "No preference"]]} testid="assistant-fit" onPick={(v) => next({ fit_preference: v })} />
            </>)}
            {["gender", "knows", "relheight", "build", "fit"].includes(key) && (
              <form className="flex gap-2" onSubmit={async (e) => { e.preventDefault(); const field = key === "knows" ? "yes_no" : key === "relheight" ? "relative_height" : key === "fit" ? "fit_preference" : key; const allowed = key === "gender" ? ["boy", "girl"] : key === "knows" ? ["yes", "no"] : key === "relheight" ? REL_HEIGHT.map(([v]) => v) : key === "build" ? BUILD.map(([v]) => v) : FIT.map(([v]) => v); const v = await interpret(field, allowed); if (v != null) { if (key === "knows") next({ knows_measurements: v === "yes" }); else next({ [key === "relheight" ? "relative_height" : key === "fit" ? "fit_preference" : key]: v }); } }}>
                <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="or type your answer" aria-label="Type your answer" data-testid="assistant-typed-input" className="ainput h-11 flex-1 text-sm" />
                <button type="submit" className="h-11 px-3 rounded-full border border-line bg-white text-xs font-bold" data-testid="assistant-typed-submit">Send</button>
              </form>
            )}
            {aiNote && <p className="text-xs text-ink-soft" role="status" data-testid="assistant-ai-note">{aiNote}</p>}
          </div>
        )}

        {(phase === "review" || phase === "saving") && (
          <div className="space-y-3">
            <p className="rounded-2xl bg-white border border-line p-3 text-sm text-ink" data-testid="assistant-q">Here's everything, oldest first. Tap a child to change anything, then save.</p>
            <ul className="space-y-2" data-testid="assistant-review">
              {sortOldestFirst(kids).map((c) => { const i = kids.indexOf(c); return (
                <li key={i} className="rounded-2xl bg-white border border-line p-3 flex items-start justify-between gap-3" data-testid={`assistant-review-${i}`}>
                  <div className="min-w-0"><p className="font-bold text-ink">{c.nickname || `Child ${i + 1}`}</p><p className="text-xs text-ink-soft break-words" data-testid={`assistant-review-summary-${i}`}>{summaryLine(c)}</p></div>
                  <button type="button" onClick={() => { setEditingOne(true); setIdx(i); setStep(0); setPhase("child"); }} className="text-xs font-bold text-brand underline shrink-0" data-testid={`assistant-review-edit-${i}`}>Edit</button>
                </li>); })}
            </ul>
            <p className="text-[11px] text-ink-soft" data-testid="assistant-review-note">Heights and weights are saved exactly as you typed them. Relative answers and brand sizes are parent-confirmed starting points for the size helper — not measurements, and never converted between brands.</p>
            <button type="button" disabled={phase === "saving"} onClick={save} data-testid="assistant-save" className="min-h-12 w-full rounded-full bg-brand text-white font-bold text-sm disabled:opacity-60">{phase === "saving" ? "Saving…" : `Save ${kids.length === 1 ? "this child" : `all ${kids.length} children`}`}</button>
          </div>
        )}
      </div>
    </div>
  );
}
