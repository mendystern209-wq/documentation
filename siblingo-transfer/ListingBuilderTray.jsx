import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ChevronDown, ChevronUp, Shirt } from "lucide-react";
import api from "../lib/apiClient";
import { useAuth } from "../context/AuthContext";
import { BUILDER_EVENT, builderTotal, loadBuilder, removeItem, saveBuilder, toDraftPayload } from "../lib/listingBuilder";
import { OutfitComposition } from "./OutfitComposition";
import { BuyLinks } from "./BuyLinks";

const dollars = (n) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(Number(n));

function mainColorEvidence(item) {
  const pixels = item?.color_details?.pixels || [];
  const main = pixels.find((pixel) => pixel.role === "main") || [...pixels].sort((a, b) => Number(b.share || 0) - Number(a.share || 0))[0];
  return main?.family || item?.color || (item?.colors || [])[0] || "";
}
function sizeSearchFromAnchor(size) {
  const raw = String(size || "").trim();
  if (!raw.includes("/")) return raw;
  const parts = raw.split("/").map((part) => part.trim()).filter(Boolean);
  const unit = (parts[parts.length - 1].match(/(?:m|y|t)$/i) || [""])[0];
  return parts.map((part, index) => (unit && index < parts.length - 1 && /^\d+(?:\.5)?$/.test(part) ? `${part}${unit}` : part)).join(",");
}

export function useBuilder() {
  const [b, setB] = useState(loadBuilder);
  useEffect(() => {
    const on = (e) => setB(e.detail || loadBuilder());
    window.addEventListener(BUILDER_EVENT, on);
    window.addEventListener("storage", () => setB(loadBuilder()));
    return () => window.removeEventListener(BUILDER_EVENT, on);
  }, []);
  return [b, (next) => setB(saveBuilder(next))];
}

// Signed-in contributors: the in-progress builder is saved to the studio as a private draft (debounced).
export function useDraftSync(builder) {
  const { user } = useAuth();
  const last = useRef("");
  useEffect(() => {
    if (!user) return;
    const payload = JSON.stringify(toDraftPayload(builder));
    if (payload === last.current) return;
    const t = setTimeout(() => {
      last.current = payload;
      if (builder.items.length === 0) api.delete("/me/listing-draft").catch(() => {});
      else api.put("/me/listing-draft", JSON.parse(payload)).catch(() => {});
    }, 700);
    return () => clearTimeout(t);
  }, [builder, user]);
}

export function ListingBuilderTray({ builder, setBuilder, onBrowseAccessories, accessoriesOpen }) {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [askSignIn, setAskSignIn] = useState(false);
  useDraftSync(builder);
  const n = builder.items.length;
  const total = builderTotal(builder);
  const clothing = builder.items.filter((i) => i.kind === "clothing").length;
  const create = () => {
    if (!user) { setAskSignIn(true); return; }
    navigate("/contribute?from=builder");
  };
  const anchor = builder.items.find((i) => i.kind === "clothing" && (i.color || (i.colors || [])[0])) || builder.items.find((i) => i.kind === "clothing");
  const anchorColor = mainColorEvidence(anchor);
  const laneForAudience = { girls: "Girls", boys: "Boys", baby: "Baby" }[anchor?.audience || ""] || "";
  const browseMatch = (world, subcategory = "") => {
    const params = new URLSearchParams();
    if (laneForAudience && world !== "Accessories") params.set("lane", laneForAudience);
    if (world) params.set("section_world", world);
    if (subcategory) params.set("subcategory", subcategory);
    if (anchorColor) params.set("colors", `main:${String(anchorColor).toLowerCase()}`);
    if (anchor?.size && world !== "Accessories") params.set("size", sizeSearchFromAnchor(anchor.size));
    navigate(`/catalog?${params.toString()}`);
  };
  const matchButtons = [
    ["Skirt", "Bottoms", "skirts"], ["Pants", "Bottoms", "pants"], ["Top", "Tops", ""],
    ["Dress", "Dresses & one-pieces", "dresses"], ["Finishing", "Accessories", ""],
  ];
  if (n === 0) return null;
  return (
    <section className="sticky top-16 z-30 rounded-2xl border border-brand/30 bg-white shadow-lift" data-testid="builder-tray" aria-label="Listing builder">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
        <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} data-testid="builder-toggle" className="flex items-center gap-2 text-left min-h-9">
          <Shirt size={16} className="text-brand" aria-hidden="true" />
          <span className="text-sm font-bold text-ink" data-testid="builder-count">{n} item{n === 1 ? "" : "s"} in your look</span>
          <span className="hidden sm:inline text-xs text-ink-soft" data-testid="builder-summary">· {clothing} clothing · {n - clothing} finishing{total != null ? ` · ${dollars(total)}` : ""}</span>
          {open ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
        </button>
        <div className="flex items-center gap-2 shrink-0 w-full sm:w-auto">
          <button type="button" onClick={onBrowseAccessories} aria-pressed={accessoriesOpen} data-testid="builder-accessories-btn" className={`min-h-9 px-3 rounded-full border text-xs font-bold flex-1 sm:flex-none ${accessoriesOpen ? "bg-ink text-white border-ink" : "border-line text-ink"}`}>Finishing pieces</button>
          <button type="button" onClick={create} data-testid="builder-create-btn" className="min-h-9 px-4 rounded-full bg-brand text-white text-xs font-bold flex-1 sm:flex-none">Create listing</button>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-1.5 border-t border-line/70 px-4 py-1.5" data-testid="builder-match-shortcuts">
        <span className="text-[11px] font-bold text-ink-soft">Match next{anchorColor ? ` with ${anchorColor}` : ""}:</span>
        {matchButtons.map(([label, world, sub]) => <button key={label} type="button" onClick={() => browseMatch(world, sub)} data-testid={`builder-match-${label.toLowerCase()}`} className="min-h-8 rounded-full border border-line bg-cream/60 px-2.5 text-[11px] font-bold text-ink hover:border-brand/50">{label}</button>)}
      </div>
      {open && (
        <div className="px-4 pb-3 space-y-2">
          <div className="grid md:grid-cols-2 gap-3" data-testid="builder-composition-area">
            <OutfitComposition items={builder.items} onRemove={(i) => setBuilder(removeItem(builder, i.key))} showDetails />
          </div>
          <BuyLinks items={builder.items} testid="builder-buy" compact />
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-soft">
            <p>{total == null ? "Total shown once every item has a known price." : "Prices reflect the latest retailer check."}</p>
            <button type="button" onClick={() => setBuilder({ ...builder, items: [] })} data-testid="builder-clear" className="underline min-h-9">Clear listing</button>
          </div>
        </div>
      )}
      {askSignIn && !user && (
        <p className="mx-4 mb-3 rounded-xl bg-blush px-3 py-2 text-sm text-ink" data-testid="builder-signin-prompt">Sign in to create the listing — your items stay in this browser. <button type="button" onClick={() => { localStorage.setItem("pending_auth_return", "/contribute?from=builder"); navigate("/auth"); }} data-testid="builder-signin-btn" className="font-bold text-brand underline">Sign in</button></p>
      )}
    </section>
  );
}

export function AccessoriesPanel({ builder, setBuilder, onAdd }) {
  const [state, setState] = useState({ loading: true, items: [] });
  const [sizes, setSizes] = useState({});
  useEffect(() => { api.get("/builder/accessories").then(({ data }) => setState({ loading: false, items: data.items })).catch(() => setState({ loading: false, items: [], error: true })); }, []);
  return (
    <section className="rounded-2xl border border-line bg-white p-4 space-y-3" data-testid="accessories-panel" aria-label="Finishing pieces">
      <div><h2 className="font-heading font-extrabold text-lg text-ink">Finishing pieces</h2><p className="text-sm text-ink-soft">Approved finishing pieces from the catalog, added to the same listing in the exact size.</p></div>
      {state.loading ? <p className="text-sm text-ink-soft">Loading…</p> : state.items.length === 0 ? (
        <p className="rounded-xl bg-cream/60 p-4 text-sm text-ink-soft" data-testid="accessories-empty">No approved accessories are available in the catalog right now. Your clothing items stay in the listing, and you can add finishing pieces by retailer link on the create page.</p>
      ) : (
        <ul className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2" data-testid="accessories-grid">
          {state.items.map((p) => { const multi = p.sizes.length > 1 || (p.sizes.length === 1 && !/one size/i.test(p.sizes[0])); const chosen = sizes[p.id] || ""; return (
            <li key={p.id} className="rounded-2xl border border-line p-2 flex flex-col gap-1.5" data-testid={`accessory-${p.id}`}>
              <img src={p.image_url} alt={p.name} className="h-24 w-full object-contain bg-[#fafafa] rounded-lg" />
              <p className="text-xs font-bold text-ink line-clamp-2">{p.name}</p>
              <p className="text-[11px] text-ink-soft">{p.retailer}{p.price != null ? ` · ${dollars(p.price)}` : ""}</p>
              {multi && <select value={chosen} onChange={(e) => setSizes({ ...sizes, [p.id]: e.target.value })} aria-label={`Size for ${p.name}`} data-testid={`accessory-size-${p.id}`} className="w-full rounded-lg border border-line px-2 py-1 text-xs"><option value="">Size</option>{p.sizes.map((s) => <option key={s} value={s}>{s}</option>)}</select>}
              <button type="button" disabled={multi && !chosen} onClick={() => onAdd({ ...p, retailer: p.retailer }, multi ? { size: chosen, id: `${p.id}:${chosen}`, price: p.price } : { size: p.sizes[0] || "", id: p.id, price: p.price }, "accessory")} aria-label={`Add ${p.name} to listing`} data-testid={`accessory-add-${p.id}`} className="min-h-9 rounded-full border border-line text-xs font-bold disabled:opacity-40">Add</button>
            </li>); })}
        </ul>
      )}
    </section>
  );
}
