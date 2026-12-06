from pathlib import Path

def edit(path, pairs):
    p=Path(path);s=p.read_text()
    for a,b in pairs:
        if a not in s: raise SystemExit(f'missing in {path}: '+a[:90])
        s=s.replace(a,b,1)
    p.write_text(s)

edit('/app/frontend/src/components/DealCard.jsx', [
('''export const countsLine = (deal) => {
  const pieces = deal.placement_count != null ? deal.placement_count : (deal.items || []).length;
  const members = deal.family_member_count || 0;
  const parents = deal.distinct_parent_count || 0;
  const extras = deal.extras_count || 0;
  const main = pieces - extras;
  const a = members ? `${main} piece${main === 1 ? "" : "s"} for ${members} family member${members === 1 ? "" : "s"}` : `${main} piece${main === 1 ? "" : "s"}`;
  const b = extras ? ` + ${extras} optional extra${extras === 1 ? "" : "s"}` : "";
  const c = parents ? ` · ${parents} distinct product${parents === 1 ? "" : "s"}` : "";
  return a + b + c;
};
export const totalLabel = (deal) => (deal.complete_the_look || (deal.extras_count || 0) > 0 ? "Collection total" : "Complete outfit total");
''','''export const countsLine = (deal) => {
  const selected = (deal.per_child_coverage || []).filter((x) => x.qualified);
  if (selected.length) {
    const distinct = new Set(selected.map((x) => x.product_id || x.product)).size;
    return `${selected.length} exact piece${selected.length === 1 ? "" : "s"} for ${selected.length} selected child${selected.length === 1 ? "" : "ren"} · ${distinct} distinct product${distinct === 1 ? "" : "s"}`;
  }
  const pieces = deal.placement_count != null ? deal.placement_count : (deal.items || []).length;
  const members = deal.family_member_count || 0;
  const parents = deal.distinct_parent_count || 0;
  const extras = deal.extras_count || 0;
  const main = pieces - extras;
  const a = members ? `${main} piece${main === 1 ? "" : "s"} for ${members} family member${members === 1 ? "" : "s"}` : `${main} piece${main === 1 ? "" : "s"}`;
  const b = extras ? ` + ${extras} optional extra${extras === 1 ? "" : "s"}` : "";
  const c = parents ? ` · ${parents} distinct product${parents === 1 ? "" : "s"}` : "";
  return a + b + c;
};
export const totalLabel = (deal) => (deal.coverage_total_price != null || deal.budget_summary?.selected_total != null ? "Your selected family total" : (deal.complete_the_look || (deal.extras_count || 0) > 0 ? "Collection total" : "Complete outfit total"));
'''),
('''  const priceVerified = deal.price_verified && deal.total_price != null;
  const covered = deal.covered_children || [];
''','''  const selectedTotal = deal.coverage_total_price ?? deal.budget_summary?.selected_total;
  const displayTotal = selectedTotal ?? deal.total_price;
  const priceVerified = deal.price_verified && displayTotal != null;
  const covered = deal.covered_children || [];
'''),
('''          <ShareButton dealId={id} title={deal.name} price={priceVerified ? deal.total_price : 0} />
''','''          <ShareButton dealId={id} title={deal.name} price={priceVerified ? displayTotal : 0} />
'''),
('''                <span><span className="font-bold text-ink">Covers:</span> <span className="capitalize">{covered.join(", ")}</span></span>
''','''                <span><span className="font-bold text-ink">Covers {deal.qualified_child_count || covered.length}/{deal.selected_child_count || (covered.length + missing.length)} children:</span> <span className="capitalize">{covered.join(", ")}</span></span>
'''),
('''          </div>
        )}

        <div className="mt-auto pt-3 border-t border-line flex items-end justify-between gap-2">
''','''            {(deal.per_child_coverage || []).some((x) => x.qualified) && (
              <ul className="mt-1.5 space-y-0.5" data-testid={`deal-exact-coverage-${id}`}>
                {(deal.per_child_coverage || []).filter((x) => x.qualified).map((x) => (
                  <li key={x.child_id} className="text-[11px] text-ink-soft leading-snug" data-testid={`exact-cover-${id}-${x.child_id}`}>
                    <span className="font-bold text-ink capitalize">{x.nickname}:</span> {x.product} · {x.size} · ${Number(x.price || 0).toFixed(2)}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        <div className="mt-auto pt-3 border-t border-line flex items-end justify-between gap-2">
'''),
('''                <p className="font-heading font-black text-2xl text-ink" data-testid={`deal-price-${id}`}>${deal.total_price.toFixed(2)}</p>
''','''                <p className="font-heading font-black text-2xl text-ink" data-testid={`deal-price-${id}`}>${displayTotal.toFixed(2)}</p>
'''),
('''          <Link
            to={`/deal/${id}`}
''','''          <Link
            to={`/deal/${id}`}
            state={{ matchDeal: deal }}
''')
])

edit('/app/frontend/src/pages/DealPage.jsx', [
('''import { useParams, useNavigate, Link } from "react-router-dom";
''','''import { useParams, useNavigate, useLocation, Link } from "react-router-dom";
'''),
('''  const navigate = useNavigate();
''','''  const navigate = useNavigate();
  const location = useLocation();
'''),
('''  const isColl = deal.kind === "collection";
  const items = isColl ? (deal.items || []) : [];
''','''  const isColl = deal.kind === "collection";
  const matchDeal = isColl && location.state?.matchDeal?.id === id ? location.state.matchDeal : null;
  const selectedTotal = matchDeal?.coverage_total_price ?? matchDeal?.budget_summary?.selected_total;
  const detailDeal = matchDeal ? { ...deal, per_child_coverage: matchDeal.per_child_coverage, selected_child_count: matchDeal.selected_child_count, qualified_child_count: matchDeal.qualified_child_count } : deal;
  const items = isColl ? (deal.items || []) : [];
'''),
('''  const price = isColl
    ? (deal.family_total != null ? deal.family_total : items.reduce((s, i) => s + (i.price || 0), 0))
    : deal.price;
''','''  const price = isColl
    ? (selectedTotal ?? (deal.family_total != null ? deal.family_total : items.reduce((s, i) => s + (i.price || 0), 0)))
    : deal.price;
'''),
('''  const priceLabel = (deal.complete_the_look || extrasCount > 0) ? "Collection total" : "Complete outfit total";
''','''  const priceLabel = selectedTotal != null ? "Your selected family total" : ((deal.complete_the_look || extrasCount > 0) ? "Collection total" : "Complete outfit total");
'''),
('''              {isColl && <p className="text-xs text-ink-muted mt-0.5" data-testid="deal-counts">{countsLine(deal)}</p>}
''','''              {isColl && <p className="text-xs text-ink-muted mt-0.5" data-testid="deal-counts">{countsLine(detailDeal)}</p>}
              {isColl && (detailDeal.per_child_coverage || []).some((x) => x.qualified) && (
                <div className="mt-2 rounded-2xl border border-success/20 bg-success/5 p-3" data-testid="deal-exact-family-summary">
                  <p className="text-xs font-bold text-success">Exact pieces for your selected children · {detailDeal.qualified_child_count}/{detailDeal.selected_child_count} covered</p>
                  <ul className="mt-1.5 space-y-1">
                    {(detailDeal.per_child_coverage || []).filter((x) => x.qualified).map((x) => (
                      <li key={x.child_id} className="text-xs text-ink-soft leading-snug" data-testid={`detail-exact-cover-${x.child_id}`}>
                        <span className="font-bold text-ink capitalize">{x.nickname}:</span> {x.product} · {x.size} · ${Number(x.price || 0).toFixed(2)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
'''),
('''              <p className="text-xs font-bold uppercase tracking-wider text-ink-muted mb-3">In this collection · {countsLine(deal)}</p>
''','''              <p className="text-xs font-bold uppercase tracking-wider text-ink-muted mb-3">In this collection · {countsLine(detailDeal)}</p>
''')
])
print('EXACT_FAMILY_UI_PATCH_OK')
