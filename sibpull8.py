import urllib.request
base='https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/'
for src,dst in [('FamilyDeals.jsx','frontend/src/pages/FamilyDeals.jsx'),('FindMeTabs.jsx','frontend/src/components/FindMeTabs.jsx')]:
 urllib.request.urlretrieve(base+src,dst)
 print('updated',dst)
