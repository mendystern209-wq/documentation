from pathlib import Path

def edit(path, pairs):
    p=Path(path);s=p.read_text()
    for a,b in pairs:
        if a not in s: raise SystemExit(f'missing in {path}: '+a[:120])
        s=s.replace(a,b,1)
    p.write_text(s)

edit('/app/frontend/src/components/DealCard.jsx', [
('''  const priceVerified = deal.price_verified && deal.total_price != null;
''','''  const selectedTotal = deal.coverage_total_price ?? deal.budget_summary?.selected_total;
  const displayTotal = selectedTotal ?? deal.total_price;
  const priceVerified = deal.price_verified && displayTotal != null;
'''),
('''price={priceVerified ? deal.total_price : 0}''','''price={priceVerified ? displayTotal : 0}'''),
('''${deal.total_price.toFixed(2)}''','''${displayTotal.toFixed(2)}'''),
('''<span className="font-bold text-ink">Size available for:</span>''','''<span className="font-bold text-ink">Covers {deal.qualified_child_count || covered.length}/{deal.selected_child_count || (covered.length + missing.length)} children:</span>'''),
('''            </p>
          )}
          {missing.length > 0 && (
''','''            </p>
          )}
          {coverageRows.some((x) => x.qualified) && (
            <ul className="mt-1.5 space-y-0.5" data-testid={`deal-exact-coverage-${id}`}>
              {coverageRows.filter((x) => x.qualified).map((x) => (
                <li key={x.child_id} className="text-[11px] text-ink-soft leading-snug" data-testid={`exact-cover-${id}-${x.child_id}`}>
                  <span className="font-bold text-ink capitalize">{x.nickname}:</span> {x.product} · {x.size} · ${Number(x.price || 0).toFixed(2)}
                </li>
              ))}
            </ul>
          )}
          {missing.length > 0 && (
'''),
('''            to={`/deal/${id}`}
''','''            to={`/deal/${id}`}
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
print('EXACT_FAMILY_UI_PATCH2_OK')
