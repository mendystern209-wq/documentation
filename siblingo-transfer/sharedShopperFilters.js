const KEY = "siblingo-shared-shopper-filters-v1";

export const SHARED_CATALOG_KEYS = ["q", "occasion", "department", "category", "season", "lane", "section_world", "subcategory", "store", "size", "in_stock", "max_price", "colors", "compare"];
export const FAMILY_COLOR_NAMES = ["red", "orange", "yellow", "green", "blue", "navy", "purple", "pink", "cream", "white", "grey", "black", "brown"];

function readRaw() {
  try {
    const value = JSON.parse(localStorage.getItem(KEY) || "{}");
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch {
    return {};
  }
}

function writeRaw(value) {
  try { localStorage.setItem(KEY, JSON.stringify(value)); } catch {}
}

export function readSharedShopperFilters() {
  return readRaw();
}

export function patchSharedShopperFilters(patch) {
  const next = { ...readRaw(), ...patch, updated_at: new Date().toISOString() };
  writeRaw(next);
  return next;
}

export function clearCatalogSharedFilters() {
  const next = { ...readRaw() };
  for (const key of SHARED_CATALOG_KEYS) delete next[key];
  delete next.color_families;
  delete next.sort_preference;
  delete next.updated_at;
  writeRaw(next);
}

export function clearFamilySharedFilters() {
  const next = { ...readRaw() };
  delete next.occasion;
  delete next.season;
  delete next.store;
  delete next.lane;
  delete next.colors;
  delete next.color_families;
  delete next.updated_at;
  writeRaw(next);
}

export function catalogSharedPatch(shared = readRaw(), surface = "catalog") {
  const patch = {};
  for (const key of SHARED_CATALOG_KEYS) {
    if (shared[key] !== undefined) patch[key] = shared[key];
  }
  if (shared.sort_preference) {
    if (surface === "sale") patch.sort = { cheapest: "price", expensive: "price_desc", name: "name" }[shared.sort_preference];
    else patch.sort = { cheapest: "price_asc", expensive: "price_desc", name: "name" }[shared.sort_preference];
  }
  return patch;
}

export function catalogSharedSnapshot(filters) {
  const patch = {};
  for (const key of SHARED_CATALOG_KEYS) patch[key] = filters[key];
  patch.color_families = catalogColorFamilies(filters.colors);
  patch.sort_preference = { price_asc: "cheapest", price: "cheapest", price_desc: "expensive", name: "name" }[filters.sort] || "";
  return patch;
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

export function normalizeFamilyColor(value) {
  const raw = String(value || "").trim().toLowerCase().replace(/^deep\s+|^light\s+/, "");
  const mapped = { gray: "grey", burgundy: "red", olive: "green" }[raw] || raw;
  return FAMILY_COLOR_NAMES.includes(mapped) ? mapped : "";
}

export function familyColorFromHex(hex) {
  if (!String(hex || "").startsWith("#")) return normalizeFamilyColor(hex);
  const { h, s, l } = hexToHsl(hex);
  if (l <= 0.09) return "black";
  if (l >= 0.93) return "white";
  if (s < 0.12) return "grey";
  if (h < 13 || h >= 345) return l < 0.32 ? "red" : "red";
  if (h < 28) return l < 0.48 ? "brown" : "orange";
  if (h < 48) return l < 0.48 ? "green" : "yellow";
  if (h < 155) return "green";
  if (h < 255) return l < 0.42 ? "navy" : "blue";
  if (h < 292) return "purple";
  return "pink";
}

export function catalogColorFamilies(colorString) {
  return (colorString || "").split(",").map((part) => {
    const bits = String(part || "").split(":");
    const color = bits.length === 2 ? bits[1] : bits[0];
    return familyColorFromHex(color);
  }).filter(Boolean).slice(0, 3);
}

export function familyColorsToCatalog(colors) {
  const clean = (colors || []).map(normalizeFamilyColor).filter(Boolean).slice(0, 3);
  return clean.map((color, index) => `${index === 0 ? "main" : "accent"}:${color}`).join(",");
}

export function sharedFamilyPatch(shared = readRaw()) {
  const patch = {};
  if (shared.occasion) patch.occasion = shared.occasion;
  const sharedSeason = String(shared.season || "").toLowerCase();
  const broadSeason = ["spring", "summer", "fall", "winter"].find((season) => sharedSeason === season || sharedSeason.startsWith(`${season} `));
  if (broadSeason) patch.season = broadSeason;
  if (shared.store) patch.store = shared.store;
  if (shared.lane === "Boys" || shared.lane === "Girls") patch.lane = shared.lane;
  if (Array.isArray(shared.color_families)) patch.colors = shared.color_families.map(normalizeFamilyColor).filter(Boolean);
  else if (shared.colors) patch.colors = catalogColorFamilies(shared.colors);
  return patch;
}

export function familySharedSnapshot(criteria, occasions) {
  const occasionList = (occasions || []).filter((x) => ["weekday", "school", "shabbos", "yom_tov"].includes(x));
  const brands = criteria.specific_brand && criteria.brand_mode === "only" ? (criteria.brands || []).filter(Boolean) : [];
  return {
    occasion: occasionList.join(","),
    season: ["spring", "summer", "fall", "winter"].includes(criteria.season) ? criteria.season : "",
    store: brands.length === 1 ? brands[0] : "",
    lane: criteria.whom === "boys" ? "Boys" : criteria.whom === "girls" ? "Girls" : "",
    color_families: (criteria.colors || []).map(normalizeFamilyColor).filter(Boolean),
    colors: familyColorsToCatalog(criteria.colors || []),
  };
}

export function persistFamilySharedFilters(criteria, occasions) {
  const existing = readRaw();
  const snapshot = familySharedSnapshot(criteria, occasions);
  const nextFamilies = Array.isArray(snapshot.color_families) ? snapshot.color_families : [];
  const oldFamilies = Array.isArray(existing.color_families) ? existing.color_families.map(normalizeFamilyColor).filter(Boolean) : catalogColorFamilies(existing.colors);
  const patch = { ...snapshot };
  delete patch.colors;
  if (JSON.stringify(oldFamilies) !== JSON.stringify(nextFamilies)) patch.colors = familyColorsToCatalog(nextFamilies);
  return patchSharedShopperFilters(patch);
}
