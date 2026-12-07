from pathlib import Path
files=[Path('/app/frontend/src/components/FamilyFilterPanel.jsx'),Path('/app/frontend/src/pages/LuluCatalog.jsx')]
for p in files:
 s=p.read_text()
 marker='  const chooseShortcut = (choice) => { setHue(choice.position); setTone(choice.tone); };'
 if marker in s and 'nearestShortcut' not in s:
  s=s.replace(marker,marker+'\n  const nearestShortcut = COLOR_SHORTCUTS.reduce((best, choice) => Math.abs(choice.position - hue) < Math.abs(best.position - hue) ? choice : best, COLOR_SHORTCUTS[0]);',1)
 else:
  # Lulu picker has no chooseShortcut variable
  marker2='  const chipLabel = (hex) => hex.startsWith("#") ? describeShade(hex) : hex;'
  if marker2 in s and 'nearestShortcut' not in s:
   s=s.replace(marker2,marker2+'\n  const nearestShortcut = COLOR_SHORTCUTS.reduce((best, choice) => Math.abs(choice.position - hue) < Math.abs(best.position - hue) ? choice : best, COLOR_SHORTCUTS[0]);',1)
 s=s.replace('hue >= choice.position - 12 && hue <= choice.position + 12 ? "border-brand bg-blush text-brand" : "border-line bg-white text-ink-soft"','nearestShortcut.label === choice.label ? "border-brand bg-blush text-brand" : "border-line bg-white text-ink-soft"')
 s=s.replace('hue >= (choice.position - 12) && hue <= (choice.position + 12) ? "border-brand bg-blush text-brand" : "border-line bg-white text-ink-soft"','nearestShortcut.label === choice.label ? "border-brand bg-blush text-brand" : "border-line bg-white text-ink-soft"')
 p.write_text(s)
print('nearest neutral shortcut highlighting aligned')
