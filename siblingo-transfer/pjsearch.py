import asyncio,json,os,re,sys
sys.path.insert(0,'/app/backend')
os.chdir('/app/backend')
import httpx
import impact_feed_refresh as fr

conf={}
for l in open('/app/backend/.env'):
 if '=' in l:
  k,v=l.strip().split('=',1);conf[k]=v.strip('"').strip("'")
os.environ.setdefault('IMPACT_ACCOUNT_SID',conf.get('IMPACT_ACCOUNT_SID',''))
os.environ.setdefault('IMPACT_AUTH_TOKEN',conf.get('IMPACT_AUTH_TOKEN',''))

async def main():
 creds=fr._creds()
 if not creds:
  out={'ok':False,'reason':'credentials_missing'}
 else:
  sid,tok=creds
  out={'ok':True,'queries':{},'catalogs':[]}
  async with httpx.AsyncClient(timeout=30,headers={'Accept':'application/json'},auth=(sid,tok)) as cx:
   cats=await fr.discover_catalogs(cx,sid)
   out['catalogs']=[{k:c.get(k) for k in ('catalog_id','catalog_name','advertiser','products','feed_updated')} for c in cats]
   us=[c for c in cats if c.get('catalog_id')=='38137'] or cats[:1]
   for keyword,limit in [('pajama',100),('nightgown',60),('sleepwear',60)]:
    rows=[];seen=set()
    for c in us:
     data=await fr._get(cx,sid,f"/Catalogs/{c['catalog_id']}/Items",{'Keyword':keyword,'PageSize':limit,'Page':1})
     for it in data.get('Items') or []:
      sku=str(it.get('CatalogItemId') or '')
      if not sku or sku in seen or (it.get('Currency') or 'USD')!='USD': continue
      seen.add(sku)
      row=fr.item_to_row(it,c['catalog_id'])
      rows.append({'sku':sku,'parent_sku':row.get('Parent SKU'),'name':it.get('Name') or row.get('Product Name'),'parent_name':it.get('ParentName') or row.get('Parent Name'),'size':row.get('Size'),'price':row.get('Current Price'),'original_price':row.get('Original Price'),'stock':row.get('Stock Availability'),'url':it.get('Url'),'image':it.get('ImageUrl'),'description':re.sub(r'<[^>]+>',' ',it.get('Description') or '')[:500],'catalog':c['catalog_id'],'is_parent':it.get('IsParent')})
    out['queries'][keyword]=rows
 open('/app/frontend/public/__pjsearch.txt','w').write(json.dumps(out,indent=2))
 print('written',sum(len(v) for v in out.get('queries',{}).values()) if out.get('ok') else out)
asyncio.run(main())
