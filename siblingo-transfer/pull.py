import urllib.request
B='https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/'
files={
'item_search.py':'backend/item_search.py',
'ItemSizeSearch.jsx':'frontend/src/pages/ItemSizeSearch.jsx',
'Alerts.jsx':'frontend/src/pages/Alerts.jsx',
'FamilyProfile.jsx':'frontend/src/pages/FamilyProfile.jsx',
'SizingDialog.jsx':'frontend/src/components/sizing/SizingDialog.jsx',
}
for src,dst in files.items():
 urllib.request.urlretrieve(B+src,dst)
 print('updated',dst)
