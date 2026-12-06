import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { CommunityApprovals } from "../../components/admin/CommunityApprovals";
import { ShieldCheck, ExternalLink, Ban, Undo2, AlertTriangle, ImageOff, Search, ChevronDown } from "lucide-react";
import { LookReviewCards } from "../../components/admin/LookReviewCards";
import api, { apiError } from "../../lib/apiClient";

const VIEWS = ["pending", "approved", "needs_changes", "rejected", "blocked", "draft", "published", "unpublished", "all"];
const VIEW_LABEL = { pending: "Pending", approved: "Approved", needs_changes: "Needs Changes", rejected: "Rejected", blocked: "Blocked", draft: "Draft", published: "Published", unpublished: "Unpublished", all: "All" };
const FILTERS = [["brand", "Brand"], ["retailer", "Retailer"], ["seller", "Seller"], ["contributor", "Contributor / source"], ["source", "Source system"], ["gender", "Boy / girl / unisex"], ["family_member", "Family member"],
  ["department", "Department / age"], ["clothing_type", "Clothing type"], ["category", "Category"], ["season", "Season"], ["occasion", "Occasion"], ["location", "Location"], ["online", "Online / local"],
  ["collection", "Collection"], ["chart_status", "Size-chart status"], ["image_status", "Image-review status"], ["affiliate_status", "Affiliate status"], ["availability", "Stock status"], ["batch", "Import batch"]];
const SORTS = [["", "Name A–Z"], ["brand", "Brand"], ["price", "Price low→high"], ["price_desc", "Price high→low"], ["submitted", "Date submitted (oldest)"], ["submitted_desc", "Date submitted (newest)"], ["verified", "Date verified"], ["blockers", "Most blockers"]];
const PAGE = 24;
const OCC_LABEL = { weekday: "Weekday", school: "School", shabbos: "Shabbos", wedding_formal: "Wedding / Formal", yom_tov: "Yom Tov", family_photos: "Family Photos / Special Event", pajamas: "Pajamas" };
const STATE_CLS = { approved: "bg-emerald-100 text-emerald-800", needs_review: "bg-amber-100 text-amber-800", blocked: "bg-red-100 text-red-800", rejected: "bg-slate-200 text-slate-800", needs_changes: "bg-orange-100 text-orange-900" };
const STATE_LABEL = { approved: "Approved", needs_review: "Needs Review", blocked: "Blocked", rejected: "Rejected", needs_changes: "Needs Changes" };
const fmtTs = (t) => (t ? new Date(t).toLocaleString() : "never");

function Badge({ children, cls = "bg-cream text-ink-soft", testid }) {
  return <span data-testid={testid} className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-bold ${cls}`}>{children}</span>;
}

function Row({ label, children, testid }) {
  return <div className="flex gap-2 text-xs leading-snug" data-testid={testid}><span className="text-ink-muted font-semibold w-24 shrink-0">{label}</span><span className="text-ink break-words min-w-0">{children}</span></div>;
}

const CLS_CODES = ["CLASSIFICATION_NEEDS_REVIEW", "SET_CLASSIFIED_AS_SINGLE_PIECE", "PAJAMAS_AS_APPAREL", "PAJAMAS_OCCASION_CONFLICT", "NON_SLEEPWEAR_AS_PAJAMAS", "CASUAL_MARKED_DRESSY", "FORMALWEAR_AS_WEEKDAY", "OCCASION_IN_UNSUITABLE", "BABY_SIZES_OLDER_DEPARTMENT", "KID_SIZES_IN_BABY_DEPARTMENT"];
const LBL = (v) => (v || "").replace(/_/g, " ");
function Chips({ label, values, selected, onToggle, testid, cls = "bg-brand text-white" }) {
  return (
    <div data-testid={testid}>
      <p className="text-[10px] font-black uppercase tracking-wider text-ink-muted mb-1">{label}</p>
      <div className="flex flex-wrap gap-1">
        {values.map((v) => { const on = selected.includes(v); return <button key={v} type="button" data-testid={`${testid}-${v}`} aria-pressed={on} onClick={() => onToggle(v)} className={`px-2 py-0.5 rounded-full text-[11px] font-bold border transition-colors ${on ? cls + " border-transparent" : "bg-white text-ink-soft border-line hover:border-brand/40"}`}>{OCC_LABEL[v] || LBL(v)}</button>; })}
      </div>
    </div>
  );
}
function Sel({ label, value, values, onChange, testid }) {
  return <label className="text-[11px] font-semibold text-ink-muted flex flex-col gap-0.5">{label}<select data-testid={testid} className="ainput h-9 text-xs font-normal text-ink" value={value || ""} onChange={(e) => onChange(e.target.value)}><option value="">— choose —</option>{values.map((v) => <option key={v} value={v}>{LBL(v)}</option>)}</select></label>;
}

function ClassificationEditor({ p, cls, setCls, opts, onSave, busy }) {
  const c = p.classification || {};
  const note = cls.note || "";
  const toggle = (k, v) => setCls((s) => ({ ...s, [k]: s[k].includes(v) ? s[k].filter((x) => x !== v) : [...s[k], v] }));
  const reviewed = c.status === "human_reviewed";
  const hist = (c.history || []).slice(-6);
  return (
    <div className={`rounded-xl border p-2.5 space-y-2 ${reviewed ? "border-emerald-200 bg-emerald-50/40" : "border-amber-300 bg-amber-50/60"}`} data-testid={`card-classification-${p.id}`}>
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <p className="text-xs font-black text-ink">Classification</p>
        <Badge cls={reviewed ? "bg-emerald-600 text-white" : "bg-amber-500 text-white"} testid={`card-classification-status-${p.id}`}>{reviewed ? `${c.source === "owner_delegate" ? "Owner-approved" : c.source === "owner_delegated_accessory_rule" ? "Owner-delegated accessory rule (reversible)" : "Human-reviewed"} · ${c.reviewed_by} · ${fmtTs(c.reviewed_at)}` : `Needs Review (source: ${c.source || "import"})`}</Badge>
      </div>
      {hist.length > 0 && (
        <ul className="text-[11px] text-ink-soft space-y-0.5" data-testid={`card-classification-history-${p.id}`}>
          {hist.map((h, i) => <li key={i}><span className="font-mono font-bold">{h.field}</span>: <span className="line-through text-red-700">{Array.isArray(h.old) ? h.old.join(", ") : String(h.old ?? "—")}</span> → <span className="font-bold">{Array.isArray(h.new) ? h.new.join(", ") : String(h.new ?? "—")}</span> <span className="text-ink-muted">· {h.source} · {h.by} · {fmtTs(h.at)}{h.reason ? ` · ${h.reason}` : ""}</span></li>)}
        </ul>
      )}
      <div className="grid grid-cols-2 gap-2">
        <Sel label="Category" value={cls.clothing_type} values={opts.categories} onChange={(v) => setCls({ ...cls, clothing_type: v })} testid={`cls-category-${p.id}`} />
        <Sel label="Set type" value={cls.set_type} values={opts.set_types} onChange={(v) => setCls({ ...cls, set_type: v })} testid={`cls-set-type-${p.id}`} />
        <Sel label="Formality / style" value={cls.formality} values={opts.formality} onChange={(v) => setCls({ ...cls, formality: v })} testid={`cls-formality-${p.id}`} />
        <Sel label="Gender" value={cls.gender} values={opts.genders} onChange={(v) => setCls({ ...cls, gender: v })} testid={`cls-gender-${p.id}`} />
        <Sel label="Age / department" value={cls.department} values={opts.departments} onChange={(v) => setCls({ ...cls, department: v })} testid={`cls-department-${p.id}`} />
        <div className="grid grid-cols-2 gap-1">
          <label className="text-[11px] font-semibold text-ink-muted flex flex-col gap-0.5">Age min<input data-testid={`cls-age-min-${p.id}`} type="number" step="0.5" min="0" className="ainput h-9 text-xs font-normal text-ink" value={cls.age_min ?? ""} onChange={(e) => setCls({ ...cls, age_min: e.target.value === "" ? null : Number(e.target.value) })} /></label>
          <label className="text-[11px] font-semibold text-ink-muted flex flex-col gap-0.5">Age max<input data-testid={`cls-age-max-${p.id}`} type="number" step="0.5" min="0" className="ainput h-9 text-xs font-normal text-ink" value={cls.age_max ?? ""} onChange={(e) => setCls({ ...cls, age_max: e.target.value === "" ? null : Number(e.target.value) })} /></label>
        </div>
      </div>
      <Chips label={`Components (${cls.components.length})`} values={opts.components} selected={cls.components} onToggle={(v) => toggle("components", v)} testid={`cls-components-${p.id}`} cls="bg-ink text-white" />
      <Chips label="Season" values={opts.seasons} selected={cls.seasons} onToggle={(v) => toggle("seasons", v)} testid={`cls-seasons-${p.id}`} cls="bg-lime-600 text-white" />
      <Chips label="Suitable occasions" values={opts.occasions} selected={cls.occasions} onToggle={(v) => toggle("occasions", v)} testid={`cls-occasions-${p.id}`} />
      <Chips label="Not suitable for" values={opts.occasions} selected={cls.occasions_unsuitable} onToggle={(v) => toggle("occasions_unsuitable", v)} testid={`cls-unsuitable-${p.id}`} cls="bg-red-600 text-white" />
      <label className="text-[11px] font-semibold text-ink-muted flex flex-col gap-0.5">Reason / note for the AI (optional — saved to this listing's history and future curation context; QA notes don't belong here)
        <textarea data-testid={`cls-note-${p.id}`} rows={2} className="ainput text-xs font-normal text-ink py-1.5" placeholder="e.g. Too formal for school; fine for parties." value={note} onChange={(e) => setCls({ ...cls, note: e.target.value })} />
      </label>
      <button data-testid={`cls-save-${p.id}`} disabled={busy} onClick={onSave} className="btn-ghost h-9 w-full justify-center text-xs">{reviewed ? "Save changes (keeps reviewed status, records your note)" : "Save classification (marks human-reviewed)"}</button>
    </div>
  );
}

const PLAIN = {
  IMAGE_SKIN_FREE_UNVERIFIED: "A person still needs to confirm the image shows no model or skin.",
  CONTENT_F_IMAGE: "A verified product-only image is needed (no people, no skin).",
  IMAGE_MISSING: "No real product image was supplied.",
  IMAGE_RIGHTS_MISSING: "The image's rights basis is not recorded.",
  IMAGE_PROVENANCE_NOT_PERMITTED: "The image source is not one we may publish from (official feed, press kit or licensed image needed).",
  CONTENT_G_PROVENANCE: "Image source, product page URL or verification status is missing.",
  CONTENT_E_VARIANTS: "Colours and sizes have not been captured with a verification time.",
  CONTENT_B_IDENTITY: "Basic listing facts are incomplete (title, category or clothing type).",
  MISSING_IDENTITY: "Basic listing facts are incomplete (title, gender or clothing type).",
  CONTENT_D_AVAILABILITY: "Stock has not been verified with a purchasable size.",
  CONTENT_C_PRICE: "Current price and currency are missing.",
  CONTENT_A_URL: "No valid retailer product page URL is saved.",
  CONTENT_H_CONFLICTS: "Open review flags on this listing must be resolved in full details.",
  NO_APPROVED_SIZE_CHART: "No approved size chart exists for this brand yet.",
  PRICE_STALE: "Price was last verified more than 72 hours ago.",
  STOCK_STALE: "Stock was last verified more than 72 hours ago.",
  OCCASION_MISSING: "Occasion is not set.",
  INVALID_OCCASION: "Occasion must be one of the standard occasions (season is a separate field).",
  DUPLICATE_URL_IN_FEED: "Another listing has the same retailer URL — one listing per product.",
  DUPLICATE_SKU_IN_FEED: "Another listing has the same retailer SKU.",
  ELIGIBILITY_PLACEMENT: "Sizes do not fit the department this listing is placed in.",
  PRODUCT_DETAILS_UNVERIFIED: "Product details could not be verified automatically — review manually.",
  LEGACY_FAILED_IMPORT: "From a failed import — superseded, not reviewable.",
};
const plain = (b) => PLAIN[b.code] || b.detail || LBL(b.code);
const AUD = (p) => { const g = (p.gender || p.family_member || "").toLowerCase(); const parts = []; if (g) parts.push(g[0].toUpperCase() + g.slice(1)); if (p.department) parts.push(p.department); if (p.age_min != null) parts.push(`ages ${p.age_min}–${p.age_max ?? "?"}`); return parts.join(" · "); };

function Fact({ label, value, testid, tone = "" }) {
  if (!value) return null;
  return <div className="min-w-0" data-testid={testid}><p className="text-[10px] font-bold uppercase tracking-wider text-ink-muted">{label}</p><p className={`text-sm leading-snug break-words ${tone || "text-ink"}`}>{value}</p></div>;
}

function Card({ p, onAction, busy, qs, focused, opts }) {
  const nav = useNavigate();
  const [note, setNote] = useState("");
  const [mode, setMode] = useState("");
  const [imgErr, setImgErr] = useState(false);
  const initCls = (c) => ({ clothing_type: c.clothing_type || "", set_type: c.set_type || "single", components: c.components || [], formality: c.formality || "", occasions: c.occasions || [],
    occasions_unsuitable: c.occasions_unsuitable || [], seasons: c.seasons || [], gender: c.gender || "", department: c.department || "", age_min: c.age_min ?? null, age_max: c.age_max ?? null });
  const [cls, setCls] = useState(() => initCls(p.classification || {}));
  useEffect(() => { setCls(initCls(p.classification || {})); }, [p.classification]); // eslint-disable-line react-hooks/exhaustive-deps
  // Gate codes, "no prior skin-free review" and classification codes are resolved by the Approve click itself (it records the review + saves the card's classification; server re-validates).
  const RESOLVED_BY_APPROVE = ["IMAGE_SKIN_FREE_UNVERIFIED", "CONTENT_F_IMAGE"];
  const genuine = (p.blockers || []).filter((b) => !b.code.startsWith("GATE_") && !CLS_CODES.includes(b.code) && !(p.image && !p.image_ai_flagged && RESOLVED_BY_APPROVE.includes(b.code)));
  const clsBlockers = (p.blockers || []).filter((b) => CLS_CODES.includes(b.code));
  const imageBlock = !p.image || imgErr;
  const legacy = p.batch === "legacy_failed";
  const canApprove = !legacy && p.review_state !== "approved" && !imageBlock && genuine.length === 0;
  const inStock = Object.values(p.stock_by_size || {}).filter(Boolean).length;
  const imageRightsBlocked = (p.blockers || []).some((b) => ["IMAGE_RIGHTS_MISSING", "IMAGE_PROVENANCE_NOT_PERMITTED"].includes(b.code));
  const canConfirmImage = p.image_flag && !imageBlock && !legacy && !p.image_ai_flagged && !imageRightsBlocked && p.review_state !== "approved";
  const PUB = { published: ["Published", "bg-emerald-600 text-white"], unpublished: ["Approved · hidden", "bg-slate-600 text-white"], draft_hidden: ["Not published", "bg-white/90 text-ink border border-line"] }[p.publication] || ["Not published", "bg-white/90 text-ink"];
  const openDetails = () => nav(`/admin/review/${p.id}?${qs}${qs ? "&" : ""}from=approvals&focus=${p.id}`);
  const sizes = p.sizes || [];
  const sizeSummary = sizes.length ? `${sizes.length} size${sizes.length === 1 ? "" : "s"} · ${sizes.slice(0, 4).join(", ")}${sizes.length > 4 ? ` +${sizes.length - 4}` : ""}${p.availability === "in_stock" && inStock ? ` · ${inStock} in stock` : ""}` : "";
  const imageEvidence = p.image_ai_flagged ? ["Flagged: person or skin detected", "text-red-700 font-bold"] : p.image_rejected ? ["Rejected by reviewer", "text-red-700 font-bold"] : p.image_flag ? ["Awaiting human review", "text-amber-800 font-bold"] : ["Verified skin-free", "text-emerald-700 font-bold"];
  const stockLabel = p.availability === "in_stock" ? "In stock" : p.availability === "out_of_stock" ? "Out of stock" : "Stock unknown";
  const shown = imageBlock ? genuine.filter((b) => !["CONTENT_F_IMAGE", "IMAGE_SKIN_FREE_UNVERIFIED", "IMAGE_MISSING"].includes(b.code)) : genuine;
  const issues = [...(imageBlock && !legacy ? ["Image is missing or does not load."] : []), ...shown.map(plain)];
  const occasion = (p.occasions?.length ? p.occasions : (p.occasion_valid ? [p.occasion_canon] : [])).map((o) => OCC_LABEL[o] || o).join(", ");
  return (
    <article id={`card-${p.id}`} data-testid={`approval-card-${p.id}`} className={`bg-white rounded-2xl border shadow-soft overflow-hidden flex flex-col ${focused ? "ring-2 ring-brand" : ""} ${legacy ? "border-slate-400" : issues.length ? "border-red-200" : "border-line"}`}>
      {legacy && <div className="bg-slate-700 text-white text-[11px] font-black tracking-wider text-center py-1" data-testid={`card-legacy-${p.id}`}>LEGACY FAILED IMPORT — DO NOT REVIEW</div>}
      <div className="bg-[#F6F2EE] h-60 flex items-center justify-center relative" data-testid={`card-image-frame-${p.id}`}>
        {p.image && !imgErr ? <img src={p.image} alt={p.name} onError={() => setImgErr(true)} className="max-h-full max-w-full object-contain" data-testid={`card-image-${p.id}`} />
          : <span className="flex items-center gap-2 text-red-700 text-sm font-bold" data-testid={`card-image-missing-${p.id}`}><ImageOff size={18} aria-hidden="true" /> {p.image ? "Image failed to load" : "No image"}</span>}
        <div className="absolute top-2 left-2 flex flex-wrap gap-1">
          <Badge cls={STATE_CLS[p.review_state]} testid={`card-state-${p.id}`}>{STATE_LABEL[p.review_state]}</Badge>
          <Badge cls={PUB[1]} testid={`card-publication-${p.id}`}>{PUB[0]}</Badge>
        </div>
        <div className="absolute top-2 right-2">
          <Badge cls={p.image_ai_flagged || p.image_rejected ? "bg-red-600 text-white" : p.image_flag ? "bg-amber-500 text-white" : "bg-emerald-100 text-emerald-800"} testid={`card-image-status-${p.id}`}>{p.image_ai_flagged ? "AI flagged" : p.image_rejected ? "Image rejected" : p.image_flag ? "Image unreviewed" : "Image verified"}</Badge>
        </div>
      </div>
      <div className="p-5 space-y-4 flex-1">
        <div>
          <h3 className="font-heading font-bold text-lg text-ink leading-snug" data-testid={`card-name-${p.id}`}>{p.name || "(untitled)"}</h3>
          <p className="text-sm text-ink-soft mt-0.5" data-testid={`card-store-${p.id}`}>{p.retailer || "Retailer unknown"}{p.brand && p.brand !== p.retailer ? ` · ${p.brand}` : ""}</p>
          <p className="text-sm mt-1.5 flex items-baseline gap-2 flex-wrap" data-testid={`card-price-${p.id}`}>
            {p.price != null ? <span className="font-heading font-bold text-xl text-ink">${p.price}</span> : <span className="text-red-700 font-bold">Price missing</span>}
            {p.original_price ? <span className="text-ink-muted line-through">${p.original_price}</span> : null}
            <span className={`text-xs font-bold ${p.availability === "in_stock" ? "text-emerald-700" : "text-ink-muted"}`} data-testid={`card-stock-${p.id}`}>{stockLabel}</span>
          </p>
        </div>
        <div className="grid grid-cols-2 gap-x-4 gap-y-3" data-testid={`card-facts-${p.id}`}>
          <Fact label="Audience" value={AUD(p)} testid={`card-audience-${p.id}`} />
          <Fact label="Category" value={LBL(p.clothing_type || p.category)} testid={`card-category-${p.id}`} />
          <Fact label="Occasion" value={occasion || "Not set"} tone={occasion ? "" : "text-red-700 font-bold"} testid={`card-occasion-${p.id}`} />
          <Fact label="Image evidence" value={imageEvidence[0]} tone={imageEvidence[1]} testid={`card-image-evidence-${p.id}`} />
        </div>
        {issues.length > 0 && !legacy && (
          <div className="rounded-xl border border-red-200 bg-red-50 p-3" data-testid={`card-blockers-${p.id}`}>
            <p className="text-sm font-bold text-red-800 flex items-center gap-1.5"><AlertTriangle size={14} aria-hidden="true" /> Cannot approve yet</p>
            <ul className="list-disc pl-5 text-sm text-red-900 space-y-1 mt-1">
              {imageBlock && <li data-testid={`card-blocker-IMAGE_MISSING-${p.id}`}>Image is missing or does not load.</li>}
              {shown.map((b, i) => <li key={`${b.code}-${i}`} data-testid={`card-blocker-${b.code}-${p.id}`}>{plain(b)}</li>)}
            </ul>
          </div>
        )}
        {clsBlockers.length > 0 && !legacy && (
          <ul className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950 space-y-1 list-disc pl-7" data-testid={`card-classification-issues-${p.id}`}>
            {clsBlockers.map((b) => <li key={b.code} data-testid={`card-blocker-${b.code}-${p.id}`}>{b.code === "CLASSIFICATION_NEEDS_REVIEW" ? "Classification not yet confirmed by a person — check the facts above, correct them under Edit classification if needed, then Approve." : b.detail}</li>)}
          </ul>
        )}
        {p.image_flag && !imageBlock && !legacy && !p.image_ai_flagged && p.review_state !== "approved" && (
          <p className="text-sm text-amber-900 bg-amber-50 border border-amber-200 rounded-xl p-3" data-testid={`card-image-warning-${p.id}`}>{imageRightsBlocked ? "Record the image's rights basis in Details before confirming it." : "Approving records you as the reviewer who confirmed this image shows no person or skin."}</p>
        )}
        {p.needs_changes_note && p.review_state === "needs_changes" && <p className="text-sm bg-orange-50 border border-orange-200 rounded-xl p-3" data-testid={`card-needs-changes-note-${p.id}`}><b>Needs changes:</b> {p.needs_changes_note}</p>}
        {p.rejection_reason && p.review_state === "rejected" && <p className="text-sm bg-slate-100 border border-slate-300 rounded-xl p-3"><b>Rejected:</b> {p.rejection_reason}</p>}
        {!legacy && opts && (
          <details className="rounded-xl border border-line" data-testid={`card-classification-details-${p.id}`}>
            <summary className="cursor-pointer select-none px-3 py-2.5 text-sm font-bold text-ink flex items-center justify-between gap-2">Edit labels <ChevronDown size={16} aria-hidden="true" className="text-ink-muted" /></summary>
            <div className="p-3 pt-0"><ClassificationEditor p={p} cls={cls} setCls={setCls} opts={opts} busy={busy} onSave={() => onAction(p, "classification", "", cls)} /></div>
          </details>
        )}
        <details className="rounded-xl border border-line" data-testid={`card-technical-${p.id}`}>
          <summary className="cursor-pointer select-none px-3 py-2.5 text-sm font-bold text-ink flex items-center justify-between gap-2">Technical details <ChevronDown size={16} aria-hidden="true" className="text-ink-muted" /></summary>
          <div className="p-3 pt-0 space-y-1.5">
            <Row label="Material" testid={`card-material-${p.id}`}>{p.material || "—"}</Row>
            <Row label="Sizes" testid={`card-sizes-${p.id}`}>{sizeSummary || "No sizes listed"}</Row>
            <Row label="Season">{(p.seasons || []).map((s) => LBL(s)).join(", ") || "—"}</Row>
            <Row label="Size chart" testid={`card-chart-${p.id}`}>{p.chart_status === "approved_match" ? "Approved match" : "No approved chart"}</Row>
            <Row label="Product ID">{p.id}</Row>
            <Row label="Source" testid={`card-source-${p.id}`}>{p.contributor}{p.source ? ` · ${p.source}` : ""}{p.ext_id ? ` · ext ${p.ext_id}` : ""}{p.sku ? ` · SKU ${p.sku}` : ""}</Row>
            <Row label="Batch">{LBL(p.batch) || "—"}{p.imported_at ? ` · ${fmtTs(p.imported_at)}` : ""}</Row>
            <Row label="Seller">{p.seller || p.retailer || "—"}</Row>
            <Row label="Colors">{(p.colors || []).join(", ") || "—"}</Row>
            <Row label="All sizes">{sizes.join(" · ") || "—"}</Row>
            <Row label="Where">{p.online ? "Online" : `Local · ${p.location || "location missing"}`}</Row>
            <Row label="Verified">price {fmtTs(p.price_verified_at)} · stock {fmtTs(p.stock_verified_at)}</Row>
            <Row label="Submitted">{fmtTs(p.submitted_at)}</Row>
            <Row label="Publication" testid={`card-publication-row-${p.id}`}>{PUB[0]}{p.approved_by ? ` · approved by ${p.approved_by} ${fmtTs(p.approved_at)}` : ""}</Row>
            <Row label="Affiliate" testid={`card-affiliate-${p.id}`}>{p.affiliate_status === "tracked" ? "Tracked link" : p.affiliate_status === "available" ? "Approved · link on publish" : "Not approved"}</Row>
            <Row label="Collections" testid={`card-collections-${p.id}`}>{(p.collections || []).length ? p.collections.map((c) => `${c.name}${c.public ? " (public)" : " (draft)"}`).join(", ") : "none"}</Row>
            {p.reverification_required && <Row label="Re-verify" testid={`card-reverify-${p.id}`}>{p.reverification_reason || "Re-verification required"}</Row>}
            {p.canonical_url && <Row label="Retailer page"><a href={p.canonical_url} target="_blank" rel="noopener noreferrer" className="text-brand underline inline-flex items-center gap-1 break-all" data-testid={`card-url-${p.id}`}>{p.canonical_url} <ExternalLink size={11} aria-hidden="true" /></a></Row>}
            {(p.blockers || []).length > 0 && <Row label="Blocker codes">{p.blockers.map((b) => b.code).join(", ")}</Row>}
            {(p.warnings || []).length > 0 && (
              <ul className="rounded-lg border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-900 space-y-0.5 list-disc pl-5" data-testid={`card-warnings-${p.id}`}>
                {p.warnings.map((w) => <li key={w.code} data-testid={`card-warning-${w.code}-${p.id}`}><span className="font-mono font-bold">{w.code}</span> — {w.detail}</li>)}
              </ul>
            )}
          </div>
        </details>
      </div>
      {!legacy && (
        <div className="p-4 border-t border-line space-y-2">
          {mode === "" && (
            <>
              <div className="grid grid-cols-3 gap-2">
                {p.review_state === "approved"
                  ? <button data-testid={`card-unpublish-${p.id}`} disabled={busy} onClick={() => setMode("unpublish")} className="btn-ghost h-11 justify-center text-sm"><Undo2 size={16} aria-hidden="true" /> Unpublish</button>
                  : <button data-testid={`card-approve-${p.id}`} disabled={busy || !canApprove} title={canApprove ? "Approve: you confirm the image shows no person or skin, the listing matches the retailer page and the classification is correct." : "Resolve the items under 'Cannot approve yet' first"} onClick={() => setMode("approve")} className="btn-primary h-11 justify-center text-sm disabled:opacity-40 disabled:cursor-not-allowed"><ShieldCheck size={16} aria-hidden="true" /> Approve</button>}
                {p.review_state === "needs_changes"
                  ? <button data-testid={`card-clear-changes-${p.id}`} disabled={busy} onClick={() => onAction(p, "clear-needs-changes")} className="btn-ghost h-11 justify-center text-sm">Back to pending</button>
                  : <button data-testid={`card-needs-changes-btn-${p.id}`} disabled={busy || p.review_state === "approved"} onClick={() => setMode("changes")} className="btn-ghost h-11 justify-center text-sm">Needs changes</button>}
                {p.review_state === "rejected"
                  ? <button data-testid={`card-unreject-${p.id}`} disabled={busy} onClick={() => onAction(p, "unreject")} className="btn-ghost h-11 justify-center text-sm">Withdraw</button>
                  : <button data-testid={`card-reject-btn-${p.id}`} disabled={busy || p.review_state === "approved"} onClick={() => setMode("reject")} className="btn-ghost h-11 justify-center text-sm text-red-700"><Ban size={14} aria-hidden="true" /> Reject</button>}
              </div>
              <div className="flex items-center justify-between gap-2">
                {canConfirmImage ? <button data-testid={`card-confirm-image-${p.id}`} disabled={busy} onClick={() => onAction(p, "confirm-image")} className="text-xs font-bold text-ink-soft underline underline-offset-2 hover:text-ink">Confirm image is safe</button> : <span />}
                <button data-testid={`card-details-${p.id}`} onClick={openDetails} className="min-h-10 rounded-full border border-brand/35 px-4 text-sm font-black text-brand">Zoom in / full details</button>
              </div>
            </>
          )}
          {mode !== "" && (
            <div className="space-y-2">
              <textarea data-testid={`card-${mode}-note-${p.id}`} className="ainput h-16 py-2 text-sm" placeholder={mode === "approve" ? "Optional explanation for the AI or future reviewer" : mode === "reject" ? "Reason for rejecting (required)" : mode === "unpublish" ? "Reason for unpublishing (optional)" : "What needs to change? (required)"} value={note} onChange={(e) => setNote(e.target.value)} aria-label={mode === "approve" ? "Approval explanation" : mode === "reject" ? "Rejection reason" : mode === "unpublish" ? "Unpublish reason" : "Required changes"} />
              <div className="grid grid-cols-2 gap-2">
                <button data-testid={`card-${mode}-submit-${p.id}`} disabled={busy || (!["unpublish", "approve"].includes(mode) && !note.trim())} onClick={() => { onAction(p, mode === "approve" ? "approve" : mode === "reject" ? "reject" : mode === "unpublish" ? "unapprove" : "needs-changes", note, cls); setMode(""); setNote(""); }} className="btn-primary h-10 justify-center text-sm disabled:opacity-40">{mode === "approve" ? "Confirm approve" : mode === "reject" ? "Confirm reject" : mode === "unpublish" ? "Confirm unpublish" : "Send back"}</button>
                <button data-testid={`card-${mode}-cancel-${p.id}`} onClick={() => { setMode(""); setNote(""); }} className="btn-ghost h-10 justify-center text-sm">Cancel</button>
              </div>
            </div>
          )}
        </div>
      )}
    </article>
  );
}

export default function ListingApprovals() {
  const [focus] = useState(() => new URLSearchParams(window.location.search).get("focus") || "");
  const [filters, setFilters] = useState(() => {
    const f = Object.fromEntries(new URLSearchParams(window.location.search).entries());
    delete f.tab; delete f.focus; delete f.from;
    return { view: "pending", ...f };
  });
  const [data, setData] = useState(null);
  const [section, setSection] = useState(() => new URLSearchParams(window.location.search).get("section") || "products");
  const [lookCounts, setLookCounts] = useState({ pending: 0, total: 0 });
  useEffect(() => { api.get("/admin/looks").then(({ data: d }) => setLookCounts({ pending: d.pending, total: d.looks.length })).catch(() => {}); }, []);
  const [shown, setShown] = useState(PAGE);
  const [busy, setBusy] = useState(false);
  const activeFilters = FILTERS.filter(([k]) => filters[k]).length;
  const [showFilters, setShowFilters] = useState(() => FILTERS.some(([k]) => filters[k]));
  const qs = useMemo(() => new URLSearchParams(Object.entries(filters).filter(([, v]) => v)).toString(), [filters]);
  const load = useCallback(() => api.get(`/admin/review/products?${qs}`).then(({ data }) => setData(data)).catch((e) => toast.error(apiError(e.response?.data?.detail))), [qs]);
  useEffect(() => { setShown(PAGE); load(); }, [load]);
  // Keep the queue position (view/filters/sort) in the URL so Open Details → Back returns to the same place.
  useEffect(() => { window.history.replaceState(null, "", `/admin?tab=approvals&${qs}`); }, [qs]);
  useEffect(() => {
    if (!data || !focus) return;
    const idx = data.items.findIndex((i) => i.id === focus);
    if (idx >= shown) { setShown(Math.ceil((idx + 1) / PAGE) * PAGE); return; }
    const t = setTimeout(() => { const el = document.getElementById(`card-${focus}`); if (el) el.scrollIntoView({ block: "center" }); }, 250);
    return () => clearTimeout(t);
  }, [data, focus, shown]);
  const set = (patch) => setFilters((f) => (patch === null ? { view: f.view || "pending" } : { ...f, ...patch }));
  const onAction = async (p, action, note = "", classification = null) => {
    setBusy(true);
    const body = action === "reject" ? { reason: note } : action === "needs-changes" ? { note } : action === "unapprove" ? { reason: note }
      : action === "approve" ? { classification, note } : action === "classification" ? classification : {};
    try {
      const { data: r } = await api.post(`/admin/review/products/${p.id}/${action === "approve" ? "card-approve" : action}`, body);
      const msg = { classification: "Classification saved — marked human-reviewed", approve: `Approved & published${r.affiliate?.status === "tracked" ? " with tracked affiliate link" : r.affiliate ? " (canonical link — affiliate program not approved, no tag invented)" : ""}`, "confirm-image": "Image confirmed safe — you are recorded as reviewer", reject: "Rejected (kept, hidden)", "needs-changes": "Sent back for changes", unapprove: "Unpublished", unreject: "Rejection withdrawn", "clear-needs-changes": "Back in Pending" }[action];
      toast.dismiss(); toast.success(msg);
      await load();
    } catch (e) {
      const det = e.response?.data?.detail;
      toast.error(det && typeof det === "object" ? `${det.message || det.error}${det.blockers ? ": " + det.blockers.map((b) => `${b.code} — ${b.detail}`).join(" | ") : ""}` : apiError(det), { duration: 12000 });
    } finally { setBusy(false); }
  };
  if (!data) return <p className="text-ink-muted" data-testid="approvals-loading">Loading approval queue…</p>;
  const items = data.items.slice(0, shown);
  const c = data.counts_all;
  return (
    <div className="space-y-4" data-testid="listing-approvals-page">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="font-heading font-black text-2xl text-ink">Listing Approvals</h2>
          <p className="text-sm text-ink-soft max-w-2xl">Approve confirms the image shows no person or skin, the listing matches the retailer page and the classification is correct — it records your review and publishes in one step.</p>
      <div className="inline-flex rounded-full border border-line bg-white p-1" role="tablist" aria-label="Approval queues" data-testid="approvals-sections">
        <button role="tab" aria-selected={section === "products"} onClick={() => setSection("products")} data-testid="approvals-section-products" className={`h-10 px-4 rounded-full text-sm font-bold ${section === "products" ? "bg-ink text-white" : "text-ink-soft"}`}>Products{data ? ` · ${data.queue_pending} pending` : ""}</button>
        <button role="tab" aria-selected={section === "listings"} onClick={() => setSection("listings")} data-testid="approvals-section-listings" className={`h-10 px-4 rounded-full text-sm font-bold ${section === "listings" ? "bg-ink text-white" : "text-ink-soft"}`}>Head-to-toe listings{lookCounts.pending ? ` · ${lookCounts.pending} pending` : ""}</button>
      </div>
        </div>
        <p className="text-sm font-bold text-ink" data-testid="approvals-result-count">{data.total} result{data.total === 1 ? "" : "s"} · showing {items.length}</p>
      </div>
      {section === "listings" && (<><LookReviewCards status="pending" /><details className="rounded-2xl border border-line bg-white" data-testid="approvals-community-legacy"><summary className="cursor-pointer select-none px-4 py-3 text-sm font-bold text-ink">Questions & answers moderation and the full listing log</summary><div className="p-4 pt-0"><CommunityApprovals /></div></details></>)}
      {section === "products" && (<>
      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Approval views" data-testid="approvals-views">
        {VIEWS.map((v) => {
          const n = { pending: data.queue_pending, approved: c.approved, needs_changes: c.needs_changes, rejected: c.rejected, blocked: c.blocked, all: c.all }[v];
          return <button key={v} role="tab" aria-selected={filters.view === v} data-testid={`approvals-view-${v}`} onClick={() => set({ view: v })} className={`px-3.5 py-2 rounded-full text-sm font-bold transition-all ${filters.view === v ? "bg-ink text-white" : "bg-white border border-line text-ink-soft hover:border-brand/40"}`}>{VIEW_LABEL[v]}{n != null ? ` · ${n}` : ""}</button>;
        })}
      </div>
      <div className="bg-white rounded-2xl border border-line shadow-soft p-4 space-y-3" data-testid="approvals-filters">
        <div className="grid sm:grid-cols-[1fr_auto_auto] gap-2">
          <label className="relative"><Search size={14} className="absolute left-3 top-3 text-ink-muted" aria-hidden="true" /><input data-testid="approvals-search" aria-label="Search listings" className="ainput h-10 pl-9 text-sm" placeholder="Search name, SKU, brand or retailer" value={filters.q || ""} onChange={(e) => set({ q: e.target.value })} /></label>
          <select data-testid="approvals-sort" aria-label="Sort" className="ainput h-10 text-sm" value={filters.sort || ""} onChange={(e) => set({ sort: e.target.value })}>{SORTS.map(([v, l]) => <option key={v} value={v}>{"Sort: " + l}</option>)}</select>
          <button type="button" data-testid="approvals-filters-toggle" aria-expanded={showFilters} onClick={() => setShowFilters((v) => !v)} className="btn-ghost h-10 text-sm justify-center">{showFilters ? "Hide filters" : `Filters${activeFilters ? ` · ${activeFilters}` : ""}`}</button>
        </div>
        {showFilters && (
          <div className="grid sm:grid-cols-3 lg:grid-cols-5 gap-2" data-testid="approvals-filter-grid">
            {FILTERS.map(([k, label]) => (
              <select key={k} data-testid={`approvals-filter-${k}`} aria-label={label} className="ainput h-10 text-sm" value={filters[k] || ""} onChange={(e) => set({ [k]: e.target.value })}>
                <option value="">{label + ": all"}</option>
                {(data.facets[k] || []).map((v) => { const val = Array.isArray(v) ? v[0] : v; const lab = Array.isArray(v) ? v[1] : v; return <option key={val} value={val}>{lab}</option>; })}
              </select>
            ))}
            <button data-testid="approvals-clear" onClick={() => set(null)} className="btn-ghost h-10 text-xs justify-center">Clear filters</button>
          </div>
        )}
      </div>
      {items.length === 0 && <p className="text-ink-muted bg-white rounded-2xl border border-line p-6" data-testid="approvals-empty">Nothing in this view.</p>}
      <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-4" data-testid="approvals-grid">
        {items.map((p) => <Card key={p.id} p={p} onAction={onAction} busy={busy} qs={qs} focused={p.id === focus} opts={data.classification_options} />)}
      </div>
      {shown < data.total && <button data-testid="approvals-load-more" onClick={() => setShown((s) => s + PAGE)} className="btn-ghost w-full justify-center">Load {Math.min(PAGE, data.total - shown)} more ({data.total - shown} remaining)</button>}
      </>)}
    </div>
  );
}
