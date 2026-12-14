import React, { useEffect, useState } from "react";
import { Tag, ExternalLink, Search, SlidersHorizontal } from "lucide-react";
import FindMeTabs from "../components/FindMeTabs";
import api from "../lib/apiClient";
import { CatalogSectionTree, readCatalogGuestChildren, childSizes, childLane, ChildPicker } from "./LuluCatalog";
import { catalogSharedPatch, catalogSharedSnapshot, clearCatalogSharedFilters, patchSharedShopperFilters } from "../lib/sharedShopperFilters";
import { useI18n } from "../i18n";

const money = (n) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(Number(n));
const when = (iso) => (iso ? new Date(iso).toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "—");
const field = "w-full rounded-lg border border-line bg-white px-2.5 py-2 text-sm text-ink focus:ring-2 focus:ring-brand focus:outline-none";
const OCCASIONS = { weekday: "Weekday", school: "School", shabbos: "Shabbos", yom_tov: "Yom Tov", wedding_formal: "Wedding / Formal", family_photos: "Family Photos", pajamas: "Pajamas", at_home: "At home", layering: "Layering" };

function hslToHex(h, s, l) {
  h = ((h % 360) + 360) % 360; s /= 100; l /= 100;
  const k = (n) => (n + h / 30) % 12;
  const a = s * Math.min(l, 1 - l);
  const f = (n) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return "#" + [f(0), f(8), f(4)].map((v) => Math.round(v * 255).toString(16).padStart(2, "0")).join("");
}
function hexToHsl(hex) {
  const n = parseInt(String(hex || "").replace("#", ""), 16);
  if (!Number.isFinite(n)) return { h: 0, s: 0, l: 0 };
  const r = ((n >> 16) & 255) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b);
  const l = (mx + mn) / 2, d = mx - mn;
  const s = d === 0 ? 0 : d / (1 - Math.abs(2 * l - 1));
  let h = 0;
  if (d) {
    if (mx === r) h = 60 * (((g - b) / d) % 6);
    else if (mx === g) h = 60 * ((b - r) / d + 2);
    else h = 60 * ((r - g) / d + 4);
  }
  return { h: (h + 360) % 360, s, l };
}
function hexLerp(a, b, t) {
  const parse = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const [ar, ag, ab] = parse(a), [br, bg, bb] = parse(b);
  return "#" + [ar + (br - ar) * t, ag + (bg - ag) * t, ab + (bb - ab) * t].map((v) => Math.round(v).toString(16).padStart(2, "0")).join("");
}
const NEUTRAL_STOPS = [[360, "#a04a38"], [375, "#7b4a2e"], [385, "#6f4127"], [410, "#14284f"], [425, "#050505"], [450, "#9a9a9a"], [475, "#f4ead7"], [499, "#ffffff"]];
function neutralColorForPosition(position) {
  if (position <= NEUTRAL_STOPS[0][0]) return NEUTRAL_STOPS[0][1];
  for (let i = 1; i < NEUTRAL_STOPS.length; i++) {
    const [pos, color] = NEUTRAL_STOPS[i];
    if (position <= pos) {
      const [prevPos, prevColor] = NEUTRAL_STOPS[i - 1];
      return hexLerp(prevColor, color, (position - prevPos) / (pos - prevPos));
    }
  }
  return NEUTRAL_STOPS[NEUTRAL_STOPS.length - 1][1];
}
function baseColorForPosition(position) { return position < 360 ? hslToHex(position, 78, 52) : neutralColorForPosition(position); }
function shadeFor(position, tone) {
  const base = baseColorForPosition(position);
  const { h, s, l } = hexToHsl(base);
  const targetLightness = tone <= 50 ? Math.max(0.035, l * Math.pow(tone / 50, 0.85)) : l + (0.965 - l) * Math.pow((tone - 50) / 50, 0.85);
  const edge = Math.min(tone, 100 - tone);
  const edgeFactor = edge < 12 ? edge / 12 : 1;
  return hslToHex(h, Math.max(0, s * edgeFactor * 100), targetLightness * 100);
}
const FIRST_COLOR_GRADIENT = "linear-gradient(90deg,hsl(0 85% 52%) 0%,hsl(35 90% 50%) 7%,hsl(60 85% 48%) 12%,hsl(135 65% 38%) 27%,hsl(205 80% 48%) 41%,hsl(250 65% 48%) 50%,hsl(300 70% 50%) 60%,hsl(345 85% 55%) 69%,hsl(359 85% 52%) 71.8%,#a04a38 72.1%,#7b4a2e 75.2%,#6f4127 77.2%,#14284f 82.2%,#050505 85.2%,#9a9a9a 90.2%,#f4ead7 95.2%,#ffffff 100%)";
function colorChoice(x) {
  const parts = String(x || "").split(":");
  return parts.length === 2 ? { role: parts[0], color: parts[1] } : { role: "main", color: parts[0] };
}
function describeShade(hex) {
  const { h, s, l } = hexToHsl(hex);
  if (l <= 0.09) return "black";
  if (l >= 0.93) return "white";
  if (s < 0.12) return "gray";
  let family = "purple";
  if (h < 13 || h >= 345) family = l < 0.32 ? "burgundy" : "red";
  else if (h < 28) family = l < 0.48 ? "brown" : "orange";
  else if (h < 48) family = l < 0.48 ? "olive" : "yellow";
  else if (h < 155) family = "green";
  else if (h < 255) family = l < 0.42 ? "navy" : "blue";
  else if (h < 292) family = "purple";
  else family = "pink";
  return `${l < 0.34 ? "deep " : l > 0.7 ? "light " : ""}${family}`;
}
function RainbowColorPicker({ value, onChange }) {
  const { t } = useI18n();
  const selected = (value || "").split(",").filter(Boolean);
  const [hue, setHue] = useState(486);
  const [tone, setTone] = useState(62);
  const [role, setRole] = useState("main");
  const color = shadeFor(hue, tone);
  const label = describeShade(color);
  const hasColor = (name) => selected.some((x) => String(colorChoice(x).color).toLowerCase() === String(name).toLowerCase());
  const add = () => {
    if (hasColor(color) || selected.length >= 3) return;
    const nextRole = selected.length === 0 ? "main" : role;
    let next = selected;
    if (nextRole === "main") next = next.map((x) => x.startsWith("main:") ? x.replace("main:", "accent:") : x);
    onChange([...next, `${nextRole}:${color}`].join(","));
  };
  return <fieldset className="rounded-xl border border-line bg-white p-2 space-y-2" data-testid="sale-rainbow-color-picker">
    <legend className="text-xs font-semibold text-ink px-1">{t("Color rainbow")} <span className="font-normal text-ink-soft">{t("choose up to 3 · no color selected means every color is included")}</span></legend>
    <div className="space-y-2">
      <div className="flex items-center gap-3">
        <input type="range" min="0" max="499" step="1" value={hue} onChange={(e) => setHue(Number(e.target.value))} aria-label="Slide through the color rainbow and neutrals" data-testid="sale-color-rainbow-slider" className="flex-1 h-[26px] rounded-full appearance-none cursor-pointer siblingo-range-thumb bg-transparent" style={{ "--thumb-fill": baseColorForPosition(hue), background: FIRST_COLOR_GRADIENT + ", linear-gradient(rgba(82,62,72,0.28), rgba(82,62,72,0.28))", backgroundSize: "100% 6px, 100% 8px", backgroundPosition: "center, center", backgroundRepeat: "no-repeat, no-repeat", backgroundClip: "padding-box", border: "none", boxShadow: "none" }} />
        <span className="min-w-28 text-sm font-bold capitalize flex items-center gap-1.5" data-testid="sale-color-current"><span className="h-5 w-5 rounded-full border border-line inline-block shadow-inner" style={{ background: color }} />{label}</span>
      </div>
      <div className="flex justify-between gap-3 text-[10px] font-semibold text-ink-muted" aria-hidden="true"><span>{t("Rainbow")}</span></div>
      <div className="flex items-start gap-2">
        <div className="flex-1 space-y-0.5">
          <input type="range" min="0" max="100" step="1" value={tone} onChange={(e) => setTone(Number(e.target.value))} aria-label="Slide lighter or deeper" data-testid="sale-color-shade-slider" className="w-full h-[26px] rounded-full appearance-none cursor-pointer siblingo-range-thumb bg-transparent" style={{ "--thumb-fill": shadeFor(hue, tone), background: `linear-gradient(90deg,${shadeFor(hue, 0)} 0%,${shadeFor(hue, 25)} 25%,${shadeFor(hue, 50)} 50%,${shadeFor(hue, 75)} 75%,${shadeFor(hue, 100)} 100%)` + ", linear-gradient(rgba(82,62,72,0.28), rgba(82,62,72,0.28))", backgroundSize: "100% 6px, 100% 8px", backgroundPosition: "center, center", backgroundRepeat: "no-repeat, no-repeat", backgroundClip: "padding-box", border: "none", boxShadow: "none" }} />
          <div className="flex justify-between text-[10px] font-semibold text-ink-muted"><span>{t("deeper version")}</span><span>{t("lighter version")}</span></div>
        </div>
        <select value={role} onChange={(e) => setRole(e.target.value)} aria-label="Color role" data-testid="sale-color-role" className="h-9 rounded-full border border-line px-3 text-xs font-bold bg-white"><option value="main">{t("Main color")}</option><option value="accent">{t("Also in the piece")}</option></select>
        <button type="button" onClick={add} disabled={hasColor(color) || selected.length >= 3} data-testid="sale-color-add" className="min-h-9 px-3 rounded-full bg-brand text-white text-xs font-bold disabled:opacity-40">{t("Add color")}</button>
{selected.map((x) => { const c = colorChoice(x); const shown = c.color.startsWith("#") ? describeShade(c.color) : c.color; return <button type="button" key={x} onClick={() => onChange(selected.filter((y) => y !== x).join(","))} aria-label={`Remove ${c.role} ${shown}`} data-testid={`sale-color-chip-${c.role}-${String(c.color).replace(/[^a-z0-9]+/gi, "-")}`} className="min-h-9 px-3 rounded-full border border-line text-xs font-bold capitalize flex items-center gap-1.5"><span className="h-3 w-3 rounded-full border" style={{ background: c.color }} />{c.role === "main" ? "Main" : "Accent"} {shown} ×</button>; })}
      </div>
    </div>

  </fieldset>;
}

const sizeList = (v) => (v || "").split(",").map((x) => x.trim()).filter(Boolean);
function saleRows(it) {
  const sale = it.sale || {};
  const rows = (sale.matching_size_sales?.length ? sale.matching_size_sales : sale.size_sales?.length ? sale.size_sales : [{ current_price: sale.current_price, original_price: sale.original_price, discount_percent: sale.discount_percent }]);
  return rows.filter((r) => Number(r.current_price) > 0 && Number(r.original_price) > Number(r.current_price));
}
function numericRange(values, format) {
  const unique = [...new Set(values.map(Number).filter(Number.isFinite))].sort((a, b) => a - b);
  if (!unique.length) return "";
  if (unique.length === 1) return format(unique[0]);
  return `${format(unique[0])}–${format(unique[unique.length - 1])}`;
}
function percentRange(rows) {
  const unique = [...new Set(rows.map((r) => Number(r.discount_percent)).filter(Number.isFinite))].sort((a, b) => a - b);
  if (!unique.length) return "";
  if (unique.length === 1) return `${unique[0]}%`;
  return `${unique[0]}–${unique[unique.length - 1]}%`;
}
function SalePriceLine({ it }) {
  const { t } = useI18n();
  const rows = saleRows(it);
  const varied = new Set(rows.map((r) => `${r.current_price}:${r.original_price}:${r.discount_percent}`)).size > 1;
  return <>
    <p className="mt-1 text-sm text-ink" data-testid={`sale-price-${it.id}`}><b>{numericRange(rows.map((r) => r.current_price), money)}</b> <s className="text-ink-soft">{numericRange(rows.map((r) => r.original_price), money)}</s> <span className="ml-1 rounded-full bg-brand text-white px-2 py-0.5 text-xs font-bold">−{percentRange(rows)}</span></p>
    {varied && <p className="text-[11px] text-ink-soft">{t("Exact price and markdown depend on the exact size.")}</p>}
  </>;
}
function SizePicker({ options, value, onChange }) {
  const { t } = useI18n();
  const chosen = sizeList(value);
  const [open, setOpen] = useState(false);
  const toggle = (sz) => onChange((chosen.includes(sz) ? chosen.filter((x) => x !== sz) : [...chosen, sz]).join(","));
  const visible = open ? options : options.filter((sz, index) => index < 12 || chosen.includes(sz));
  if (!options.length) return null;
  return <fieldset className="space-y-1.5" data-testid="sale-size-picker">
    <legend className="text-xs font-semibold text-ink">{t("Sale sizes")} <span className="font-normal text-ink-soft">· choose one or more{chosen.length ? ` · ${chosen.length} selected` : ""}</span></legend>
    <div className="flex flex-wrap gap-1.5">
      {visible.map((sz) => { const on = chosen.includes(sz); return <button type="button" key={sz} onClick={() => toggle(sz)} aria-pressed={on} data-testid={`sale-size-chip-${sz.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}`} className={`min-h-9 px-3 rounded-full border text-xs font-bold transition-colors ${on ? "bg-brand text-white border-brand" : "bg-white border-line text-ink hover:border-brand/40"}`}>{sz}</button>; })}
      {options.length > 12 && <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} data-testid="sale-size-picker-more" className="min-h-9 px-3 rounded-full text-xs font-bold text-brand underline">{open ? "Fewer sizes" : `All ${options.length} sizes`}</button>}
      {chosen.length > 0 && <button type="button" onClick={() => onChange("")} data-testid="sale-size-picker-clear" className="min-h-9 px-2 text-xs underline text-ink-soft">{t("Clear sizes")}</button>}
    </div>
  </fieldset>;
}

function SaleCard({ it }) {
  return <li className="rounded-2xl border border-line bg-white p-3 flex flex-col min-w-0" data-testid={`sale-card-${it.id}`}>
    {it.image_url && <img src={it.image_url} alt={it.title} loading="lazy" className="h-44 w-full object-contain rounded-xl bg-[#fafafa]" />}
    <p className="mt-2 text-xs text-ink-soft truncate">{it.retailer}{it.category ? ` · ${it.category}` : ""}</p>
    <p className="font-bold text-ink text-sm leading-snug" data-testid={`sale-title-${it.id}`}>{it.title}</p>
    <SalePriceLine it={it} />
    {it.sale.sizes?.length > 0 && <p className="text-xs text-ink-soft" data-testid={`sale-sizes-${it.id}`}>Sale sizes in stock: {it.sale.sizes.join(", ")}</p>}
    <p className="text-[11px] text-ink-soft mt-1">Verified {when(it.checked_at)} · {it.sale.verified === "store_live_check" ? "store price check" : "official partner catalog"}</p>
    <a href={it.url} target="_blank" rel="noopener noreferrer sponsored nofollow" className="mt-auto pt-3 inline-flex items-center gap-1.5 text-sm font-bold text-brand underline" data-testid={`sale-open-${it.id}`}>Open at {it.retailer} <ExternalLink size={14} aria-hidden="true" /></a>
  </li>;
}

const blank = { q: "", occasion: "", department: "", category: "", season: "", lane: "", section_world: "", subcategory: "", store: "", size: "", in_stock: false, max_price: "", sort: "percent", colors: "", compare: false, child: "" };
const filterValueLabel = (v) => OCCASIONS[v] || String(v || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

export default function BrowseSales() {
  const { t } = useI18n();
  const [d, setD] = useState(null);
  const [filters, setFilters] = useState(() => ({ ...blank, ...catalogSharedPatch(undefined, "sale") }));
  const [guestChildren] = useState(() => readCatalogGuestChildren());
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(true);
  const [showFilters, setShowFilters] = useState(true);
  const [page, setPage] = useState(1);
  const update = (key, value) => { setPage(1); setFilters((f) => ({ ...f, [key]: value })); };

  useEffect(() => { patchSharedShopperFilters(catalogSharedSnapshot(filters)); }, [filters]);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setErr("");
    api.get("/on-sale/browse", { params: { ...filters, page, limit: 48 }, signal: controller.signal })
      .then(({ data }) => setD(data))
      .catch((e) => { if (e.code !== "ERR_CANCELED") setErr("Could not load verified sales right now."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [filters, page]);

  const facets = d?.facets || { occasions: [], departments: [], categories: [], seasons: [], stores: [], sizes: [], section_tree: [] };
  const selectRow = [["occasion", "Occasion", facets.occasions], ["department", "Shopping for", facets.departments], ["category", "Clothing", facets.categories], ["season", "Season", facets.seasons], ["store", "Store", facets.stores]];
  return (
    <div className="max-w-6xl mx-auto px-4 py-6 sm:py-10" data-testid="browse-sales-page">
      <FindMeTabs />
      <div className="mt-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-heading font-extrabold text-3xl sm:text-4xl text-ink flex items-center gap-2"><Tag size={26} className="text-brand" aria-hidden="true" /> On sale now</h1>
          <p className="mt-2 text-sm text-ink-soft max-w-2xl" data-testid="browse-sales-intro">Only markdowns the store itself shows right now — regular price, sale price and the exact sizes it applies to. Nothing estimated, nothing from old lists. Free for everyone.</p>
        </div>
        <button type="button" onClick={() => setShowFilters((v) => !v)} aria-expanded={showFilters} data-testid="browse-sales-toggle-filters" className="h-11 px-5 rounded-full border-2 border-line bg-white font-bold text-sm flex items-center gap-2 hover:border-brand/30 transition-all"><SlidersHorizontal size={16} /> {showFilters ? "Hide filters" : "Show filters"}</button>
      </div>

      {showFilters && <section className="mt-5 rounded-3xl border border-line bg-white p-3 sm:p-4 space-y-3" data-testid="browse-sales-filters">
        <CatalogSectionTree tree={facets.section_tree || []} selected={filters} onSelect={(patch) => { setFilters((f) => ({ ...f, ...patch, department: "" })); setPage(1); }} />
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-52 flex-1"><Search size={17} className="absolute left-3 top-3 text-ink-soft" /><input aria-label="Search sales" placeholder="Search a sale, store or clothing type" value={filters.q} onChange={(e) => update("q", e.target.value)} data-testid="browse-sales-search" className={`${field} pl-9`} /></div>
          <ChildPicker children={guestChildren} value={filters.child || ""} onChange={(id) => {
            const child = guestChildren.find((c) => c.id === id);
            if (!child) { setFilters((f) => ({ ...f, child: "" })); setPage(1); return; }
            const sizes = childSizes(child);
            setFilters((f) => ({ ...f, child: id, size: sizes.join(","), lane: childLane(child) || f.lane, section_world: "", subcategory: "" }));
            setPage(1);
          }} />
        </div>
        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-2">
          {selectRow.map(([key, label, values]) => { const publicValues = key === "occasion" ? (values || []).filter((v) => v !== "family_photos") : values; return <label key={key} className="text-xs font-semibold text-ink">{label}<select value={filters[key]} onChange={(e) => update(key, e.target.value)} data-testid={`sale-filter-${key}`} className={`${field} mt-1`}><option value="">All</option>{filters[key] && !publicValues.includes(filters[key]) && <option value={filters[key]}>{filterValueLabel(filters[key])}</option>}{publicValues.map((v) => <option key={v} value={v}>{filterValueLabel(v)}</option>)}</select></label>; })}
          <label className="text-xs font-semibold text-ink">Max price ($)<input className={`${field} mt-1`} inputMode="decimal" value={filters.max_price} placeholder="Any" onChange={(e) => update("max_price", e.target.value)} data-testid="sale-filter-max-price" /></label>
          <label className="text-xs font-semibold text-ink">{t("Sort by")}<select className={`${field} mt-1`} value={filters.sort} onChange={(e) => update("sort", e.target.value)} data-testid="browse-sales-sort"><option value="percent">{t("Biggest markdown")}</option><option value="price">{t("Lowest price")}</option><option value="price_desc">{t("Highest price")}</option><option value="name">{t("Name")}</option></select></label>
        </div>
        <RainbowColorPicker value={filters.colors} onChange={(v) => update("colors", v)} />
        <SizePicker options={facets.sizes || []} value={filters.size} onChange={(v) => update("size", v)} />
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          <label className="flex items-center gap-2 min-h-9 text-sm font-semibold text-ink" data-testid="sale-filter-in-stock"><input type="checkbox" checked={filters.in_stock} onChange={(e) => update("in_stock", e.target.checked)} />{t("Only sizes marked available")}</label>
          <label className="flex items-center gap-2 min-h-9 text-sm font-semibold text-ink" data-testid="sale-filter-compare"><input type="checkbox" checked={filters.compare} onChange={(e) => update("compare", e.target.checked)} />{t("Compare cheapest vs biggest bargain")}</label>
          <p className="text-xs text-ink-soft">{t("No filter or color selected means all verified sale items are shown.")}</p>
          <button type="button" onClick={() => { clearCatalogSharedFilters(); setFilters(blank); setPage(1); }} data-testid="browse-sales-clear-filters" className="min-h-9 px-2 underline text-sm text-ink">{t("Clear filters")}</button>
        </div>
      </section>}

      {err && <p className="mt-6 text-sm text-red-700" data-testid="browse-sales-error">{err}</p>}
      {loading && !err && <p className="mt-6 text-sm text-ink-soft" data-testid="browse-sales-loading">Checking current store prices…</p>}
      {d && !loading && (
        <>
          <ul className="mt-4 flex flex-wrap gap-2 text-xs text-ink-soft" data-testid="browse-sales-sources">
            {d.sources.map((s) => <li key={s.merchant} className="rounded-full border border-line bg-white px-3 py-1" data-testid={`browse-sales-source-${s.merchant.replace(/\W+/g, "-").toLowerCase()}`}><b className="text-ink">{s.merchant}</b> · {s.method}{s.total != null ? ` · ${s.checked}/${s.total} styles checked` : ` · ${s.checked} on sale`}{s.refreshing ? " · check running" : ""} · last {when(s.last_refresh)}</li>)}
          </ul>
          <p className="mt-4 text-sm font-semibold text-ink-soft" data-testid="browse-sales-count">{Number(d.count).toLocaleString()} verified {d.count === 1 ? "sale" : "sales"}{d.pages > 1 ? ` · page ${d.page} of ${d.pages}` : ""}</p>
          {d.count === 0 && d.color_split?.length >= 2 && d.color_split.some((lane) => lane.total > 0) ? (
            <section className="mt-4 rounded-3xl border border-line bg-white p-3 sm:p-4" data-testid="browse-sales-color-split">
              <p className="text-sm font-bold text-ink">No exact sale pieces combine those colors under the current filters. Showing each color separately so you can compare them side by side.</p>
              <div className="mt-3 grid gap-4 lg:grid-cols-2">
                {d.color_split.map((lane) => { const label = lane.color?.startsWith("#") ? describeShade(lane.color) : lane.color; return <section key={`${lane.role}-${lane.color}`} className="rounded-2xl border border-line bg-cream/45 p-2.5" data-testid={`browse-sales-color-split-${String(lane.color).replace(/[^a-z0-9]+/gi, "-")}`}>
                  <div className="flex items-center justify-between gap-2 px-1 pb-2"><h2 className="font-heading text-lg font-black capitalize text-ink">{label} sale pieces</h2><span className="text-xs font-bold text-ink-soft">{lane.total} sale{lane.total === 1 ? "" : "s"}</span></div>
                  {lane.items.length ? <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">{lane.items.map((it) => <SaleCard key={`${lane.color}-${it.retailer}-${it.id}`} it={it} />)}</ul> : <p className="rounded-xl bg-white p-4 text-sm text-ink-soft">No {label} sale pieces match the other filters.</p>}
                </section>; })}
              </div>
            </section>
          ) : d.count === 0 && <p className="mt-3 rounded-2xl border border-line bg-white p-6 text-sm text-ink" data-testid="browse-sales-empty">{d.empty_reason}</p>}
          {filters.compare && d.comparison ? (
            <section className="mt-4 rounded-3xl border border-line bg-white p-3 sm:p-4" data-testid="browse-sales-bargain-comparison">
              <p className="text-sm font-bold text-ink">Two different truths side by side: lowest sale price on one side, strongest markdown percentage on the other.</p>
              <div className="mt-3 grid gap-4 lg:grid-cols-2">
                <section className="rounded-2xl border border-line bg-cream/45 p-2.5" data-testid="comparison-cheapest-panel">
                  <div className="flex flex-col gap-1 px-1 pb-3 sm:flex-row sm:items-center sm:justify-between"><h2 className="font-heading text-lg font-black text-ink">{t("Cheapest sale prices")}</h2><span className="text-xs font-bold text-ink-soft">{t("lowest current price first")}</span></div>
                  <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">{d.comparison.cheapest.map((it) => <SaleCard key={`cheap-${it.retailer}-${it.id}`} it={it} />)}</ul>
                </section>
                <section className="rounded-2xl border border-line bg-cream/45 p-2.5" data-testid="comparison-bargain-panel">
                  <div className="flex flex-col gap-1 px-1 pb-3 sm:flex-row sm:items-center sm:justify-between"><h2 className="font-heading text-lg font-black text-ink">{t("Biggest bargains")}</h2><span className="text-xs font-bold text-ink-soft">{t("highest markdown percent first")}</span></div>
                  <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">{d.comparison.biggest_bargain.map((it) => <SaleCard key={`bargain-${it.retailer}-${it.id}`} it={it} />)}</ul>
                </section>
              </div>
            </section>
          ) : (
            <ul className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3" data-testid="browse-sales-grid">
              {d.items.map((it) => <SaleCard key={`${it.retailer}-${it.id}`} it={it} />)}
            </ul>
          )}
          {d.pages > 1 && (
            <nav className="mt-6 flex items-center justify-center gap-3" aria-label="Sale pages" data-testid="browse-sales-pagination">
              <button type="button" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))} data-testid="browse-sales-prev" className="min-h-10 px-4 rounded-full border border-line bg-white text-sm font-bold disabled:opacity-40">{t("Previous")}</button>
              <span className="text-sm font-semibold text-ink-soft" data-testid="browse-sales-page-label">Page {d.page} of {d.pages}</span>
              <button type="button" disabled={page >= d.pages} onClick={() => setPage((p) => Math.min(d.pages, p + 1))} data-testid="browse-sales-next" className="min-h-10 px-4 rounded-full border border-line bg-white text-sm font-bold disabled:opacity-40">{t("Next")}</button>
            </nav>
          )}
        </>
      )}
    </div>
  );
}
