import { createPortal } from "react-dom";
import React, { useEffect, useMemo, useState } from "react";
import { X, ChevronDown, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import api, { apiError } from "../../lib/apiClient";
import { useDialogA11y } from "../../lib/useDialogA11y";
import { BrandCombobox } from "../BrandCombobox";
import { MeasurementsEditor, emptyDraftFromProfile, changedMeasurements } from "./MeasurementsEditor";
import { useUnits } from "./units";
import { categoryLabel, optionsFor, useGarments } from "./categories";


const PUBLISHED_FITS = [["regular", "Regular"], ["slim", "Slim"], ["husky", "Husky"], ["plus", "Plus"]];
const SHOE_SYSTEMS = ["US", "UK", "EU"];
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");

function Section({ id, title, summary, open, onToggle, children }) {
  return (
    <section className="rounded-2xl border border-line bg-white" data-testid={`sec-${id}`}>
      <button type="button" aria-expanded={open} aria-controls={`sec-body-${id}`} data-testid={`sec-toggle-${id}`} onClick={onToggle} className="w-full min-h-[52px] px-4 flex items-center justify-between gap-3 text-left">
        <span><span className="font-heading font-extrabold text-base text-ink">{title}</span>{!open && summary && <span className="block text-xs text-ink-soft">{summary}</span>}</span>
        <ChevronDown size={18} className={`text-ink-muted transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && <div id={`sec-body-${id}`} className="px-4 pb-4">{children}</div>}
    </section>
  );
}


function manualAverage(child, key) {
  const dob = child.birthday ? new Date(child.birthday + "T00:00:00") : null;
  const months = dob && !Number.isNaN(dob.getTime()) ? Math.max(0, (Date.now() - dob.getTime()) / 2629746000) : 72;
  const h = Math.min(72, Math.max(20, 20 + months * 0.28));
  const w = Math.min(130, Math.max(8, 8 + months * 0.55));
  return Math.round((key === "height" ? h : w) * 2) / 2;
}
function ManualBoundLine({ child, bounds, setBounds, prefix, label, unit, min, max }) {
  const avg = manualAverage(child, prefix);
  const outerSpan = Math.max(1, max - min);
  const baseHalfSpan = Math.max(10, Math.ceil((outerSpan / 4) / 5) * 5);
  const entered = [bounds[`${prefix}_min`], bounds[`${prefix}_max`]].map((v) => parseFloat(v)).filter((v) => Number.isFinite(v));
  const neededHalfSpan = entered.reduce((widest, v) => Math.max(widest, Math.abs(v - avg)), baseHalfSpan);
  const halfSpan = Math.ceil(neededHalfSpan * 2) / 2;
  const viewMin = avg - halfSpan;
  const viewMax = avg + halfSpan;
  const pos = (v) => `${Math.max(0, Math.min(100, ((v - viewMin) / (viewMax - viewMin)) * 100))}%`;
  const ticks = []; for (let t = Math.ceil(viewMin / 5) * 5; t <= viewMax; t += 5) ticks.push(t);
  const clean = (v) => v.replace(/[^\d.]/g, "").replace(/(\..*)\./g, "$1");
  return (
    <div className="rounded-2xl border border-line bg-white p-3 space-y-3" data-testid={`manual-${prefix}-bounds`}>
      <p className="text-xs font-bold text-ink">{label} guide <span className="font-normal text-ink-soft">optional</span></p>
      <p className="text-[11px] text-ink-soft">Approximate guide for this age: <b className="text-ink">{avg} {unit}</b>. Move either line or type an exact point.</p>
      {[["min", "Not less than"], ["max", "Not more than"]].map(([side, sideLabel]) => {
        const key = `${prefix}_${side}`; const cur = bounds[key] || ""; const num = parseFloat(cur); const slider = Number.isFinite(num) ? num : avg;
        return <div key={side} className="space-y-1" data-testid={`manual-${prefix}-${side}-line`}>
          <div className="flex items-center justify-between"><span className="text-[11px] font-semibold text-ink-soft">{sideLabel}</span><b className="text-[11px] text-ink">{cur ? `${cur} ${unit}` : "not set"}</b></div>
          <input type="range" min={viewMin} max={viewMax} step="0.5" value={slider} onChange={(e) => setBounds({ ...bounds, [key]: e.target.value })} data-testid={`manual-${prefix}-${side}-slider`} aria-label={`${label} ${sideLabel}`} className="w-full h-2 accent-brand cursor-pointer" />
          <div className="relative h-6" aria-hidden="true">{ticks.map((t) => <span key={t} className="absolute top-0 -translate-x-1/2 text-[9px] text-ink-muted" style={{ left: pos(t) }}><span className="block h-2 w-px bg-line mx-auto" />{t % 10 === 0 ? t : ""}</span>)}<span className="absolute top-0 -translate-x-1/2" style={{ left: pos(avg) }}><span className="block h-3 w-0.5 bg-brand mx-auto" /><span className="block text-[9px] font-bold text-brand mt-2">avg</span></span></div>
          <div className="flex items-center gap-2"><input inputMode="decimal" value={cur} placeholder={`Type exact ${unit}`} onChange={(e) => setBounds({ ...bounds, [key]: clean(e.target.value) })} data-testid={`manual-${prefix}-${side}-input`} aria-label={`Type exact ${label} ${sideLabel}`} className="h-10 flex-1 rounded-xl border-2 border-line bg-cream px-3 text-sm" />{cur && <button type="button" onClick={() => setBounds({ ...bounds, [key]: "" })} className="text-xs text-ink-soft underline">Clear</button>}</div>
        </div>;
      })}
    </div>
  );
}

// Single-column sizing editor: A Measurements (open) · B Brand & size · C Shoe size. Save = PUT measurements + POST family.
export function SizingDialog({ child, brands, ctOptions, availability, onSaved, onChanged, onClose }) {
  const [step, setStep] = useState(0);
  const [prof, setProf] = useState(null);
  const [mDraft, setMDraft] = useState({});
  const [system, setSystem] = useUnits();
  const [rows, setRows] = useState((child.brand_sizes || []).map((b, i) => ({ ...b, kind: b.kind || "wears", _k: `${i}-${b.brand}` })));
  const [bounds, setBounds] = useState({ height_min: child.height_min || "", height_max: child.height_max || "", weight_min: child.weight_min || "", weight_max: child.weight_max || "" });
  const [shoe, setShoe] = useState({ footwear_size: child.footwear_size || "", footwear_system: child.footwear_system || "", footwear_brand: child.footwear_brand || "" });
  const [saving, setSaving] = useState(false);
  const [errors, setErrors] = useState([]);
  useEffect(() => {
    api.get("/family/children/" + child.id + "/measurements").then((r) => {
      setProf(r.data);
      const base = emptyDraftFromProfile(r.data.measurement_profile);
      (r.data.unconfirmed_card_values || []).forEach((u) => {
        if (base[u.key] === undefined) base[u.key] = { key: u.key, value: u.value, unit: u.unit, dirty: false };
      });
      setMDraft(base);
    }).catch(() => setProf({ measurement_profile: [] }));
  }, [child.id]);
  const legacy = (prof?.unconfirmed_card_values || []).filter((u) => !(prof?.measurement_profile || []).some((m) => m.key === u.key));
  const { support } = useGarments(child.type);
  const guideUnavailable = (r) => r.brand && r.clothing_type && !((support[r.clothing_type]?.brands || []).includes(r.brand));

  const initialRows = useMemo(() => JSON.stringify((child.brand_sizes || []).map((b) => ({ ...b, kind: b.kind || "wears" }))), [child]);
  const dirty = changedMeasurements(mDraft).length > 0 || JSON.stringify(rows.map(({ _k, ...r }) => r)) !== initialRows || shoe.footwear_size !== (child.footwear_size || "") || shoe.footwear_system !== (child.footwear_system || "") || shoe.footwear_brand !== (child.footwear_brand || "");
  const close = () => { if (!dirty || window.confirm("Discard unsaved sizing changes?")) onClose(); };
  const ref = useDialogA11y(true, close);

  const wearsRows = rows.filter((r) => r.kind === "wears");
  const refRows = rows.filter((r) => r.kind === "chart_reference");
  const upd = (k, patch) => setRows(rows.map((r) => (r._k === k ? { ...r, ...patch } : r)));
  const del = (k) => setRows(rows.filter((r) => r._k !== k));
  const add = () => setRows([...rows, { _k: `n-${Date.now()}`, kind: "wears", brand: "", clothing_type: optionsFor(child.type)[0]?.key || "shirts", fit: "regular", size: "" }]);
  const confirmLegacy = async (key, origin) => {
    try { await api.post(`/family/children/${child.id}/measurements/confirm-legacy`, { key, origin }); const r = await api.get(`/family/children/${child.id}/measurements`); setProf(r.data); setMDraft((d) => ({ ...emptyDraftFromProfile(r.data.measurement_profile), ...Object.fromEntries(Object.entries(d).filter(([, e]) => e.dirty)) })); } catch { toast.error("Could not save"); }
  };

  const save = async () => {
    const errs = [];
    const bad = rows.filter((r) => r.kind === "wears" && ((r.brand || "").trim() || String(r.size || "").trim()) && !((r.brand || "").trim() && String(r.size || "").trim()));
    if (bad.length) errs.push("Each brand row needs both a brand and a size (or remove the row).");
    const ms = changedMeasurements(mDraft);
    for (const [prefix, label] of [["height", "Height"], ["weight", "Weight"]]) { const lo = parseFloat(bounds[`${prefix}_min`]); const hi = parseFloat(bounds[`${prefix}_max`]); if (Number.isFinite(lo) && Number.isFinite(hi) && lo > hi) errs.push(`The ${label} lower point cannot be higher than the upper point.`); }
    const badM = Object.values(mDraft).filter((e) => e.dirty && String(e.value).trim() !== "" && !(Number(e.value) > 0));
    if (badM.length) errs.push("Measurements must be positive numbers.");
    setErrors(errs);
    if (errs.length) return;
    setSaving(true);
    try {
      if (ms.length) await api.put(`/family/children/${child.id}/measurements`, { measurements: ms });
      const clean = rows.filter((r) => (r.brand || "").trim() && String(r.size || "").trim()).map(({ _k, ...r }) => r);
      const { data: fam } = await api.get("/family");
      const children = fam.children.map((c) => (c.id === child.id ? { ...c, brand_sizes: clean, ...shoe, ...bounds, sizing_updated_at: new Date().toISOString() } : c));
      const { data } = await api.post("/family", { ...fam, children });
      toast.success("Sizing saved");
      onSaved(data);
    } catch (e) { toast.error(apiError(e.response?.data?.detail) || "Could not save sizing"); }
    setSaving(false);
  };

  return createPortal(
    <div className="fixed inset-0 h-[100dvh] z-[120] bg-ink/50 backdrop-blur-sm flex items-end sm:items-center justify-center p-0 sm:p-4" onClick={close}>
      <div ref={ref} role="dialog" aria-modal="true" aria-labelledby="sizing-dialog-title" tabIndex={-1} onClick={(e) => e.stopPropagation()} data-testid="sizing-dialog" className="bg-cream w-full sm:max-w-lg h-[94dvh] sm:h-auto sm:max-h-[92vh] sm:rounded-3xl rounded-t-3xl shadow-lift flex flex-col outline-none">
        <header className="flex items-start justify-between gap-3 px-5 pt-5 pb-3">
          <div><h3 id="sizing-dialog-title" className="font-heading font-black text-xl text-ink">{child.nickname || "This child"}'s sizing</h3><p className="text-sm text-ink-soft">Optional — step {step + 1} of 3. Add what you know now, or skip and add it later.</p></div>
          <button type="button" onClick={close} data-testid="sizing-dialog-close" aria-label="Close" className="h-11 w-11 rounded-full text-ink-muted hover:bg-white flex items-center justify-center"><X size={20} /></button>
        </header>
        <div className="px-5 pb-3" data-testid="sizing-step-indicator">
          <div className="flex items-center justify-between text-[11px] font-bold mb-1"><span className={step === 0 ? "text-brand" : "text-ink-muted"}>Measurements</span><span className={step === 1 ? "text-brand" : "text-ink-muted"}>Brand & size</span><span className={step === 2 ? "text-brand" : "text-ink-muted"}>Shoes</span></div>
          <div className="h-2 rounded-full bg-white border border-line overflow-hidden"><div className="h-full bg-brand transition-all" style={{ width: `${((step + 1) / 3) * 100}%` }} /></div>
        </div>
        <div className="flex-1 overflow-y-auto px-5 space-y-3 pb-3">
          {step === 0 && <Section id="a" title="Measurements" summary="Height, weight and more" open={true} onToggle={() => {}}>
            <div className="mb-3 flex items-center justify-between gap-2 flex-wrap">
              <p className="text-xs font-semibold text-ink-soft">Actual measurements</p>

            </div>
            {prof ? <MeasurementsEditor draft={mDraft} setDraft={setMDraft} system={system} setSystem={setSystem} legacy={legacy} onConfirmLegacy={confirmLegacy} idPrefix="dlg" /> : <p className="text-sm text-ink-muted">Loading…</p>}

            <div className="mt-4 space-y-3" data-testid="manual-bounds-editor">
              <p className="text-xs font-semibold text-ink-soft">Optional height and weight guide lines</p>
              <ManualBoundLine child={child} bounds={bounds} setBounds={setBounds} prefix="height" label="Height" unit={system === "metric" ? "cm" : "in"} min={system === "metric" ? 50 : 20} max={system === "metric" ? 190 : 75} />
              <ManualBoundLine child={child} bounds={bounds} setBounds={setBounds} prefix="weight" label="Weight" unit={system === "metric" ? "kg" : "lb"} min={system === "metric" ? 2 : 5} max={system === "metric" ? 75 : 160} />
            </div>
          </Section>}
          {step === 1 && <Section id="b" title="Brand & size" summary={wearsRows.length ? `${wearsRows.length} size${wearsRows.length > 1 ? "s" : ""} that fit now` : "A size that fits now"} open={true} onToggle={() => {}}>
            <div className="space-y-2">
              {wearsRows.map((r, i) => (
                <div key={r._k} className="rounded-xl border border-line bg-cream/60 p-2.5 space-y-2" data-testid={`brand-row-${i}`}>
                  <div className="flex items-center gap-2">
                    <div className="flex-1 min-w-0"><BrandCombobox brands={brands} value={r.brand} onChange={(v) => upd(r._k, { brand: v })} testid={`brand-select-${i}`} /></div>
                    <button type="button" onClick={() => del(r._k)} data-testid={`brand-del-${i}`} aria-label="Remove this size" className="h-11 w-11 rounded-full text-brand hover:bg-brand-light flex items-center justify-center shrink-0"><Trash2 size={16} /></button>
                  </div>
                  {r.brand && availability && availability[r.brand] === false && <p className="text-[11px] text-ink-muted" data-testid={`brand-unavailable-${i}`}>Kept as your note — {r.brand} has no official chart for this garment, so it is kept as a note only.</p>}
                  {r.brand && !(availability && availability[r.brand] === false) && guideUnavailable(r) && <p className="text-[11px] text-ink-muted" data-testid={`brand-guide-unavailable-${i}`}>Saved as your note — Size guide unavailable for {r.brand} {categoryLabel(child.type, r.clothing_type).toLowerCase()} (no official chart names this garment).</p>}
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    <select data-testid={`brand-type-${i}`} aria-label="Clothing category" value={r.clothing_type} onChange={(e) => upd(r._k, { clothing_type: e.target.value })} className="h-11 rounded-xl border-2 border-line bg-white px-3 text-sm">{optionsFor(child.type, r.clothing_type).map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}</select>
                    <select data-testid={`brand-fit-${i}`} aria-label="Size type" value={r.fit || "regular"} onChange={(e) => upd(r._k, { fit: e.target.value })} className="h-11 rounded-xl border-2 border-line bg-white px-3 text-sm">{PUBLISHED_FITS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
                    <input data-testid={`brand-size-${i}`} aria-label="Size label" value={r.size} onChange={(e) => upd(r._k, { size: e.target.value })} placeholder="Size, e.g. S or 8" className="h-11 rounded-xl border-2 border-line bg-white px-3 text-sm" />
                  </div>
                </div>
              ))}
              <button type="button" onClick={add} data-testid="add-brand-btn" className="min-h-[44px] px-4 rounded-full border-2 border-dashed border-brand/40 text-brand font-bold text-sm flex items-center gap-1.5 hover:bg-brand-light"><Plus size={14} /> {wearsRows.length ? "Add another size" : "Add"}</button>
              <p className="text-[11px] text-ink-muted">A brand's published fit (Regular / Slim / Husky / Plus) is separate from how you like clothes to fit.</p>
              {refRows.length > 0 && (
                <div className="pt-1" data-testid="saved-references">
                  <p className="text-xs font-semibold text-ink-soft">Saved references (from official charts — not confirmed fits)</p>
                  {refRows.map((r, i) => (
                    <div key={r._k} className="mt-1 flex items-center justify-between gap-2 rounded-xl border border-dashed border-line px-3 min-h-[44px] text-sm text-ink" data-testid={`saved-ref-row-${i}`}>
                      <span className="truncate">{r.brand} · {categoryLabel(child.type, r.clothing_type)} · {cap(r.fit || "regular")} · {r.size}{availability && availability[r.brand] === false ? <span className="text-ink-muted"> · unavailable</span> : ""}</span>
                      <button type="button" onClick={() => del(r._k)} data-testid={`saved-ref-del-${i}`} aria-label="Remove saved reference" className="h-11 w-11 rounded-full text-brand hover:bg-brand-light flex items-center justify-center shrink-0"><Trash2 size={16} /></button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </Section>}
          {step === 2 && <Section id="c" title="Shoe size" summary={shoe.footwear_size ? `${shoe.footwear_system ? shoe.footwear_system + " " : ""}${shoe.footwear_size}${shoe.footwear_brand ? ` · ${shoe.footwear_brand}` : ""}` : "Optional"} open={true} onToggle={() => {}}>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <select data-testid="shoe-system" aria-label="Size system" value={shoe.footwear_system} onChange={(e) => setShoe({ ...shoe, footwear_system: e.target.value })} className="h-11 rounded-xl border-2 border-line bg-white px-3 text-sm"><option value="">Size system…</option>{SHOE_SYSTEMS.map((s) => <option key={s} value={s}>{s}</option>)}</select>
              <input data-testid="shoe-size" aria-label="Shoe size" value={shoe.footwear_size} onChange={(e) => setShoe({ ...shoe, footwear_size: e.target.value })} placeholder="Size, e.g. 12 Toddler" className="h-11 rounded-xl border-2 border-line bg-white px-3 text-sm" />
              <input data-testid="shoe-brand" aria-label="Footwear brand" value={shoe.footwear_brand} onChange={(e) => setShoe({ ...shoe, footwear_brand: e.target.value })} placeholder="Brand (optional)" className="h-11 rounded-xl border-2 border-line bg-white px-3 text-sm" />
            </div>
            <p className="text-[11px] text-ink-muted mt-2">Footwear is kept separate from clothing and never used to estimate body measurements.</p>
          </Section>}
          {errors.length > 0 && <div role="alert" data-testid="sizing-errors" className="rounded-xl border-2 border-red-300 bg-red-50 p-3 text-sm text-ink">{errors.map((e) => <p key={e}>{e}</p>)}</div>}
        </div>
        <footer className="px-5 py-4 border-t border-line bg-cream sm:rounded-b-3xl flex gap-2">
          <button type="button" onClick={close} data-testid="sizing-cancel" className="h-12 px-5 rounded-full border-2 border-line text-ink-soft font-bold hover:border-brand/30">{dirty ? "Cancel" : "Skip"}</button>
          {step > 0 && <button type="button" onClick={() => setStep(step - 1)} data-testid="sizing-back" className="h-12 px-5 rounded-full border-2 border-line text-ink-soft font-bold hover:border-brand/30">Back</button>}
          {step < 2 ? <button type="button" onClick={() => setStep(step + 1)} data-testid="sizing-next" className="flex-1 h-12 rounded-full bg-brand text-white font-bold hover:bg-brand-hover">Next</button> : <button type="button" onClick={save} disabled={saving} data-testid="sizing-save" className="flex-1 h-12 rounded-full bg-brand text-white font-bold hover:bg-brand-hover disabled:opacity-60">{saving ? "Saving…" : "Save sizing"}</button>}
        </footer>
      </div>
    </div>
  , document.body);
}
