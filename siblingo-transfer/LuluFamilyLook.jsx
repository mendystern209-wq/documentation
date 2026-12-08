import React, { useEffect, useState } from "react";
import api from "../lib/apiClient";
import { OutfitComposition } from "../components/OutfitComposition";
const key = "siblingo-lulu-family-look-v1";
const money = n => new Intl.NumberFormat("en-US", {style:"currency",currency:"USD"}).format(n / 100);
const field = "w-full rounded-xl border border-line bg-white px-3 py-3 text-base";
export function loadFamilyLook() {
  try {
    const value = JSON.parse(localStorage.getItem(key));
    if (Array.isArray(value) && value.length > 0 && value.length <= 12 && value.every(r => typeof r.id === "string" && typeof r.label === "string" && Array.isArray(r.items) && r.items.length <= 8 && r.items.every(i => typeof i.handle === "string" && typeof i.variant_id === "string" && Number.isInteger(i.price_cents)))) return value;
  } catch {}
  return [{id:"child-1",label:"Child 1",items:[]}];
}
export default function LuluFamilyLook({rows,setRows,target,setTarget,onBrowse}) {
  const [budget,setBudget] = useState(()=>{try{return localStorage.getItem(key+"-budget") || "";}catch{return "";}});
  useEffect(()=>{try{localStorage.setItem(key+"-budget",budget);}catch{}},[budget]);
  const [quote,setQuote] = useState(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [checkoutBusy,setCheckoutBusy] = useState("");
  const [retry,setRetry] = useState(0);
  const [clock,setClock] = useState(Date.now());
  const items = rows.flatMap(r => r.items);
  useEffect(() => {const timer=setInterval(()=>setClock(Date.now()),60000); return ()=>clearInterval(timer);},[]);
  useEffect(() => {try {localStorage.setItem(key,JSON.stringify(rows));} catch {setError("Your browser could not save this look.");}},[rows]);
  const productSignature=JSON.stringify(items.map(i=>({handle:i.handle,variant_id:i.variant_id,expected_price:(i.price_cents/100).toFixed(2)})));
  useEffect(() => {
    setQuote(null);
    if (!items.length) {setBusy(false);return;}
    const controller = new AbortController();
    setBusy(true);setError("");
    api.post("/lulu/look/quote",{items:items.map(i=>({handle:i.handle,variant_id:i.variant_id,expected_price:(i.price_cents/100).toFixed(2)}))},{signal:controller.signal})
      .then(({data})=>{if(!controller.signal.aborted){setQuote(data);setClock(Date.now());}})
      .catch(()=>{if(!controller.signal.aborted)setError("We could not recheck your look. Your saved choices are still here. Please try again.");})
      .finally(()=>{if(!controller.signal.aborted)setBusy(false);});
    return ()=>controller.abort();
  // rows contains only local labels and selected items; only product references are sent for checks.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  },[productSignature,retry]);
  const verified = quote?.items || [];
  const find = item => verified.find(v=>v.handle===item.handle && v.variant_id===item.variant_id);
  const changed = verified.some(i=>i.price_changed);
  const fresh = quote && clock-Date.parse(quote.checked_at)<300000;
  const ready = fresh && quote.all_available && !changed && rows.every(r=>r.items.length>0);
  const limit = /^\d+(\.\d{1,2})?$/.test(budget) ? Math.round(Number(budget)*100) : null;
  const total = quote?.total_cents;
  const storeCarts = (() => {
    const hosts = {"Lulu Kids Clothing": "https://www.lulukidsclothing.com", "Lulu Kids": "https://www.lulukidsclothing.com", "The Casual Place": "https://thecasualplace.com"};
    const grouped = {};
    for (const item of items) {
      const retailer = item.retailer || "Lulu Kids Clothing";
      const id = String(item.variant_id || "").match(/(\d+)$/)?.[1];
      if (!id || !hosts[retailer]) continue;
      grouped[retailer] = grouped[retailer] || { retailer, host: hosts[retailer], quantities: {}, count: 0 };
      grouped[retailer].quantities[id] = (grouped[retailer].quantities[id] || 0) + 1;
      grouped[retailer].count += 1;
    }
    return Object.values(grouped).map((cart) => {
      const lines = Object.entries(cart.quantities).map(([id, qty]) => `${id}:${qty}`).join(",");
      return { ...cart, url: lines ? `${cart.host}/cart/${lines}` : "" };
    }).filter((cart) => cart.url);
  })();
  async function openStoreCart(cart) {
    const cartItems = items.filter((item) => (item.retailer || "Lulu Kids Clothing") === cart.retailer);
    if (!cartItems.length) return;
    setCheckoutBusy(cart.retailer); setError("");
    const win = window.open("", "_blank");
    try {
      const { data } = await api.post("/lulu/look/checkout", { items: cartItems.map(i => ({ handle: i.handle, variant_id: i.variant_id, expected_price: (i.price_cents / 100).toFixed(2) })) });
      if (win) { win.opener = null; win.location.href = data.checkout_url; }
      else window.location.assign(data.checkout_url);
    } catch (e) {
      if (win) win.close();
      setError(e.response?.data?.detail || `Could not open the ${cart.retailer} cart. Recheck the selected items and try again.`);
    } finally { setCheckoutBusy(""); }
  }
  const remove = (row,index) => setRows(rows.map(r=>r.id===row?{...r,items:r.items.filter((_,i)=>i!==index)}:r));
  return <section aria-label="Family outfit builder" className="border border-line rounded-3xl bg-white p-5 md:p-7 mb-7 space-y-5">
    <div className="flex flex-wrap justify-between gap-3"><div><h2 className="font-heading text-2xl font-bold text-ink">Your family cart</h2><p className="text-sm text-ink-soft mt-2">Choose an exact size on a clothing card, then add it to a child. Review the total, recheck exact stock, and continue to the store cart from here. Saved on this device only; names and family notes stay in your browser.</p></div><button className="underline min-h-11" onClick={()=>{const id=`child-${Date.now()}`;setRows([...rows,{id,label:`Child ${rows.length+1}`,items:[]}]);setTarget(id);}} disabled={rows.length>=12}>Add a child</button></div>
    <div className="grid sm:grid-cols-2 gap-4"><label className="text-sm font-bold">Add clothing to<select className={`${field} mt-1`} value={target} onChange={e=>setTarget(e.target.value)}>{rows.map(r=><option key={r.id} value={r.id}>{r.label || "Child"}</option>)}</select></label><label className="text-sm font-bold">Family clothing budget ($)<input className={`${field} mt-1`} inputMode="decimal" placeholder="Optional, for example 250" value={budget} onChange={e=>setBudget(e.target.value)} /></label></div>
    {rows.map(r=><div key={r.id} className="border border-line rounded-2xl p-4 space-y-3"><div className="flex gap-3 items-center"><input aria-label={`Name for ${r.label || "child"}`} maxLength={40} className={field} value={r.label} onChange={e=>setRows(rows.map(x=>x.id===r.id?{...x,label:e.target.value}:x))}/>{rows.length>1&&<button className="underline min-h-11" onClick={()=>{const next=rows.filter(x=>x.id!==r.id);setRows(next);if(target===r.id)setTarget(next[0].id);}}>Remove child</button>}</div>
      {!r.items.length&&<p className="text-sm text-ink-soft">No clothing selected yet. Browse below and add an exact size for this child.</p>}
      {r.items.length>0&&<div data-testid={`family-cart-worn-layout-${r.id}`}>
        <OutfitComposition
          items={r.items.map((item,index)=>{const current=find(item);return {key:`${item.variant_id}-${index}`,name:item.title,category:item.category || item.title,image_url:item.image_url,size:current?.size || item.size,price:(current?.price_cents ?? item.price_cents)/100,retailer:item.retailer || "Lulu Kids Clothing",kind:"clothing",cartIndex:index};})}
          onRemove={(piece)=>remove(r.id,piece.cartIndex)}
          showDetails
        />
        <ul className="mt-2 space-y-1 text-xs text-ink-soft" data-testid={`family-cart-availability-${r.id}`}>
          {r.items.map((item,index)=>{const current=find(item);return <li key={`${item.variant_id}-${index}-status`} role="status"><b className="text-ink">{item.title}</b> · {busy?"Checking exact size…":(current?.error ? String(current.error) : "") || (current?.available===true?"Available when checked":current?.available===false?"Sold out — choose another size or item":"Availability needs checking")}{current?.price_changed?" · price changed, review below":""}</li>;})}
        </ul>
      </div>}
      <div className="bg-blush rounded-xl p-3 text-sm"><strong>Complete the look</strong><p className="mt-1">Add a cardigan, vest or other layer from the catalog.</p><button className="underline min-h-11" onClick={()=>{setTarget(r.id);onBrowse("Cardigans");}}>Browse layers for {r.label || "this child"}</button><p className="text-ink-soft" data-testid="family-look-finishing-note">Finishing pieces (socks, shoe socks, hats and hair accessories from PatPat, each sold by that store) are added in the head-to-toe listing builder — press <strong>Build boutique listing</strong> on a garment, then <strong>Finishing pieces</strong>. They are not included in this total.</p></div>
    </div>)}
    <div aria-live="polite" className="bg-blush border border-line rounded-2xl p-4 space-y-2"><h3 className="font-bold">Selected clothing total: {total!=null?money(total):items.length?"Recheck to confirm":"$0.00"}</h3><p className="text-sm">{busy?"Rechecking prices and stock…":!items.length?"Add clothing to start your family cart.":!fresh?"Recheck your saved items to confirm current prices and availability.":changed?"Review and accept the changed prices before using this total.":!ready?"Your cart needs attention: add clothing for each child and replace any unavailable items.":limit===null?"Your selected clothing was available when checked.":total<=limit?`${money(limit-total)} left in your clothing budget.`:`${money(total-limit)} above your clothing budget.`}</p><p className="text-xs text-ink-soft">Clothing only. Tax, shipping and unlisted accessories are not included. Stock can change; final checkout stays with each merchant. Items from different stores open in separate store carts.</p>{quote&&<p className="text-xs text-ink-soft">Checked {new Date(quote.checked_at).toLocaleString()}</p>}
      {changed&&<button className="underline min-h-11" onClick={()=>setRows(rows.map(r=>({...r,items:r.items.map(i=>({...i,price_cents:find(i)?.price_cents ?? i.price_cents}))})))}>Accept the displayed updated prices</button>}
      <div className="flex flex-wrap items-center gap-3 pt-1">
        <button disabled={!items.length || busy} className="underline min-h-11 disabled:opacity-40" onClick={()=>setRetry(n=>n+1)}>Recheck all selected items</button>
        {items.length>0 && (ready && storeCarts.length ? <span className="flex flex-wrap items-center gap-2" data-testid="family-cart-store-checkouts">{storeCarts.map((cart) => <button key={cart.retailer} type="button" disabled={Boolean(checkoutBusy)} onClick={() => openStoreCart(cart)} data-testid={`family-cart-store-checkout-${cart.retailer}`} className="inline-flex min-h-11 items-center rounded-full bg-brand px-5 text-sm font-black text-white shadow-soft disabled:opacity-50">{checkoutBusy === cart.retailer ? "Opening…" : `Open ${cart.retailer} cart · ${cart.count} item${cart.count === 1 ? "" : "s"}`}</button>)}</span> : <span className="inline-flex min-h-11 items-center rounded-full border border-line px-4 text-sm font-bold text-ink-muted" data-testid="family-cart-checkout-waiting">Store cart opens after exact stock and price checks pass</span>)}
      </div>
      {error&&<p role="alert" className="text-red-700">{error}</p>}
    </div>
  </section>;
}
