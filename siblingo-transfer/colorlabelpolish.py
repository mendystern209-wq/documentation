import subprocess,os
from pathlib import Path
root=Path('/app')
changes=[
('frontend/src/components/FamilyFilterPanel.jsx','''<div className="flex text-[10px] font-semibold text-ink-muted" aria-hidden="true"><span className="w-[72%]">Rainbow</span><span className="flex-1 text-center">Brown · navy · black · grey</span><span>Cream/white</span></div>''','''<div className="flex justify-between gap-3 text-[10px] font-semibold text-ink-muted" aria-hidden="true"><span>Rainbow</span><span className="text-right">Brown · navy · black · gray · cream/white</span></div>'''),
('frontend/src/pages/LuluCatalog.jsx','''<div className="flex text-[10px] font-semibold text-ink-muted" aria-hidden="true"><span className="w-[72%]">Rainbow</span><span className="flex-1 text-center">Brown · navy · black · gray</span><span>Cream/white</span></div>''','''<div className="flex justify-between gap-3 text-[10px] font-semibold text-ink-muted" aria-hidden="true"><span>Rainbow</span><span className="text-right">Brown · navy · black · gray · cream/white</span></div>''')]
for rel,old,new in changes:
 p=root/rel;s=p.read_text()
 if old not in s:raise SystemExit('missing '+rel)
 p.write_text(s.replace(old,new,1));print('patched',rel)
os.chdir(root/'frontend');subprocess.run(['npm','run','build'],check=True)
os.chdir(root);subprocess.run(['git','add','frontend/src'],check=True);subprocess.run(['git','commit','-m','Clarify neutral color labels'],check=True)
print('COMMIT '+subprocess.check_output(['git','rev-parse','--short','HEAD'],text=True).strip())
