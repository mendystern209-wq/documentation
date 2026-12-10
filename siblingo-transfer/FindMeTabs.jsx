import React from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { Sparkles, Tag, Gift, ShoppingBag, Ruler } from "lucide-react";
import { HIDE_SALES } from "../lib/siteConfig";
import { useI18n } from "../i18n";

const TABS = [
  { to: "/family-deals", label: "Curated Family Sets", icon: Sparkles, testid: "find-me-tab-family" },
  { to: "/catalog", label: "Browse Catalog", icon: ShoppingBag, testid: "find-me-tab-catalog" },
  { to: "/on-sale", label: "On Sale", icon: Tag, testid: "find-me-tab-on-sale" },
  { to: "/catalog?missing=1", label: "Find a missing size", icon: Ruler, testid: "find-me-tab-missing-size", missingTab: true },
  { to: "/sales", label: "Local Sales", icon: Tag, testid: "find-me-tab-sales", hideable: true },
  { to: "/giveaways", label: "Free Giveaways", icon: Gift, testid: "find-me-tab-giveaways", hideable: true },
];

export default function FindMeTabs() {
  const { t: tt } = useI18n();
  const navigate = useNavigate();
  const { pathname, search } = useLocation();
  const missingMode = pathname === "/catalog" && new URLSearchParams(search).get("missing") === "1";
  const tabs = TABS.filter((t) => !(HIDE_SALES && t.hideable));
  // With only the Family Deals tab left, a lone pill is pointless — hide the bar entirely.
  if (tabs.length < 2) return null;
  return (
    <div data-testid="find-me-tabs" className="flex flex-wrap gap-2">
      {tabs.map((t) => {
        const active = t.missingTab ? missingMode : (t.to === "/catalog" ? pathname === "/catalog" && !missingMode : pathname === t.to);
        const Icon = t.icon;
        return (
          <button
            key={t.to}
            onClick={() => navigate(t.to)}
            data-testid={t.testid}
            className={`inline-flex items-center gap-2 h-10 px-4 rounded-full text-sm font-bold transition-all ${
              active ? "bg-brand text-white shadow" : "bg-white text-ink-soft border border-line hover:border-brand/40"
            }`}
          >
            <Icon size={16} /> {tt(t.label)}
          </button>
        );
      })}
    </div>
  );
}
