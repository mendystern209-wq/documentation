from pathlib import Path
p=Path('/app/frontend/src/pages/ItemSizeSearch.jsx')
s=p.read_text()
repls={
'placeholder="Example: 8"':'placeholder="Example: 8 or 7/8"',
'<datalist id="size-examples"><option value="2" /><option value="4" /><option value="6" /><option value="8" /><option value="10" /><option value="12" /></datalist>':'<datalist id="size-examples"><option value="2" /><option value="4" /><option value="6" /><option value="7/8" /><option value="8" /><option value="9/10" /><option value="10" /><option value="11/12" /><option value="12" /></datalist>',
'Use the merchant’s exact size label. For Lulu Kids, enter the number only — for example, 8 rather than 8 Years.':'Use the merchant’s exact size label. For Lulu Kids, girls often use numbers such as 8, while boys often use ranges such as 7/8. Copy the merchant label whenever you know it.',
'Try simpler item words, such as “navy cardigan” instead of a long store description.':'Try simpler item words, such as “navy cardigan” instead of a long store description. If the merchant uses a range label, enter it exactly — for example, 7/8 rather than only 8.'
}
for old,new in repls.items():
 if old not in s: raise SystemExit('missing expected copy: '+old[:80])
 s=s.replace(old,new,1)
p.write_text(s)
print('find missing size copy clarified')
