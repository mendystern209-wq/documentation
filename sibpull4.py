import urllib.request
base = "https://raw.githubusercontent.com/mendystern209-wq/documentation/main/siblingo-transfer/"
files = {
    "FamilyFilterPanel.jsx": "frontend/src/components/FamilyFilterPanel.jsx",
    "FamilyDeals.jsx": "frontend/src/pages/FamilyDeals.jsx",
    "SizingDialog.jsx": "frontend/src/components/sizing/SizingDialog.jsx",
}
for src, dst in files.items():
    urllib.request.urlretrieve(base + src, dst)
    print("updated", dst)
print("TRANSFER DONE")
