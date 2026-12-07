import React, { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ShieldCheck, MailCheck, Mail, Eye, Share2 } from "lucide-react";
import api from "../lib/apiClient";
import { Seo } from "../components/Seo";
import { Avatar, CopyRow, FollowButton, Modal, money } from "../components/community/Bits";


const PUBLIC_SITE_URL = "https://siblingo.co";
export default function ContributorProfile() {
  const { handle } = useParams();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(false);
  const [share, setShare] = useState(false);
  useEffect(() => { api.get(`/contributors/${handle}`).then(({ data }) => setD(data)).catch(() => setErr(true)); }, [handle]);
  if (err) return <div className="max-w-3xl mx-auto py-16 text-center" data-testid="profile-missing"><p className="font-heading font-extrabold text-xl text-ink">Contributor not found.</p></div>;
  if (!d) return <p className="text-ink-muted py-10 text-center">Loading profile…</p>;
  const p = d.profile;
  const trust = [
    p.email_verified ? { icon: MailCheck, t: "Contact email verified", s: "The contributor confirmed access to their email. This does not verify their legal identity or expertise." } : { icon: Mail, t: "Contact email not verified", s: "No email confirmation is on record for this contributor." },
    { icon: ShieldCheck, t: "Each look reviewed", s: "Only approved submissions appear here. See each look for what Siblingo checked." },
    { icon: Eye, t: "Relationships disclosed", s: "Sponsorships, gifts and retailer connections appear beside the relevant look." },
  ];
  return (
    <div className="max-w-4xl mx-auto py-6 sm:py-10 space-y-8" data-testid="contributor-profile">
      <Seo title={`${p.display_name} (@${p.handle}) — Siblingo contributor`} description={p.bio.slice(0, 150)} path={`/u/${p.handle}`} />
      <section className="rounded-[2rem] border border-line bg-white p-6 sm:p-8">
        <p className="text-xs font-bold uppercase tracking-wide text-brand">Community · Contributor profile</p>
        <div className="mt-3 flex flex-col sm:flex-row sm:items-start gap-4">
          <Avatar initials={p.initials} size="lg" />
          <div className="flex-1 min-w-0">
            <h1 className="font-heading font-black text-3xl sm:text-4xl text-ink leading-tight" data-testid="profile-name">{p.display_name}</h1>
            <p className="text-ink-muted font-semibold" data-testid="profile-handle">@{p.handle}{p.is_demo && <span className="ml-2 rounded-full bg-cream border border-line px-2 py-0.5 text-[10px] font-bold uppercase">Demo contributor</span>}</p>
            {p.bio && <p className="mt-2 text-base text-ink-soft">{p.bio}</p>}
            {p.specialties.length > 0 && <div className="mt-3 flex flex-wrap gap-2">{p.specialties.map((s) => <span key={s} className="rounded-full bg-blush px-3 py-1 text-xs font-bold text-brand">{s}</span>)}</div>}
          </div>
          <div className="flex flex-wrap gap-2">
            <FollowButton handle={p.handle} following={p.following} name={p.display_name} onChange={(v) => setD((c) => ({ ...c, profile: { ...c.profile, following: v } }))} />
            <button onClick={() => setShare(true)} data-testid="share-profile-btn" className="inline-flex items-center gap-1.5 h-11 px-4 rounded-full border border-line bg-white text-sm font-bold text-ink-soft hover:text-brand"><Share2 size={14} /> Share profile</button>
          </div>
        </div>
      </section>

      <section data-testid="profile-looks">
        <h2 className="font-heading font-extrabold text-base md:text-lg text-ink">Approved looks <span className="text-ink-muted font-semibold">· {d.looks.length}</span></h2>
        {d.looks.length === 0 ? <p className="mt-2 text-sm text-ink-muted">No approved looks yet.</p> : (
          <ul className="mt-3 grid sm:grid-cols-2 gap-3">
            {d.looks.map((l) => (
              <li key={l.id} className="rounded-3xl border border-line bg-white p-4" data-testid={`profile-look-${l.id}`}>
                <p className="text-xs font-bold text-brand">On {l.collection_name}</p>
                <p className="mt-1 font-heading font-extrabold text-ink">{l.name}</p>
                <p className="mt-1 text-xs text-ink-soft">{l.items.length} accessories · {money(l.accessory_total)} · Approved revision {l.revision}{l.is_demo ? " · Demo" : ""}</p>
                <Link to={l.public_url || `/c/${l.collection_id}?look=${l.id}`} className="mt-3 inline-flex items-center h-10 px-4 rounded-full bg-brand text-white text-sm font-bold hover:bg-brand-hover" data-testid={`open-look-${l.id}`}>{l.listing_type === "head_to_toe" ? "Open listing" : "Open approved look"}</Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="rounded-[2rem] border border-line bg-white p-6" data-testid="profile-trust">
        <h2 className="font-heading font-extrabold text-base md:text-lg text-ink">Know who you follow</h2>
        <ul className="mt-3 grid sm:grid-cols-3 gap-3">{trust.map(({ icon: I, t, s }) => <li key={t} className="rounded-2xl bg-cream/60 border border-line p-3"><p className="text-sm font-bold text-ink inline-flex items-center gap-1.5"><I size={14} className="text-brand" /> {t}</p><p className="mt-1 text-xs text-ink-soft">{s}</p></li>)}</ul>
        <p className="mt-3 text-xs text-ink-muted">Follow to save this contributor under Know Me, where new approved looks appear in your Following feed. In-app Ding Me alerts for new looks are a separate opt-in there — following alone never subscribes you to email or texts. Private contact, family and payout details are never shown.</p>
      </section>

      {share && <Modal title="Share this boutique" onClose={() => setShare(false)} testid="share-profile-dialog"><div className="rounded-3xl border border-brand/20 bg-gradient-to-br from-blush/60 to-cream p-4" data-testid="share-social-preview"><p className="text-[10px] font-black uppercase tracking-wider text-brand">Social preview</p><p className="mt-1 font-heading text-xl font-black text-ink">{p.display_name}</p><p className="text-xs font-semibold text-ink-muted">@{p.handle} · Siblingo boutique</p><p className="mt-2 text-sm text-ink-soft">{p.bio || "Coordinated head-to-toe children's looks."}</p></div><CopyRow label="Public boutique link" url={`${PUBLIC_SITE_URL}/api/share/u/${p.handle}`} testid="share-copy-profile" /><div className="flex flex-wrap gap-2"><a href={`https://wa.me/?text=${encodeURIComponent(`Shop ${p.display_name}'s boutique on Siblingo ${PUBLIC_SITE_URL}/api/share/u/${p.handle}`)}`} target="_blank" rel="noreferrer" data-testid="share-profile-whatsapp" className="inline-flex h-10 items-center rounded-full bg-brand px-4 text-xs font-black text-white">Share on WhatsApp</a><a href={`https://www.facebook.com/sharer/sharer.php?u=${encodeURIComponent(`${PUBLIC_SITE_URL}/api/share/u/${p.handle}`)}`} target="_blank" rel="noreferrer" data-testid="share-profile-facebook" className="inline-flex h-10 items-center rounded-full border border-line bg-white px-4 text-xs font-black text-ink">Facebook</a></div><p className="text-[11px] text-ink-muted">Contains no family details. Shows the contributor's boutique brand in chat previews, then opens their public profile.</p></Modal>}
    </div>
  );
}