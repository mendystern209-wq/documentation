import pymongo,json,collections,re
conf={}
for l in open('/app/backend/.env'):
 if '=' in l:
  k,v=l.strip().split('=',1);conf[k]=v.strip('"').strip("'")
db=pymongo.MongoClient(conf['MONGO_URL'],serverSelectionTimeoutMS=8000)[conf.get('DB_NAME','test_database')]
qs=[('all',{}),('approved',{'approved':{'$ne':False},'content_approved':True,'hidden':{'$ne':True}}),('pajama_text',{'$or':[{'occasion':'pajamas'},{'occasions':'pajamas'},{'name':re.compile('pajama|sleep|night',re.I)}]}),('pajama_approved',{'approved':{'$ne':False},'content_approved':True,'hidden':{'$ne':True},'$or':[{'occasion':'pajamas'},{'occasions':'pajamas'},{'name':re.compile('pajama|sleep|night',re.I)}]})]
for n,q in qs:
 print(n,db.collections.count_documents(q))
print('occasions')
for x in db.collections.aggregate([{'$group':{'_id':{'occasion':'$occasion','occasions':'$occasions'},'n':{'$sum':1}}},{'$sort':{'n':-1}}]):print(x)
print('approved occasion samples')
for c in db.collections.find({'approved':{'$ne':False},'content_approved':True,'hidden':{'$ne':True}},{'_id':0,'id':1,'name':1,'occasion':1,'occasions':1,'item_ids':1,'retailer':1,'brand':1,'status':1,'hidden':1,'approved':1,'content_approved':1}).limit(30):print(c)
print('pajama samples')
for c in db.collections.find({'$or':[{'occasion':'pajamas'},{'occasions':'pajamas'},{'name':re.compile('pajama|sleep|night',re.I)}]},{'_id':0,'id':1,'name':1,'occasion':1,'occasions':1,'item_ids':1,'retailer':1,'brand':1,'status':1,'hidden':1,'approved':1,'content_approved':1}).limit(20):print(c)
print('merchant names')
for x in db.products.aggregate([{'$group':{'_id':'$retailer','n':{'$sum':1}}},{'$sort':{'n':-1}}]):print(x)
