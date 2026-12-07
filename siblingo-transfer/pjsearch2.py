import json,base64,urllib.request,urllib.parse,re
conf={}
for l in open('/app/backend/.env'):
 if '=' in l:
  k,v=l.strip().split('=',1);conf[k]=v.strip('"').strip("'")
sid=conf.get('IMPACT_ACCOUNT_SID','');tok=conf.get('IMPACT_AUTH_TOKEN','')
if not sid or not tok:
 out={'ok':False,'reason':'credentials_missing'}
else:
 auth=base64.b64encode((sid+':'+tok).encode()).decode()
 def get(path,params=None):
  url='https://api.impact.com/Mediapartners/'+sid+path
  if params:url+='?'+urllib.parse.urlencode(params)
  req=urllib.request.Request(url,headers={'Accept':'application/json','Authorization':'Basic '+auth,'User-Agent':'Siblingo catalog research'})
  with urllib.request.urlopen(req,timeout=30) as r:return json.loads(r.read().decode())
 try:
  cats=[]
  data=get('/Catalogs')
  for c in data.get('Catalogs') or []:
   name=(c.get('Name') or '')+' '+(c.get('CampaignName') or c.get('AdvertiserName') or '')
   if re.search('patpat',name,re.I) or str(c.get('Id')) in ('26676','38137','39413'):
    cats.append({'catalog_id':str(c.get('Id')),'catalog_name':c.get('Name'),'advertiser':c.get('CampaignName') or c.get('AdvertiserName'),'products':c.get('NumberOfItems'),'feed_updated':(c.get('DateLastUpdated') or '')[:10]})
  us=[c for c in cats if c['catalog_id']=='38137'] or cats[:1]
  out={'ok':True,'catalogs':cats,'queries':{}}
  for keyword,limit in [('pajama',100),('nightgown',60),('sleepwear',60)]:
   rows=[];seen=set()
   for c in us:
    data=get('/Catalogs/'+c['catalog_id']+'/Items',{'Keyword':keyword,'PageSize':limit,'Page':1})
    for it in data.get('Items') or []:
     sku=str(it.get('CatalogItemId') or it.get('Sku') or '')
     if not sku or sku in seen or (it.get('Currency') or 'USD')!='USD':continue
     seen.add(sku)
     rows.append({'sku':sku,'parent_sku':it.get('ParentSku'),'name':it.get('Name'),'parent_name':it.get('ParentName'),'size':it.get('Size'),'color':it.get('Color') or it.get('Colors'),'price':it.get('CurrentPrice'),'original_price':it.get('OriginalPrice'),'stock':it.get('StockAvailability'),'url':it.get('Url'),'image':it.get('ImageUrl'),'description':re.sub(r'<[^>]+>',' ',it.get('Description') or '')[:500],'catalog':c['catalog_id'],'is_parent':it.get('IsParent')})
   out['queries'][keyword]=rows
 except Exception as e:
  out={'ok':False,'reason':type(e).__name__+': '+str(e)[:200]}
open('/app/frontend/public/__pjsearch.txt','w').write(json.dumps(out,indent=2))
print('written',sum(len(v) for v in out.get('queries',{}).values()) if out.get('ok') else out)
