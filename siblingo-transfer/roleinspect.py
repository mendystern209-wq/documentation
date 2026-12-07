import pymongo
conf={}
for l in open('/app/backend/.env'):
    if '=' in l:
        k,v=l.strip().split('=',1);conf[k]=v.strip('"').strip("'")
c=pymongo.MongoClient(conf['MONGO_URL'],serverSelectionTimeoutMS=8000)
db=c[conf.get('DB_NAME','test_database')]
print('roles',list(db.users.aggregate([{'$group':{'_id':'$role','n':{'$sum':1}}}])))
print('admins',list(db.users.find({'role':'admin'},{'_id':0,'email':1,'name':1}).limit(20)))
print('products approved accessories',db.products.count_documents({'approved':True,'category':{'$in':['hair','hair accessory','accessories','socks','tights','footwear','shoes','hat']}}))
print('patpat total',db.products.count_documents({'retailer':'PatPat'}),'approved',db.products.count_documents({'retailer':'PatPat','approved':True}))
print('sample patpat',list(db.products.find({'retailer':'PatPat'},{'_id':0,'id':1,'name':1,'category':1,'approved':1,'review_status':1}).limit(5)))
