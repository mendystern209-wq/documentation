import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ExternalLink, RefreshCw, Ruler, Search, Store, X } from "lucide-react";
import api, { apiError } from "../lib/apiClient";
import { Seo } from "../components/Seo";
import { RainbowColorPicker } from "../components/FamilyFilterPanel";

const field = "w-full rounded-xl border border-line bg-white px-3 py-2.5 text-sm text-ink focus:ring-2 focus:ring-brand focus:outline-none";
const dollars = n => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(Number(n));
const statusCopy = {
  available: ["Available when last checked", "bg-emerald-50 text-emerald-700 border-emerald-200"],
  unknown: ["Check availability", "bg-amber-50 text-amber-800 border-amber-200"],
  unavailable: ["Sold out", "bg-red-50 text-red-700 border-red-200"],
};

function Action({ result }) {
  if (!result.action_url) return <span className="inline-flex min-h-9 items-center px-3 rounded-full border border-line text-xs font-bold text-ink-muted">Merchant link being prepared</span>;
  const label = result.availability === "unavailable" ? "View item" : "Open match";
  const cls = "inline-flex min-h-9 items-center gap-1.5 px-3 rounded-full bg-brand text-white text-xs font-bold";
  if (result.action_url.startsWith("/")) return <Link to={result.action_url} className={cls}>{label}</Link>;
  return <a href={result.action_url} target="_blank" rel="noreferrer" className={cls}>{label}<ExternalLink size={13} /></a>;
}

function ResultCard({ result }) {
  const [status, cls] = statusCopy[result.availability] || statusCopy.unknown;
  return <article className="rounded-2xl border border-line bg-white overflow-hidden flex flex-col" data-testid={`item-result-${result.source}-${result.title}`}>
    <div className="relative aspect-[5/4] bg-[#fafafa] p-2">
      {result.image_url ? <img src={result.image_url} alt={result.title} loading="lazy" className="w-full h-full object-contain" /> : <div className="w-full h-full flex items-center justify-center text-ink-muted"><Store size={34} /></div>}
      <span className={`absolute left-2 top-2 rounded-full border px-2 py-1 text-[10px] font-black ${cls}`}>{status}</span>
    </div>
    <div className="p-3 flex flex-col flex-1 gap-2">
      <div>
        <p className="text-[11px] font-bold text-brand uppercase tracking-wide">{result.merchant}</p>
        <h2 className="font-heading font-extrabold text-sm leading-snug text-ink mt-0.5 line-clamp-2">{result.title}</h2>
      </div>
      <div className="flex flex-wrap gap-1.5 text-xs">
        <span className="rounded-full bg-blush px-2 py-1 font-bold text-ink">Size {result.size_label}</span>
        <span className="rounded-full bg-cream px-2 py-1 font-semibold text-ink-soft capitalize">{result.match_strength} match</span>
      </div>
      <p className="text-sm font-bold text-ink">{result.price != null ? dollars(result.price) : "Price needs checking"}</p>
      <p className="text-[11px] text-ink-soft">{result.note}</p>
      <div className="mt-auto pt-1"><Action result={result} /></div>
    </div>
  </article>;
}

function ResultSection({ title, results, muted = false }) {
  if (!results.length) return null;
  return <section className={muted ? "opacity-80" : ""}>
    <h2 className="font-heading font-black text-xl text-ink mb-3">{title} <span className="text-sm text-ink-soft">({results.length})</span></h2>
    <div className="grid sm:grid-cols-2 lg:grid-cols-4 2xl:grid-cols-5 gap-3">{results.map((r, i) => <ResultCard key={`${r.source}-${r.merchant}-${r.title}-${r.size_label}-${i}`} result={r} />)}</div>
  </section>;
}

export default function ItemSizeSearch() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [form, setForm] = useState({ q: "", size: "", exclude_retailer: "", color: "" });
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [searched, setSearched] = useState(false);

  useEffect(() => {
    const q = (searchParams.get("q") || "").trim();
    const size = (searchParams.get("size") || "").trim();
    const exclude = (searchParams.get("exclude_retailer") || "").trim();
    const color = (searchParams.get("color") || "").trim();
    setForm({ q, size, exclude_retailer: exclude, color });
    if (!q || !size) { setData(null); setSearched(false); return; }
    let cancelled = false;
    setLoading(true); setError(""); setSearched(true);
    api.get("/item-search", { params: { q, size, exclude_retailer: exclude, color } })
      .then(({ data }) => { if (!cancelled) setData(data); })
      .catch(e => { if (!cancelled) { setData(null); setError(apiError(e.response?.data?.detail)); } })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [searchParams]);

  function submit(e) {
    e.preventDefault();
    const params = { q: form.q.trim(), size: form.size.trim() };
    if (form.exclude_retailer.trim()) params.exclude_retailer = form.exclude_retailer.trim();
    if (form.color.trim()) params.color = form.color.trim();
    setSearchParams(params);
  }

  function clearExclusion() {
    const next = { ...form, exclude_retailer: "" };
    setForm(next);
    setSearchParams({ q: next.q.trim(), size: next.size.trim(), ...(next.color.trim() ? { color: next.color.trim() } : {}) });
  }

  const results = data?.results || [];
  const available = results.filter(r => r.availability === "available");
  const unknown = results.filter(r => r.availability === "unknown");
  const unavailable = results.filter(r => r.availability === "unavailable");

  return <div data-testid="item-size-search" className="space-y-6">
    <Seo title="Find a missing size across partner stores" description="Search partner stores for a specific clothing item in one exact merchant size. Exact size labels only; parents choose the final size." path="/find-item" />
    <div className="bg-white rounded-3xl border border-line shadow-card p-6 md:p-8">
      <p className="font-bold text-brand text-sm mb-2">FIND A MISSING SIZE</p>
      <h1 className="font-heading font-black text-3xl md:text-4xl text-ink">Search partner stores for one exact item and size.</h1>
      <p className="mt-3 text-ink-soft max-w-3xl text-sm md:text-base">If a local store is missing one child’s size, search for the same or a similar item across Siblingo partner catalogs. We use exact merchant size evidence only — no size conversion or fit prediction. When one merchant label prints two sizes, such as 7/8, either printed size can find that same label.</p>
      <form onSubmit={submit} className="grid md:grid-cols-[1fr_220px_auto] gap-3 mt-6" data-testid="item-size-form">
        <label className="text-xs font-semibold text-ink">Item you want
          <div className="relative mt-1"><Search size={17} className="absolute left-3 top-3 text-ink-soft" /><input value={form.q} onChange={e => setForm(f => ({ ...f, q: e.target.value }))} className={`${field} pl-9`} placeholder="Example: navy cardigan, hood jacket, shabbos dress" minLength={2} required /></div>
        </label>
        <label className="text-xs font-semibold text-ink">Exact size label
          <div className="relative mt-1"><Ruler size={16} className="absolute left-3 top-3 text-ink-soft" /><input value={form.size} onChange={e => setForm(f => ({ ...f, size: e.target.value }))} className={`${field} pl-9`} placeholder="Example: 8 or 7/8" list="size-examples" required /></div>
          <datalist id="size-examples"><option value="2" /><option value="4" /><option value="6" /><option value="7/8" /><option value="8" /><option value="9/10" /><option value="10" /><option value="11/12" /><option value="12" /></datalist>
        </label>
        <button disabled={loading} className="self-end min-h-11 px-6 rounded-full bg-brand text-white font-bold disabled:opacity-50 inline-flex items-center justify-center gap-2" data-testid="item-size-submit"><RefreshCw size={16} className={loading ? "animate-spin" : ""} />{loading ? "Searching…" : "Search"}</button>
      </form>
      <div className="mt-4 rounded-2xl border border-line bg-blush/35 p-3" data-testid="item-color-filter">
        <p className="mb-2 text-xs font-bold text-ink">Optional color</p>
        <RainbowColorPicker value={form.color ? [form.color] : []} maxColors={1} helpText="Optional — choose one color family to narrow this exact-size search." onChange={(colors) => setForm(f => ({ ...f, color: colors[0] || "" }))} />
      </div>
      {form.exclude_retailer && <div className="mt-3 flex flex-wrap items-center gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900" data-testid="retailer-exclusion-notice">
        <span>Showing stores other than <strong>{form.exclude_retailer}</strong>.</span>
        <button type="button" onClick={clearExclusion} className="inline-flex min-h-7 items-center gap-1 rounded-full bg-white border border-amber-300 px-2 font-bold text-amber-900" data-testid="clear-retailer-exclusion"><X size={12} />Include {form.exclude_retailer}</button>
      </div>}
    </div>

    {error && <div role="alert" className="rounded-2xl bg-white border border-line p-5 text-red-700"><span>{error}</span><button type="button" onClick={() => setSearchParams({ q: form.q.trim(), size: form.size.trim() })} className="ml-3 underline font-bold" data-testid="item-search-retry">Try again</button></div>}
    {loading && <p role="status" className="rounded-2xl bg-white border border-line p-5 text-ink-soft">Checking exact merchant size labels…</p>}

    {!loading && searched && data && <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p role="status" className="text-sm text-ink-soft">{results.length} exact-size {results.length === 1 ? "match" : "matches"} for “{data.query}” in size “{data.size}”{data.color ? ` in ${data.color}` : ""}{data.retailers_searched.length ? ` · ${data.retailers_searched.join(", ")}` : ""}</p>
        <p className="text-xs text-ink-muted">Exact labels only — parents choose the final size.</p>
      </div>
      {!results.length && <div className="rounded-3xl bg-white border border-line p-8 text-ink-soft"><strong className="text-ink">No exact-size partner match.</strong><br />Try simpler item words, such as “navy cardigan” instead of a long store description. If the merchant prints a range label such as 7/8, entering either printed size can find it; the result still shows the merchant label exactly.</div>}
      <ResultSection title="Available in this size when last checked" results={available} />
      <ResultSection title="Exact size found — availability needs checking" results={unknown} />
      {unavailable.length > 0 && <details className="rounded-2xl border border-line bg-white p-4"><summary className="cursor-pointer font-bold text-ink">Sold-out exact matches ({unavailable.length})</summary><div className="pt-4"><ResultSection title="Sold out" results={unavailable} muted /></div></details>}
      <div className="rounded-2xl bg-blush border border-line p-4 text-sm text-ink-soft">{(data.notes || []).map(n => <p key={n}>{n}</p>)}</div>
    </>}

    {!searched && <div className="grid md:grid-cols-3 gap-3 text-sm">
      <div className="rounded-2xl bg-white border border-line p-4"><strong className="text-ink">1. Describe the item.</strong><br /><span className="text-ink-soft">Use simple words like color and clothing type.</span></div>
      <div className="rounded-2xl bg-white border border-line p-4"><strong className="text-ink">2. Enter the exact missing size.</strong><br /><span className="text-ink-soft">Use the merchant’s exact size label when you know it. For Lulu Kids, girls often use numbers such as 8, while boys often use printed ranges such as 7/8; either printed part of the range can find that label.</span></div>
      <div className="rounded-2xl bg-white border border-line p-4"><strong className="text-ink">3. Check before checkout.</strong><br /><span className="text-ink-soft">The merchant confirms final availability, price, and checkout details.</span></div>
    </div>}
  </div>;
}
