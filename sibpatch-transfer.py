from pathlib import Path

def dedupe_starts(path, prefixes):
    p=Path(path); lines=p.read_text().splitlines(True); out=[]; seen=set()
    for line in lines:
        key=next((x for x in prefixes if line.startswith(x)),None)
        if key:
            if key in seen: continue
            seen.add(key)
        out.append(line)
    p.write_text(''.join(out))

dedupe_starts('/app/frontend/src/lib/setupAssistant.js',['  const hb=','  const wb=','  if (hb)'])
dedupe_starts('/app/frontend/src/pages/CollectionView.jsx',['import { OutfitComposition } from "../components/OutfitComposition";'])
p=Path('/app/frontend/src/pages/LuluCatalog.jsx')
lines=p.read_text().splitlines(True)
idx=[i for i,l in enumerate(lines) if l.startswith('const RAINBOW =')]
if len(idx)>1:
    end=next((i for i in range(idx[1],len(lines)) if lines[i].startswith('export const sizeList')),idx[1]+25)
    del lines[idx[1]:end]
    p.write_text(''.join(lines))
print('DEDUPED')
