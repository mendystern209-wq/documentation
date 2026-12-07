from pathlib import Path
p=Path('/app/frontend/src/components/FamilyFilterPanel.jsx')
s=p.read_text()
if 'family-colors-open' not in s:
    block='''    { id: "colors", label: "Colors", value: colorText, testid: "filter-colors", body: (\n      <RainbowColorPicker value={criteria.colors || []} onChange={(colors) => set({ colors })} />\n    ) },\n'''
    if block not in s:
        raise SystemExit('colors control block not found')
    s=s.replace(block,'',1)
    anchor='''        <div className="grid gap-3 grid-cols-1 sm:grid-cols-2 xl:grid-cols-4" data-testid="filter-grid">\n          {controls.map((c) => <Control key={c.id} id={c.id} label={c.label} value={c.value} testid={c.testid} mobile={mobile} open={openId === c.id} onOpenChange={openFor(c.id)} beforeClose={c.beforeClose}>{c.body}</Control>)}\n        </div>\n'''
    insert=anchor+'''        <div className="mt-4 rounded-3xl border border-line bg-cream/35 p-3 md:p-4" data-testid="family-colors-open">\n          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">\n            <p className="text-xs font-bold uppercase tracking-wider text-ink-muted">Colors</p>\n            <span className="text-xs font-semibold text-ink-soft capitalize" data-testid="family-colors-value">{colorText}</span>\n          </div>\n          <RainbowColorPicker value={criteria.colors || []} onChange={(colors) => set({ colors })} />\n        </div>\n'''
    if anchor not in s:
        raise SystemExit('filter grid anchor not found')
    s=s.replace(anchor,insert,1)
    p.write_text(s)
    print('patched visible family colors')
else:
    print('already patched')
