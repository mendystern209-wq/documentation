import pymongo,json
conf={}
for l in open('/app/backend/.env'):
    if '=' in l:
        k,v=l.strip().split('=',1);conf[k]=v.strip('"').strip("'")
db=pymongo.MongoClient(conf['MONGO_URL'],serverSelectionTimeoutMS=8000)[conf.get('DB_NAME','test_database')]
print('ownerrecords')
for u in db.users.find({'email':'mendystern209@gmail.com'},{'_id':0,'id':1,'email':1,'name':1,'role':1,'google_id':1,'created_at':1}): print(u)
q={'retailer':'PatPat','approved':True}
print('approved patpat')
for p in db.products.find(q,{'_id':0,'id':1,'name':1,'category':1,'clothing_type':1,'components':1,'approved':1,'hidden':1,'status':1,'review_status':1,'price':1,'sku':1,'variants':1,'color':1,'colors':1,'affiliate_url':1,'image_status':1,'image_approved':1,'stock_verified':1,'link_verified':1}).limit(30):
 print(json.dumps(p,default=str)[:900])
