import pymongo
conf={}
for l in open('/app/backend/.env'):
    if '=' in l:
        k,v=l.strip().split('=',1);conf[k]=v.strip('"').strip("'")
c=pymongo.MongoClient(conf['MONGO_URL'],serverSelectionTimeoutMS=8000)
print('dbs',c.list_database_names())
for n in c.list_database_names():
    if n in ('admin','local','config'):continue
    db=c[n]
    out={}
    for col in ['users','products','lulu_products','collections','saved_searches']:
        try:out[col]=db[col].count_documents({})
        except Exception as e:out[col]='err'
    print(n,out)
    try:
      print('owner',db.users.find_one({'email':'mendystern209@gmail.com'},{'_id':0,'email':1,'role':1,'name':1}))
    except Exception as e: print('ownererr')
