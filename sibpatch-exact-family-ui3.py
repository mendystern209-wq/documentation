from pathlib import Path

def replace_block(s,start,end,new):
    i=s.index(start); j=s.index(end,i)
    return s[:i]+new+s[j:]

def need(s,x,path):
    if x not in s: raise SystemExit('missing in '+path+': '+x[:100])

p=Path('/app/frontend/src/components/DealCard.jsx')
s=p.read_text()
new_counts='''export const countsLine = (deal) => {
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

'''
s=replace_block(s,'export const countsLine','export default function DealCard',new_counts)
need(s,'  const priceVerified = deal.price_verified && deal.total_price != null;\n',str(p))
s=s.replace('  const priceVerified = deal.price_verified && deal.total_price != null;\n','''  const selectedTotal = deal.coverage_total_price ?? deal.budget_summary?.selected_total;
  const displayTotal = selectedTotal ?? deal.total_price;
  const priceVerified = deal.price_verified && displayTotal != null;
''',1)
s=s.replace('price={priceVerified ? deal.total_price : 0}','price={priceVerified ? displayTotal : 0}',1)
s=s.replace('${deal.total_price.toFixed(2)}','${displayTotal.toFixed(2)}',1)
need(s,'Size available for:',str(p))
s=s.replace('Size available for:','Covers {deal.qualified_child_count || covered.length}/{deal.selected_child_count || (covered.length + missing.length)} children:',1)
anchor='{missing.length > 0 && ('
need(s,anchor,str(p))
insert='''{coverageRows.some((x) => x.qualified) && (
            <ul className="mt-1.5 space-y-0.5" data-testid={`deal-exact-coverage-${id}`}>
              {coverageRows.filter((x) => x.qualified).map((x) => (
                <li key={x.child_id} className="text-[11px] text-ink-soft leading-snug" data-testid={`exact-cover-${id}-${x.child_id}`}>
                  <span className="font-bold text-ink capitalize">{x.nickname}:</span> {x.product} · {x.size} · ${Number(x.price || 0).toFixed(2)}
                </li>
              ))}
            </ul>
          )}
          '''
s=s.replace(anchor,insert+anchor,1)
linkline='            to={`/deal/${id}`}\n'
need(s,linkline,str(p))
s=s.replace(linkline,'            to={`/deal/${id}`}\n            state={{ matchDeal: deal }}\n',1)
p.write_text(s)

p=Path('/app/frontend/src/pages/DealPage.jsx')
s=p.read_text()
pairs=[
('import { useParams, useNavigate, Link } from "react-router-dom";','import { useParams, useNavigate, useLocation, Link } from "react-router-dom";'),
('  const navigate = useNavigate();','  const navigate = useNavigate();\n  const location = useLocation();'),
('  const isColl = deal.kind === "collection";\n  const items = isColl ? (deal.items || []) : [];','''  const isColl = deal.kind === "collection";
  const matchDeal = isColl && location.state?.matchDeal?.id === id ? location.state.matchDeal : null;
  const selectedTotal = matchDeal?.coverage_total_price ?? matchDeal?.budget_summary?.selected_total;
  const detailDeal = matchDeal ? { ...deal, per_child_coverage: matchDeal.per_child_coverage, selected_child_count: matchDeal.selected_child_count, qualified_child_count: matchDeal.qualified_child_count } : deal;
  const items = isColl ? (deal.items || []) : [];'''),
('''  const price = isColl
    ? (deal.family_total != null ? deal.family_total : items.reduce((s, i) => s + (i.price || 0), 0))
    : deal.price;''','''  const price = isColl
    ? (selectedTotal ?? (deal.family_total != null ? deal.family_total : items.reduce((s, i) => s + (i.price || 0), 0)))
    : deal.price;'''),
('  const priceLabel = (deal.complete_the_look || extrasCount > 0) ? "Collection total" : "Complete outfit total";','  const priceLabel = selectedTotal != null ? "Your selected family total" : ((deal.complete_the_look || extrasCount > 0) ? "Collection total" : "Complete outfit total");')]
for a,b in pairs:
    need(s,a,str(p));s=s.replace(a,b,1)
s=s.replace('countsLine(deal)','countsLine(detailDeal)')
anchor='data-testid="deal-counts">{countsLine(detailDeal)}</p>'
need(s,anchor,str(p))
insert='''data-testid="deal-counts">{countsLine(detailDeal)}</p>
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
              )}'''
s=s.replace(anchor,insert,1)
p.write_text(s)
print('EXACT_FAMILY_UI_PATCH3_OK')
