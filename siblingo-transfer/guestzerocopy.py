import subprocess,os
p='/app/backend/server.py'
s=open(p).read()
pairs=[
('occasion: str = "pajamas"  # one occasion, or several comma-separated (strict: labelled for every one)','occasion: str = "weekday"  # one occasion, or several comma-separated (strict: labelled for every one)'),
('match_type: str = "exact_match"  # PRIMARY (mutually exclusive): exact_match | coordinating','match_type: str = "coordinating"  # PRIMARY (mutually exclusive): exact_match | coordinating'),
('resp["zero_message"] += " Add each selected child\'s current retailer size in Know Me so coverage can be proven exactly; Siblingo never guesses a size."','resp["zero_message"] += (" Add each selected child\'s usual size so coverage can be proven exactly; Siblingo never guesses a size." if user is None else " Add each selected child\'s current retailer size in Know Me so coverage can be proven exactly; Siblingo never guesses a size.")')]
for old,new in pairs:
 if old not in s:raise SystemExit('missing '+old[:80])
 s=s.replace(old,new,1)
open(p,'w').write(s);print('patched guest zero copy/defaults')
subprocess.run(['python3','-m','py_compile','/app/backend/server.py'],check=True)
os.chdir('/app');subprocess.run(['git','add','backend/server.py'],check=True);subprocess.run(['git','commit','-m','Clarify guest zero-result guidance'],check=True)
print('COMMIT '+subprocess.check_output(['git','rev-parse','--short','HEAD'],text=True).strip())
