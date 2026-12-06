import urllib.request
base='https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/'
for src,dst in [('LuluCatalog.jsx','frontend/src/pages/LuluCatalog.jsx'),('lulu_catalog.py','backend/lulu_catalog.py')]:
 urllib.request.urlretrieve(base+src,dst)
 print('updated',dst)
