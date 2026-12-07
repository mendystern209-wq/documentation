import subprocess,os
p='/app/frontend/src/components/ListingBuilderTray.jsx'
s=open(p).read()
pairs=[
('Choose an exact size, press <b className="text-ink">Build boutique listing</b>, and each piece appears below in the order it is worn.','Choose an exact size, press <b className="text-ink">Copy for listing</b>, then press <b className="text-ink">Done — paste into draft</b>. Pieces appear below in the order they are worn.'),
('Prices as shown at the retailer today.','Prices reflect the latest retailer check.')]
for old,new in pairs:
 if old not in s:raise SystemExit('missing '+old[:50])
 s=s.replace(old,new,1)
open(p,'w').write(s);print('patched builder wording')
os.chdir('/app/frontend');subprocess.run(['npm','run','build'],check=True)
os.chdir('/app');subprocess.run(['git','add','frontend/src'],check=True);subprocess.run(['git','commit','-m','Clarify listing builder copy'],check=True)
print('COMMIT '+subprocess.check_output(['git','rev-parse','--short','HEAD'],text=True).strip())
