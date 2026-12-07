import subprocess,os
p='/app/frontend/src/components/FamilyFilterPanel.jsx'
s=open(p).read();old='title="Back to the defaults: All the children · Pajamas · All seasons · Any brand · no budget"';new='title="Back to the defaults: All the children · Weekday · All seasons · Any brand · no budget"'
if old not in s:raise SystemExit('missing reset title')
open(p,'w').write(s.replace(old,new,1));print('patched reset title')
os.chdir('/app/frontend');subprocess.run(['npm','run','build'],check=True)
os.chdir('/app');subprocess.run(['git','add','frontend/src'],check=True);subprocess.run(['git','commit','-m','Correct reset default wording'],check=True)
print('COMMIT '+subprocess.check_output(['git','rev-parse','--short','HEAD'],text=True).strip())
