import { OnePlace } from "../components/OnePlace";
import { DemoVideo } from "../components/DemoVideo";
import { LiveCollectionsGrid } from "../components/LiveCollectionsGrid";
import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Tag, User, Users, Baby, ArrowRight, ShieldCheck, Heart, Search } from "lucide-react";
import api from "../lib/apiClient";
import { Seo } from "../components/Seo";
import { Logo } from "../components/Logo";
import { Editable } from "../components/Editable";
import { useAuth } from "../context/AuthContext";
import { HIDE_SALES } from "../lib/siteConfig";

// Self-hosted, reviewed product-only flat-lay (no people/skin) — served from /public.
const HERO = "/hero-wardrobe.jpg";

const WHO = [
  { key: "all", label: "All the children", sub: "Coordinate the whole crew", icon: Users },
  { key: "boys", label: "All the boys", sub: "A matching look for the boys", icon: User },
  { key: "girls", label: "All the girls", sub: "A matching look for the girls", icon: User },
];

export default function Home() {
  const navigate = useNavigate();
  const { user } = useAuth();
  const [picks, setPicks] = useState([]); // real catalog listings for the compact homepage section; hidden when empty
  const [missingOpen, setMissingOpen] = useState(false);
  const [setsCount, setSetsCount] = useState(null);
  const [missingSize, setMissingSize] = useState("");

  useEffect(() => {
    api.get("/collections").then(({ data }) => setSetsCount(Array.isArray(data) ? data.length : 0)).catch(() => setSetsCount(0));
    api.get("/lulu/catalog", { params: { limit: 6, sort: "featured" } }).then(({ data }) => setPicks((data?.products || []).slice(0, 6))).catch(() => setPicks([]));
  }, []);

  // Guests are returned to family setup after sign-in / registration (Auth reads pending_auth_return).
  const goSizing = () => { if (!user) localStorage.setItem("pending_auth_return", "/family-profile"); navigate(user ? "/family-profile" : "/auth"); };
  // Map the Home shopping-path keys to the Match Builder's "whom" values.
  const WHOM_MAP = { all: "kids_only", boys: "boys", girls: "girls" };
  const pickFilter = (key) => {
    const audience = key === "boys" ? "boys" : key === "girls" ? "girls" : "all";
    navigate(`/family-deals?audience=${audience}`, { state: { whom: WHOM_MAP[key] || "kids_only" } });
  };

  return (
    <div className="space-y-14 fade-up">
      <Seo title="Coordinated family outfits for the whole family" path="/" />
      {/* Hero */}
      <section className="grid md:grid-cols-12 gap-5">
        <div className="md:col-span-7 bg-white rounded-3xl border border-line shadow-card p-8 md:p-12 flex flex-col justify-center">
          <Logo height="h-12 md:h-16" withTagline taglineClassName="text-xs md:text-sm mt-2 tracking-[0.2em]" className="self-start mb-6" />
          <Editable id="home.hero.title" as="h1" className="font-heading font-black text-4xl sm:text-5xl lg:text-6xl leading-[1.05] text-ink">
            Your family. Our team. One matching theme.
          </Editable>
          <Editable id="home.hero.subtitle.winter" as="p" className="font-body text-base text-ink-soft mt-4 max-w-md">
            Explore our winter catalog by occasion, style and size.
          </Editable>
          {!user && <p className="text-xs text-ink-muted mt-6" data-testid="hero-sizing-account-note">Create an account to save optional family notes and sizing preferences.</p>}
          <div className="flex flex-wrap gap-3 mt-5 text-sm">
            <span className="flex items-center gap-1.5 text-ink-soft font-semibold"><Users size={16} className="text-gold-text" /> <Editable id="home.hero.chip1.every-child">Find pieces for every child</Editable></span>
            <span className="flex items-center gap-1.5 text-ink-soft font-semibold"><Heart size={16} className="text-gold-text" /> <Editable id="home.hero.chip2.save-searches">Save searches for your family</Editable></span>
            <span className="flex items-center gap-1.5 text-ink-soft font-semibold"><Tag size={16} className="text-gold-text" /> <Editable id="home.hero.chip3.sales-budget">Spot sales within your budget</Editable></span>
          </div>
          <div className="mt-5 rounded-2xl border border-line bg-blush/45 p-4 max-w-xl" data-testid="honest-product-images-note">
            <p className="text-sm text-ink leading-relaxed"><b><Editable id="home.hero.product-images-only.headline.v4">Product images only — never children’s photos — so you’re not swayed by a cute child wearing it.</Editable></b> <Editable id="home.hero.product-images-only.support.v6">Every listing shows the garment itself.</Editable></p>
          </div>
        </div>
        <div className="md:col-span-5 rounded-3xl overflow-hidden border border-line shadow-card relative min-h-[280px]">
          <img src={HERO} alt="Neatly organized family wardrobe" className="absolute inset-0 w-full h-full object-cover" />
          <div className="absolute inset-0 bg-gradient-to-t from-ink/45 to-transparent" />
          <div className="absolute bottom-5 left-5 right-16 flex flex-wrap gap-2">
            <span className="bg-white/90 backdrop-blur text-ink text-xs font-bold px-3 py-1.5 rounded-full flex items-center gap-1"><ShieldCheck size={13} className="text-gold-text" /> <Editable id="home.hero.badge1">Coordinated family collections</Editable></span>
            <span className="bg-white/90 backdrop-blur text-ink text-xs font-bold px-3 py-1.5 rounded-full flex items-center gap-1"><Heart size={13} className="text-gold-text" /> <Editable id="home.hero.badge2">Head-to-toe coordination</Editable></span>
          </div>
        </div>
      </section>

      {/* Who are you shopping for today */}
      <section>
        <div className="text-center mb-7">
          <Editable id="home.who.title" as="h2" className="font-heading font-black text-3xl sm:text-4xl text-ink">Who are you shopping for today?</Editable>
          <Editable id="home.who.subtitle" as="p" className="text-ink-soft mt-2">Pick a starting point — you can change it any time.</Editable>
        </div>
        <div className="grid sm:grid-cols-3 gap-5">
          {WHO.map((w) => (
            <button
              key={w.key}
              onClick={() => pickFilter(w.key)}
              data-testid={`who-${w.key}`}
              className="text-left bg-white rounded-3xl border border-line shadow-soft p-7 hover:shadow-lift hover:-translate-y-1 transition-all group"
            >
              <div className="w-14 h-14 rounded-2xl bg-brand-light flex items-center justify-center mb-5 group-hover:scale-110 transition-transform">
                <w.icon className="text-brand" size={26} strokeWidth={2} />
              </div>
              <Editable id={`home.who.${w.key}.label`} as="h3" className="font-heading font-extrabold text-xl text-ink">{w.label}</Editable>
              <Editable id={`home.who.${w.key}.sub`} as="p" className="text-ink-soft mt-1 text-sm">{w.sub}</Editable>
              <span className="inline-flex items-center gap-1.5 text-brand font-bold mt-4 text-sm" data-testid={`who-${w.key}-cta`}>Start matching <ArrowRight size={16} /></span>
            </button>
          ))}
        </div>
      </section>

      {/* Secondary services */}
      <section className={HIDE_SALES ? "" : "grid md:grid-cols-2 gap-5"}>
        {!HIDE_SALES && (
          <button
            onClick={() => navigate("/sales")}
            data-testid="choice-sales"
            className="text-left bg-white rounded-3xl border border-line shadow-soft p-8 hover:shadow-lift hover:-translate-y-1 transition-all group"
          >
            <div className="w-14 h-14 rounded-2xl bg-brand-light flex items-center justify-center mb-5 group-hover:scale-110 transition-transform">
              <Tag className="text-brand" size={26} strokeWidth={2} />
            </div>
            <h2 className="font-heading font-extrabold text-2xl text-ink"><Editable id="home.sales.title">Find Me</Editable></h2>
            <Editable id="home.sales.desc" as="p" className="text-ink-soft mt-2">See what nearby stores have on now, and we'll quietly email you when a deal matches what you're looking for.</Editable>
            <span className="inline-flex items-center gap-1.5 text-brand font-bold mt-5"><Editable id="home.sales.cta">Start browsing</Editable> <ArrowRight size={18} /></span>
          </button>
        )}

        <button
          onClick={goSizing}
          data-testid="choice-profile"
          className="w-full text-left bg-brand rounded-3xl shadow-card p-8 hover:shadow-lift hover:-translate-y-1 transition-all group text-white"
        >
          <div className="w-14 h-14 rounded-2xl bg-white/20 flex items-center justify-center mb-5 group-hover:scale-110 transition-transform">
            <Users className="text-white" size={26} strokeWidth={2} />
          </div>
          <h2 className="font-heading font-extrabold text-2xl"><Editable id="home.family.title">Set up your family</Editable></h2>
          <Editable id="home.family.desc" as="p" className="text-white mt-2">Save optional measurements, the sizes each child wears today, and shopping preferences — every set then shows the exact retailer size labels for your children.</Editable>
          <span className="inline-flex items-center gap-1.5 font-bold mt-5"><Editable id="home.family.cta">Add my family</Editable> <ArrowRight size={18} /></span>
        </button>
      </section>

      <LiveCollectionsGrid />
      <section className="space-y-6" data-testid="home-product-tour">
        <DemoVideo />
      </section>
      <OnePlace testid="home-one-place" />
      {/* Catalog entry area: family sets stay the main model; missing-size is a secondary tool that opens on request */}
      {picks.length > 0 && (
        <section data-testid="home-catalog-picks">
          <div className="rounded-3xl bg-brand text-white p-6 md:p-8 mb-5 flex flex-col md:flex-row md:items-center justify-between gap-5 shadow-card" data-testid="home-family-sets-entry">
            <div>
              <p className="text-xs font-bold uppercase tracking-[0.15em] text-white/95">Start here</p>
              <h2 className="font-heading font-black text-2xl sm:text-3xl mt-1"><Editable id="home.entry.family.title">Curated family sets for every child</Editable></h2>
              {setsCount === 0
                ? <p className="text-white mt-2 max-w-xl text-sm md:text-base" data-testid="home-family-sets-personalized">Family collections are personalized to your children's sizes — set up your family once and every set shows the exact retailer size for each child.</p>
                : <Editable id="home.entry.family.desc" as="p" className="text-white mt-2 max-w-xl text-sm md:text-base">Choose the occasion and who you are dressing — each set is matched to your children with exact retailer sizes and prices.</Editable>}
            </div>
            <button onClick={() => navigate(setsCount === 0 ? (user ? "/family-profile" : "/auth") : "/family-deals")} data-testid="home-family-sets-cta" className="shrink-0 min-h-12 px-6 rounded-full bg-white text-brand font-bold text-base hover:-translate-y-0.5 active:scale-95 transition-all shadow-md inline-flex items-center gap-2"><Users size={18} /> {setsCount === 0 ? "Set up my family" : "Browse family sets"} <ArrowRight size={16} /></button>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 mb-5">
            <h2 className="font-heading font-extrabold text-2xl text-ink flex items-center gap-2"><Heart size={22} className="text-brand" /> <Editable id="home.picks.title">Winter catalog picks</Editable></h2>
            <div className="flex items-center gap-3">
              <button onClick={() => navigate("/catalog")} className="min-h-[40px] px-4 rounded-full bg-ink text-white font-bold text-sm flex items-center gap-1.5 hover:-translate-y-0.5 transition-all" data-testid="see-all-catalog"><Editable id="home.picks.seeall">Browse the catalog</Editable> <ArrowRight size={15} /></button>
              <button onClick={() => setMissingOpen((v) => !v)} aria-expanded={missingOpen} aria-controls="home-missing-size" data-testid="picks-find-missing-size" className="min-h-[36px] px-3 rounded-full text-ink-soft text-sm font-semibold hover:text-ink underline-offset-4 hover:underline inline-flex items-center gap-1.5"><Search size={14} /> <Editable id="home.picks.find-missing-size">Find a missing size</Editable></button>
            </div>
          </div>
          {missingOpen && (
            <form id="home-missing-size" onSubmit={(e) => { e.preventDefault(); navigate(`/catalog?missing=1${missingSize ? `&size=${encodeURIComponent(missingSize)}` : ""}`); }} className="mb-5 rounded-2xl border border-line bg-white p-4 flex flex-col sm:flex-row sm:items-end gap-3" data-testid="home-missing-size-panel">
              <label className="text-xs font-semibold text-ink flex-1">Exact size still needed<input value={missingSize} onChange={(e) => setMissingSize(e.target.value)} placeholder="e.g. 7/8 or 12m" data-testid="home-missing-size-input" className="mt-1 w-full rounded-xl border border-line bg-white px-3 py-2.5 text-sm text-ink focus:ring-2 focus:ring-brand focus:outline-none" /></label>
              <button type="submit" data-testid="home-missing-size-go" className="min-h-10 px-4 rounded-full border border-ink text-ink font-bold text-sm">Open the size filter</button>
              <p className="text-[11px] text-ink-soft sm:max-w-[16rem]">A secondary tool: filters the open catalog to the merchant's own size labels. No account needed.</p>
            </form>
          )}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 sm:gap-4">
            {picks.map((p) => {
              const from = p.matching_price != null ? p.matching_price : p.price_from;
              return (
                <button key={p.id || p.handle} onClick={() => navigate("/catalog")} data-testid={`catalog-pick-${p.id || p.handle}`} className="text-left bg-white rounded-2xl border border-line overflow-hidden hover:shadow-md hover:-translate-y-0.5 transition-all">
                  <div className="aspect-[4/5] bg-cream">{p.image_url && <img src={p.image_url} alt={p.title} loading="lazy" className="w-full h-full object-contain" onError={(e) => { e.currentTarget.style.visibility = "hidden"; }} />}</div>
                  <div className="p-2.5">
                    <p className="text-xs font-bold text-ink line-clamp-2">{p.title}</p>
                    <p className="text-xs text-ink-soft mt-1">{from != null ? `From $${Number(from).toFixed(2)}` : "Check availability"}</p>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* Looking for something else */}
      {!HIDE_SALES && (
      <section>
        <div className="rounded-3xl border border-steel-line bg-navy p-8 md:p-10 flex flex-col md:flex-row md:items-center justify-between gap-6 shadow-card">
          <div>
            <Editable id="home.market.eyebrow" as="p" className="text-xs font-bold uppercase tracking-[0.15em] text-white/85">Looking for something else?</Editable>
            <Editable id="home.market.title" as="h2" className="font-heading font-black text-2xl sm:text-3xl text-white mt-2">Search every local sale — not just clothing.</Editable>
            <Editable id="home.market.desc" as="p" className="text-white/95 mt-2 max-w-xl">Groceries, furniture, appliances, electronics, baby items, housewares, Judaica, gifts, services — or type in anything else. Pick your community and set an alert.</Editable>
          </div>
          <button
            onClick={() => navigate("/marketplace")}
            data-testid="home-marketplace-btn"
            className="shrink-0 h-14 px-7 rounded-lg bg-white text-navy font-bold text-base hover:bg-blush hover:-translate-y-0.5 active:scale-95 transition-all shadow-md flex items-center gap-2"
          >
            <Search size={20} /> <Editable id="home.market.cta">Search All Local Sales</Editable>
          </button>
        </div>
      </section>
      )}
    </div>
  );
}
