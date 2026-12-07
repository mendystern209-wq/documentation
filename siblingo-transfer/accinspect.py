import pymongo,json
conf={}
for l in open('/app/backend/.env'):
 if '=' in l:
  k,v=l.strip().split('=',1);conf[k]=v.strip('"').strip("'")
db=pymongo.MongoClient(conf['MONGO_URL'],serverSelectionTimeoutMS=8000)[conf.get('DB_NAME','test_database')]
cats=['socks','tights','tights_socks','hat','hats','cap','caps','shoes','shoe socks','footwear','hair','hair_accessory','hair_accessories','belt','jewelry','accessory','accessories']
q={'approved':True,'hidden':{'$ne':True},'$or':[{'category':{'$in':cats}},{'clothing_type':{'$in':cats}}]}
print('count',db.products.count_documents(q))
for p in db.products.find(q,{'_id':0}):
 reasons=[]
 for k in ['approved','image_approved','price_verified','link_verified','stock_verified']:
  if p.get(k) is not True: reasons.append(k+':'+str(p.get(k)))
 if p.get('status') in ['draft','archived','rejected']: reasons.append('status:'+str(p.get('status')))
 if not str(p.get('canonical_url') or '').startswith('https://'): reasons.append('canonical:'+str(p.get('canonical_url')))
 if p.get('availability')!='in_stock': reasons.append('availability:'+str(p.get('availability')))
 print(json.dumps({'id':p.get('id'),'name':p.get('name'),'cat':p.get('category'),'ctype':p.get('clothing_type'),'gender':p.get('gender'),'dept':p.get('department'),'sizes':p.get('sizes'),'avail':p.get('availability'),'status':p.get('status'),'reasons':reasons,'variant_in_stock':sum(1 for v in p.get('variants',[]) if v.get('availability')=='in_stock'),'variant_count':len(p.get('variants',[]))},default=str))
