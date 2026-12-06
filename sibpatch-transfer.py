from pathlib import Path
p=Path('/app/frontend/src/components/SetupAssistant.jsx')
lines=p.read_text().splitlines(True)
starts=[i for i,l in enumerate(lines) if l.strip()=='{key === "bounds" && (<>']
if len(starts)>1:
 end=next((i for i in range(starts[1],len(lines)) if lines[i].strip()=='{key === "build" && (<>'),starts[1]+15)
 del lines[starts[1]:end]
 p.write_text(''.join(lines))
p=Path('/app/frontend/src/pages/CollectionView.jsx')
lines=p.read_text().splitlines(True)
out=[];seen=False
for l in lines:
 if 'picked.length > 0 && <OutfitComposition compact showDetails' in l:
  if seen: continue
  seen=True
 out.append(l)
p.write_text(''.join(out))
print('DUPFIX_OK')
