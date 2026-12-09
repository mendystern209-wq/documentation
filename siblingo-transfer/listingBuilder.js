// Listing builder: head-to-toe items collected from the catalog, kept in localStorage until "Create listing".
export const BUILDER_KEY = "siblingo-listing-builder";
export const BUILDER_EVENT = "siblingo-builder-change";
export const MAX_ITEMS = 40;
const ONE_SIZE = /^(one size|os|o\/s|one-size|free size)$/i;

export const emptyBuilder = () => ({ version: 1, items: [], collection_id: "", listing_type: "head_to_toe", name: "" });

export function loadBuilder() {
  try {
    const raw = JSON.parse(localStorage.getItem(BUILDER_KEY) || "null");
    if (!raw || !Array.isArray(raw.items)) return emptyBuilder();
    return { ...emptyBuilder(), ...raw, items: raw.items.filter((i) => i && i.key && i.name && i.canonical_url) };
  } catch { return emptyBuilder(); }
}

export function saveBuilder(b) {
  try { localStorage.setItem(BUILDER_KEY, JSON.stringify(b)); } catch {}
  try { window.dispatchEvent(new CustomEvent(BUILDER_EVENT, { detail: b })); } catch {}
  return b;
}

// Sized clothing needs an exact chosen size; a genuine one-size product (single one-size variant or no sizes) does not.
export function requiresSize(product) {
  const sizes = productSizes(product);
  if (sizes.length === 0) return false;
  if (sizes.length === 1 && ONE_SIZE.test(String(sizes[0]).trim())) return false;
  return true;
}

export function productSizes(product) {
  if (Array.isArray(product?.variants)) return product.variants.map((v) => v.size || v.options?.map((o) => o.value).join(" / ")).filter(Boolean);
  return (product?.sizes || []).filter(Boolean);
}

export function audienceFor(product) {
  const txt = [...(product?.departments || []), product?.gender || "", product?.department || ""].join(" ").toLowerCase();
  const g = /girl/.test(txt), b = /boy/.test(txt), baby = /baby|infant|newborn/.test(txt);
  if (baby && !g && !b) return "baby";
  if (g && !b) return "girls";
  if (b && !g) return "boys";
  return "all";
}

// Mirrors backend size_display.display_size: casing + documented storefront typos only; meaning never changes.
export function displaySize(value) {
  const v = String(value || "").trim();
  const fixes = { "12m/8m": "12M/18M" };
  if (fixes[v.toLowerCase()]) return fixes[v.toLowerCase()];
  let m = v.match(/^(\d+)m(\d+)\/m$/i);
  if (m) return `${m[1]}M/${m[2]}M`;
  m = v.match(/^(\d+)m\/(\d+)$/i);
  if (m && Number(m[2]) > Number(m[1])) return `${m[1]}M/${m[2]}M`;
  return /^[0-9][0-9mxt/ ]{0,9}$/i.test(v) ? v.toUpperCase() : v;
}

export function itemFromCatalog(product, variant, kind = "clothing") {
  return {
    key: `${product.handle || product.id}::${variant?.id || variant?.size || "one-size"}`,
    source: product.handle ? "catalog" : "approved_product",
    name: product.title || product.name, retailer: product.retailer || "Lulu Kids",
    canonical_url: product.canonical_url, image_url: product.image_url || product.image || "",
    product_id: product.handle || product.id || "", external_partner: Boolean(product.external_partner),
    affiliate_url: product.affiliate_url || "", affiliate_url_by_size: product.affiliate_url_by_size || null,
    category: String((product.category === "Accessories" && (product.merchant_category || product.clothing_type)) || product.category || "").toLowerCase(), audience: audienceFor(product), kind,
    color: product.color || "", colors: product.colors || [], color_details: product.color_details || null,
    size: displaySize(variant?.size || ""), variant_id: variant?.id || "", price: variant?.price != null ? Number(variant.price) : product.price != null ? Number(product.price) : null,
  };
}

// Returns { ok, reason, builder }. Never guesses a size and never adds the same exact item twice.
export function addItem(builder, product, variant, kind = "clothing") {
  if (requiresSize(product) && !(variant && (variant.size || variant.id))) return { ok: false, reason: "Choose the exact size first.", builder };
  if (!product?.canonical_url || !String(product.canonical_url).startsWith("https://")) return { ok: false, reason: "This product has no retailer page link.", builder };
  const item = itemFromCatalog(product, variant, kind);
  if (builder.items.some((i) => i.key === item.key)) return { ok: false, reason: `${item.name}${item.size ? `, size ${item.size},` : ""} is already in your listing.`, builder };
  if (builder.items.length >= MAX_ITEMS) return { ok: false, reason: `A listing holds up to ${MAX_ITEMS} items.`, builder };
  return { ok: true, reason: `${item.name}${item.size ? `, size ${item.size},` : ""} added to your listing.`, builder: { ...builder, items: [...builder.items, item] } };
}

export const removeItem = (builder, key) => ({ ...builder, items: builder.items.filter((i) => i.key !== key) });

// Truthful running total: only when every item has a known price.
export function builderTotal(builder) {
  const prices = builder.items.map((i) => i.price);
  if (!prices.length || prices.some((p) => p == null || Number.isNaN(Number(p)))) return null;
  return prices.reduce((a, p) => a + Number(p), 0);
}

// Truthful look category from the product's own category/type (never from whether it was added as "clothing" or "accessory").
export function lookCategory(productCategory, kind = "clothing") {
  const c = String(productCategory || "").toLowerCase();
  if (/outerwear|jacket|coat|robe|parka|puffer|vest|blazer|cardigan/.test(c)) return "outerwear";
  if (/shoe|boot|sneaker|sandal|footwear|slipper/.test(c)) return "footwear";
  if (/sock|tight|legging/.test(c)) return "tights_socks";
  if (/hair|bow|headband|clip|barrette/.test(c)) return "hair";
  if (/jewel|necklace|bracelet|earring|ring/.test(c)) return "jewelry";
  if (/hat|belt|scarf|glove|mitten|bag|accessor/.test(c)) return "other";
  return kind === "clothing" || /dress|top|shirt|pant|skirt|sweater|jumper|one piece|set|pajama|sleep|at home|blouse|short|romper|overall/.test(c) ? "clothing" : "other";
}

// Exact prefill for the contributor create flow.
export function toLookItems(builder) {
  return builder.items.map((i) => ({ name: i.name, url: i.canonical_url, category: lookCategory(i.category, i.kind), audience: i.audience || "all", variant: i.size || "", price: i.price != null ? String(i.price) : "", variant_id: i.variant_id || "", merchant: i.retailer || "" }));
}

export const toDraftPayload = (b) => ({ items: b.items.map(({ source, ...i }) => i), collection_id: b.collection_id || "", listing_type: b.listing_type || "head_to_toe", name: b.name || "" });
