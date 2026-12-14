import React, { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { ArrowRight, BookmarkPlus, Check, ChevronDown, Info, Pencil, RotateCcw, User } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "./ui/popover";
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "./ui/sheet";
import api from "../lib/apiClient";
import { BrandMultiSelect } from "./BrandMultiSelect";
import { Editable } from "./Editable";
import { useI18n } from "../i18n";

export const WHOM = [
  { v: "kids_only", label: "All the children" },
  { v: "boys", label: "All the boys" },
  { v: "girls", label: "All the girls" },
  { v: "pick", label: "Custom" },
];
export const OCCASIONS = [
  { v: "weekday", label: "Weekday" },
  { v: "school", label: "School" },
  { v: "shabbos", label: "Shabbos" },
  { v: "wedding_formal", label: "Wedding / Formal" },
  { v: "yom_tov", label: "Yom Tov" },
  { v: "family_photos", label: "Family Photos" },
  { v: "pajamas", label: "Pajamas" },
];
export const PUBLIC_OCCASIONS = OCCASIONS.filter((o) => o.v !== "family_photos");
export const SEASONS = [
  { v: "all_seasons", label: "All Seasons" },
  { v: "spring", label: "Spring" },
  { v: "summer", label: "Summer" },
  { v: "fall", label: "Fall" },
  { v: "winter", label: "Winter" },
];
export const SLEEPWEAR = [
  { v: "nightgown", label: "Nightgown" },
  { v: "pajama_set", label: "Pajama set" },
];
// Owner decision: "Pajama set" = retailer-verified pajamas, two-piece OR one-piece/footed. Nightgown stays strict.
export const SLEEPWEAR_RULE = "Pajama set includes retailer-verified pajamas, whether two-piece or one-piece/footed. Nightgown shows only verified nightgowns; we never substitute between them. Filters apply per child's own piece.";
const MATCH = [
  { v: "exact_match", label: "Exact Match", sub: "The same recognizable outfit, print, fabric and style for everyone, using the available baby, boy and girl versions." },
  { v: "coordinating", label: "Coordinating", sub: "Different outfits chosen to look beautiful together through coordinated colors, fabrics, prints and style." },
];
const FINISHING = [
  { v: "socks", label: "Socks or tights" },
  { v: "hair", label: "Hair accessories" },
  { v: "jewelry", label: "Jewelry" },
  { v: "footwear", label: "Footwear" },
];
const BRAND_MODES = [
  { v: "prefer", label: "Prefer these brands", sub: "Show these first, but include other complete matches." },
  { v: "only", label: "Only these brands", sub: "No results from other brands; the brand must cover every selected child." },
];
// Occasions: `occasions` (array) is the source of truth; `occasion` mirrors it as a comma list for the API, URL and saved searches.
// Several occasions = sets labelled appropriate for EVERY selected occasion (owner rule). Pajamas is exclusive.
export const occasionsOf = (c) => {
  const raw = Array.isArray(c?.occasions) && c.occasions.length ? c.occasions : String(c?.occasion || "").split(",");
  const list = raw.map((v) => String(v).trim()).filter((v) => OCCASIONS.some((o) => o.v === v));
  return list.length ? [...new Set(list)] : ["weekday"];
};
export const withOccasions = (list) => ({ occasions: list, occasion: list.join(",") });
export const occasionsLabel = (list) => list.map((v) => (OCCASIONS.find((o) => o.v === v) || {}).label || v).join(" + ");
export const DEFAULT_CRITERIA = { whom: "kids_only", occasion: "weekday", occasions: ["weekday"], season: "all_seasons", sleepwear_style: "", match_type: "coordinating", specific_brand: false, brands: [], brand_mode: "prefer", complete_the_look: false, finishing_pieces: [], color_relationship: false, colors: [], budget_type: "family", budget_amount: "", child_ids: [] };

export function Pill({ active, onClick, children, testid, disabled, role = "button", pressedAttr }) {
  const aria = role === "radio" || role === "switch" ? { "aria-checked": !!active } : { "aria-pressed": !!active };
  return (
    <button type="button" onClick={onClick} data-testid={testid} role={role} disabled={disabled} {...aria}
      className={`min-h-[44px] px-4 rounded-full text-sm font-semibold inline-flex items-center gap-1.5 border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${
        disabled ? "bg-cream/60 text-ink-muted/50 border-line cursor-not-allowed"
        : active ? "bg-brand text-white border-brand" : "bg-white text-ink-soft border-line hover:border-brand/50 hover:bg-blush/40"}`}>
      {active && <Check size={14} />}
      {children}
    </button>
  );
}

function useIsMobile() {
  const [m, setM] = useState(() => typeof window !== "undefined" && window.matchMedia("(max-width: 767px)").matches);
  useEffect(() => { const mq = window.matchMedia("(max-width: 767px)"); const fn = (e) => setM(e.matches); mq.addEventListener("change", fn); return () => mq.removeEventListener("change", fn); }, []);
  return m;
}

function More({ id, summary = "More information", children }) {
  return (
    <details className="mt-2 text-xs text-ink-muted" data-testid={id}>
      <summary className="inline-flex items-center gap-1 cursor-pointer font-semibold text-brand hover:underline list-none [&::-webkit-details-marker]:hidden"><Info size={12} /> {summary}</summary>
      <div className="mt-1.5 leading-relaxed">{children}</div>
    </details>
  );
}

// One compact control in the 2×4 grid: label, current answer, chevron. Opens a popover (desktop) or bottom sheet (phone).
function Control({ id, label, value, open, onOpenChange, children, title, mobile, testid, beforeClose }) {
  const { t } = useI18n();
  const change = (o) => { if (!o && beforeClose && beforeClose() === false) return; onOpenChange(o); };
  const trigger = (
    <button type="button" data-testid={testid} aria-haspopup="dialog" aria-expanded={open} className={`w-full min-h-[64px] text-left rounded-2xl border px-3.5 py-2.5 bg-white transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${open ? "border-brand shadow-sm" : "border-line hover:border-brand/50"}`}>
      <span className="block text-[11px] font-bold uppercase tracking-wider text-ink-muted">{t(label)}</span>
      <span className="mt-0.5 flex items-center justify-between gap-2">
        <span className="text-sm font-semibold text-ink truncate" data-testid={`${testid}-value`}>{value}</span>
        <ChevronDown size={16} className={`shrink-0 text-brand transition-transform ${open ? "rotate-180" : ""}`} />
      </span>
    </button>
  );
  const doneRow = (
    <div className="mt-4 flex justify-end">
      <button type="button" onClick={() => change(false)} data-testid={`${testid}-done`} className="h-10 px-5 rounded-full bg-brand text-white text-sm font-bold hover:bg-brand-hover transition-colors">{t("Done")}</button>
    </div>
  );
  const body = (
    <div data-testid={`${testid}-popup`}>
      <p className="text-xs font-bold uppercase tracking-wider text-ink-muted mb-3">{t(title || label)}</p>
      {children}
      {doneRow}
    </div>
  );
  if (mobile) {
    return (
      <Sheet open={open} onOpenChange={change}>
        <SheetTrigger asChild>{trigger}</SheetTrigger>
        <SheetContent side="bottom" className="rounded-t-3xl max-h-[85vh] overflow-y-auto p-5 pb-8"><SheetTitle className="sr-only">{title || label}</SheetTitle><SheetDescription className="sr-only">{t("Choose an option, then tap Done.")}</SheetDescription>{body}</SheetContent>
      </Sheet>
    );
  }
  return (
    <Popover open={open} onOpenChange={change}>
      <PopoverTrigger asChild>{trigger}</PopoverTrigger>
      <PopoverContent side="bottom" align="start" sideOffset={6} collisionPadding={12} className="flex max-h-[min(72vh,640px)] w-[min(92vw,380px)] flex-col overflow-hidden rounded-2xl border border-line bg-white p-0 shadow-lg" aria-label={title || label}>
        <div className="overflow-y-auto p-4 pb-1" data-testid={`${testid}-popup-scroll`}>
          <p className="text-xs font-bold uppercase tracking-wider text-ink-muted mb-3">{t(title || label)}</p>
          {children}
        </div>
        <div className="border-t border-line/60 bg-white px-4 py-2.5 shadow-[0_-4px_10px_rgba(0,0,0,0.06)]">{doneRow}</div>
      </PopoverContent>
    </Popover>
  );
}

function Opt({ active, onClick, testid, children, role = "radio", sub }) {
  return (
    <button type="button" role={role} aria-checked={!!active} onClick={onClick} data-testid={testid} className={`w-full min-h-[44px] flex items-center gap-2.5 rounded-xl px-3 py-2 text-left text-sm border transition-colors ${active ? "border-brand bg-blush text-ink font-semibold" : "border-transparent text-ink-soft hover:bg-cream"}`}>
      <span className={`w-5 h-5 shrink-0 rounded-full border flex items-center justify-center ${role === "checkbox" ? "rounded-md" : ""} ${active ? "bg-brand border-brand text-white" : "border-line bg-white"}`}>{active && <Check size={13} />}</span>
      <span className="min-w-0 flex-1"><span className="block">{children}</span>{sub && <span className="block text-xs text-ink-muted font-normal">{sub}</span>}</span>
    </button>
  );
}


const COLOR_HEX = { red: "#e11d48", orange: "#f97316", yellow: "#eab308", green: "#16a34a", blue: "#3b82f6", navy: "#16264e", purple: "#8b5cf6", pink: "#ec4899", cream: "#f5e7c6", white: "#ffffff", grey: "#9ca3af", black: "#111827", brown: "#92400e" };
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
function describeShade(hex) {
  const { h, s, l } = hexToHsl(hex);
  if (l <= 0.09) return "black";
  if (l >= 0.93) return "white";
  if (s < 0.12) return "grey";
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
function familyForPosition(position, tone, hex) {
  if (position >= 450) return tone < 62 ? "cream" : "white";
  if (position >= 425) return "grey";
  if (position >= 410) return "black";
  if (position >= 385) return "navy";
  if (position >= 360) return "brown";
  const base = describeShade(hex).replace(/^deep |^light /, "");
  return { burgundy: "red", olive: "green", gray: "grey" }[base] || base;
}
const FIRST_COLOR_GRADIENT = "linear-gradient(90deg,hsl(0 85% 52%) 0%,hsl(35 90% 50%) 7%,hsl(60 85% 48%) 12%,hsl(135 65% 38%) 27%,hsl(205 80% 48%) 41%,hsl(250 65% 48%) 50%,hsl(300 70% 50%) 60%,hsl(345 85% 55%) 69%,hsl(359 85% 52%) 71.8%,#a04a38 72.1%,#7b4a2e 75.2%,#6f4127 77.2%,#14284f 82.2%,#050505 85.2%,#9a9a9a 90.2%,#f4ead7 95.2%,#ffffff 100%)";
export function RainbowColorPicker({ value = [], onChange, maxColors = 3, helpText = null }) {
  const { t } = useI18n();
  const [hue, setHue] = useState(486);
  const [tone, setTone] = useState(62);
  const color = shadeFor(hue, tone);
  const family = familyForPosition(hue, tone, color);
  const add = (c = family) => {
    if (value.includes(c)) return;
    if (maxColors === 1) onChange([c]);
    else if (value.length < maxColors) onChange([...value, c]);
  };
  const remove = (c) => onChange(value.filter((x) => x !== c));
  return (
    <div data-testid="rainbow-color-picker" className="space-y-3">
      <p className="text-xs text-ink-soft">{helpText || t(`Choose up to ${maxColors} color${maxColors === 1 ? "" : "s"}. Sets must include the color families you choose.`)}</p>
      <div className="rounded-2xl border border-line p-3 bg-white space-y-2">
        <div className="flex items-center justify-between gap-3 mb-1"><span className="text-xs font-bold text-ink-soft">{t("Rainbow color slider")}</span><span className="inline-flex items-center gap-1.5 text-xs font-bold text-ink capitalize" data-testid="color-current"><span className="w-4 h-4 rounded-full border border-line shadow-inner" style={{ background: color }} />{t("Slider is on")}: {t(family)}</span></div>
        <input type="range" min="0" max="499" step="1" value={hue} onChange={(e) => setHue(Number(e.target.value))} aria-label={t("Slide through the color rainbow and neutrals")} data-testid="color-rainbow-slider" className="w-full h-[26px] rounded-full appearance-none cursor-pointer siblingo-range-thumb bg-transparent" style={{ "--thumb-fill": baseColorForPosition(hue), background: FIRST_COLOR_GRADIENT + ", linear-gradient(rgba(82,62,72,0.28), rgba(82,62,72,0.28))", backgroundSize: "100% 6px, 100% 8px", backgroundPosition: "center, center", backgroundRepeat: "no-repeat, no-repeat", backgroundClip: "padding-box", border: "none", boxShadow: "none" }} />
        <div className="flex justify-between gap-3 text-[10px] font-semibold text-ink-muted" aria-hidden="true"><span>{t("Rainbow")}</span></div>
        <input type="range" min="0" max="100" step="1" value={tone} onChange={(e) => setTone(Number(e.target.value))} aria-label={t("Slide lighter or deeper")} data-testid="color-shade-slider" className="w-full h-[26px] rounded-full appearance-none cursor-pointer siblingo-range-thumb bg-transparent" style={{ "--thumb-fill": shadeFor(hue, tone), background: `linear-gradient(90deg,${shadeFor(hue, 0)} 0%,${shadeFor(hue, 25)} 25%,${shadeFor(hue, 50)} 50%,${shadeFor(hue, 75)} 75%,${shadeFor(hue, 100)} 100%)` + ", linear-gradient(rgba(82,62,72,0.28), rgba(82,62,72,0.28))", backgroundSize: "100% 6px, 100% 8px", backgroundPosition: "center, center", backgroundRepeat: "no-repeat, no-repeat", backgroundClip: "padding-box", border: "none", boxShadow: "none" }} />
        <div className="flex justify-between text-[10px] font-semibold text-ink-muted -mt-1"><span>{t("deeper version")}</span><span>{t("lighter version")}</span></div>
        <button type="button" onClick={() => add()} disabled={value.includes(family) || (maxColors !== 1 && value.length >= maxColors)} data-testid="color-add-rainbow" className="mt-1 h-10 px-4 rounded-full bg-brand text-white text-sm font-bold disabled:opacity-40">{maxColors === 1 ? t("Use this color") : t("Add this color")}</button>
      </div>
      <div className="flex flex-wrap gap-1.5" data-testid="selected-color-chips">
        {value.length === 0 && <span className="text-xs text-ink-muted">{t("No color selected — all colors are included.")}</span>}
        {value.map((c) => <button key={c} type="button" onClick={() => remove(c)} data-testid={`selected-color-${c}`} className="h-9 px-3 rounded-full bg-blush border border-brand/30 text-xs font-bold text-brand inline-flex items-center gap-1.5 capitalize"><span className="w-3.5 h-3.5 rounded-full border border-line" style={{ background: COLOR_HEX[c] || color }} />{t(c)} ×</button>)}
      </div>
    </div>
  );
}

export function FamilyFilterPanel({ criteria, setCriteria, family, user, selectWhom, audienceZero, loading, saving, onBuild, onSave, onReset, kids, openId, setOpenId, onOccasionChange }) {
  const { t } = useI18n();
  const [ready, setReady] = useState(null);
  const lastWarn = useRef("");
  const mobile = useIsMobile();
  const set = (patch) => setCriteria((cr) => ({ ...cr, ...(typeof patch === "function" ? patch(cr) : patch) }));
  const childKey = criteria.child_ids.join(",");
  const openFor = (id) => (o) => setOpenId(o ? id : (openId === id ? null : openId));
  const pick = (id, patch) => { set(patch); setOpenId(null); };
  const [readyTry, setReadyTry] = useState(0);
  const [exactCollectionsAvailable, setExactCollectionsAvailable] = useState(null);
  const [coordinatingCollectionsAvailable, setCoordinatingCollectionsAvailable] = useState(null);
  useEffect(() => {
    let active = true;
    api.get("/collections").then(({ data }) => {
      const arr = Array.isArray(data) ? data : (data?.collections || data?.results || []);
      if (!active) return;
      setExactCollectionsAvailable(arr.some((c) => c?.match_type === "exact_match"));
      setCoordinatingCollectionsAvailable(arr.some((c) => c?.match_type !== "exact_match"));
    }).catch(() => {
      if (!active) return;
      setExactCollectionsAvailable(false);
      setCoordinatingCollectionsAvailable(false);
    });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    if (exactCollectionsAvailable === false && criteria.match_type === "exact_match" && coordinatingCollectionsAvailable !== false) set({ match_type: "coordinating" });
    if (coordinatingCollectionsAvailable === false && criteria.match_type === "coordinating" && exactCollectionsAvailable) set({ match_type: "exact_match" });
  }, [exactCollectionsAvailable, coordinatingCollectionsAvailable, criteria.match_type]); // eslint-disable-line react-hooks/exhaustive-deps
  const availableMatchOptions = MATCH.filter((o) => (o.v === "exact_match" ? exactCollectionsAvailable : coordinatingCollectionsAvailable !== false));
  const matchOptions = availableMatchOptions.length ? availableMatchOptions : MATCH.filter((o) => o.v === "coordinating");
  const guestKey = user ? "" : (family?.children || []).map((c) => `${c.id}:${c.type}`).join(",");
  useEffect(() => {
    if (!criteria.specific_brand) return;
    if (!kids?.length) { setReady({ brands: [], names: [], no_children: true, message: user ? "Choose at least one child above to see which brands currently have approved sets that cover them." : "Add a child above (age group is enough) to see which brands currently have approved sets that cover them." }); return; }
    setReady(null);
    // Brands offered = brands of approved live sets that cover this exact selection (never chart-only brands).
    const body = { ...criteria, ...withOccasions(occasionsOf(criteria)), specific_brand: false, brands: [], budget_amount: null, guest_children: user ? [] : (family?.children || []) };
    api.post("/match/brands", body).then(({ data }) => {
      setReady(data);
      const ok = new Set(data.names);
      const gone = (criteria.brands || []).filter((b) => !ok.has(b));
      if (gone.length) {
        const key = gone.join("|") + childKey + criteria.occasion + criteria.brand_mode;
        if (lastWarn.current !== key) { lastWarn.current = key; toast.info(`${gone.join(", ")} ${gone.length === 1 ? "has" : "have"} no approved sets covering this selection and ${gone.length === 1 ? "was" : "were"} removed from this search. Your saved preferences are unchanged.`); }
        set({ brands: (criteria.brands || []).filter((b) => ok.has(b)) });
      }
    }).catch((err) => setReady({ brands: [], names: [], error: true, message: err?.response?.status === 401 ? "Your session has ended — sign in again to see brand availability." : "Couldn't load brand availability right now. Check your connection and try again." }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [criteria.specific_brand, criteria.occasion, criteria.season, criteria.sleepwear_style, criteria.match_type, childKey, criteria.brand_mode, guestKey, kids?.length, readyTry]);
  const allKids = (family && family.children) || [];
  const selectedKids = allKids.filter((c) => criteria.child_ids.includes(c.id));
  const whomLabel = criteria.whom === "pick" ? `${t("Custom")} · ${selectedKids.length} ${selectedKids.length === 1 ? t("child") : t("children")}` : t((WHOM.find((w) => w.v === criteria.whom) || {}).label || "");
  const occList = occasionsOf(criteria);
  const occLabelTr = (list) => list.map((v) => t((OCCASIONS.find((o) => o.v === v) || {}).label || v)).join(" + ");
  const occLabel = occList.length > 1 ? `${occLabelTr(occList)} · ${t("all")} ${occList.length}` : occLabelTr(occList);
  const toggleOccasion = (v) => { if (!(occList.includes(v) && occList.length === 1) && onOccasionChange) onOccasionChange(); set((cr) => {
    const cur = occasionsOf(cr);
    let next;
    if (v === "pajamas") next = ["pajamas"];
    else if (cur.includes(v)) next = cur.length > 1 ? cur.filter((x) => x !== v) : cur;
    else next = [...cur.filter((x) => x !== "pajamas"), v];
    return { ...withOccasions(next), sleepwear_style: next.includes("pajamas") ? cr.sleepwear_style : "" };
  });};
  const seasonLabel = t((SEASONS.find((o) => o.v === (criteria.season || "all_seasons")) || {}).label || "");
  const sleepLabel = criteria.sleepwear_style ? t((SLEEPWEAR.find((o) => o.v === criteria.sleepwear_style) || {}).label || "") : (user ? t("Each child's preference") : t("Either style (guest default)"));
  const matchLabel = t((MATCH.find((o) => o.v === criteria.match_type) || {}).label || "");
  const lookLabel = criteria.finishing_pieces.length ? `${criteria.finishing_pieces.length} ${criteria.finishing_pieces.length === 1 ? t("add-on") : t("add-ons")}` : t("None");
  const brandLabel = !criteria.specific_brand || criteria.brands.length === 0 ? t("Any brand") : `${criteria.brand_mode === "only" ? t("Only") : t("Prefer")}: ${criteria.brands.join(", ")}`;
  const colorText = (criteria.colors || []).length ? criteria.colors.map((c) => t(c)).join(", ") : t("Any colors");
  const budgetLabel = criteria.budget_amount ? `${criteria.budget_type === "per_child" ? t("Per child") : t("Whole family")} · $${Number(criteria.budget_amount).toLocaleString()}` : t("No budget set");
  // The input edits a local draft; only valid values (blank = unlimited, 0 = valid) are committed to the search.
  const [budgetDraft, setBudgetDraft] = useState(criteria.budget_amount);
  const [budgetError, setBudgetError] = useState("");
  useEffect(() => { if (openId === "budget") { setBudgetDraft(criteria.budget_amount); setBudgetError(""); } }, [openId]); // eslint-disable-line react-hooks/exhaustive-deps
  const budgetInvalidMsg = () => criteria.budget_amount
    ? `Enter an amount of $0 or more. Your previous budget (${budgetLabel}) has not changed.`
    : "Enter an amount of $0 or more. No budget is applied — the search stays unlimited until you enter a valid amount.";
  // Plain text field (not type=number): no spinner, arrow-key or mouse-wheel stepping can silently turn a cleared field into 0.
  const onBudget = (e) => {
    const v = e.target.value.trim();
    setBudgetDraft(e.target.value);
    if (v === "") { setBudgetError(""); set({ budget_amount: "" }); return; }
    if (!/^\d+(\.\d{0,2})?$/.test(v)) { setBudgetError(budgetInvalidMsg()); return; }
    setBudgetError("");
    set({ budget_amount: v });
  };
  // Done must not close the Budget panel while the draft is invalid; the field is focused instead.
  const budgetBeforeClose = () => { if (budgetError) { document.getElementById("budget-amount")?.focus(); return false; } return true; };
  const pajamas = occList.includes("pajamas");
  const controls = [
    { id: "whom", label: "Shopping for", value: whomLabel, testid: "filter-whom", body: (
      <div className="space-y-1" role="radiogroup" aria-label="Who are we shopping for?">
        {WHOM.map((o) => <Opt key={o.v} active={criteria.whom === o.v} onClick={() => selectWhom(o.v)} testid={`whom-${o.v}`}>{t(o.label)}</Opt>)}
        <div className="pt-2 mt-1 border-t border-line/70" role="group" aria-label="Children">
          <p className="text-[11px] font-semibold text-ink-muted px-1 mb-1">{criteria.whom === "pick" ? t("Tick each child to include") : t("Children in this search (tap to include or leave out)")}</p>
          {kids.map((c) => { const on = criteria.child_ids.includes(c.id); return <Opt key={c.id} role="checkbox" active={on} onClick={() => set((cr) => ({ whom: "pick", child_ids: on ? cr.child_ids.filter((x) => x !== c.id) : [...cr.child_ids, c.id] }))} testid={on ? `session-chip-${c.id}` : `session-add-${c.id}`}>{c.nickname}</Opt>; })}
          {criteria.child_ids.length === 0 && <p className="text-xs text-gold-text font-semibold px-1 mt-1" data-testid="whom-empty-note">{t("Choose at least one child — matching results include only sets with a size for every child you pick.")}</p>}
          <a href="/family-profile" className="inline-flex items-center gap-1 mt-2 px-1 text-xs font-semibold text-brand hover:underline" data-testid="whom-manage-children"><User size={12} /> {t("Add or manage children")}</a>
        </div>
      </div>) },
    { id: "occasion", label: "Occasion", value: occLabel, testid: "filter-occasion", body: (
      <div>
        <div className="space-y-1" role="group" aria-label="Occasion — choose one or more">
          {PUBLIC_OCCASIONS.map((o) => <Opt key={o.v} role="checkbox" active={occList.includes(o.v)} onClick={() => toggleOccasion(o.v)} testid={`occasion-${o.v}`} sub={o.v === "pajamas" ? t("Pajamas is its own occasion and is never combined.") : undefined}>{t(o.label)}</Opt>)}
        </div>
        <p className="text-xs text-ink-muted mt-2 px-1" data-testid="occasion-rule-note">{occList.length > 1 ? t("Showing sets appropriate for every selected occasion.") : t("Pick several occasions to see only sets labelled appropriate for all of them.")}</p>
      </div>) },
    { id: "season", label: "Season", value: seasonLabel, testid: "filter-season", body: <div className="space-y-1" role="radiogroup" aria-label="Season">{SEASONS.map((o) => <Opt key={o.v} active={(criteria.season || "all_seasons") === o.v} onClick={() => pick("season", { season: o.v })} testid={`season-${o.v}`}>{t(o.label)}</Opt>)}</div> },
    ...(pajamas ? [{ id: "sleepwear", label: "Sleepwear style", value: sleepLabel, testid: "filter-sleepwear", body: (
      <div>
        <div className="space-y-1" role="radiogroup" aria-label="Sleepwear style">
          {user
            ? <Opt active={!criteria.sleepwear_style} onClick={() => pick("sleepwear", { sleepwear_style: "" })} testid="sleepwear-style-profile" sub={t("Each girl's saved preference (Nightgown only / Pajama set only / Either) always applies.")}>{t("Each child's preference")}</Opt>
            : <Opt active={!criteria.sleepwear_style} onClick={() => pick("sleepwear", { sleepwear_style: "" })} testid="sleepwear-style-profile" sub={t("Guest children have no saved preference, so girls match nightgowns or pajama sets. Pick a style below to narrow this search.")}>{t("Either style (guest default)")}</Opt>}
          {SLEEPWEAR.map((o) => <Opt key={o.v} active={criteria.sleepwear_style === o.v} onClick={() => pick("sleepwear", { sleepwear_style: o.v })} testid={`sleepwear-filter-${o.v}`}>{t(o.label)}</Opt>)}
        </div>
        <More id="sleepwear-more"><span data-testid="sleepwear-style-note">{t(SLEEPWEAR_RULE)} {user ? t("Set each child's preference in the Family Profile.") : t("Sign in to save a per-child preference in the Family Profile.")}</span></More>
      </div>) }] : []),
    { id: "match", label: "Matching style", value: matchLabel, testid: "filter-match", body: (
      <div>
        <div className="space-y-1" role="radiogroup" aria-label="Matching style">{matchOptions.map((o) => <Opt key={o.v} active={criteria.match_type === o.v} onClick={() => pick("match", { match_type: o.v })} testid={`match-${o.v}`} sub={t(o.sub)}>{t(o.label)}</Opt>)}</div>
        <More id="match-more">{exactCollectionsAvailable ? "Exact Match finds one identical-looking outfit for every child. Coordinating finds different outfits designed to go together in color and style. Both always cover every selected child." : "Coordinating finds different outfits designed to go together in color and style while covering every selected child."}</More>
      </div>) },
    { id: "look", label: "Complete the Look", value: lookLabel, testid: "filter-look", body: (
      <div data-testid="complete-the-look-section">
        <p className="text-xs text-ink-soft px-1">{t("Choose any finishing pieces you want added. Leave them all unpressed for none.")}</p>
        <div className="mt-2 flex flex-wrap gap-2 px-1" role="group" aria-label="Finishing pieces">
          <Pill active={criteria.finishing_pieces.length === FINISHING.length} onClick={() => set((cr) => { const all = cr.finishing_pieces.length === FINISHING.length; const next = all ? [] : FINISHING.map((f) => f.v); return { finishing_pieces: next, complete_the_look: next.length > 0 }; })} testid="finishing-select-all">{t("Select all")}</Pill>
          {FINISHING.map((f) => { const on = criteria.finishing_pieces.includes(f.v); return <Pill key={f.v} active={on} onClick={() => set((cr) => { const next = on ? cr.finishing_pieces.filter((x) => x !== f.v) : [...cr.finishing_pieces, f.v]; return { finishing_pieces: next, complete_the_look: next.length > 0 }; })} testid={`finishing-${f.v}`}>{t(f.label)}</Pill>; })}
        </div>
        <More id="finishing-more">{t("Finishing pieces are optional — they never replace a missing main outfit or drop a child. Only pieces appropriate for the selected children and supported by the listing are shown.")}</More>
      </div>) },
    { id: "brand", label: "Brand", value: brandLabel, testid: "filter-brand", body: (
      <div data-testid="specific-brand-section">
        <Opt role="switch" active={!!criteria.specific_brand} onClick={() => set((cr) => {
          const turningOn = !cr.specific_brand;
          const prefillBrands = turningOn && (!cr.brands || cr.brands.length === 0) && user?.favorite_brands?.length ? user.favorite_brands : cr.brands;
          const prefillMode = turningOn && user?.favorite_brand_mode ? user.favorite_brand_mode : cr.brand_mode;
          return { specific_brand: turningOn, brands: prefillBrands || [], brand_mode: prefillMode || "prefer" };
        })} testid="specific-brand-toggle" sub={t("Prefer or require brands that currently have approved sets covering the selected children.")}>{t("Specific Brand")}</Opt>
        {criteria.specific_brand && (
          <div className="mt-2 px-1">
            {user?.favorite_brands?.length > 0 && <p className="text-xs text-ink-muted mb-1" data-testid="specific-brand-prefill-note">Prefilled from your preferred sizing brands — changes apply to this search only.</p>}
            <div role="radiogroup" aria-label="Brand mode" className="flex flex-wrap gap-2 mb-1">
              {BRAND_MODES.map((m) => <Pill key={m.v} role="radio" active={criteria.brand_mode === m.v} onClick={() => set({ brand_mode: m.v })} testid={`brand-mode-${m.v}`}>{t(m.label)}</Pill>)}
            </div>
            <p className="text-xs text-ink-muted" data-testid="brand-mode-help">{t(BRAND_MODES.find((m) => m.v === criteria.brand_mode)?.sub || "")}</p>
            {criteria.brands.length === 0 && <p className="text-xs font-semibold text-gold-text mt-1" data-testid="brand-choose-prompt">{t("Choose a brand — until you do, this search includes any brand.")}</p>}
            <BrandMultiSelect value={criteria.brands} onChange={(brands) => set({ brands })} testidPrefix="search-brand" options={ready?.brands || []} loading={!ready} message={ready?.message} state={ready?.error ? "error" : ready?.no_children ? "no_children" : undefined} onRetry={() => setReadyTry((n) => n + 1)} />
            {ready?.chart_reference?.length > 0 && <p className="text-[11px] text-ink-muted mt-2" data-testid="brand-chart-reference-note">Size-chart reference coverage only (not available listings): {ready.chart_reference.join(", ")}.</p>}
          </div>
        )}
      </div>) },
    { id: "budget", label: "Budget", value: budgetLabel, testid: "filter-budget", body: (
      <div>
        <p className="text-[11px] font-semibold text-ink-muted mb-1.5">{t("Budget type")}</p>
        <div role="radiogroup" aria-label={t("Budget type")} className="flex flex-wrap gap-2">
          {["family", "per_child"].map((b) => <Pill key={b} role="radio" active={criteria.budget_type === b} onClick={() => set({ budget_type: b })} testid={`budget-${b}`}>{b === "family" ? t("Whole family") : t("Per child")}</Pill>)}
        </div>
        <label htmlFor="budget-amount" id="budget-amount-label" className="block text-[11px] font-semibold text-ink-muted mt-3 mb-1.5">{criteria.budget_type === "per_child" ? t("Amount per child ($, optional)") : t("Total family amount ($, optional)")}</label>
        <input id="budget-amount" data-testid="budget-amount-input" type="text" inputMode="decimal" autoComplete="off" aria-labelledby="budget-amount-label" aria-invalid={!!budgetError} aria-describedby={budgetError ? "budget-error" : undefined} value={budgetDraft}
          onChange={onBudget}
          placeholder={criteria.budget_type === "per_child" ? "e.g. 40" : "e.g. 150"} className={`w-full h-11 px-4 rounded-full border bg-white focus:border-brand outline-none text-sm ${budgetError ? "border-red-400" : "border-line"}`} />
        {budgetError ? <p id="budget-error" role="alert" data-testid="budget-error" className="text-xs font-semibold text-red-600 mt-1.5">{budgetError}</p> : <p className="text-xs text-ink-muted mt-1.5">{t("Optional. Leave blank for no budget limit; $0 is allowed.")}</p>}
      </div>), beforeClose: budgetBeforeClose },
  ];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2" data-testid="shopping-for-strip">
        <span className="text-xs font-bold uppercase tracking-wider text-ink-muted">{t("Shopping for:")}</span>
        {selectedKids.length === 0 && <span className="text-sm text-gold-text font-semibold" data-testid="shopping-for-none">{t("no child selected")}</span>}
        {selectedKids.map((c) => <span key={c.id} data-testid={`shopping-for-chip-${c.id}`} className="inline-flex items-center gap-1 h-8 px-3 rounded-full bg-blush text-brand text-xs font-bold border border-brand/30"><Check size={12} /> {c.nickname}</span>)}
        <button type="button" onClick={() => setOpenId("whom")} data-testid="shopping-for-edit" className="h-8 px-3 rounded-full text-xs font-semibold text-brand hover:bg-blush/60 inline-flex items-center gap-1 transition-colors"><Pencil size={12} /> {t("Edit")}</button>
      </div>
      <div className="bg-white rounded-3xl border border-line shadow-sm p-4 md:p-5" data-testid="family-filter-panel" id="family-filter-panel">
        <div className="grid gap-3 grid-cols-1 sm:grid-cols-2 xl:grid-cols-4" data-testid="filter-grid">
          {controls.map((c) => <Control key={c.id} id={c.id} label={c.label} value={c.value} testid={c.testid} mobile={mobile} open={openId === c.id} onOpenChange={openFor(c.id)} beforeClose={c.beforeClose}>{c.body}</Control>)}
        </div>
        <div className="mt-4 rounded-3xl border border-line bg-cream/35 p-3 md:p-4" data-testid="family-colors-open">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs font-bold uppercase tracking-wider text-ink-muted">{t("Colors")}</p>
            <span className="text-xs font-semibold text-ink-soft capitalize" data-testid="family-colors-value">{colorText}</span>
          </div>
          <RainbowColorPicker value={criteria.colors || []} onChange={(colors) => set({ colors })} />
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-3" data-testid="row-actions">
          <button type="button" onClick={onBuild} disabled={loading || audienceZero || criteria.child_ids.length === 0} data-testid="build-match-btn" className="h-12 px-7 rounded-full bg-brand text-white font-bold hover:bg-brand-hover active:scale-[0.98] transition-all inline-flex items-center gap-2 disabled:opacity-60 w-full sm:w-auto justify-center">
            {loading ? t("Finding sets…") : <><Editable id="deals.build-btn">{t("Find Matching Sets")}</Editable> <ArrowRight size={18} /></>}
          </button>
          <button type="button" onClick={onSave} disabled={saving || audienceZero || criteria.child_ids.length === 0} data-testid="save-search-btn-builder" className="h-11 px-5 rounded-full border border-brand/40 text-brand bg-white font-semibold text-sm hover:bg-blush/50 transition-colors inline-flex items-center gap-2 disabled:opacity-60 w-full sm:w-auto justify-center">
            <BookmarkPlus size={16} /> {saving ? t("Saving…") : t("Save search")}
          </button>
          <button type="button" onClick={onReset} data-testid="filters-reset" title="Back to the defaults: All the children · Weekday · All seasons · Any brand · no budget" className="h-11 px-3 rounded-full text-ink-muted text-sm font-semibold hover:text-brand inline-flex items-center gap-1.5 transition-colors"><RotateCcw size={14} /> {t("Reset to defaults")}</button>
          {criteria.child_ids.length === 0 && !audienceZero && <p className="basis-full text-xs text-gold-text font-semibold" data-testid="no-child-note">{t("Pick at least one child under Shopping for before searching.")}</p>}
        </div>
      </div>
    </div>
  );
}
