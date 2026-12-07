from pathlib import Path
files=[Path('/app/frontend/src/components/FamilyFilterPanel.jsx'),Path('/app/frontend/src/pages/LuluCatalog.jsx')]
old_base='''function baseColorForPosition(position) {
  if (position < 360) return hslToHex(position, 78, 52);
  if (position < 385) return hexLerp("#c99564", "#6f4127", (position - 360) / 24);
  if (position < 410) return hexLerp("#6688bd", "#14284f", (position - 385) / 24);
  if (position < 425) return hexLerp("#050505", "#343434", (position - 410) / 14);
  if (position < 450) return hexLerp("#686868", "#c5c5c5", (position - 425) / 24);
  return hexLerp("#d8c9a9", "#ffffff", Math.min(1, (position - 450) / 49));
}
'''
new_base='''const NEUTRAL_STOPS = [
  [360, "#a04a38"], [375, "#7b4a2e"], [385, "#6f4127"], [410, "#14284f"],
  [425, "#050505"], [450, "#9a9a9a"], [475, "#f4ead7"], [499, "#ffffff"],
];
function neutralColorForPosition(position) {
  if (position <= NEUTRAL_STOPS[0][0]) return NEUTRAL_STOPS[0][1];
  for (let i = 1; i < NEUTRAL_STOPS.length; i++) {
    const [pos, color] = NEUTRAL_STOPS[i];
    if (position <= pos) {
      const [prevPos, prevColor] = NEUTRAL_STOPS[i - 1];
      return hexLerp(prevColor, color, (position - prevPos) / (pos - prevPos));
    }
  }
  return NEUTRAL_STOPS[NEUTRAL_STOPS.length - 1][1];
}
function baseColorForPosition(position) {
  if (position < 360) return hslToHex(position, 78, 52);
  return neutralColorForPosition(position);
}
'''
old_gradient='linear-gradient(90deg,hsl(0 85% 52%) 0%,hsl(35 90% 50%) 7%,hsl(60 85% 48%) 12%,hsl(135 65% 38%) 27%,hsl(205 80% 48%) 41%,hsl(250 65% 48%) 50%,hsl(300 70% 50%) 60%,hsl(345 85% 55%) 69%,hsl(359 85% 52%) 71.8%,#c99564 72%,#6f4127 77%,#6688bd 77%,#14284f 82%,#050505 82%,#343434 85%,#686868 85%,#c5c5c5 90%,#d8c9a9 90%,#ffffff 100%)'
new_gradient='linear-gradient(90deg,hsl(0 85% 52%) 0%,hsl(35 90% 50%) 7%,hsl(60 85% 48%) 12%,hsl(135 65% 38%) 27%,hsl(205 80% 48%) 41%,hsl(250 65% 48%) 50%,hsl(300 70% 50%) 60%,hsl(345 85% 55%) 69%,hsl(359 85% 52%) 71.8%,#a04a38 72.1%,#7b4a2e 75.2%,#6f4127 77.2%,#14284f 82.2%,#050505 85.2%,#9a9a9a 90.2%,#f4ead7 95.2%,#ffffff 100%)'
for p in files:
    s=p.read_text()
    if old_base not in s: raise SystemExit(f'base target missing in {p}')
    s=s.replace(old_base,new_base,1)
    if old_gradient not in s: raise SystemExit(f'gradient target missing in {p}')
    s=s.replace(old_gradient,new_gradient,1)
    old_style='style={{ background: FIRST_COLOR_GRADIENT }}'
    if old_style not in s: raise SystemExit(f'style target missing in {p}')
    s=s.replace(old_style,'style={{ background: FIRST_COLOR_GRADIENT, border: "1px solid rgba(82, 62, 72, 0.28)", boxShadow: "inset 0 0 0 1px rgba(255,255,255,0.35)" }}')
    p.write_text(s)
print('color slider neutral blending aligned')
