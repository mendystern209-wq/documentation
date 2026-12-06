import React, { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import api from "../lib/apiClient";
import { useAuth } from "../context/AuthContext";
import { OutfitComposition } from "../components/OutfitComposition";
import { Seo } from "../components/Seo";
import { IdentityEditor } from "../components/community/IdentityEditor";
import { loadBuilder, saveBuilder, emptyBuilder, toLookItems } from "../lib/listingBuilder";

const CATS = [["clothing", "Main clothing"], ["outerwear", "Outerwear / loungewear"], ["footwear", "Footwear"], ["tights_socks", "Socks / tights"], ["hair", "Hair accessory"], ["jewelry", "Jewelry"], ["other", "Other accessory"]];
const MAIN = ["clothing", "outerwear"];
const AUD = [["girls", "Girls"], ["boys", "Boys"], ["baby", "Baby"], ["all", "All children"]];
const RELS = [["none", "No sponsorship, gifts, employment or ownership"], ["gifted", "Gifted product"], ["paid", "Paid collaboration"], ["employee_owner", "Employee or business owner"], ["other", "Other connection / multiple relationships"]];
const blank = () => ({ name: "", url: "", category: "hair", audience: "girls", variant: "", price: "" });

export default function CreateLook() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [anchors, setAnchors] = useState({ real: [], demo: [] });
  const cols = [...anchors.real, ...anchors.demo];
  const [profile, setProfile] = useState(undefined);
  const fromBuilder = params.get("from") === "builder";
  const [prefilled] = useState(() => (fromBuilder ? toLookItems(loadBuilder()) : []));
  const [builderImages] = useState(() => (fromBuilder ? Object.fromEntries(loadBuilder().items.map((i) => [i.canonical_url, i.image_url])) : {}));
  const [f, setF] = useState(() => ({ listing_type: params.get("collection") ? "accessories" : "head_to_toe", collection_id: params.get("collection") || "", name: fromBuilder ? loadBuilder().name || "" : "", items: prefilled.length ? prefilled : [blank()], why: "", relationship: "", relationship_note: "", honest: false, accept_stylist_terms: false }));
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get("/looks/anchors").then(({ data }) => setAnchors(data)).catch(() => {}); }, []);
  useEffect(() => { if (user) api.get("/me/contributor-profile").then(({ data }) => setProfile(data.profile)).catch(() => setProfile(null)); }, [user]);

  if (!user) {
    return (
      <div className="max-w-2xl mx-auto py-12 text-center space-y-4" data-testid="contribute-guest">
        <p className="text-xs font-bold uppercase tracking-wide text-brand">Community · Complete the look</p>
        <h1 className="font-heading font-black text-4xl text-ink leading-tight">A good find deserves a place in the look.</h1>
        <p className="text-ink-soft">You're invited to create a head-to-toe listing{params.get("collection") ? ` or suggest finishing pieces for “${cols.find((c) => c.id === params.get("collection"))?.name || "this collection"}”` : ""}. Sign in to save and submit — we'll bring you straight back here. Invitations never grant editing rights to the original collection.</p>
        <button onClick={() => { localStorage.setItem("pending_auth_return", window.location.pathname + window.location.search); navigate("/auth"); }} data-testid="contribute-signin" className="h-12 px-6 rounded-full bg-brand text-white font-bold">Sign in to continue</button>
      </div>
    );
  }

  const setItem = (i, patch) => setF((c) => ({ ...c, items: c.items.map((it, n) => (n === i ? { ...it, ...patch } : it)) }));
  const submit = async () => {
    setBusy(true);
    try {
      const body = { ...f, accept_stylist_terms: true, items: f.items.filter((it) => it.url.trim()).map((it) => ({ ...it, price: it.price === "" ? null : Number(it.price) })) };
      const { data } = await api.post("/looks", body);
      toast.success(data.look.status === "approved" ? "Published (immediate publishing granted)" : "Sent for review. You'll see the decision and reasons in your studio.");
      if (fromBuilder) { saveBuilder(emptyBuilder()); api.delete("/me/listing-draft").catch(() => {}); }
      navigate("/studio/looks");
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not submit"); } finally { setBusy(false); }
  };
  const linkCount = f.items.filter((it) => it.url.trim()).length;
  const needsNote = ["gifted", "paid", "employee_owner", "other"].includes(f.relationship);
  const standalone = f.listing_type === "head_to_toe";
  const hasMain = f.items.some((it) => it.url.trim() && MAIN.includes(it.category));
  const ready = profile && (standalone ? hasMain : f.collection_id) && f.name.trim().length >= 2 && linkCount > 0 && f.relationship && (!needsNote || f.relationship_note.trim()) && f.honest && f.accept_stylist_terms;

  return (
    <div className="max-w-3xl mx-auto py-6 sm:py-10 space-y-6" data-testid="create-look-page">
      <Seo title="Create a look — suggest accessories" description="Add retailer links to an existing Siblingo collection. We'll review the items together." path="/contribute" />
      <header><p className="text-xs font-bold uppercase tracking-wide text-brand">Community · Complete the look</p><h1 className="mt-2 font-heading font-black text-4xl sm:text-5xl text-ink leading-tight">A good find deserves a place in the look.</h1><p className="mt-3 text-ink-soft">Create a standalone head-to-toe listing, or suggest finishing pieces for an existing collection. Every item is reviewed before it is shown.</p></header>

      {profile === undefined ? null : profile ? (
        <div className="rounded-3xl border border-line bg-white p-4 flex items-center justify-between gap-3" data-testid="publishing-as"><p className="text-sm"><span className="text-ink-muted">Publishing as</span> <b className="text-ink">{profile.display_name}</b> <span className="text-ink-muted">@{profile.handle}</span></p><Link to="/studio" className="text-sm font-bold text-brand">Edit profile</Link></div>
      ) : (
        <div className="space-y-2"><p className="text-sm font-semibold text-ink">First, set up the public identity your look will be attributed to:</p><IdentityEditor compact onSaved={setProfile} /></div>
      )}

      {fromBuilder && prefilled.length > 0 && <p className="rounded-2xl bg-blush px-4 py-3 text-sm text-ink" data-testid="builder-prefill-note">{prefilled.length} item{prefilled.length === 1 ? "" : "s"} carried over from your listing builder — name, retailer page, category, audience, exact size and today's price are filled in. Edit or remove anything below.</p>}
      {fromBuilder && prefilled.length === 0 && <p className="rounded-2xl bg-cream px-4 py-3 text-sm text-ink-soft" data-testid="builder-prefill-empty">Your listing builder is empty. Add items from the <Link to="/catalog" className="font-bold text-brand underline">catalog</Link> or paste retailer links below.</p>}
      <section className="rounded-[2rem] border border-line bg-white p-5 sm:p-6 space-y-5" data-testid="look-form">
        <fieldset className="space-y-2" data-testid="listing-type">
          <legend className="text-sm font-bold text-ink">What are you creating?</legend>
          <label className="flex items-start gap-3 min-h-[44px] rounded-2xl border border-line px-3 py-2 cursor-pointer has-[:checked]:border-brand has-[:checked]:bg-blush/40"><input type="radio" name="listing_type" value="head_to_toe" checked={standalone} onChange={() => setF({ ...f, listing_type: "head_to_toe", collection_id: "" })} data-testid="type-head-to-toe" className="mt-1 h-4 w-4" /><span className="text-sm text-ink"><b>Standalone head-to-toe listing</b><span className="block text-xs text-ink-soft">Your own combination of main clothing plus finishing pieces. Reviewed on its own; it is not attached to any collection.</span></span></label>
          <label className="flex items-start gap-3 min-h-[44px] rounded-2xl border border-line px-3 py-2 cursor-pointer has-[:checked]:border-brand has-[:checked]:bg-blush/40"><input type="radio" name="listing_type" value="accessories" checked={!standalone} onChange={() => setF({ ...f, listing_type: "accessories" })} data-testid="type-accessories" className="mt-1 h-4 w-4" /><span className="text-sm text-ink"><b>Finishing pieces for an existing collection</b><span className="block text-xs text-ink-soft">Accessories suggested for a live Siblingo collection.</span></span></label>
        </fieldset>
        {!standalone && (
          <label className="block text-sm font-bold text-ink">Collection
            <select value={f.collection_id} onChange={(e) => setF({ ...f, collection_id: e.target.value })} data-testid="look-collection" className="mt-1 w-full h-11 px-4 rounded-full border border-line bg-white text-sm font-normal focus:border-brand outline-none">
              <option value="">Choose…</option>
              {anchors.real.length > 0 && <optgroup label="Live collections">{anchors.real.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</optgroup>}

            </select>
            {anchors.real.length === 0 && <span className="block mt-1 text-xs font-normal text-ink-soft" data-testid="no-live-anchors">No live collections are open for finishing pieces right now — create a standalone listing instead.</span>}
          </label>
        )}
        {standalone && !hasMain && linkCount > 0 && <p className="text-xs text-amber-900 bg-amber-50 border border-amber-200 rounded-xl px-3 py-2" data-testid="needs-main-garment">A head-to-toe listing needs at least one item marked Main clothing or Outerwear.</p>}
        <label className="block text-sm font-bold text-ink">{standalone ? "Name your listing" : "Name your look"}<input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="look-name" maxLength={60} className="mt-1 w-full h-11 px-4 rounded-full border border-line text-sm font-normal focus:border-brand outline-none" placeholder="Classic emerald touches" /></label>

        <div className="space-y-3">
          <p className="text-sm font-bold text-ink">{standalone ? "Items in this listing" : "Finishing pieces"} <span className="text-ink-muted font-semibold">· {linkCount} added</span></p>
          {standalone && f.items.some((it) => it.url.trim() || it.name.trim()) && <OutfitComposition compact items={f.items.filter((it) => it.url.trim() || it.name.trim()).map((it, i) => ({ ...it, key: `${i}-${it.url}`, image_url: builderImages[it.url] || "", size: it.variant }))} />}
          {f.items.map((it, i) => (
            <div key={i} className="rounded-2xl border border-line bg-cream/40 p-3 space-y-2" data-testid={`look-item-${i}`}>
              <div className="grid sm:grid-cols-2 gap-2">
                <input value={it.url} onChange={(e) => setItem(i, { url: e.target.value })} data-testid={`item-url-${i}`} aria-label="Retailer product link" placeholder="https://retailer.com/product-page" className="h-11 px-4 rounded-full border border-line text-sm bg-white focus:border-brand outline-none" />
                <input value={it.name} onChange={(e) => setItem(i, { name: e.target.value })} data-testid={`item-name-${i}`} aria-label="Product name" placeholder="Product name" maxLength={80} className="h-11 px-4 rounded-full border border-line text-sm bg-white focus:border-brand outline-none" />
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <select value={it.category} onChange={(e) => setItem(i, { category: e.target.value })} data-testid={`item-category-${i}`} aria-label="Category" className="h-11 px-3 rounded-full border border-line text-sm bg-white">{CATS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
                <select value={it.audience} onChange={(e) => setItem(i, { audience: e.target.value })} data-testid={`item-audience-${i}`} aria-label="For" className="h-11 px-3 rounded-full border border-line text-sm bg-white">{AUD.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
                <input value={it.variant} onChange={(e) => setItem(i, { variant: e.target.value })} data-testid={`item-variant-${i}`} aria-label="Color / size / variant" placeholder="Color / size / variant" className="h-11 px-3 rounded-full border border-line text-sm bg-white" />
                <input value={it.price} onChange={(e) => setItem(i, { price: e.target.value.replace(/[^\d.]/g, "") })} data-testid={`item-price-${i}`} aria-label="Listed price (optional)" placeholder="Listed price (optional)" inputMode="decimal" className="h-11 px-3 rounded-full border border-line text-sm bg-white" />
              </div>
              {f.items.length > 1 && <button type="button" onClick={() => setF((c) => ({ ...c, items: c.items.filter((_, n) => n !== i) }))} data-testid={`item-remove-${i}`} className="text-xs font-bold text-ink-muted hover:text-brand inline-flex items-center gap-1 min-h-[36px]"><Trash2 size={12} /> Remove</button>}
            </div>
          ))}
          <button type="button" onClick={() => setF((c) => ({ ...c, items: [...c.items, blank()] }))} data-testid="item-add" className="inline-flex items-center gap-1.5 h-10 px-4 rounded-full border-2 border-brand/40 text-brand text-sm font-bold"><Plus size={14} /> Add another product</button>
          <p className="text-xs text-ink-muted">Paste the product page and add the exact color and size. Affiliate parameters in your link are removed; the raw link is kept as evidence and replaced by an approved Siblingo link after review.</p>
        </div>

        <label className="block text-sm font-bold text-ink">Why it works together<textarea value={f.why} onChange={(e) => setF({ ...f, why: e.target.value })} data-testid="look-why" rows={3} maxLength={600} className="mt-1 w-full rounded-2xl border border-line p-3 text-sm font-normal focus:border-brand outline-none" /></label>

        <fieldset className="space-y-2"><legend className="text-sm font-bold text-ink">Your relationship with the featured retailer</legend>
          {RELS.map(([v, l]) => <label key={v} className="flex items-center gap-3 min-h-[44px] rounded-2xl border border-line px-3 cursor-pointer has-[:checked]:border-brand has-[:checked]:bg-blush/40"><input type="radio" name="rel" value={v} checked={f.relationship === v} onChange={() => setF({ ...f, relationship: v })} data-testid={`rel-${v}`} className="h-4 w-4" /><span className="text-sm text-ink">{l}</span></label>)}
          <p className="text-xs text-ink-muted">Siblingo contributor commission is disclosed separately.</p>
          {needsNote && <label className="block text-sm font-bold text-ink">Explain the relationship for shoppers<textarea value={f.relationship_note} onChange={(e) => setF({ ...f, relationship_note: e.target.value })} data-testid="rel-note" rows={2} maxLength={400} className="mt-1 w-full rounded-2xl border border-line p-3 text-sm font-normal focus:border-brand outline-none" placeholder="e.g. The retailer sent me the tights at no charge." /></label>}
        </fieldset>

        <section className="rounded-2xl border border-line bg-cream/40 p-4 space-y-2" data-testid="stylist-terms-block">
          <h2 className="font-heading font-extrabold text-ink">Stylist Terms</h2>
          <p className="text-sm text-ink-soft">Required before creating or publishing boutique listings.</p>
          <details className="text-sm text-ink-soft" data-testid="stylist-terms-details"><summary className="cursor-pointer font-bold text-brand">Read the Stylist Terms</summary><ul className="mt-2 list-disc space-y-1 pl-5">
            <li>You confirm listings are accurate, product-only where images are shown, and based on retailer pages or evidence you may use.</li>
            <li>You must disclose gifts, payment, employment, ownership, or any other material retailer relationship.</li>
            <li>Siblingo may review, edit requirements, unpublish, or reject listings that are inaccurate, unsafe, immodest, infringing, or misleading.</li>
            <li>You give Siblingo permission to display your submitted listing text, arrangement, public stylist name, and approved product references in the service.</li>
            <li>Earnings are not guaranteed. Commission is counted only when the applicable retailer or affiliate program records it under Siblingo's approved tracking rules.</li>
            <li>Before payout, you must provide accurate payout and any required tax information through the secure payout flow. Siblingo may delay or refuse payout for fraud, chargebacks, incorrect records, or unlawful activity.</li>
            <li>You may stop creating listings, but approved published listings may remain visible while their review, attribution, and earnings history are preserved.</li>
          </ul></details>
          <label className="flex items-start gap-3 text-sm text-ink min-h-[44px]"><input type="checkbox" checked={f.accept_stylist_terms} onChange={(e) => setF({ ...f, accept_stylist_terms: e.target.checked })} data-testid="accept-stylist-terms" className="mt-1 h-5 w-5" /> I agree to the Stylist Terms, including accurate disclosure, review/moderation, earnings rules, and payout verification.</label>
        </section>
        <label className="flex items-start gap-3 text-sm text-ink min-h-[44px]"><input type="checkbox" checked={f.honest} onChange={(e) => setF({ ...f, honest: e.target.checked })} data-testid="look-honest" className="mt-1 h-5 w-5" /> I have described these items honestly and identified any relationship with the retailer.</label>
        <button onClick={submit} disabled={!ready || busy} data-testid="look-submit" className="h-12 w-full rounded-full bg-brand text-white font-bold disabled:opacity-50">{standalone ? "Send listing for review" : "Send look for review"}</button>
        <p className="text-xs text-ink-muted">Product-only images and retailer permissions are checked before publication. A submission, review or ordinary share does not itself earn commission.</p>
      </section>
    </div>
  );
}
