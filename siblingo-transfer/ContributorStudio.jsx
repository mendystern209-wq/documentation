import React, { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Plus, MousePointerClick, ShoppingBag, Hourglass, Wallet, BadgeDollarSign, MessageCircle, User, Shirt, LineChart, HelpCircle } from "lucide-react";
import { toast } from "sonner";
import api from "../lib/apiClient";
import { Seo } from "../components/Seo";
import { IdentityEditor } from "../components/community/IdentityEditor";
import { CopyRow, Modal, money } from "../components/community/Bits";

const PUBLIC_SITE_URL = "https://siblingo.co";

const STATUS = { approved: ["Approved", "bg-success/10 text-success"], pending: ["In review", "bg-cream text-ink-soft"], needs_changes: ["Needs changes", "bg-gold/20 text-gold-text"], draft: ["Draft", "bg-cream text-ink-soft"] };

const TABS = [
  { key: "overview", label: "Overview", icon: User, title: "Your public identity", sub: "What shoppers see when they follow you." },
  { key: "looks", label: "Looks", icon: Shirt, title: "Your looks", sub: "Every look you have created and its review state." },
  { key: "earnings", label: "Earnings", icon: LineChart, title: "Earnings", sub: "Clicks and reported results for your looks." },
  { key: "payout", label: "Payout", icon: Wallet, title: "Payout", sub: "What is available and what has been paid." },
  { key: "questions", label: "Questions", icon: MessageCircle, title: "Questions", sub: "Shoppers asking about your looks." },
];

function Details({ summary = "Details", children, testid }) {
  return (
    <details className="text-xs text-ink-muted" data-testid={testid}>
      <summary className="cursor-pointer inline-flex items-center gap-1 font-bold text-ink-soft hover:text-brand"><HelpCircle size={12} /> {summary}</summary>
      <div className="mt-2 space-y-1">{children}</div>
    </details>
  );
}

function Stat({ icon: I, label, v, testid }) {
  const unavailable = v && typeof v === "object" && !v.available;
  const val = typeof v === "object" && v !== null ? v.value : v;
  return (
    <div className="rounded-3xl border border-line bg-white p-5" data-testid={testid}>
      <p className="text-xs font-bold text-ink-muted inline-flex items-center gap-1.5"><I size={14} className="text-brand" /> {label}</p>
      <p className="mt-2 font-heading font-black text-2xl text-ink">{unavailable || val == null ? <span className="text-base text-ink-muted font-bold">Not reported</span> : typeof val === "number" && label !== "Clicks" ? money(val) : val}</p>
      {!!(v && typeof v === "object" && v.reason) && <p className="mt-1 text-[11px] text-ink-muted">{v.reason}</p>}
    </div>
  );
}

function EditLookDialog({ look, onClose, onSaved }) {
  const [f, setF] = useState({ name: look.name, why: look.why, relationship: look.relationship || "none", relationship_note: look.relationship_note || "", items: look.itemsDraft });
  const setItem = (i, patch) => setF((c) => ({ ...c, items: c.items.map((it, n) => (n === i ? { ...it, ...patch } : it)) }));
  const save = async () => {
    try {
      const { data } = await api.put(`/looks/${look.id}`, { ...f, base_revision: look.base_revision, items: f.items.map((it) => ({ ...it, price: it.price === "" ? null : Number(it.price) })) });
      toast.success(data.status === "approved" ? `Published as revision ${data.revision}` : `Revision ${data.revision} sent for review${data.public_version_kept ? " — your approved version stays live until then" : ""}`);
      onSaved();
    } catch (e) { toast.error(e?.response?.data?.detail || "Could not save"); }
  };
  return (
    <Modal title={`Edit “${look.name}” → revision ${look.base_revision + 1}`} onClose={onClose} testid="edit-look-dialog">
      {look.review_note && look.status === "needs_changes" && <p className="text-sm rounded-2xl bg-gold/10 border border-gold/30 p-3 text-ink" data-testid="edit-reviewer-note"><b>Reviewer asked:</b> {look.review_note}</p>}
      <input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} data-testid="edit-name" aria-label="Look name" className="w-full h-11 px-4 rounded-full border border-line text-sm" />
      {f.items.map((it, i) => <div key={i} className="grid grid-cols-2 gap-2 text-xs"><input value={it.url} onChange={(e) => setItem(i, { url: e.target.value })} data-testid={`edit-url-${i}`} aria-label="Product link" className="h-10 px-3 rounded-full border border-line col-span-2" /><input value={it.name} onChange={(e) => setItem(i, { name: e.target.value })} aria-label="Product name" className="h-10 px-3 rounded-full border border-line" /><input value={it.variant} onChange={(e) => setItem(i, { variant: e.target.value })} data-testid={`edit-variant-${i}`} aria-label="Variant" placeholder="Color / size / variant" className="h-10 px-3 rounded-full border border-line" /></div>)}
      <textarea value={f.relationship_note} onChange={(e) => setF({ ...f, relationship_note: e.target.value })} data-testid="edit-rel-note" aria-label="Relationship explanation" rows={2} className="w-full rounded-2xl border border-line p-3 text-sm" placeholder={`Relationship: ${f.relationship} — explanation for shoppers`} />
      <button onClick={save} data-testid="edit-submit" className="h-11 w-full rounded-full bg-brand text-white font-bold text-sm">Resubmit for review</button>
      <p className="text-[11px] text-ink-muted">If this look changed elsewhere in the meantime, you will be asked to reload.</p>
    </Modal>
  );
}

function DraftCard({ draft, onDiscard }) {
  if (!draft || !draft.item_count) return null;
  const clothing = draft.items.filter((i) => i.kind === "clothing").length;
  return (
    <div className="rounded-3xl border border-brand/30 bg-blush/30 p-5" data-testid="studio-draft">
      <div className="flex flex-wrap items-center justify-between gap-2"><p className="font-heading font-extrabold text-ink">{draft.name || "Listing in progress"}</p><span className="rounded-full px-2.5 py-0.5 text-[11px] font-bold bg-white text-ink-soft border border-line" data-testid="studio-draft-status">Draft · not submitted</span></div>
      <p className="text-xs text-ink-soft mt-1" data-testid="studio-draft-summary">{draft.item_count} item{draft.item_count === 1 ? "" : "s"} · {clothing} clothing · {draft.item_count - clothing} finishing · saved {new Date(draft.updated_at).toLocaleString()}</p>
      <ul className="mt-2 flex flex-wrap gap-1.5">{draft.items.slice(0, 8).map((i) => <li key={i.key} className="rounded-full bg-white border border-line px-2 py-0.5 text-[11px] text-ink">{i.name}{i.size ? ` · ${i.size}` : ""}</li>)}{draft.items.length > 8 && <li className="text-[11px] text-ink-soft">+{draft.items.length - 8} more</li>}</ul>
      <div className="mt-3 flex flex-wrap gap-2">
        <Link to="/contribute?from=builder" data-testid="studio-draft-continue" className="h-9 px-4 rounded-full bg-brand text-white text-xs font-bold inline-flex items-center">Continue listing</Link>
        <Link to="/catalog" data-testid="studio-draft-add-more" className="h-9 px-4 rounded-full border border-line bg-white text-xs font-bold text-ink inline-flex items-center">Add more items</Link>
        <button type="button" onClick={onDiscard} data-testid="studio-draft-discard" className="h-9 px-3 rounded-full text-xs font-bold text-ink-soft hover:text-brand">Discard draft</button>
      </div>
    </div>
  );
}

function LooksSection({ looks, onEdit, draft, onDiscardDraft }) {
  return (
    <section data-testid="studio-looks" className="space-y-3">
      <DraftCard draft={draft} onDiscard={onDiscardDraft} />
      {looks.length === 0 ? <p className="rounded-3xl border border-line bg-white p-6 text-sm text-ink-muted" data-testid="studio-no-looks">No looks yet. Build one from the <Link to="/catalog" className="font-bold text-brand underline">catalog</Link> or start from any collection's “Suggest accessories”.</p> : (
        <ul className="space-y-3">{looks.map((l) => { const [lab, cls] = STATUS[l.status] || STATUS.draft; return (
          <li key={l.id} className="rounded-3xl border border-line bg-white p-5" data-testid={`studio-look-${l.id}`}>
            <div className="flex flex-wrap items-center justify-between gap-2"><p className="font-heading font-extrabold text-ink">{l.name}</p><span className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${cls}`} data-testid={`studio-look-status-${l.id}`}>{lab} · revision {l.revision}</span></div>
            <p className="text-xs text-ink-soft mt-1">{l.listing_type === "head_to_toe" ? "Standalone head-to-toe listing" : l.collection_name} · {l.items.length} products · {money(l.accessory_total)}</p>
            {l.status === "needs_changes" && l.review_note && <p className="mt-3 text-sm text-ink rounded-2xl bg-gold/10 border border-gold/30 p-3" data-testid={`studio-look-note-${l.id}`}>{l.review_note}</p>}
            {l.status === "pending" && l.blockers.length > 0 && <Details summary="What the reviewer checks"><p>{l.blockers.join("; ")}.</p></Details>}
            <div className="mt-3 flex flex-wrap items-center gap-3">
              {!l.is_demo && <button onClick={() => onEdit(l)} data-testid={`studio-look-edit-${l.id}`} className="h-9 px-3 rounded-full border border-line bg-white text-xs font-bold text-ink-soft hover:text-brand">{l.status === "needs_changes" ? "Fix & resubmit" : "Edit → new revision"}</button>}
            </div>
            {l.status === "approved" && <div className="mt-3"><CopyRow label={l.listing_type === "head_to_toe" ? "Public listing link" : "Tracked approved-look link"} url={`${PUBLIC_SITE_URL}${l.public_url || `/c/${l.collection_id}?look=${l.id}`}`} testid={`copy-look-link-${l.id}`} /></div>}
            {l.listing_type === "head_to_toe" && <p className="mt-2 text-[11px] text-ink-soft" data-testid={`look-standalone-note-${l.id}`}>Standalone listings get their own public page once approved. They are not part of family matching or saved-search results.</p>}
          </li>); })}</ul>
      )}
    </section>
  );
}

function EarningsSection({ earn, tl, range, setRange }) {
  return (
    <section data-testid="studio-earnings" className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="text-xs font-bold text-ink-muted">Period <select value={range} onChange={(e) => setRange(e.target.value)} data-testid="earnings-range" className="ml-1 h-9 px-3 rounded-full border border-line bg-white text-xs"><option value="all">All time</option><option value="30">Last 30 days</option><option value="90">Last 90 days</option></select></label>
        {tl && <p className="text-xs text-ink-muted" data-testid="earnings-range-note">{range === "all" ? "Lifetime" : `Last ${range} days`}: <b data-testid="earn-range-clicks">{tl.clicks}</b> dated clicks{tl.ledger.events ? ` · ${tl.ledger.events} ledger events` : " · no merchant events"}</p>}
      </div>
      {!earn ? <p className="text-sm text-ink-muted">Loading…</p> : (
        <>
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
            <Stat icon={MousePointerClick} label="Clicks" v={earn.clicks} testid="earn-clicks" />
            <Stat icon={ShoppingBag} label="Reported purchases" v={earn.reported_purchases} testid="earn-purchases" />
            <Stat icon={Hourglass} label="Pending earnings" v={earn.pending_earnings} testid="earn-pending" />
            <Stat icon={BadgeDollarSign} label="Accessory earnings" v={earn.accessory_earnings} testid="earn-accessory" />
            <Stat icon={BadgeDollarSign} label="Qualifying outfit reward" v={earn.outfit_reward} testid="earn-outfit" />
          </div>
          <Details summary="How earnings are counted" testid="earnings-basis"><p>Clicks do not imply orders or money. {earn.basis.policy}</p>{tl?.lifetime_note && <p>{tl.lifetime_note}</p>}</Details>
          <div>
            <h3 className="text-sm font-bold text-ink mb-2">By look</h3>
            {earn.by_look.length === 0 ? <p className="text-xs text-ink-muted">No looks yet.</p> : <ul className="divide-y divide-line rounded-3xl border border-line bg-white">{(tl?.by_look || earn.by_look).map((b) => <li key={b.look_id} className="flex items-center justify-between gap-3 p-4 text-sm" data-testid={`earn-look-${b.look_id}`}><span className="font-semibold text-ink">{b.name} <span className="text-ink-muted font-normal">· {STATUS[b.status]?.[0] || b.status}</span></span><span className="text-ink-soft">{b.clicks} clicks · purchases n/a · earnings n/a</span></li>)}</ul>}
          </div>
        </>
      )}
    </section>
  );
}

function PayoutSection({ earn, payout, startPayout, correctPayout, busy }) {
  const p = payout?.payout;
  return (
    <section data-testid="studio-payout" className="space-y-5">
      <div className="rounded-3xl border border-brand/25 bg-white p-5" data-testid="secure-payout-setup">
        <p className="text-xs font-black uppercase tracking-wide text-brand">Secure payout details</p>
        {!p ? <p className="mt-2 text-sm text-ink-muted">Loading payout setup…</p> : !p.connected ? (
          <>
            <p className="mt-2 text-sm text-ink-soft">Connect your bank, identity and tax details directly in Stripe. Siblingo does not receive or store your full bank account or routing number.</p>
            <button type="button" onClick={startPayout} disabled={busy} data-testid="connect-payout-btn" className="mt-4 h-11 px-5 rounded-full bg-brand text-white text-sm font-black disabled:opacity-50">Set up secure payout</button>
          </>
        ) : (
          <>
            <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
              <span className={`rounded-full px-3 py-1 text-xs font-black ${p.payouts_enabled ? "bg-success/10 text-success" : "bg-gold/15 text-gold-text"}`} data-testid="payout-connection-status">{p.payouts_enabled ? "Payout ready" : p.details_submitted ? "Stripe review in progress" : "Setup incomplete"}</span>
              {p.bank && <span className="text-xs text-ink-soft" data-testid="payout-bank-summary">{p.bank.bank_name || "Bank"} ending in {p.bank.last4}</span>}
            </div>
            {!!p.requirements_due.length && <p className="mt-2 text-xs text-gold-text" data-testid="payout-requirements-note">Stripe still needs {p.requirements_due.length} item{p.requirements_due.length === 1 ? "" : "s"} before payouts are enabled.</p>}
            <div className="mt-4 flex flex-wrap gap-2">
              {!p.details_submitted && <button type="button" onClick={startPayout} disabled={busy} data-testid="finish-payout-btn" className="h-10 px-4 rounded-full bg-brand text-white text-xs font-black disabled:opacity-50">Finish setup</button>}
              {p.details_submitted && <button type="button" onClick={correctPayout} disabled={busy} data-testid="correct-payout-btn" className="h-10 px-4 rounded-full border border-line bg-white text-xs font-black text-ink disabled:opacity-50">Correct bank or tax details</button>}
            </div>
            <p className="mt-2 text-[11px] text-ink-muted">{p.storage_note}</p>
          </>
        )}
      </div>
      {!earn ? <p className="text-sm text-ink-muted">Loading…</p> : (
        <>
          <div className="grid sm:grid-cols-2 gap-4">
            <Stat icon={Wallet} label="Available for payout" v={earn.available_for_payout} testid="earn-available" />
            <Stat icon={BadgeDollarSign} label="Paid to you" v={earn.paid_to_you} testid="earn-paid" />
          </div>
          <div>
            <h3 className="text-sm font-bold text-ink mb-2">Payout history</h3>
            {earn.payout_history.length === 0 ? <p className="rounded-3xl border border-line bg-white p-5 text-xs text-ink-muted" data-testid="payout-empty">No payouts recorded.</p> : <ul className="divide-y divide-line rounded-3xl border border-line bg-white text-sm">{earn.payout_history.map((p, i) => <li key={i} className="flex justify-between p-4"><span>{p.note}</span><b>{money(p.amount)}</b></li>)}</ul>}
          </div>
          <Details summary="Privacy and payment basis" testid="studio-privacy-note"><p>Legal name, payout information and private contact details are never shown on your public profile.</p><p>Earnings depend on qualifying purchases and commission actually received by Siblingo.</p></Details>
        </>
      )}
    </section>
  );
}

function QuestionsSection({ qs, answer, setAnswer, reply }) {
  return (
    <section data-testid="studio-questions">
      {qs.length === 0 ? <p className="rounded-3xl border border-line bg-white p-6 text-sm text-ink-muted">No questions yet.</p> : <ul className="space-y-3">{qs.map((q) => (
        <li key={q.id} className="rounded-3xl border border-line bg-white p-5 text-sm" data-testid={`studio-question-${q.id}`}>
          <p className="text-ink"><b>Q:</b> {q.text} <span className="text-[10px] font-bold uppercase text-ink-muted ml-1">{q.status}</span></p>
          {q.answer ? <p className="mt-2 text-ink-soft"><b className="text-ink">You:</b> {q.answer.text} <span className="text-[10px] font-bold uppercase text-ink-muted ml-1">{q.answer.status}</span></p> : (
            <div className="mt-3 flex gap-2"><input value={answer[q.id] || ""} onChange={(e) => setAnswer({ ...answer, [q.id]: e.target.value })} data-testid={`answer-text-${q.id}`} aria-label="Your answer" className="flex-1 h-11 px-4 rounded-full border border-line focus:border-brand outline-none" placeholder="Your public answer" /><button onClick={() => reply(q)} disabled={!(answer[q.id] || "").trim()} data-testid={`answer-send-${q.id}`} className="h-11 px-4 rounded-full bg-brand text-white font-bold text-sm disabled:opacity-50">Send</button></div>
          )}
        </li>))}</ul>}
    </section>
  );
}

function ShareBoutiqueCard({ profile }) {
  if (!profile) return <section className="rounded-3xl border border-line bg-white p-5" data-testid="share-boutique-card"><p className="font-heading font-extrabold text-ink">Share your boutique</p><p className="mt-1 text-sm text-ink-soft">Set up your public identity first; then Siblingo creates your own boutique link for social sharing.</p></section>;
  const shareUrl = `${PUBLIC_SITE_URL}/api/share/u/${profile.handle}`;
  const publicUrl = `${PUBLIC_SITE_URL}/u/${profile.handle}`;
  const socialText = `Shop my boutique on Siblingo — ${profile.display_name}. Coordinated head-to-toe children's looks, reviewed before publishing.`;
  const encoded = encodeURIComponent(`${socialText} ${shareUrl}`);
  return <section className="overflow-hidden rounded-[2rem] border border-brand/25 bg-gradient-to-br from-blush/70 via-white to-cream shadow-soft" data-testid="share-boutique-card">
    <div className="grid gap-5 p-5 sm:grid-cols-[1fr_auto] sm:items-center sm:p-6">
      <div>
        <p className="text-xs font-black uppercase tracking-wide text-brand">Your boutique brand</p>
        <h2 className="mt-1 font-heading text-2xl font-black text-ink">Share {profile.display_name}</h2>
        <p className="mt-1 text-sm text-ink-soft">Your public boutique link is ready for WhatsApp, social posts, messages and your bio. It shows only your public styling identity and approved listings — never private family or payout details.</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <a href={publicUrl} target="_blank" rel="noreferrer" data-testid="open-my-boutique" className="inline-flex h-10 items-center rounded-full border border-line bg-white px-4 text-xs font-black text-ink">Open my boutique</a>
          <a href={`https://wa.me/?text=${encoded}`} target="_blank" rel="noreferrer" data-testid="share-boutique-whatsapp" className="inline-flex h-10 items-center rounded-full bg-brand px-4 text-xs font-black text-white">Share on WhatsApp</a>
          <a href={`https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(shareUrl)}`} target="_blank" rel="noreferrer" data-testid="share-boutique-facebook" className="inline-flex h-10 items-center rounded-full border border-line bg-white px-4 text-xs font-black text-ink">Facebook</a>
        </div>
      </div>
      <div className="w-full rounded-3xl border border-line bg-white/90 p-4 shadow-soft sm:w-72" data-testid="share-boutique-preview">
        <p className="text-[10px] font-black uppercase tracking-wider text-brand">Social preview</p>
        <p className="mt-2 font-heading text-lg font-black text-ink">{profile.display_name}</p>
        <p className="text-xs font-semibold text-ink-muted">@{profile.handle} · Siblingo boutique</p>
        <p className="mt-2 line-clamp-3 text-xs text-ink-soft">{profile.bio || "Coordinated head-to-toe children's looks."}</p>
      </div>
    </div>
    <div className="border-t border-line bg-white/75 p-4"><CopyRow label="Boutique sharing link" url={shareUrl} testid="copy-boutique-link" /></div>
  </section>;
}

export default function ContributorStudio() {
  const { tab: tabParam } = useParams();
  const navigate = useNavigate();
  const tab = TABS.find((t) => t.key === tabParam) || TABS[0];
  const [looks, setLooks] = useState([]);
  const [earn, setEarn] = useState(null);
  const [qs, setQs] = useState([]);
  const [answer, setAnswer] = useState({});
  const [range, setRange] = useState("all");
  const [tl, setTl] = useState(null);
  const [edit, setEdit] = useState(null);
  const [draft, setDraft] = useState(null);
  const [profile, setProfile] = useState(null);
  const [payout, setPayout] = useState(null);
  const [payoutBusy, setPayoutBusy] = useState(false);
  const discardDraft = async () => { try { await api.delete("/me/listing-draft"); localStorage.removeItem("siblingo-listing-builder"); setDraft(null); toast.success("Draft discarded"); } catch { toast.error("Could not discard the draft"); } };
  useEffect(() => { api.get(`/me/earnings/timeline?days=${range === "all" ? 0 : range}`).then(({ data }) => setTl(data)).catch(() => {}); }, [range]);
  const load = () => { api.get("/me/looks").then(({ data }) => setLooks(data.looks)).catch(() => {}); api.get("/me/listing-draft").then(({ data }) => setDraft(data.draft)).catch(() => {}); api.get("/me/earnings").then(({ data }) => setEarn(data)).catch(() => {}); api.get("/me/questions").then(({ data }) => setQs(data.questions)).catch(() => {}); api.get("/me/contributor-profile").then(({ data }) => setProfile(data.profile)).catch(() => {}); api.get("/me/payout").then(({ data }) => setPayout(data)).catch(() => setPayout({ payout: null })); };
  useEffect(() => { load(); }, []);
  useEffect(() => { if (tabParam && !TABS.some((t) => t.key === tabParam)) navigate("/studio", { replace: true }); }, [tabParam, navigate]);
  const reply = async (q) => {
    try { const { data } = await api.post(`/looks/${q.look_id}/questions/${q.id}/answer`, { text: answer[q.id] }); toast.success(data.status === "published" ? "Answer published" : "Answer sent for review"); setAnswer((a) => ({ ...a, [q.id]: "" })); load(); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not send"); }
  };
  const openEdit = (l) => setEdit({ ...l, base_revision: l.revision, itemsDraft: (l.items_full || l.items).map((it) => ({ name: it.name, url: it.url || "", category: it.category, audience: it.audience, variant: it.variant || "", price: it.price ?? "" })) });
  const startPayout = async () => {
    setPayoutBusy(true);
    try { const { data } = await api.post("/me/payout/connect"); toast.success(data.note || "Continue securely in Stripe"); window.location.assign(data.url); }
    catch (e) { toast.error(e?.response?.data?.detail || "Payout setup is not available yet"); setPayoutBusy(false); }
  };
  const correctPayout = async () => {
    setPayoutBusy(true);
    try { const { data } = await api.post("/me/payout/correction-link"); toast.success(data.note || "Correct details securely in Stripe"); window.location.assign(data.url); }
    catch (e) { toast.error(e?.response?.data?.detail || "Could not open payout correction"); setPayoutBusy(false); }
  };
  const counts = { looks: looks.length + (draft?.item_count ? 1 : 0), questions: qs.filter((q) => !q.answer).length };
  return (
    <div className="max-w-4xl mx-auto py-6 sm:py-10 space-y-8" data-testid="contributor-studio">
      <Seo title="Contributor studio" description="Your public identity, looks and earnings." path="/studio" />
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div><p className="text-xs font-bold uppercase tracking-wide text-brand">Contributor studio</p><h1 className="mt-2 font-heading font-black text-4xl text-ink leading-tight">{tab.title}</h1><p className="mt-2 text-ink-soft">{tab.sub}</p></div>
        <Link to={draft?.item_count ? "/contribute?from=builder" : "/catalog"} data-testid="studio-create-look" className="inline-flex items-center gap-1.5 h-12 px-5 rounded-full bg-brand text-white font-bold"><Plus size={16} /> {draft?.item_count ? "Continue listing" : "Create a listing"}</Link>
      </header>
      <nav aria-label="Studio sections" className="-mx-4 px-4 overflow-x-auto" data-testid="studio-tabs">
        <ul className="flex gap-2 min-w-max">
          {TABS.map((t) => { const active = t.key === tab.key; const n = counts[t.key]; return (
            <li key={t.key}><Link to={t.key === "overview" ? "/studio" : `/studio/${t.key}`} data-testid={`studio-tab-${t.key}`} aria-current={active ? "page" : undefined} className={`inline-flex items-center gap-1.5 h-10 px-4 rounded-full text-sm font-bold transition-colors ${active ? "bg-ink text-white" : "bg-white border border-line text-ink-soft hover:border-brand/40 hover:text-brand"}`}><t.icon size={15} /> {t.label}{n ? <span className={`ml-0.5 rounded-full px-1.5 text-[11px] ${active ? "bg-white/20" : "bg-cream"}`}>{n}</span> : null}</Link></li>
          ); })}
        </ul>
      </nav>

      {tab.key === "overview" && <><ShareBoutiqueCard profile={profile} /><IdentityEditor /></>}
      {tab.key === "looks" && <LooksSection looks={looks} onEdit={openEdit} draft={draft} onDiscardDraft={discardDraft} />}
      {tab.key === "earnings" && <EarningsSection earn={earn} tl={tl} range={range} setRange={setRange} />}
      {tab.key === "payout" && <PayoutSection earn={earn} payout={payout} startPayout={startPayout} correctPayout={correctPayout} busy={payoutBusy} />}
      {tab.key === "questions" && <QuestionsSection qs={qs} answer={answer} setAnswer={setAnswer} reply={reply} />}

      {edit && <EditLookDialog look={edit} onClose={() => setEdit(null)} onSaved={() => { setEdit(null); load(); }} />}
    </div>
  );
}
