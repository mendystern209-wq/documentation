from pathlib import Path
p=Path('/app/frontend/src/pages/StaticPages.jsx')
s=p.read_text()
s=s.replace('affiliate links, partner submissions and membership rules.','affiliate links, partner submissions and account responsibilities.',1)
s=s.replace('You are responsible for keeping your account credentials secure and for activity under your account. Premium features may require a paid subscription as described at checkout.','You are responsible for keeping your account credentials secure and for activity under your account. SIBLINGO accounts are free.',1)
s=s.replace('Browsing, sizing assistance and saved searches are free; optional paid features, when available, are described before purchase.','Browsing, sizing assistance and saved searches are free. SIBLINGO does not charge shoppers a separate fee.',1)
p.write_text(s)
print('free legal copy aligned')
