from pathlib import Path

def patch(path, replacements):
    p = Path(path)
    s = p.read_text()
    for old, new in replacements:
        if old not in s:
            raise SystemExit(f"MISSING in {path}: {old[:120]!r}")
        s = s.replace(old, new, 1)
    p.write_text(s)
    print(f"patched {path}")

patch("frontend/src/components/HelpChat.jsx", [
    ('className="fixed bottom-3 right-3 z-40 h-12 pl-1.5 pr-3 rounded-full bg-brand text-white font-bold text-xs shadow-lg inline-flex items-center gap-2 hover:bg-ink transition-colors sm:bottom-4 sm:right-4 sm:h-13 sm:pr-4 sm:text-sm"',
     'className="group fixed bottom-3 right-3 z-40 h-12 pl-1.5 pr-3 rounded-full bg-brand text-white font-bold text-xs shadow-lg inline-flex items-center gap-2 hover:bg-ink transition-colors sm:bottom-4 sm:right-4 sm:h-13 sm:pr-4 sm:text-sm"'),
    ('className="h-10 w-10 rounded-full bg-white/90 object-contain p-0.5" data-testid="help-bird-icon group-hover:animate-bounce"',
     'className="h-10 w-10 rounded-full bg-white/90 object-contain p-0.5 group-hover:animate-bounce" data-testid="help-bird-icon"'),
    ('{cfg?.ai_generation ? <Bot size={16} className="text-brand" /> : <LifeBuoy size={16} className="text-brand" />}',
     '<img src="/mascot-bird.png" alt="" className="h-8 w-8 rounded-full bg-blush object-contain p-0.5" data-testid="help-header-bird" />'),
    ('{busy && <p className="text-xs text-ink-muted" data-testid="help-thinking">Looking that up…</p>}',
     '{busy && <div className="flex items-center gap-2 text-xs text-ink-muted" data-testid="help-thinking"><img src="/mascot-bird.png" alt="" className="h-7 w-7 animate-bounce" /><span>Working on it for you…</span></div>}'),
])

patch("frontend/src/pages/Home.jsx", [
    ('<p className="text-sm text-ink leading-relaxed"><b><Editable id="home.hero.product-images-only.headline.v3">Product images only — never children’s photos.</Editable></b> <Editable id="home.hero.product-images-only.support.v4">Every listing shows the garment itself.</Editable></p>',
     '<p className="text-sm text-ink leading-relaxed"><b><Editable id="home.hero.product-images-only.headline.v4">Product images only — never children’s photos — so you’re not swayed by a cute child wearing it.</Editable></b> <Editable id="home.hero.product-images-only.support.v5">Every listing shows the garment itself. You can tell the AI support bird any new height, weight, or brand-size information and it can update your child’s profile for you.</Editable></p>'),
])

patch("frontend/src/components/DealCard.jsx", [
    ('const selectedTotal = deal.coverage_total_price ?? deal.budget_summary?.selected_total;',
     'const selectedTotal = deal.selected_total_price ?? deal.coverage_total_price ?? deal.budget_summary?.selected_total;'),
    ('<Collage tiles={deal.collage} name={deal.name} />',
     '<Collage tiles={deal.selected_collage || deal.collage} name={deal.name} />'),
])

patch("frontend/src/pages/FamilyDeals.jsx", [
    ('function CollectionsShowcase({ canUnlock, onCard, suppressEmpty, onData, occasion = "all", season = "all_seasons", sleepwear = "", audience = "all", onEdit, onReset, summary }) {',
     'function CollectionsShowcase({ canUnlock, onCard, suppressEmpty, onData, occasion = "all", season = "all_seasons", sleepwear = "", audience = "all", onEdit, onReset, summary, childIds = [] }) {'),
    ('  const sleepwearActive = occasion && occasion.split(",").includes("pajamas") ? sleepwear : "";',
     '  const sleepwearActive = occasion && occasion.split(",").includes("pajamas") ? sleepwear : "";\n  const childKey = (childIds || []).join(",");'),
    ('    if (audience === "boys" || audience === "girls") q.set("target_audience", audience);',
     '    if (audience === "boys" || audience === "girls") q.set("target_audience", audience);\n    if (childKey) q.set("child_ids", childKey);'),
    ('  }, [occasion, season, sleepwearActive, audience, retry]); // eslint-disable-line react-hooks/exhaustive-deps',
     '  }, [occasion, season, sleepwearActive, audience, childKey, retry]); // eslint-disable-line react-hooks/exhaustive-deps'),
    ('summary={<AppliedSummary criteria={criteria} onEdit={scrollToPanel} testid="collections-applied-filters" />} />',
     'summary={<AppliedSummary criteria={criteria} onEdit={scrollToPanel} testid="collections-applied-filters" />} childIds={criteria.child_ids} />'),
])

patch("backend/server.py", [
    ('                           target_audience: Optional[str] = None):',
     '                           target_audience: Optional[str] = None, child_ids: Optional[str] = None):'),
    ('        if target_audience:\n            targets = [c for c in targets if _child_selected(c, target_audience, [])]',
     '        requested_ids = {x.strip() for x in (child_ids or "").split(",") if x.strip()}\n        if requested_ids:\n            targets = [c for c in targets if str(c.get("id")) in requested_ids]\n        elif target_audience:\n            targets = [c for c in targets if _child_selected(c, target_audience, [])]'),
    ('        if not view["complete"]:\n            continue\n        if style in ("nightgown", "pajama_set") and style not in view["sleepwear_styles"]:',
     '        if not view["complete"]:\n            continue\n        if targets and not view.get("covers_all_selected_children"):\n            continue\n        if style in ("nightgown", "pajama_set") and style not in view["sleepwear_styles"]:'),
    ('            "coverage_total_price": cov["total_price"],\n        })\n    return card',
     '            "coverage_total_price": cov["total_price"],\n        })\n        selected_rows = [r for r in cov["per_child_coverage"] if r.get("qualified") and r.get("product_id")]\n        by_id = {str(it.get("id")): it for it in items}\n        selected_items = [by_id.get(str(r.get("product_id"))) for r in selected_rows]\n        selected_items = [it for it in selected_items if it]\n        if selected_items:\n            card["selected_collage"] = [{"name": it.get("name", ""), "image": _safe_item_image(it)} for it in selected_items[:4]]\n            card["selected_piece_count"] = len(selected_rows)\n            card["selected_total_price"] = cov["total_price"]\n    return card'),
])
print("ALL PATCHED")
