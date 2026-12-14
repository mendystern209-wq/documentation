import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Search, RefreshCw, Ruler, ShoppingBag, Check, Users, ArrowRight, X, ExternalLink, ChevronDown, ChevronRight } from "lucide-react";
import api, { API } from "../lib/apiClient";
import LuluFamilyLook, {loadFamilyLook, saveFamilyLook} from "./LuluFamilyLook";
import FindMeTabs from "../components/FindMeTabs";
import { ListingBuilderTray, AccessoriesPanel, useBuilder } from "../components/ListingBuilderTray";
import { addItem, itemFromCatalog } from "../lib/listingBuilder";
import { OutfitComposition } from "../components/OutfitComposition";
import { catalogSharedPatch, catalogSharedSnapshot, clearCatalogSharedFilters, patchSharedShopperFilters } from "../lib/sharedShopperFilters";
import { useI18n } from "../i18n";

const OCCASIONS = { weekday: "Weekday", school: "School", shabbos: "Shabbos", yom_tov: "Yom Tov", at_home: "At home", layering: "Layering" };
const dollars = n => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(Number(n));

function sizeSearchFromAnchor(size) {
  const raw = String(size || "").trim();
  if (!raw.includes("/")) return raw;
  const parts = raw.split("/").map((part) => part.trim()).filter(Boolean);
  const unit = (parts[parts.length - 1].match(/(?:m|y|t)$/i) || [""])[0];
  return parts.map((part, index) => (unit && index < parts.length - 1 && /^\d+(?:\.5)?$/.test(part) ? `${part}${unit}` : part)).join(",");
}

function mainColorEvidence(product) {
  const pixels = product?.color_details?.pixels || [];
  const main = pixels.find((pixel) => pixel.role === "main") || [...pixels].sort((a, b) => Number(b.share || 0) - Number(a.share || 0))[0];
  return main?.family || product?.color || (product?.colors || [])[0] || "";
}
const field = "w-full rounded-lg border border-line bg-white px-2.5 py-2 text-sm text-ink focus:ring-2 focus:ring-brand focus:outline-none";
const CATALOG_FILTER_DEFAULTS = { q: "", occasion: "", department: "", category: "", season: "", lane: "", section_world: "", subcategory: "", store: "", size: "", in_stock: false, max_price: "", sort: "featured", colors: "", compare: false, child: "" };
const filterValueLabel = (v) => OCCASIONS[v] || String(v || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
const compactField = "w-full rounded-lg border border-line bg-white px-2 py-1.5 text-sm text-ink focus:ring-2 focus:ring-brand focus:outline-none";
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
  const l = (mx + mn) / 2;
  const d = mx - mn;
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

const NEUTRAL_STOPS = [
  [360, "#a04a38"], [375, "#7b4a2e"], [385, "#6f4127"], [410, "#14284f"],
  [425, "#050505"], [450, "#9a9a9a"], [475, "#f4ead7"], [499, "#ffffff"],
];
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
function baseColorForPosition(position) {
  if (position < 360) return hslToHex(position, 78, 52);
  return neutralColorForPosition(position);
}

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
  else if (h < 205) family = l < 0.42 ? "navy" : "blue";
  else if (h < 255) family = l < 0.42 ? "navy" : "blue";
  else if (h < 292) family = "purple";
  else family = "pink";
  return `${l < 0.34 ? "deep " : l > 0.7 ? "light " : ""}${family}`;
}

const FAMILY_HEX = { red: "#e11d48", orange: "#f97316", yellow: "#eab308", green: "#16a34a", blue: "#3b82f6", navy: "#16264e", purple: "#8b5cf6", pink: "#ec4899", cream: "#f5e7c6", beige: "#d6c2a0", white: "#ffffff", gray: "#9ca3af", black: "#111827", brown: "#92400e" };

function RainbowColorPicker({ value, onChange }) {
  const { t } = useI18n();
  const selected = (value || "").split(",").filter(Boolean);
  const [hue, setHue] = useState(486);
  const [tone, setTone] = useState(62);
  const [role, setRole] = useState("any");
  const color = shadeFor(hue, tone);
  const label = describeShade(color);
  const hasColor = (name) => selected.some((x) => String(colorChoice(x).color).toLowerCase() === String(name).toLowerCase());
  const add = () => {
    if (hasColor(color) || selected.length >= 3) return;
    const nextRole = role;
    let next = selected;
    if (nextRole === "main") next = next.map((x) => x.startsWith("main:") ? x.replace("main:", "accent:") : x);
    onChange([...next, `${nextRole}:${color}`].join(","));
  };
  const chipLabel = (hex) => hex.startsWith("#") ? describeShade(hex) : hex;
  return <fieldset className="rounded-xl border border-line bg-white p-2 space-y-2" data-testid="rainbow-color-picker">
    <legend className="text-xs font-semibold text-ink px-1">{t("Color rainbow")} <span className="font-normal text-ink-soft">{t("first choose any color or neutral, then slide the same color deeper or lighter · choose up to 3")}</span></legend>
    <div className="space-y-2">
      <div className="flex items-center gap-3">
        <input type="range" min="0" max="499" step="1" value={hue} onChange={(e) => setHue(Number(e.target.value))} aria-label="Slide through the color rainbow and neutrals" data-testid="color-rainbow-slider" className="flex-1 h-[26px] rounded-full appearance-none cursor-pointer siblingo-range-thumb bg-transparent" style={{ "--thumb-fill": baseColorForPosition(hue), background: FIRST_COLOR_GRADIENT + ", linear-gradient(rgba(82,62,72,0.28), rgba(82,62,72,0.28))", backgroundSize: "100% 6px, 100% 8px", backgroundPosition: "center, center", backgroundRepeat: "no-repeat, no-repeat", backgroundClip: "padding-box", border: "none", boxShadow: "none" }} />
        <span className="min-w-28 text-sm font-bold capitalize flex items-center gap-1.5" data-testid="color-current"><span className="h-5 w-5 rounded-full border border-line inline-block shadow-inner" style={{ background: color }} />{label}</span>
      </div>
      <div className="flex justify-between gap-3 text-[10px] font-semibold text-ink-muted" aria-hidden="true"><span>{t("Rainbow")}</span></div>
      <div className="flex items-start gap-2">
        <div className="flex-1 space-y-0.5">
          <input type="range" min="0" max="100" step="1" value={tone} onChange={(e) => setTone(Number(e.target.value))} aria-label="Slide lighter or deeper" data-testid="color-shade-slider" className="w-full h-[26px] rounded-full appearance-none cursor-pointer siblingo-range-thumb bg-transparent" style={{ "--thumb-fill": shadeFor(hue, tone), background: `linear-gradient(90deg,${shadeFor(hue, 0)} 0%,${shadeFor(hue, 25)} 25%,${shadeFor(hue, 50)} 50%,${shadeFor(hue, 75)} 75%,${shadeFor(hue, 100)} 100%)` + ", linear-gradient(rgba(82,62,72,0.28), rgba(82,62,72,0.28))", backgroundSize: "100% 6px, 100% 8px", backgroundPosition: "center, center", backgroundRepeat: "no-repeat, no-repeat", backgroundClip: "padding-box", border: "none", boxShadow: "none" }} />
          <div className="flex justify-between text-[10px] font-semibold text-ink-muted"><span>{t("deeper version")}</span><span>{t("lighter version")}</span></div>
        </div>
        <select value={role} onChange={(e) => setRole(e.target.value)} aria-label="Color role" data-testid="color-role" className="h-9 rounded-full border border-line px-3 text-xs font-bold bg-white"><option value="any">{t("Anywhere")}</option><option value="main">{t("Main color")}</option><option value="accent">{t("Also in the piece")}</option><option value="top">{t("In tops")}</option><option value="bottom">{t("In bottoms")}</option><option value="accessories">{t("In accessories")}</option></select>
        <button type="button" onClick={add} disabled={hasColor(color) || selected.length >= 3} data-testid="color-add" className="min-h-9 px-3 rounded-full bg-brand text-white text-xs font-bold disabled:opacity-40">{t("Add color")}</button>
{selected.map((x) => { const c = colorChoice(x); const shown = chipLabel(c.color); return <button type="button" key={x} onClick={() => onChange(selected.filter((y) => y !== x).join(","))} aria-label={`Remove ${c.role} ${shown}`} data-testid={`color-chip-${c.role}-${String(c.color).replace(/[^a-z0-9]+/gi, "-")}`} className="min-h-9 px-3 rounded-full border border-line text-xs font-bold capitalize flex items-center gap-1.5"><span className="h-3 w-3 rounded-full border" style={{ background: c.color }} />{({ any: "Anywhere", main: "Main", accent: "In piece", top: "Top", bottom: "Bottom", accessories: "Accessory" }[c.role] || c.role)} {shown} ×</button>; })}
      </div>
    </div>

  </fieldset>;
}

export const sizeList = (v) => (v || "").split(",").map((x) => x.trim()).filter(Boolean);

export function readCatalogGuestChildren() {
  try { const g = JSON.parse(localStorage.getItem("siblingo.guest_family") || "null"); if (g && Array.isArray(g.children)) return g.children; } catch { /* ignore */ }
  return [];
}

export function childSizes(child) {
  const out = [];
  for (const entry of child?.brand_sizes || []) { const sz = String(entry?.size || "").trim(); if (sz && !out.includes(sz)) out.push(sz); }
  const note = String(child?.size_note || "").trim();
  if (note && !out.includes(note)) out.push(note);
  return out;
}

export function childLane(child) {
  const type = String(child?.type || "");
  if (type.startsWith("baby")) return "Baby";
  if (type.startsWith("teen")) return "Teens";
  if (type === "girl") return "Girls";
  if (type === "boy") return "Boys";
  return "";
}

export function ChildPicker({ children, value, onChange }) {
  const { t } = useI18n();
  if (!children.length) return null;
  return <label className="flex min-w-44 items-center gap-2 text-xs font-semibold text-ink" data-testid="catalog-child-picker">
    <span className="shrink-0">{t("Child")}</span>
    <select value={value} onChange={(e) => onChange(e.target.value)} className={`${field} min-w-0 flex-1`} aria-label={t("Shop for a specific child")}>
      <option value="">{t("Anyone")}</option>
      {children.map((c) => <option key={c.id} value={c.id}>{c.nickname || c.type}</option>)}
    </select>
  </label>;
}
const COPY_TRAY_KEY = "siblingo-listing-copy-tray-v1";
function loadCopyTray() {
  try { const raw = JSON.parse(localStorage.getItem(COPY_TRAY_KEY) || "[]"); return Array.isArray(raw) ? raw.filter((x) => x?.key && x?.product?.canonical_url && x?.variant) : []; } catch { return []; }
}
function copyTrayProduct(product, variant) {
  return { handle: product.handle, title: product.title, retailer: product.retailer, canonical_url: product.canonical_url, image_url: product.image_url, category: product.category, merchant_category: product.merchant_category || "", clothing_type: product.clothing_type || "", departments: product.departments || [], gender: product.gender || "", color: product.color || "", colors: product.colors || [], color_details: product.color_details || null, external_partner: Boolean(product.external_partner), affiliate_url: product.affiliate_url || "", affiliate_url_by_size: product.affiliate_url_by_size || null, variants: [variant] };
}


// Multi-select exact merchant sizes (ORed). No conversion between brands or labels — only sizes the catalog actually lists.
export function SizePicker({ options, value, onChange }) {
  const { t } = useI18n();
  const chosen = sizeList(value);
  const [open, setOpen] = useState(false);
  const toggle = (sz) => onChange((chosen.includes(sz) ? chosen.filter((x) => x !== sz) : [...chosen, sz]).join(","));
  const visible = open ? options : options.slice(0, 14);
  return (
    <fieldset className="space-y-1.5" data-testid="catalog-size-picker">
      <legend className="text-xs font-semibold text-ink">{t("Sizes")} <span className="font-normal text-ink-soft">· choose one or more{chosen.length ? ` · ${chosen.length} selected` : ""}</span></legend>
      <div className="flex flex-wrap gap-1.5">
        {visible.map((sz) => { const on = chosen.includes(sz); return (
          <button type="button" key={sz} onClick={() => toggle(sz)} aria-pressed={on} data-testid={`size-chip-${sz.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}`} className={`min-h-9 px-3 rounded-full border text-xs font-bold transition-colors ${on ? "bg-brand text-white border-brand" : "bg-white border-line text-ink hover:border-brand/40"}`}>{sz}</button>
        ); })}
        {options.length > 14 && <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} data-testid="size-picker-more" className="min-h-9 px-3 rounded-full text-xs font-bold text-brand underline">{open ? "Fewer sizes" : `All ${options.length} sizes`}</button>}
        {chosen.length > 0 && <button type="button" onClick={() => onChange("")} data-testid="size-picker-clear" className="min-h-9 px-2 text-xs underline text-ink-soft">{t("Clear sizes")}</button>}
      </div>
    </fieldset>
  );
}

const HERO_CATEGORIES = ["Dresses", "Sets", "One pieces"];
const TOP_CATEGORIES = ["Tops", "Sweaters", "Jumpers"];
const BOTTOM_CATEGORIES = ["Skirts", "Pants"];
const LAYER_CATEGORIES = ["Cardigans", "Outerwear", "Blazers", "Vests", "Sweaters"];

function colorFamilyWords(hex) {
  const family = describeShade(hex).split(" ").pop();
  return {
    black: ["black"], white: ["white"], gray: ["gray", "grey", "silver"], brown: ["brown", "tan"], navy: ["navy"], blue: ["blue", "navy"],
    red: ["red", "burgundy", "maroon"], burgundy: ["burgundy", "maroon", "red"], pink: ["pink", "blush", "rose"], green: ["green", "olive", "sage"],
    yellow: ["yellow", "gold", "mustard"], orange: ["orange", "rust"], purple: ["purple", "lavender", "lilac", "plum"], olive: ["olive", "green"],
  }[family] || [family];
}

function textMatchesColor(product, hex) {
  const text = [product.name, product.title, product.color, ...(product.colors || [])].filter(Boolean).join(" ").toLowerCase();
  return colorFamilyWords(hex).some((word) => new RegExp(`\\b${word}\\b`, "i").test(text));
}

function normSize(value) {
  return String(value || "").toLowerCase().replace(/\s+/g, "");
}

function chooseCatalogVariant(product, preferredSizes) {
  const variants = product.variants || [];
  const available = variants.filter((v) => v.available === true);
  const pool = available.length ? available : variants;
  for (const wanted of preferredSizes) {
    const hit = pool.find((v) => normSize(v.size) === normSize(wanted));
    if (hit) return hit;
  }
  return pool[0] || null;
}

function chooseAccessorySize(product, preferredSizes) {
  const sizes = product.sizes || [];
  for (const wanted of preferredSizes) {
    const hit = sizes.find((s) => normSize(s) === normSize(wanted));
    if (hit) return hit;
  }
  return sizes.length === 1 && /one size/i.test(sizes[0]) ? "" : sizes[0] || "";
}

function buildColorProposal(products, accessories, accentHex, department, preferredSizes) {
  const scored = [...products].sort((a, b) => {
    const ad = department && (a.departments || []).includes(department) ? 0 : 1;
    const bd = department && (b.departments || []).includes(department) ? 0 : 1;
    return ad - bd || String(a.title).localeCompare(String(b.title));
  });
  const used = new Set();
  const pick = (categories) => {
    const hit = scored.find((product) => categories.includes(product.category) && !used.has(product.handle));
    if (hit) used.add(hit.handle);
    return hit;
  };
  const pieces = [];
  const hero = pick(HERO_CATEGORIES);
  if (hero) pieces.push({ key: "hero", label: "Main outfit piece", product: hero, kind: "clothing", source: "catalog" });
  else {
    const top = pick(TOP_CATEGORIES);
    const bottom = pick(BOTTOM_CATEGORIES);
    if (top) pieces.push({ key: "top", label: "Main top", product: top, kind: "clothing", source: "catalog" });
    if (bottom) pieces.push({ key: "bottom", label: "Matching bottom", product: bottom, kind: "clothing", source: "catalog" });
  }
  const layer = pick(LAYER_CATEGORIES);
  if (layer) pieces.push({ key: "layer", label: "Layer", product: layer, kind: "clothing", source: "catalog" });

  const matchingAccessories = accessories.filter((item) => item.in_stock !== false && textMatchesColor(item, accentHex));
  const categoryRank = { accessories: 0, hair: 0, socks: 1, footwear: 2 };
  const chosenCategories = new Set();
  for (const item of [...matchingAccessories].sort((a, b) => (categoryRank[a.category] ?? 5) - (categoryRank[b.category] ?? 5) || String(a.name).localeCompare(String(b.name)))) {
    const cat = item.category || "other";
    if (chosenCategories.has(cat) || pieces.filter((p) => p.source === "accessory").length >= 3) continue;
    chosenCategories.add(cat);
    pieces.push({ key: `accessory-${item.id}`, label: cat === "footwear" ? "Shoes / shoe socks" : cat === "socks" ? "Socks / tights" : "Finishing accessory", product: item, kind: "accessory", source: "accessory" });
  }
  const choices = {};
  for (const piece of pieces) {
    choices[piece.key] = piece.source === "catalog" ? chooseCatalogVariant(piece.product, preferredSizes)?.id || "" : chooseAccessorySize(piece.product, preferredSizes);
  }
  return { pieces, choices, accessoryMatches: matchingAccessories.length };
}

function ColorCoordinationModal({ mainColor, accentColor, preferredSizes, department, onClose, onAdd }) {
  const { t } = useI18n();
  const [state, setState] = useState({ loading: true, pieces: [], choices: {}, error: "", accessoryMatches: 0 });
  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      api.get("/lulu/catalog", { params: { colors: `main:${mainColor}`, limit: 48, in_stock: true, sort: "featured" }, signal: controller.signal }),
      api.get("/builder/accessories", { signal: controller.signal }),
    ]).then(([clothing, finishing]) => {
      const result = buildColorProposal(clothing.data.products || [], finishing.data.items || [], accentColor, department, preferredSizes);
      setState({ loading: false, error: "", accessoryMatches: result.accessoryMatches, pieces: result.pieces, choices: result.choices });
    }).catch(() => { if (!controller.signal.aborted) setState({ loading: false, pieces: [], choices: {}, accessoryMatches: 0, error: "The coordination builder could not load. Please try again." }); });
    return () => controller.abort();
  }, [mainColor, accentColor, department, JSON.stringify(preferredSizes)]);
  const setChoice = (key, value) => setState((cur) => ({ ...cur, choices: { ...cur.choices, [key]: value } }));
  const removePiece = (key) => setState((cur) => ({ ...cur, pieces: cur.pieces.filter((piece) => piece.key !== key) }));
  const readyPieces = state.pieces.filter((piece) => piece.source === "accessory" ? state.choices[piece.key] !== undefined : state.choices[piece.key]);
  const mainLabel = describeShade(mainColor);
  const accentLabel = describeShade(accentColor);
  return <div className="fixed inset-0 z-[82] flex items-center justify-center bg-ink/45 p-3" role="dialog" aria-modal="true" aria-label="Create color coordination" data-testid="color-coordination-modal" onClick={onClose}>
    <div className="max-h-[92vh] w-full max-w-4xl overflow-y-auto rounded-3xl bg-white shadow-lift" onClick={(e) => e.stopPropagation()}>
      <div className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-line bg-white/95 px-5 py-3 backdrop-blur">
        <div><p className="text-xs font-black uppercase tracking-wider text-brand">{t("Color coordination")}</p><h2 className="font-heading text-xl font-black text-ink capitalize">{state.loading || state.accessoryMatches > 0 ? `${mainLabel} outfit · ${accentLabel} finishing pieces` : `${mainLabel} outfit`}</h2></div>
        <button type="button" onClick={onClose} aria-label="Close color coordination" className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-line bg-white text-ink"><X size={19} /></button>
      </div>
      <div className="space-y-4 p-5">
        <p className="rounded-2xl bg-cream/70 p-3 text-sm text-ink-soft">Siblingo combines exact catalog pieces using the first color for clothing and the second color for approved finishing pieces. Review the exact sizes before adding it to your styling studio draft.</p>
        {state.loading && <p className="text-sm text-ink-soft">Creating a coordination from the live catalog…</p>}
        {state.error && <p role="alert" className="rounded-xl bg-red-50 p-3 text-sm text-red-700">{state.error}</p>}
        {!state.loading && !state.error && state.pieces.length === 0 && <p className="rounded-xl bg-cream p-4 text-sm text-ink-soft" data-testid="coordination-empty">No exact in-stock clothing matched this color combination closely enough. Try another shade or add pieces manually.</p>}
        {!state.loading && state.pieces.length > 0 && <div className="grid gap-3 md:grid-cols-2" data-testid="coordination-pieces">
          {state.pieces.map((piece) => { const product = piece.product; const choice = state.choices[piece.key]; const variant = piece.source === "catalog" ? (product.variants || []).find((v) => v.id === choice) : null; const price = piece.source === "catalog" ? variant?.price ?? product.matching_price ?? product.price : product.price; return (
            <article key={piece.key} className="rounded-2xl border border-line bg-white p-3" data-testid={`coordination-piece-${piece.key}`}>
              <div className="flex gap-3">
                <img src={product.image_url} alt={product.title || product.name} className="h-24 w-20 rounded-xl bg-[#fafafa] object-contain" />
                <div className="min-w-0 flex-1">
                  <p className="text-[11px] font-black uppercase tracking-wide text-brand">{piece.label}</p>
                  <h3 className="line-clamp-2 text-sm font-bold text-ink">{product.title || product.name}</h3>
                  <p className="mt-1 text-xs text-ink-soft">{product.retailer}{price != null ? ` · ${dollars(price)}` : ""}</p>
                </div>
                <button type="button" onClick={() => removePiece(piece.key)} aria-label={`Remove ${product.title || product.name}`} className="h-8 w-8 rounded-full border border-line text-ink-muted"><X size={14} className="mx-auto" /></button>
              </div>
              {piece.source === "catalog" ? <label className="mt-2 block text-xs font-bold text-ink-soft">{t("Exact merchant size")}<select value={choice || ""} onChange={(e) => setChoice(piece.key, e.target.value)} data-testid={`coordination-size-${piece.key}`} className="mt-1 h-10 w-full rounded-xl border border-line bg-white px-3 text-sm text-ink"><option value="">{t("Choose exact size")}</option>{(product.variants || []).map((v) => <option key={v.id} value={v.id} disabled={v.available === false}>{v.size} · {dollars(v.price)}{v.available === false ? " · not available" : ""}</option>)}</select></label>
              : (product.sizes || []).length > 1 ? <label className="mt-2 block text-xs font-bold text-ink-soft">{t("Exact merchant size")}<select value={choice || ""} onChange={(e) => setChoice(piece.key, e.target.value)} data-testid={`coordination-size-${piece.key}`} className="mt-1 h-10 w-full rounded-xl border border-line bg-white px-3 text-sm text-ink"><option value="">{t("Choose exact size")}</option>{product.sizes.map((size) => <option key={size} value={size}>{size}</option>)}</select></label> : <p className="mt-2 text-xs font-semibold text-ink-soft">{t("One size")}</p>}
            </article>); })}
        </div>}
        {!state.loading && state.pieces.some((piece) => piece.source === "clothing") && state.accessoryMatches === 0 && <p className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">No approved finishing piece matched the second color exactly. The clothing coordination can still be added, and you can choose finishing pieces manually.</p>}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
          <p className="text-xs text-ink-soft">Nothing is published automatically. The builder saves as your styling-studio draft, then you review and submit it.</p>
          <button type="button" disabled={!readyPieces.length} onClick={() => onAdd(readyPieces.map((piece) => ({ ...piece, choice: state.choices[piece.key] })))} data-testid="add-color-coordination" className="min-h-11 rounded-full bg-brand px-5 text-sm font-black text-white disabled:opacity-40">{t("Add coordination to styling draft")}</button>
        </div>
      </div>
    </div>
  </div>;
}

function ProductDetailsModal({ product, onClose }) {
  const { t } = useI18n();
  const [zoomed, setZoomed] = useState(false);
  const rows = product.variants || [];
  useEffect(() => {
    const closeOnEscape = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-[120] flex items-center justify-center bg-ink/45 p-3" role="dialog" aria-modal="true" aria-label={`${product.title} details`} data-testid={`product-details-${product.handle}`} onClick={onClose}>
      <div className="max-h-[92vh] w-full max-w-5xl overflow-y-auto rounded-3xl bg-white shadow-lift" onClick={(e) => e.stopPropagation()}>
        <div className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-line bg-white/95 px-5 py-3 backdrop-blur">
          <div className="min-w-0"><p className="text-xs font-black uppercase tracking-wider text-brand">{t("Product details")}</p><h2 className="truncate font-heading text-xl font-black text-ink">{product.title}</h2></div>
          <button type="button" onClick={onClose} aria-label="Close product details" data-testid="product-details-close" className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-line bg-white text-ink"><X size={19} /></button>
        </div>
        <div className="grid gap-5 p-5 md:grid-cols-[minmax(260px,0.9fr)_minmax(0,1.1fr)]">
          <div>
            <button type="button" onClick={() => setZoomed((v) => !v)} data-testid="product-image-zoom" className="block w-full rounded-2xl border border-line bg-[#fafafa] p-3 text-center" aria-label={zoomed ? "Zoom product image out" : "Zoom product image in"}>
              <div className="max-h-[62vh] overflow-auto">
                {product.image_url ? <img src={product.image_url} alt={product.title} className={`mx-auto object-contain transition-transform ${zoomed ? "max-w-none scale-150 origin-top" : "max-h-[58vh] w-full"}`} /> : <div className="flex min-h-52 items-center justify-center px-8 text-center text-sm font-bold text-ink-soft">{t("No product-only image available for this item.")}</div>}
              </div>
              <span className="mt-2 inline-block rounded-full bg-cream px-3 py-1 text-xs font-bold text-ink-soft">{zoomed ? "Press to zoom out" : "Press image to zoom in"}</span>
            </button>
            {product.canonical_url && <a href={product.external_partner ? product.canonical_url : `${API}/lulu/go/${encodeURIComponent(product.handle)}?surface=details`} target="_blank" rel="noreferrer" data-testid="product-merchant-link" className="mt-3 inline-flex min-h-10 items-center gap-1.5 rounded-full border border-line px-4 text-sm font-bold text-ink"><ExternalLink size={14} /> Open at {product.retailer || "the store"}</a>}
          </div>
          <div className="space-y-4">
            <div className="flex flex-wrap gap-2 text-xs font-bold text-ink-soft">
              {[product.retailer, ...(product.departments || []), product.category, ...(product.occasions || []).map((o) => OCCASIONS[o] || o), product.season].filter(Boolean).map((x, i) => <span key={`${x}-${i}`} className="rounded-full bg-cream px-2.5 py-1">{x}</span>)}
            </div>
            <section className="rounded-2xl border border-line p-4">
              <h3 className="font-heading font-black text-ink">{t("Material, care and merchant description")}</h3>
              <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-ink-soft" data-testid="product-description">{product.description || "The merchant did not provide a description for this product."}</p>
            </section>
            <section className="rounded-2xl border border-line p-4">
              <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-heading font-black text-ink">{t("Exact merchant sizes")}</h3>{product.chart_url ? <a href={product.chart_url} target="_blank" rel="noreferrer" data-testid="product-size-chart-link" className="inline-flex items-center gap-1 rounded-full border border-line px-3 py-1.5 text-xs font-bold text-brand"><Ruler size={13} /> Open size chart</a> : <span className="text-xs font-semibold text-ink-muted" data-testid="product-no-size-chart">{t("No official size chart is available for this style; the retailer\u2019s size label is shown so you can choose.")}</span>}</div>
              {product.chart_scope && <p className="mt-1 text-xs text-ink-soft">{product.chart_scope}</p>}{product.external_partner && <p className="mt-1 text-xs font-semibold text-ink-soft" data-testid="partner-catalog-evidence">Latest partner catalog evidence from {product.retailer}; final price and stock are confirmed by the retailer.</p>}
              <div className="mt-3 max-h-64 overflow-auto rounded-xl border border-line" data-testid="product-size-table">
                <table className="w-full text-sm">
                  <thead className="bg-cream text-left text-xs uppercase tracking-wide text-ink-muted"><tr><th className="px-3 py-2">{t("Size")}</th><th className="px-3 py-2">{t("Price")}</th><th className="px-3 py-2">{t("Status")}</th></tr></thead>
                  <tbody>{rows.length === 0 && <tr><td colSpan="3" className="px-3 py-4 text-sm text-ink-soft">{t("The merchant does not provide exact size rows for this item.")}</td></tr>}{rows.map((v) => <tr key={v.id} className="border-t border-line"><td className="px-3 py-2 font-bold text-ink">{v.size || v.options?.map((o) => o.value).join(" / ")}</td><td className="px-3 py-2">{dollars(v.price)}</td><td className={`px-3 py-2 font-semibold ${v.available === false ? "text-red-700" : "text-ink-soft"}`}>{v.available === true ? (product.external_partner ? "Available in the latest partner catalog" : "Availability can change; confirm with the retailer") : v.available === false ? "Not available" : "Check availability"}</td></tr>)}</tbody>
                </table>
              </div>
              <p className="mt-2 text-xs text-ink-soft">The retailer confirms final price, stock, tax and shipping at checkout. Parents choose the final size.</p>
            </section>
            {product.color_details?.pixels?.length > 0 && <section className="rounded-2xl border border-line p-4"><h3 className="font-heading font-black text-ink">{t("Observed colors")}</h3><div className="mt-2 flex flex-wrap gap-2">{product.color_details.pixels.map((pix) => <span key={pix.hex} className="inline-flex items-center gap-1.5 rounded-full border border-line px-2.5 py-1 text-xs font-bold text-ink-soft"><span className="h-3.5 w-3.5 rounded-full border" style={{ background: pix.hex }} />{pix.role} {pix.family}</span>)}</div></section>}
          </div>
        </div>
      </div>
    </div>
  );
}

function ColorDots({ product, onPick }) {
  const entries = (product.color_variants || []).filter((v) => v && v.color);
  if (entries.length < 2) return null;
  return <div className="flex flex-wrap items-center gap-1" data-testid={`color-dots-${product.handle}`}>
    {entries.slice(0, 9).map((v) => {
      const hex = FAMILY_HEX[v.color] || "#b6b6b6";
      const label = `${v.color}${v.handle === product.handle ? "" : ` — view in ${v.color}`}`;
      if (v.handle === product.handle) return <span key={v.handle} title={v.color} aria-label={`this color: ${v.color}`} className="h-3.5 w-3.5 rounded-full border-2 border-ink/70" style={{ background: hex }} />;
      return <button key={v.handle} type="button" onClick={() => onPick && onPick(v.handle)} title={`also comes in ${v.color}`} aria-label={label} data-testid={`color-dot-${product.handle}-${String(v.color).replace(/[^a-z0-9]+/gi, "-")}`} className="h-3.5 w-3.5 rounded-full border border-line shadow-inner transition-transform hover:scale-125 cursor-pointer" style={{ background: hex }} />;
    })}
    <span className="text-[10px] font-semibold text-ink-soft">{entries.length} colors</span>
  </div>;
}

function Product({ item, shoppingEnabled, saved, toggleSaved, addToLook, copyForListing, targetLabel }) {
  const { t } = useI18n();
  const [p, setP] = useState(item);
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [checkedVariant, setCheckedVariant] = useState("");
  const [detailsOpen, setDetailsOpen] = useState(false);
  async function openColorVariant(handle) {
    // Tapping a color dot swaps the card itself into that color's listing — same position on the
    // page, no search box, no popup. The other color is the merchant's own listing, so its image,
    // exact sizes and prices come along with it; anything less would be untruthful.
    try {
      const { data } = await api.get("/lulu/catalog", { params: { q: handle, limit: 16 } });
      const hit = (data.products || []).find((x) => x.handle === handle);
      if (hit) { setP(hit); setSelected(""); setCheckedVariant(""); setError(""); setNotice(""); }
    } catch (e) { /* network hiccup — leave the card as-is */ }
  }
  const [unavailableOpen, setUnavailableOpen] = useState(false);
  useEffect(() => { setP(item); setCheckedVariant(""); }, [item]);
  const variant = p.variants.find(v => v.id === selected);
  const shoppingReady = p.shopping_ready !== false;
  const noPurchasableSizes = p.variants.length > 0 && p.in_stock === false;
  const exactMatchedVariants = p.variants.filter((v) => (p.matching_sizes || []).includes(v.size));
  const exactMatchUnavailable = exactMatchedVariants.length > 0 && !exactMatchedVariants.some((v) => v.available === true);
  const exactMatchNeedsCheck = exactMatchUnavailable && exactMatchedVariants.some((v) => v.available === null);
  const exactMatchBadge = exactMatchUnavailable ? (exactMatchNeedsCheck ? "Selected size needs availability check" : "Selected size not currently available") : "";
  const availabilityBadge = exactMatchBadge || (noPurchasableSizes ? "No sizes currently available" : !shoppingReady ? "Merchant details incomplete" : "");
  const externalPartner = Boolean(p.external_partner);
  const selectedSizeUnavailable = variant?.available === false;
  const cartActionUnavailable = noPurchasableSizes || selectedSizeUnavailable;
  const availabilityCheckable = shoppingReady && p.availability_checkable !== false;
  const limitation = p.unavailable_reason || `${p.retailer || "The merchant"} does not provide enough exact product information for Siblingo to check this item.`;
  async function verify() {
    if (!availabilityCheckable) { setUnavailableOpen(true); setError(""); setNotice(""); return; }
    if (!variant) { setError("Choose a size so we can check availability for you."); setNotice(""); return; }
    setBusy(true); setError(""); setNotice(""); setCheckedVariant("");
    try { const { data } = await api.get(`/lulu/products/${p.handle}/availability`); setP(data); setCheckedVariant(selected); }
    catch (e) { setError(e.response?.data?.detail || "Could not check store availability. Please try again."); }
    finally { setBusy(false); }
  }
  async function shop() {
    setBusy(true); setError("");
    try {
      const { data } = await api.post("/lulu/checkout", { handle: p.handle, variant_id: selected, expected_price: variant.price });
      window.location.assign(data.checkout_url);
    } catch (e) { setCheckedVariant(""); setError(e.response?.data?.detail || "Could not open the store. Please recheck your size."); }
    finally { setBusy(false); }
  }
  const departments = p.departments;
  return <article className="rounded-2xl border border-line bg-white overflow-hidden flex flex-col" data-testid={`lulu-product-${p.handle}`}>
    <div className="relative h-36 md:h-40 bg-[#fafafa] p-2">
      <button type="button" onClick={() => setDetailsOpen(true)} aria-label={`Open details for ${p.title}`} data-testid={`open-product-details-${p.handle}`} className="block h-full w-full cursor-zoom-in">
        {p.image_url ? <img src={p.image_url} alt={p.title} loading="lazy" className="w-full h-full object-contain" onError={e => { e.currentTarget.style.visibility = "hidden"; }} /> : <span className="flex h-full w-full items-center justify-center px-4 text-center text-xs font-bold text-ink-soft">{t("No product-only image")}</span>}
      </button>
      <button onClick={() => toggleSaved(p.handle)} aria-pressed={saved} aria-label={`${saved ? "Remove" : "Save"} ${p.title}`} className={`absolute top-2 right-2 rounded-full min-h-8 px-2 text-xs font-bold border shadow-sm ${saved ? "bg-brand text-white border-brand" : "bg-white text-ink border-line"}`}>{saved ? <><Check size={13} className="inline mr-1" />{t("Saved")}</> : t("Save")}</button>
    </div>
    <div className="p-3 flex flex-col flex-1 gap-2">
      <div>{(departments.length > 0 || p.retailer) && <p className="text-[11px] text-ink-soft" data-testid={`catalog-card-meta-${p.handle}`}>{[...departments, p.retailer].filter(Boolean).join(" · ")}</p>}<button type="button" onClick={() => setDetailsOpen(true)} className="text-left min-h-9 w-full" data-testid={`open-product-title-${p.handle}`}><h2 className="font-heading font-extrabold text-sm leading-snug text-ink mt-0.5 line-clamp-2 underline decoration-transparent hover:decoration-brand">{p.title}</h2></button></div>
      <ColorDots product={p} onPick={openColorVariant} />
      {availabilityBadge && <p className="inline-flex w-fit rounded-full bg-cream px-2.5 py-1 text-[11px] font-black uppercase tracking-wide text-ink-soft" data-testid={`not-available-badge-${p.handle}`}>{availabilityBadge}</p>}
      <p className="text-sm font-bold text-ink">{variant ? dollars(variant.price) : exactMatchNeedsCheck ? "Exact size needs availability check" : exactMatchUnavailable ? "Exact size currently unavailable" : p.comparison_price != null ? `From ${dollars(p.comparison_price)}` : p.matching_price != null ? `From ${dollars(p.matching_price)}` : noPurchasableSizes && p.price_from != null ? `Last listed from ${dollars(p.price_from)}` : p.price_from != null ? `From ${dollars(p.price_from)}` : "Currently unavailable"}</p>
      {p.comparison_show_bargain && p.comparison_discount_percent != null && <p className="-mt-1 text-[11px] font-black uppercase tracking-wide text-brand" data-testid={`catalog-card-bargain-${p.handle}`}>Best available markdown {p.comparison_discount_percent}% · was {dollars(p.comparison_original_price)}</p>}
      <div className="flex gap-1.5 items-center">
        <label className="sr-only" htmlFor={`size-${p.handle}`}>{t("Choose the exact size")}</label>
        <select id={`size-${p.handle}`} value={selected} disabled={!p.variants.length} onChange={e => { setSelected(e.target.value); setCheckedVariant(""); setError(""); }} className={`${compactField} min-w-0 flex-1 disabled:bg-cream disabled:text-ink-muted`} aria-label={`Size for ${p.title}`}>
          <option value="">{p.variants.length ? t("Size") : t("No exact size provided")}</option>{p.variants.map(v => <option key={v.id} value={v.id}>{`${v.size || v.options.map(o => o.value).join(" / ")} · ${dollars(v.price)}${shoppingReady && v.available === false ? " · Not available" : shoppingReady && v.available === null ? " · Check" : ""}`}</option>)}
        </select>
        {p.chart_url?.includes("/pages/size-chart") && <a href={p.chart_url} target="_blank" rel="noreferrer" title="Size guide — charts are references; you choose the final size" className="shrink-0 min-h-8 px-2 rounded-lg border border-line text-brand font-bold text-xs inline-flex items-center gap-1"><Ruler size={13} />{t("Guide")}</a>}
      </div>
      {checkedVariant === selected && variant && <p role="status" className={`text-xs font-semibold ${variant.available === false ? "text-red-700" : "text-ink-soft"}`}>{variant.available === true ? (externalPartner ? "This size was available in the latest partner catalog." : "This size is available.") : variant.available === false ? "This size is not available." : "Availability could not be confirmed."}{variant.available === false && <> <Link className="underline" to={`/find-item?q=${encodeURIComponent(p.title)}&size=${encodeURIComponent(variant.size)}&exclude_retailer=${encodeURIComponent(p.retailer || "Lulu Kids Clothing")}`}>{t("Find this size at other stores")}</Link></>}</p>}
      <div className="mt-auto pt-1 space-y-1.5">
        <div className="grid grid-cols-2 gap-1.5">
          {!externalPartner ? <button type="button" disabled={busy || cartActionUnavailable} aria-disabled={!shoppingReady || cartActionUnavailable} onClick={()=>{ if (!shoppingReady) { setUnavailableOpen(true); return; } if (!variant) { setError("Choose a size so we can add it to your cart."); setNotice(""); return; } if (variant.available === false) { setError("This exact size is not available at the store right now."); setNotice(""); return; } if (variant.available !== true) { setError("Press Check first so we can verify this exact size before adding it."); setNotice(""); return; } const msg=addToLook(p,variant); setNotice(msg || "Added to your cart."); setError(""); }} aria-label={`Add to cart: ${p.title} for ${targetLabel || "family cart"}`} data-testid={`add-family-look-${p.handle}`} className={`min-h-9 rounded-full bg-brand text-white py-1.5 text-sm font-bold disabled:opacity-40 ${!shoppingReady || cartActionUnavailable ? "opacity-45" : ""}`}>{t("Add to cart")}</button> : variant?.affiliate_url && variant.available === true ? <a href={`${API}/partner-click/${encodeURIComponent(p.handle)}?size=${encodeURIComponent(variant.size || "")}&surface=catalog`} target="_blank" rel="noreferrer" data-testid={`open-exact-partner-item-${p.handle}`} className="min-h-9 rounded-full bg-brand py-1.5 text-center text-sm font-bold leading-6 text-white">{t("Open exact item")}</a> : variant?.available === false ? <span className="min-h-9 rounded-full border border-line py-1.5 text-center text-sm font-bold leading-6 text-ink-muted">{t("Not available")}</span> : variant ? <span className="min-h-9 rounded-full border border-line py-1.5 text-center text-sm font-bold leading-6 text-ink-muted">{t("Availability not confirmed")}</span> : <span className="min-h-9 rounded-full border border-line py-1.5 text-center text-sm font-bold leading-6 text-ink-muted">{t("Choose a size")}</span>}
          <button onClick={verify} disabled={busy} className="min-h-9 py-1.5 rounded-full border border-brand text-brand text-sm font-bold disabled:opacity-40 inline-flex justify-center items-center gap-1"><RefreshCw size={13} className={busy ? "animate-spin" : ""} />{busy ? "Checking…" : "Check"}</button>
        </div>
        <button disabled={busy || cartActionUnavailable} aria-disabled={!shoppingReady || cartActionUnavailable} onClick={()=>{ if (!shoppingReady) { setUnavailableOpen(true); return; } if (!variant) { setError("Choose a size so we can copy it for your boutique listing."); setNotice(""); return; } if (variant.available === false) { setError("This exact size is not available at the store right now."); setNotice(""); return; } if (variant.available !== true) { setError("Press Check first so we can verify this exact size before copying it."); setNotice(""); return; } const r=copyForListing(p,variant); if (r?.ok) { setNotice(r.reason); setError(""); } else { setError(r?.reason || "Could not copy this item."); setNotice(""); } }} aria-label={`Copy for listing: ${p.title}${variant ? ` size ${variant.size}` : ""}`} data-testid={`copy-listing-${p.handle}`} className={`w-full min-h-8 rounded-full border border-line bg-white text-xs font-bold text-ink-soft hover:border-brand/40 hover:text-brand disabled:opacity-40 ${!shoppingReady || cartActionUnavailable ? "opacity-45" : ""}`}>{t("Copy for listing")}</button>
        {shoppingEnabled && !externalPartner && <button onClick={shop} disabled={!selected || variant?.available !== true || checkedVariant !== selected || busy} className="w-full min-h-9 py-1.5 rounded-full bg-brand text-white text-sm font-bold disabled:opacity-40">{t("Continue to store")}</button>}
        {notice && !error && <p role="status" className="text-success text-xs font-semibold" data-testid={`catalog-card-notice-${p.handle}`}>{notice}</p>}
        {error && <p role="alert" className="text-red-700 text-xs" data-testid={`catalog-card-action-message-${p.handle}`}>{error}</p>}
      </div>
    </div>
    {unavailableOpen && <div className="fixed inset-0 z-[130] flex items-center justify-center bg-ink/45 p-4" role="dialog" aria-modal="true" aria-label={`${p.title} availability information`} onClick={() => setUnavailableOpen(false)}>
      <div className="w-full max-w-sm rounded-3xl bg-white p-5 shadow-lift" onClick={(e) => e.stopPropagation()} data-testid={`unavailable-popup-${p.handle}`}>
        <h3 className="font-heading text-lg font-black text-ink">{t("Not available")}</h3>
        <p className="mt-2 text-sm leading-relaxed text-ink-soft">{limitation}</p>
        <div className="mt-4 grid gap-2">{p.canonical_url && <a href={p.external_partner ? p.canonical_url : `${API}/lulu/go/${encodeURIComponent(p.handle)}?surface=unavailable`} target="_blank" rel="noreferrer" className="min-h-10 rounded-full border border-line px-4 text-center text-sm font-bold leading-10 text-ink">Open at {p.retailer || "the store"}</a>}<button type="button" onClick={() => setUnavailableOpen(false)} className="min-h-10 rounded-full bg-brand px-4 text-sm font-black text-white">OK</button></div>
      </div>
    </div>}
    {detailsOpen && <ProductDetailsModal product={p} onClose={() => setDetailsOpen(false)} />}
  </article>;
}

// One consistent count: rows the store has withdrawn are excluded; incomplete current-catalog rows remain visible only as clearly unavailable entries.
export function countLabel(d, t = (s) => s) {
  if (!d) return `0 ${t("styles")}`;
  const listed = d.listed_total ?? d.catalog_total ?? 0;
  const base = d.total === listed
    ? `${listed} ${listed === 1 ? t("style in the catalog") : t("styles in the catalog")}`
    : `${d.total} ${t("of")} ${listed} ${t("styles match your filters")}`;
  const incomplete = d.incomplete_total ? ` · ${d.incomplete_total} ${t("being confirmed with the store")}` : "";
  return (d.removed_at_store ? `${base} · ${d.removed_at_store} ${t("no longer sold by the store (not shown)")}` : base) + incomplete;
}

export function CatalogSectionTree({ tree, selected, onSelect, trailing }) {
  const { t } = useI18n();
  const [openLane, setOpenLane] = useState(selected.lane || "");
  const [openWorld, setOpenWorld] = useState(selected.section_world || "");
  useEffect(() => { setOpenLane(selected.lane || ""); setOpenWorld(selected.section_world || ""); }, [selected.lane, selected.section_world]);
  if (!tree?.length) return null;
  const choose = (lane, world = "", subcategory = "") => {
    onSelect({ lane, section_world: world, subcategory });
    setOpenLane(lane); setOpenWorld(world);
  };
  const laneLabel = (label) => label === "Kids" ? t("Boys/Girls") : t(label);
  return <section className="rounded-2xl border border-line bg-cream/70 p-2.5" aria-label="Catalog sections" data-testid="catalog-section-tree">
    {(selected.lane || selected.section_world || selected.subcategory) && <div className="flex justify-end px-1 pb-1"><button type="button" onClick={() => choose("")} className="min-h-8 px-2 text-xs font-bold text-ink underline" data-testid="clear-catalog-section">{t("Clear section")}</button></div>}
    <div className="flex items-center gap-1.5 overflow-x-auto pb-2">
      {trailing}
      <span className="flex-1" aria-hidden="true" />
      {tree.map((lane) => {
        const active = selected.lane === lane.id;
        const open = openLane === lane.id;
        return <button key={lane.id} type="button" aria-expanded={open} aria-pressed={active} onClick={() => { if (active) { choose(""); } else { choose(lane.id); setOpenLane(open ? "" : lane.id); } }} data-testid={`catalog-lane-${lane.id}`} className={`flex min-h-10 shrink-0 items-center gap-1.5 rounded-full border px-3.5 text-sm font-black ${active ? "border-brand bg-brand text-white" : "border-line bg-white text-ink"}`}>
          {open ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}{laneLabel(lane.label)}
        </button>;
      })}
    </div>
    {openLane && tree.filter((lane) => lane.id === openLane).map((lane) => <div key={lane.id} className="flex flex-wrap items-center gap-1.5 border-t border-line pt-2" data-testid={`catalog-lane-panel-${lane.id}`}>
      {lane.children.map((world) => {
        const activeWorld = selected.section_world === world.id && selected.lane === lane.id;
        const open = openWorld === world.id;
        return <div key={world.id} className="contents">
          <button type="button" aria-expanded={open} aria-pressed={activeWorld} onClick={() => { if (activeWorld) { choose(lane.id); setOpenWorld(""); } else { choose(lane.id, world.id); setOpenWorld(open ? "" : world.id); } }} data-testid={`catalog-world-${lane.id}-${world.id}`} className={`flex min-h-9 items-center justify-between gap-1.5 rounded-full border px-3 text-left text-sm font-black ${activeWorld ? "border-brand bg-blush text-brand" : "border-line bg-white text-ink"}`}>
            <span>{t(world.label)}</span><span className="flex items-center gap-1 text-xs text-ink-soft">{open ? <ChevronDown size={13} aria-hidden="true" /> : <ChevronRight size={13} aria-hidden="true" />}</span>
          </button>
          {open && <div className="flex w-full flex-wrap gap-1.5 px-2 pb-1 pt-1" data-testid={`catalog-subsections-${lane.id}-${world.id}`}>
            {world.children.map((sub) => {
              const activeSub = activeWorld && selected.subcategory === sub.id;
              return <button key={sub.id} type="button" aria-pressed={activeSub} onClick={() => choose(lane.id, world.id, activeSub ? "" : sub.id)} data-testid={`catalog-subsection-${lane.id}-${world.id}-${sub.id}`} className={`min-h-8 rounded-full border px-3 text-xs font-bold ${activeSub ? "border-brand bg-brand text-white" : "border-line bg-white text-ink-soft"}`}>{t(sub.label)}</button>;
            })}
          </div>}
        </div>;
      })}
    </div>)}
  </section>;
}

export default function LuluCatalog() {
  const { t } = useI18n();
  const [searchParams] = useSearchParams();
  const [filters, setFilters] = useState(() => ({ ...CATALOG_FILTER_DEFAULTS, ...catalogSharedPatch() }));
  const [guestChildren] = useState(() => readCatalogGuestChildren());
  const [look,setLook] = useState(loadFamilyLook);
  const [target,setTarget] = useState(()=>look[0].id);
  useEffect(() => { saveFamilyLook(look); }, [look]);
  const [lookOpen,setLookOpen] = useState(false);
  useEffect(() => {
    if (!lookOpen) return undefined;
    const onKey = (e) => { if (e.key === "Escape") setLookOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [lookOpen]);
  const [lookNotice,setLookNotice] = useState("");
  const addToLook=(product,variant)=>{
    let msg;
    if((look.find(r=>r.id===target)?.items.length || 0)>=8) msg="Use up to 8 items in each child’s family cart.";
    else if(look.flatMap(r=>r.items).length>=40) msg="Your family cart can hold up to 40 items.";
    else if(look.find(r=>r.id===target)?.items.some(i=>i.variant_id===variant.id)) msg="That exact item is already in this child’s family cart.";
    else {
      setLook(rows=>rows.map(r=>r.id===target?{...r,items:r.items.some(i=>i.variant_id===variant.id)?r.items:[...r.items,{handle:product.handle,variant_id:variant.id,title:product.title,canonical_url:product.canonical_url || "",image_url:product.image_url,category:product.category || "",departments:product.departments || [],colors:product.colors || [],main_color:mainColorEvidence(product),size:variant.size,price_cents:Math.round(Number(variant.price)*100),retailer:product.retailer || "Lulu Kids Clothing"}]}:r));
      msg=`${product.title}, size ${variant.size}, added to ${look.find(r=>r.id===target)?.label || "your cart"}.`;
    }
    setLookNotice(msg);
    return msg;
  };
  const [builder, setBuilder] = useBuilder();
  const [copyTray, setCopyTray] = useState(loadCopyTray);
  const [copyTrayOpen, setCopyTrayOpen] = useState(false);
  useEffect(() => { try { localStorage.setItem(COPY_TRAY_KEY, JSON.stringify(copyTray)); } catch {} }, [copyTray]);
  const copyForListing = (product, variant) => {
    const key = `${product.handle}::${variant?.id || variant?.size || "one-size"}`;
    if (copyTray.some((entry) => entry.key === key)) return { ok: false, reason: "That exact item is already in your listing tray." };
    const entry = { key, product: copyTrayProduct(product, variant), variant, added_at: new Date().toISOString() };
    setCopyTray((items) => [...items, entry]);
    setCopyTrayOpen(true);
    return { ok: true, reason: `${product.title}, size ${variant.size}, copied to your listing tray.` };
  };
  const pasteCopyTray = () => {
    let next = builder;
    let added = 0;
    const remaining = [];
    const problems = [];
    for (const entry of copyTray) {
      const kind = entry.product.category === "Accessories" ? "accessory" : "clothing";
      const result = addItem(next, entry.product, entry.variant, kind);
      if (result.ok) { next = result.builder; added += 1; }
      else {
        if (!/already in your listing/i.test(result.reason)) { remaining.push(entry); problems.push(result.reason); }
      }
    }
    if (added) setBuilder(next);
    setCopyTray(remaining);
    if (!remaining.length) setCopyTrayOpen(false);
    setLookNotice(added ? `${added} copied item${added === 1 ? "" : "s"} pasted into your styling draft.${problems.length ? ` ${problems[0]}` : ""}` : (problems[0] || "Nothing new to paste."));
    if (added) setTimeout(() => document.getElementById("listing-builder")?.scrollIntoView({ behavior: "smooth", block: "start" }), 80);
  };
  const [accessoriesOpen, setAccessoriesOpen] = useState(false);
  const [coordinationOpen, setCoordinationOpen] = useState(false);
  const [missingOpen, setMissingOpen] = useState(() => searchParams.get("missing") === "1");
  useEffect(() => {
    if (searchParams.get("missing") === "1") {
      setMissingOpen(true);
      setTimeout(() => document.getElementById("missing-size-panel")?.scrollIntoView({ behavior: "smooth", block: "start" }), 150);
    }
  }, [searchParams]);
  const addToListing = (product, variant, kind = "clothing") => {
    const r = addItem(builder, product, variant, kind);
    if (r.ok) setBuilder(r.builder);
    setLookNotice(r.reason);
    return r;
  };
  const addGeneratedCoordination = (pieces) => {
    let next = builder;
    let added = 0;
    const problems = [];
    for (const piece of pieces) {
      const variant = piece.source === "catalog" ? (piece.product.variants || []).find((v) => v.id === piece.choice) : { size: piece.choice || "" };
      const result = addItem(next, piece.product, variant, piece.kind);
      if (result.ok) { next = result.builder; added += 1; }
      else problems.push(result.reason);
    }
    if (added) {
      if (!next.name) next = { ...next, name: `${describeShade(selectedColorValues[0]?.color || "")} + ${describeShade(selectedColorValues[1]?.color || "")} coordination` };
      setBuilder(next);
      setCoordinationOpen(false);
      setLookNotice(`${added} coordinated piece${added === 1 ? "" : "s"} added to your styling draft.${problems.length ? ` ${problems[0]}` : ""}`);
      setTimeout(() => document.getElementById("listing-builder")?.scrollIntoView({ behavior: "smooth", block: "start" }), 80);
    } else setLookNotice(problems[0] || "No pieces could be added.");
  };
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(() => { try { return JSON.parse(localStorage.getItem("siblingo-lulu-saved") || "[]"); } catch { return []; } });
  const [onlySaved, setOnlySaved] = useState(false);
  const [filtersCollapsed, setFiltersCollapsed] = useState(() => { try { return localStorage.getItem("siblingo.catalog.filtersCollapsed") === "1"; } catch { return false; } });
  const toggleFiltersCollapsed = () => setFiltersCollapsed((v) => { const next = !v; try { localStorage.setItem("siblingo.catalog.filtersCollapsed", next ? "1" : "0"); } catch { /* private mode */ } return next; });
  const [retry, setRetry] = useState(0);
  const update = (key, value) => { setFilters(f => ({ ...f, [key]: value })); setPage(1); };
  useEffect(() => { patchSharedShopperFilters(catalogSharedSnapshot(filters)); }, [filters]);
  useEffect(() => {
    const keys = ["q", "size", "lane", "section_world", "subcategory", "colors", "category", "store", "occasion"];
    const patch = {};
    for (const key of keys) { const value = searchParams.get(key); if (value !== null) patch[key] = value; }
    if (Object.keys(patch).length) {
      if (searchParams.get("section_world") !== null || searchParams.get("subcategory") !== null || searchParams.get("lane") !== null) {
        // Section shortcuts open a clean garment section instead of inheriting a conflicting text/category/department filter.
        patch.q = searchParams.get("q") ?? "";
        patch.category = searchParams.get("category") ?? "";
        patch.department = searchParams.get("department") ?? "";
      }
      setFilters(f => ({ ...f, ...patch }));
      setPage(1);
    }
  }, [searchParams]);
  function toggleSaved(handle) { setSaved(s => { const next = s.includes(handle) ? s.filter(h => h !== handle) : [...s, handle]; try { localStorage.setItem("siblingo-lulu-saved", JSON.stringify(next)); } catch {} return next; }); }
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setLoading(true); setError("");
      try { const { data: result } = await api.get("/lulu/catalog", { params: { ...filters, max_price:filters.max_price, page, limit: 24, saved: onlySaved ? saved.join(",") || "none" : "" }, signal: controller.signal }); if (!controller.signal.aborted) setData(result); }
      catch (e) { if (!controller.signal.aborted) setError("The catalog could not load. Please try again."); }
      finally { if (!controller.signal.aborted) setLoading(false); }
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [filters, page, retry, onlySaved, saved]);
  const products = error ? [] : data?.products || [];
  const cartCount = look.flatMap(r => r.items).length;
  const cartCents = look.flatMap(r => r.items).reduce((sum, item) => sum + (item.price_cents || 0), 0);
  const cartEstimate = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(cartCents / 100);
  const openCart = () => { setLookOpen(true); setTimeout(() => document.getElementById("family-look")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50); };
  const selectedColorValues = (filters.colors || "").split(",").map(colorChoice).filter((choice) => choice.color);
  const coordinationColorsReady = selectedColorValues.length >= 2;
  return <div data-testid="lulu-catalog">
    <div className="mb-2 flex flex-wrap items-stretch gap-x-4 gap-y-1.5">
      <div className="flex flex-col justify-center gap-1.5">
        <h1 className="font-heading font-black text-2xl md:text-3xl text-ink" data-testid="catalog-title">{t("Explore the catalog.")}</h1>
        <FindMeTabs />
      </div>
      <div className="flex w-full items-center rounded-xl border border-dashed border-brand/50 bg-white px-2.5 py-1 text-[11px] leading-snug text-ink-soft sm:ml-auto sm:w-56" data-testid="listing-builder-hint"><span><b className="text-ink">{t("Build a boutique listing")}:</b> {t("choose an exact size, press")} <b className="text-ink">{t("Copy for listing")}</b>, {t("then paste it into your draft.")}</span></div>
    </div>
    <div className="mb-4 space-y-3" data-testid="listing-builder">
      <ListingBuilderTray builder={builder} setBuilder={setBuilder} accessoriesOpen={accessoriesOpen} onBrowseAccessories={() => setAccessoriesOpen((v) => !v)} />
      {accessoriesOpen && <AccessoriesPanel builder={builder} setBuilder={setBuilder} onAdd={addToListing} />}
    </div>
    {missingOpen && (
      <section id="missing-size-panel" className="mb-5 rounded-3xl border border-line bg-white p-4 md:p-5 space-y-3" data-testid="catalog-missing-size-panel" aria-label="Find a missing size">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="font-heading font-bold text-base md:text-lg text-ink">{t("Find a missing size")}</h2>
          <p className="text-xs text-ink-soft">Secondary tool: filter this catalog to the exact merchant sizes you still need. Sizes are the merchant's own labels — no conversion.</p>
        </div>
        <SizePicker options={data?.facets.sizes || []} value={filters.size} onChange={(v) => { update("size", v); }} />
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <label className="flex items-center gap-2 min-h-9" data-testid="missing-size-in-stock"><input type="checkbox" checked={filters.in_stock} onChange={e => update("in_stock", e.target.checked)} />{t("Only show pieces marked available in those sizes")}</label>
          <Link to={`/find-item${filters.size ? `?size=${encodeURIComponent(sizeList(filters.size)[0])}` : ""}`} data-testid="missing-size-other-stores" className="underline font-semibold text-ink">{t("Search other stores for this size")}</Link>
        </div>
      </section>
    )}
    <button type="button" onClick={() => setLookOpen(true)} data-testid="floating-family-cart" aria-label={`Open family cart with ${cartCount} selected pieces`} className="fixed bottom-5 left-5 z-40 flex h-14 w-14 items-center justify-center rounded-full bg-ink text-white shadow-lift"><ShoppingBag size={23} aria-hidden="true" />{cartCount > 0 && <span className="absolute -right-1 -top-1 flex h-6 min-w-6 items-center justify-center rounded-full border-2 border-white bg-brand px-1 text-xs font-black" data-testid="family-cart-count">{cartCount}</span>}</button>
    {lookOpen && <div className="fixed inset-0 z-[110] bg-ink/40" role="dialog" aria-modal="true" aria-label="Family cart" onClick={() => setLookOpen(false)}><div className="absolute bottom-0 right-0 top-0 w-full max-w-3xl overflow-y-auto bg-cream p-3 shadow-lift md:p-5" onClick={(e) => e.stopPropagation()}><div className="mb-3 flex justify-end"><button type="button" onClick={() => setLookOpen(false)} className="min-h-10 rounded-full border border-line bg-white px-4 text-sm font-black text-ink" data-testid="close-family-cart">{t("Close cart")}</button></div><LuluFamilyLook trackingByMerchant={data?.tracking_by_merchant || {}} rows={look} setRows={setLook} target={target} setTarget={setTarget} onBrowse={category=>{setFilters(f=>({...f,category}));setPage(1);setLookOpen(false);document.getElementById("lulu-filters")?.scrollIntoView({behavior:"smooth"});}} onBrowseMatch={({world,subcategory,color,size,lane,rowId})=>{if(rowId)setTarget(rowId);setFilters(f=>({...f,q:"",department:"",category:"",lane:world==="Accessories"?"":(lane||""),section_world:world||"",subcategory:subcategory||"",size:world==="Accessories"?"":(sizeSearchFromAnchor(size)||f.size),colors:color?`main:${String(color).toLowerCase()}`:""}));setPage(1);setLookOpen(false);setTimeout(()=>document.getElementById("lulu-filters")?.scrollIntoView({behavior:"smooth"}),60);}} /></div></div>}
    {lookNotice&&<p role="status" className="p-4 mb-4 bg-blush rounded-xl">{lookNotice}</p>}
    <div id="lulu-filters" className="relative bg-[#fdeef3] border border-brand/20 rounded-2xl p-2 md:p-2.5 mb-3 space-y-1.5">

      {!filtersCollapsed && <>
      <CatalogSectionTree tree={data?.facets.section_tree || []} selected={filters} onSelect={(patch) => { setFilters((f) => ({ ...f, ...patch })); setPage(1); }} trailing={<span className="flex shrink-0 items-center gap-x-2 pr-1">
        <button aria-pressed={onlySaved} onClick={() => {setOnlySaved(v => !v); setPage(1);}} className={`min-h-8 px-1 text-[11px] font-bold underline flex items-center gap-1 ${onlySaved ? "text-brand" : "text-ink"}`}><ShoppingBag size={13} className="inline" />{saved.length}</button>
        <button type="button" onClick={() => { clearCatalogSharedFilters(); setFilters(CATALOG_FILTER_DEFAULTS); setPage(1); setOnlySaved(false); }} data-testid="catalog-clear-filters" className="min-h-8 px-1 underline text-[11px] font-bold text-ink">{t("Clear filters")}</button>
        <button type="button" onClick={toggleFiltersCollapsed} data-testid="toggle-catalog-filters" className="min-h-8 px-1 underline text-[11px] font-bold text-ink">{filtersCollapsed ? t("Show filters") : t("Hide filters")}</button>
      </span>} />
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-52 flex-1"><Search size={17} className="absolute left-3 top-3 text-ink-soft" /><input aria-label="Search clothing" placeholder={t("Search a style, color or product name")} value={filters.q} onChange={e => update("q", e.target.value)} className={`${field} pl-9`} /></div>
        <ChildPicker children={guestChildren} value={filters.child || ""} onChange={(id) => {
          const child = guestChildren.find((c) => c.id === id);
          if (!child) { setFilters((f) => ({ ...f, child: "" })); setPage(1); return; }
          const sizes = childSizes(child);
          setFilters((f) => ({ ...f, child: id, size: sizes.join(","), lane: childLane(child) || f.lane, section_world: "", subcategory: "" }));
          setPage(1);
        }} />
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-1.5">
        {[['occasion', 'Occasion', data?.facets.occasions], ['department', 'Shopping for', data?.facets.departments], ['category', 'Clothing type', data?.facets.categories], ['season', 'Season', data?.facets.seasons], ['store', 'Store', data?.facets.stores], ['size', 'Size', data?.facets.sizes]].map(([key, label, values]) => <label key={key} className="text-xs font-semibold text-ink">{t(label)}<select value={filters[key]} onChange={e => update(key, e.target.value)} className={`${field} mt-1`}><option value="">{t("All")}</option>{key === "size" && filters.size.includes(",") && <option value={filters.size}>{`${sizeList(filters.size).length} sizes selected`}</option>}{key !== "size" && filters[key] && !(values || []).includes(filters[key]) && <option value={filters[key]}>{filterValueLabel(filters[key])}</option>}{values?.map(v => <option key={v} value={v}>{filterValueLabel(v)}</option>)}</select></label>)}
        <label className="text-xs font-semibold">{t("Max price ($)")}<input className={`${field} mt-1`} inputMode="decimal" value={filters.max_price} placeholder="Any" onChange={e=>update("max_price",e.target.value)} /></label>
        <label className="text-xs font-semibold">{t("Sort by")}<select className={`${field} mt-1`} value={filters.sort} onChange={e=>update("sort",e.target.value)}><option value="featured">{t("Featured")}</option><option value="price_asc">{t("Cheapest first")}</option><option value="bargain">{t("Biggest bargains")}</option><option value="compare">{t("Cheapest + bargains")}</option><option value="price_desc">{t("Most expensive first")}</option><option value="name">{t("Name")}</option></select></label>
      </div>
      <RainbowColorPicker value={filters.colors || ""} onChange={(v) => update("colors", v)} />
      {/* SizePicker (multi-size, ORed) is built and tested but intentionally not mounted: the owner is confirming whether multi-size belongs here or only in the missing-size flow. */}
      </>}
    </div>
    <div className="flex flex-wrap items-center justify-between gap-3 mb-3"><p role="status" className="text-sm text-ink-soft">{loading ? t("Loading clothing…") : countLabel(data, t)}{data?.refreshing && ` · ${t("Updating availability…")}`}</p><button className="text-sm text-brand font-bold min-h-9 px-2" onClick={() => setRetry(v => v + 1)}>{t("Refresh catalog")}</button></div>
    {error && <div role="alert" className="rounded-2xl bg-white border border-line p-6 text-red-700">{error}<button className="ml-4 underline" onClick={() => setRetry(v => v + 1)}>{t("Try again")}</button></div>}
    {filters.sort === "compare" && data?.comparison ? (
      <section className="rounded-3xl border border-line bg-white p-3 md:p-4" data-testid="catalog-bargain-comparison">
        <div className="grid gap-4 lg:grid-cols-3">
          <section className="rounded-2xl border border-line bg-cream/45 p-2.5 lg:col-span-2" data-testid="catalog-comparison-cheapest-panel">
            <div className="flex items-center justify-between px-1 pb-2"><h2 className="font-heading text-base font-black text-ink">{t("Cheapest current prices")}</h2><span className="text-xs font-bold text-ink-soft">{t("regular-priced styles")}</span></div>
            <div className="grid grid-cols-2 gap-2">{data.comparison.cheapest.map((p) => <Product key={`cheap-${p.handle}`} item={p} shoppingEnabled={Boolean(data.tracking_by_merchant?.[p.retailer] ?? data.tracking_enabled)} saved={saved.includes(p.handle)} toggleSaved={toggleSaved} addToLook={addToLook} copyForListing={copyForListing} targetLabel={look.find(r=>r.id===target)?.label} />)}</div>
          </section>
          <section className="rounded-2xl border border-line bg-cream/45 p-2.5" data-testid="catalog-comparison-bargain-panel">
            <div className="flex items-center justify-between px-1 pb-2"><h2 className="font-heading text-base font-black text-ink">{t("Biggest bargains")}</h2><span className="text-xs font-bold text-ink-soft">{t("sale styles")}</span></div>
            <div className="grid grid-cols-2 gap-2 lg:grid-cols-1">{data.comparison.biggest_bargain.map((p) => <Product key={`bargain-${p.handle}`} item={p} shoppingEnabled={Boolean(data.tracking_by_merchant?.[p.retailer] ?? data.tracking_enabled)} saved={saved.includes(p.handle)} toggleSaved={toggleSaved} addToLook={addToLook} copyForListing={copyForListing} targetLabel={look.find(r=>r.id===target)?.label} />)}</div>
          </section>
        </div>
      </section>
    ) : (
      <div className={`grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 2xl:grid-cols-6 gap-2 md:gap-3 transition-opacity${loading ? " opacity-40 pointer-events-none" : ""}`} aria-busy={loading}>{products.map(p => <Product key={p.handle} item={p} shoppingEnabled={Boolean(data.tracking_by_merchant?.[p.retailer] ?? data.tracking_enabled)} saved={saved.includes(p.handle)} toggleSaved={toggleSaved} addToLook={addToLook} copyForListing={copyForListing} targetLabel={look.find(r=>r.id===target)?.label} />)}</div>
    )}
    {!loading && !error && !products.length && data?.color_split?.length >= 2 && data.color_split.some((lane) => lane.total > 0) ? (
      <section className="rounded-3xl border border-line bg-white p-3 md:p-4" data-testid="catalog-color-split-fallback">
        <p className="text-sm font-bold text-ink" data-testid="catalog-color-split-explanation">No exact pieces combine those colors under the current filters. Showing each color separately so you can build the combination yourself.</p>
        {(data.color_pairings || []).length > 0 && <div className="mt-3" data-testid="catalog-color-pairings">
          <p className="text-xs font-black uppercase tracking-wide text-brand">{t("Ready-made combinations")}</p>
          <div className="mt-2 grid grid-cols-2 gap-2 md:grid-cols-3">
            {data.color_pairings.map((c, ci) => <div key={`pair-${ci}`} className="rounded-2xl border border-line bg-cream/45 p-2" data-testid={`color-pairing-${ci}`}>
              <div className="grid grid-cols-2 gap-1.5">
                {[c.upper, c.lower].map((piece, pi) => <a key={`pair-piece-${pi}`} href={`${API}/lulu/go/${encodeURIComponent(piece.handle)}?surface=pairing`} target="_blank" rel="noreferrer" className="block" title={piece.title}>
                  <img src={piece.image_url} alt={piece.title} className="aspect-square w-full rounded-xl object-cover bg-white" loading="lazy" />
                  <span className="mt-1 block text-[10px] font-bold leading-tight text-ink line-clamp-2">{piece.title}</span>
                </a>)}
              </div>
              <p className="mt-1.5 text-center text-xs font-black text-ink" data-testid={`pairing-price-${ci}`}>${typeof c.combined_price === "number" ? c.combined_price.toFixed(2) : c.combined_price} <span className="font-bold text-ink-soft">{t("together")}</span></p>
            </div>)}
          </div>
        </div>}
        <div className="mt-3 grid gap-4 lg:grid-cols-2">
          {data.color_split.map((lane) => {
            const label = lane.color?.startsWith("#") ? describeShade(lane.color) : lane.color;
            return <section key={`${lane.role}-${lane.color}`} className="rounded-2xl border border-line bg-cream/45 p-2.5" data-testid={`catalog-color-split-${lane.color.replace(/[^a-z0-9]+/gi, "-")}`} aria-label={`${label} pieces`}>
              <div className="flex items-center justify-between gap-2 px-1 pb-2"><h2 className="font-heading text-lg font-black capitalize text-ink">{label} pieces</h2><span className="text-xs font-bold text-ink-soft">{lane.total} style{lane.total === 1 ? "" : "s"}</span></div>
              {lane.products.length ? <div className="grid grid-cols-2 gap-2 md:grid-cols-3">{lane.products.map((p) => <Product key={`${lane.color}-${p.handle}`} item={p} shoppingEnabled={Boolean(data.tracking_by_merchant?.[p.retailer] ?? data.tracking_enabled)} saved={saved.includes(p.handle)} toggleSaved={toggleSaved} addToLook={addToLook} copyForListing={copyForListing} targetLabel={look.find(r=>r.id===target)?.label} />)}</div> : <p className="rounded-xl bg-white p-4 text-sm text-ink-soft">No {label} pieces match the other filters.</p>}
            </section>;
          })}
        </div>
      </section>
    ) : !loading && !error && !products.length && <p className="rounded-3xl bg-white border border-line p-8 text-ink-soft">{onlySaved ? "No saved styles match these filters. Save a style or clear your filters." : "No styles match these filters. Try another size or occasion."}</p>}
    {data?.pages > 1 && <nav aria-label="Catalog pages" className="flex justify-center items-center gap-5 my-8"><button disabled={page <= 1 || loading} onClick={() => { setPage(p => p - 1); window.scrollTo({ top: 0, behavior: "smooth" }); }} className="min-h-11 px-5 bg-white border border-line rounded-full disabled:opacity-40">{t("Previous")}</button><span className="text-sm text-ink">Page {data?.page || page} of {data.pages}</span><button disabled={page >= data.pages || loading} onClick={() => { setPage(p => p + 1); window.scrollTo({ top: 0, behavior: "smooth" }); }} className="min-h-11 px-5 bg-white border border-line rounded-full disabled:opacity-40">{t("Next")}</button></nav>}
    {copyTray.length > 0 && <div className="fixed bottom-24 sm:bottom-5 right-5 z-[70] w-[calc(100%-2rem)] max-w-md pointer-events-none" data-testid="listing-copy-tray">
      {!copyTrayOpen ? <button type="button" onClick={() => setCopyTrayOpen(true)} data-testid="open-listing-copy-tray" className="pointer-events-auto ml-auto flex min-h-12 items-center gap-2 rounded-full bg-ink px-4 text-sm font-black text-white shadow-lift">Listing tray · {copyTray.length}</button> : (
        <section className="pointer-events-auto rounded-3xl border border-line bg-white p-4 shadow-lift" aria-label="Listing copy tray">
          <div className="flex items-center justify-between gap-3"><div><p className="text-xs font-black uppercase tracking-wide text-brand">{t("Listing copy tray")}</p><p className="text-sm font-bold text-ink">{copyTray.length} item{copyTray.length === 1 ? "" : "s"} ready to paste</p></div><button type="button" onClick={() => setCopyTrayOpen(false)} aria-label="Close listing tray" className="h-9 w-9 rounded-full border border-line"><X size={15} className="mx-auto" /></button></div>
          <div className="mt-3 max-h-[62vh] overflow-y-auto pr-1" data-testid="copy-tray-worn-layout">
            <OutfitComposition
              items={copyTray.map((entry) => ({ ...itemFromCatalog(entry.product, entry.variant, "clothing"), key: entry.key }))}
              onRemove={(item) => setCopyTray((items) => items.filter((x) => x.key !== item.key))}
              showDetails
            />
          </div>
          <div className="mt-3 grid grid-cols-2 gap-2"><button type="button" onClick={() => { setCopyTray([]); setCopyTrayOpen(false); }} data-testid="clear-listing-copy-tray" className="min-h-10 rounded-full border border-line text-xs font-bold text-ink-soft">{t("Clear")}</button><button type="button" onClick={pasteCopyTray} data-testid="paste-listing-copy-tray" className="min-h-10 rounded-full bg-brand text-xs font-black text-white">{t("Done — paste into draft")}</button></div>
          <p className="mt-2 text-[11px] text-ink-soft">Paste goes into your current styling-studio draft. Nothing publishes automatically.</p>
        </section>)}
    </div>}
    {coordinationOpen && coordinationColorsReady && <ColorCoordinationModal mainColor={selectedColorValues[0].color} accentColor={selectedColorValues[1].color} preferredSizes={sizeList(filters.size)} department={filters.department} onClose={() => setCoordinationOpen(false)} onAdd={addGeneratedCoordination} />}
    <p className="text-xs text-ink-soft mt-6">Checkout, payment, shipping and returns stay with the merchant. Parents choose the final size. Product images are shown without child models so each garment can be judged honestly. <Link className="underline" to="/affiliate-disclosure">{t("Affiliate disclosure")}</Link></p>
  </div>;
}
