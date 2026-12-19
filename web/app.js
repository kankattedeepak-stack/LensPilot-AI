'use strict';
// Everything involving eligibility, money and reservations goes through Python.
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const rupees = n => '₹' + (n/100).toLocaleString('en-IN',{minimumFractionDigits:n%100?2:0,maximumFractionDigits:2});
const title = s => (s || '').replace(/\b[a-z]/g, v => v.toUpperCase()).replace(/Tr90/g,'TR90').replace('Owndays','OWNDAYS');
const dateLabel = date => new Date(date+'T12:00:00Z').toLocaleDateString('en-IN',{weekday:'short',day:'numeric',month:'short',timeZone:'UTC'});
const paths = {
  scan:'M3 8V5q0-2 2-2h3m8 0h3q2 0 2 2v3M3 16v3q0 2 2 2h3m8 0h3q2 0 2-2v-3M7 10c0-6 10-6 10 0v3c0 3-3 5-5 5s-5-2-5-5Zm-2 2h14',
  camera:'M8 5l1-2h6l1 2h3q3 0 3 3v9q0 3-3 3H5q-3 0-3-3V8q0-3 3-3ZM16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0Z',
  upload:'M12 16V3m-5 5 5-5 5 5M4 15v4q0 2 2 2h12q2 0 2-2v-4',
  ruler:'M4 6h16q2 0 2 2v8q0 2-2 2H4q-2 0-2-2V8q0-2 2-2ZM6 6v6m4-6v3m4-3v6m4-6v3',
  bolt:'M13 2 4 14h7l-1 8 10-12h-8l1-8Z',
  route:'M3 6a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M16 18a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M8 6h10a3 3 0 1 1 0 6H6a3 3 0 0 0 0 6h10',
  clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l4 2',
  rx:'M2 12c4-10 16-10 20 0-4 10-16 10-20 0Zm13 0a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  cost:'M6 4h12m-12 5h12M6 4h3a5 5 0 0 1 0 10H6l8 7',
  box:'M3 7 12 2l9 5v10l-9 5-9-5V7Zm0 0 9 5 9-5m-9 5v10M7.5 4.5l9 5',
  down:'M12 3v12m-4-4 4 4 4-4M4 15v5h16v-5',
  mic:'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0V5Zm-4 6v1a7 7 0 0 0 14 0v-1m-7 8v3m-4 0h8',
  speaker:'M3 9h4l5-4v14l-5-4H3V9Zm13-2a7 7 0 0 1 0 10m3-13a11 11 0 0 1 0 16',
  stop:'M5 5h14v14H5Z',
  wave:'M2 10v4m4-8v12m4-15v18m4-13v8m4-11v14m4-9v4',
  search:'M20.8 20.8 16 16 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0',
  chevron:'m6 9 6 6 6-6', back:'M20 12H4m7-7-7 7 7 7',
  up:'M12 20V4m-7 7 7-7 7 7', close:'M6 6l12 12M18 6 6 18',
  user:'M16.1 7.2a4.1 4.1 0 1 1-8.2 0 4.1 4.1 0 0 1 8.2 0M4.5 21a7.5 6.2 0 0 1 15 0',
  pin:'M20 10c0 5.2-8 12-8 12S4 15.2 4 10a8 8 0 1 1 16 0M15 10a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  heart:'M12 21C10.7 19.8 2 14.5 2 8.6A5.5 5.5 0 0 1 12 5.5a5.5 5.5 0 0 1 10 3.1C22 14.5 13.3 19.8 12 21Z',
  bag:'M5.7 7h12.6c1 0 1.5.6 1.6 1.5l.9 11c.1 1-.6 1.7-1.6 1.7H4.8c-1 0-1.7-.7-1.6-1.7l.9-11c.1-.9.6-1.5 1.6-1.5ZM8.4 9V6a3.6 3.6 0 0 1 7.2 0v3',
  sort:'M7 20V4m-4 4 4-4 4 4M17 4v16m-4-4 4 4 4-4',
  sliders:'M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0M17 17a2 2 0 1 1-4 0 2 2 0 0 1 4 0',
  check:'m5 12 4 4L19 6', shield:'M12 2L4 5v6c0 6 4 9 8 11 4-2 8-5 8-11V5L12 2Zm-4 9 3 3 5-5',
  trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
  reset:'M4 5v6h6M4 11a8.5 8.5 0 1 1 2 7',
  spark:'M10 4C11.5 11 12.5 12 19 13.5 12.5 15 11.5 16 10 23 8.5 16 7.5 15 1 13.5 7.5 12 8.5 11 10 4ZM18.4 0C19.2 4 20 4.8 24 5.5 20 6.2 19.2 7 18.4 11 17.6 7 16.8 6.2 13 5.5 16.8 4.8 17.6 4 18.4 0Z'
};
function icon(key,n=21){
 return `<svg class="${key}" width="${n}" height="${n}" aria-hidden="true" viewBox="0 0 24 24" fill="${key==='spark'?'currentColor':'none'}" stroke="currentColor" stroke-width="${key==='spark'?0:1.75}" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[key]}"/></svg>`;
}
$$('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon));
const shapes = {
 rectangle:'M2 7Q2 5 5 5H14Q17 5 17 7L16 14Q16 16 13 16H6Q3 16 3 14Z',
 round:'M2.5 11a7 7 0 1 1 14 0 7 7 0 0 1-14 0Z',
 square:'M2 6Q2 4 5 4H14Q17 4 17 7L16 15Q15 18 13 18H6Q3 17 3 15Z',
 'cat eye':'M2 4Q11 4 16.5 8Q18 16 12 17Q5 18 2 4Z',
 aviator:'M2.5 13Q3 5 9 5H13Q16 5 16.5 9L16 12Q11 19 6 18Q2 17 2.5 13ZM12 3H20',
 geometric:'M2 8 6 4 13 4 17 8 15 15 11 18 6 17 3 14Z',
 oval:'M2 11a7.5 5.8 0 1 1 15 0 7.5 5.8 0 1 1-15 0',
 clubmaster:'M2 8Q6 3 16 7Q18 15 12 17Q4 19 2 8ZM2 6Q6 2 16 5'
};
function glasses(shape,w=32) {
 const d=shapes[shape]||shapes.rectangle;
 return `<svg width="${w}" height="${Math.round(w*.55)}" viewBox="0 0 40 22" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/><path transform="translate(40 0) scale(-1 1)" d="${d}"/><path d="M1 8h1m15 1q3-2 6 0m15-1h1"/></svg>`;
}
const prompts=['Black rectangle frames for a wide face, under Rs 2,000, blue-cut lenses, delivered to Pune by Friday.',
  'Blue-cut lenses under ₹2,000','Wide fit glasses under ₹1,500','Round frames under ₹2,000','Black frames under ₹400','How much does blue-cut cost?'];
const categories={eyeframe:'Eyeglasses',sunglasses:'Sunglasses',blue:'Blue-cut'};
const panel=$('#panel');
let items=[], byId=Object.create(null), user, held=null, ai=false, view='', product=null, blue=false, toastTimer;
let category='eyeframe', shape='', search='', filters={}, show=12, order='best', saved=new Set();
const quotes=new Map();
let sourceData=null;
const catalogKey=key=>sourceData?key+'-'+sourceData.tag:key;
function snapshotContent(){
 if(!sourceData)return '';
 const d=sourceData;
 const label=!d.available?'Stock unavailable':d.mode==='file'?'File stock':'Simulated stock';
 return `<span class="${d.available?'':'unavailable'}">${label}</span>
 <span>${Number(d.products).toLocaleString('en-IN')} frames</span>
 <span class="snapshotName">${esc(d.name)} · Illustrations</span>
 <span title="Catalog version">${esc(d.tag)} · rev ${esc(d.revision)}</span>`;
}
function updateSource(data){
 if(!data)return;
 sourceData=data;
 const html=snapshotContent();
 for(const badge of $$('[data-snapshot]')){
  if(badge.innerHTML!==html)badge.innerHTML=html;
 }
}
function notify(s){
 clearTimeout(toastTimer);
 const el=$('#status');
 (panel.open?panel:document.body).append(el);
 el.textContent=s; el.hidden=false;
 toastTimer=setTimeout(()=>{el.hidden=true},3300);
}
function button(action,label,val='',cls='alt'){
 return `<button type="button" class="${cls}" data-action="${action}" data-value="${esc(val)}">${label}</button>`;
}
function counts(){
 const count=(sel,n)=>{ $(sel).hidden=!n;$(sel).textContent=n };
 count('#savedCount',saved.size);count('#bagCount',held?1:0);
 $('#city').textContent=title(user.city);if($('#studioCount'))count('#studioCount',held?1:0);
}
async function api(route,body,method=body?'POST':'GET'){
 const response=await fetch('/api/'+route,{method,headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
 const data=await response.json();
 updateSource(data.dataset||data.recovery?.dataset);
 if(!response.ok)throw Object.assign(new Error(data.error||'Unable to verify. Please try again.'),{recovery:data.recovery,status:response.status});
 return data;
}
// Generate illustrative silhouettes from the current row. No catalog images are requested.
const palette={black:'#181d27',gold:'#a97828',brown:'#774331',red:'#a32d45',blue:'#255180',
 green:'#176252',grey:'#677385',pink:'#c87290',silver:'#89969e',transparent:'#719ea5',
 tortoise:'#764228',gunmetal:'#49545d',white:'#9ca9ac'};
let artSequence=0;
function photo(p){
 const art='frameArt'+(++artSequence);
 const d=Object.hasOwn(shapes,p?.shape)?shapes[p.shape]:shapes.rectangle;
 const colour=Object.hasOwn(palette,p?.colour)?palette[p.colour]:'#34435b';
 const sun=p?.classification==='sunglasses';
 const width=p?.rim==='rimless' ? 0.24 : p?.material==='metal'||p?.material==='titanium' ? 0.57 : 1.13;
 const lens=`<path d="${d}" stroke="${colour}" stroke-width="${width}" fill="url(#${art})"/>
  <path d="M5.2 10L8 7.2M6.8 11.1L10.5 7.4" stroke="white" opacity="${sun ? 0.21 : 0.83}" stroke-width=".52"/>
  <path d="M1.2 8.35H2.9" stroke="${colour}" stroke-width="1.28"/>
  <path d="M1.6 8.35H2" stroke="#e6d196" stroke-width=".35"/>`;
 return `<svg class="pic" role="img" aria-label="${esc(title(p?.colour)+' '+title(p?.shape))} frame illustration" viewBox="-2 -2 44 26" stroke-linejoin="round" stroke-linecap="round">
   <defs><linearGradient id="${art}" x2="0%" y2="100%">
    <stop offset="0%" stop-color="${sun?'#172838':'#cfe6f5'}" stop-opacity="${sun?1:.58}"/>
    <stop offset="100%" stop-color="${sun?'#526b67':'#ffffff'}" stop-opacity="${sun ? 0.93 : 0.68}"/>
   </linearGradient></defs>
   <ellipse cx="20" cy="20" rx="15" ry=".8" fill="#22364a" opacity=".07"/>
   <path d="M2 8Q13 5 27 13M38 8Q27 5 13 13" stroke="${colour}" opacity=".49" stroke-width=".6" fill="none"/>
   <path d="M16.6 9Q20 6.1 23.4 9" fill="none" stroke="${colour}" stroke-width="${Math.max(width,.65)}"/>
   ${lens}<g transform="translate(40 0) scale(-1 1)">${lens}</g>
  </svg>`;
}
function saveButton(id) {
 const on=saved.has(id);
 return `<button class="save ${on?'on':''}" data-action="save" data-value="${esc(id)}" aria-label="${on?'Remove from':'Add to'} wishlist" aria-pressed="${on}">${icon('heart')}</button>`;
}
function priceMarkup(p){
 const off=p.market_paise>p.price_paise?Math.round(100-p.price_paise*100/p.market_paise):0;
 return `<span class="row"><span class="money">${rupees(p.price_paise)}</span>${off?`<del>${rupees(p.market_paise)}</del><span class="saving">${off}% off</span>`:''}</span>`;
}
function spec(p){return [title(p.colour),title(p.shape),title(p.size)].filter(Boolean).join(' · ')}
function card(p){
 return `<article class="card"><button class="cardMain" data-action="product" data-value="${esc(p.product_id)}" aria-label="View ${esc(p.name)}">
 <span class="imageStage">${photo(p)}</span><span class="cardText"><strong>${esc(title(p.brand))}</strong><span class="spec">${esc(spec(p))}</span>${priceMarkup(p)}</span></button>${saveButton(p.product_id)}</article>`;
}
function score(p){
 const gate=p.has_stock && p[user.lens_kind]?0:500;
 return gate+(p.width_mm?Math.abs(p.width_mm-user.width_mm)*5:5000);
}
function matches(p) {
 if(!search){
  if(category==='blue'?!(p.classification==='eyeframe'&&p.blue_cut):p.classification!==category)return false;
 }else{
  const words=[p.name,p.colour,p.shape,p.rim,p.brand,p.size,p.material,p.classification,p.product_id].join(' ').toLowerCase();
  if(!search.toLowerCase().split(/\s+/).every(w=>words.includes(w)))return false;
 }
 if(shape && shape!==p.shape)return false;
 return Object.entries(filters).every(([key,v])=>key==='price'?p.price_paise<=v*100:key==='stock'?!!p.has_stock:p[key]===v);
}
function renderGrid(){
 const rows=items.filter(matches).sort((a,b)=>{
  if(order==='low')return a.price_paise-b.price_paise;
  if(order==='high')return b.price_paise-a.price_paise;
  if(order==='fit')return Math.abs((a.width_mm||0)-user.width_mm)-Math.abs((b.width_mm||0)-user.width_mm);
  return score(a)-score(b);
 });
 $$('nav button').forEach(b=>b.classList.toggle('active',!search&&b.dataset.value===category));
 $('#catalogTitle').textContent=search?'Results':categories[category];
 $('#total').textContent=rows.length+' '+(rows.length===1?'frame':'frames');
 const filterKeys=Object.keys(filters);
 $('#filterCount').textContent=filterKeys.length||'';
 $('#sortLabel').textContent=$('#orderBy').selectedOptions[0].text;
 $('#shapes').innerHTML=['',...Object.keys(shapes)].map(k=>
  `<button class="${shape===k?'active':''}" aria-pressed="${shape===k}" data-action="shape" data-value="${k}">${k?glasses(k)+(k==='cat eye'?'Cat-eye':title(k)):'All shapes'}</button>`).join('');
 const chips=filterKeys.map(k=>button('unset',esc(k==='price'?'Up to '+rupees(filters[k]*100):k==='stock'?'In stock':title(filters[k]))+icon('close',14),k,''));
 if(search)chips.unshift(button('unset','“'+esc(search)+'” '+icon('close',14),'search',''));
 $('#applied').innerHTML=chips.length?chips.join('')+button('clear','Clear all','','textlink'):'';
 $('#grid').setAttribute('aria-busy','false');
 $('#grid').innerHTML=rows.length?rows.slice(0,show).map(card).join(''):`<div class="empty">${glasses('round',78)}<h3>No matching frames</h3><p>Try a different search or clear your filters.</p>${button('clear','Clear all filters')}</div>`;
 $('#more').hidden=show>=rows.length;
}
function resetGrid(go=false){
 show=12;renderGrid();
 if(go)$('#shop').scrollIntoView({behavior:'smooth'});
}
function clearSearch(){
 search='';$('#searchText').value='';$('.head').classList.remove('searching');
}
function clearFilters(){filters={};shape='';clearSearch();resetGrid()}
function openPanel(name,heading,content,mode='side',back=''){
 voiceUI.stop();
 // Move the status element out of the dialog before replacing its content.
 document.body.append($('#status'));$('#status').hidden=true;
 view=name;
 panel.className=mode;
 panel.innerHTML=`<div class="panelTop"><div class="row">${back?`<button class="back iconbtn" data-action="${back}" aria-label="Back">${icon('back')}</button>`:''}<h2 id="panelTitle">${heading}</h2></div>
 <button type="button" aria-label="Close" class="iconbtn" data-action="close">${icon('close',23)}</button></div>${content}`;
 if(!panel.open)panel.showModal();
}
function closePanel(){
 if(view!=='chat'&&typeof Assistant!=='undefined'&&Assistant.active()){openChat();return}
 voiceUI.stop();view='';panel.close();
}
panel.addEventListener('cancel',e=>{e.preventDefault();if(view==='chat')Assistant.browse();else closePanel()});
panel.addEventListener('click',e=>{
 if(e.target!==panel)return;
 const r=panel.getBoundingClientRect();
 if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)closePanel();
});
function field(label,key,opts,val){
 return `<label class="field">${label}<select name="${key}">${opts.map(v=>`<option value="${esc(v)}" ${val===v?'selected':''}>${esc(title(v.replaceAll('_',' ')))}</option>`).join('')}</select></label>`;
}
function number(label,key,val,step=1,req=true,attr=''){
 return `<label class="field">${label}<input type="number" name="${key}" step="${step}" value="${esc(val)}" ${req?'required':''} ${attr}></label>`;
}
function filterPanel(){
 const pick=(key,label,values)=>`<div><h3>${label}</h3><div class="choices" style="margin-top:10px">${values.map(v=>`<label class="choice ${filters[key]===v?'active':''}"><input type="checkbox" name="${key}" value="${esc(v)}" ${filters[key]===v?'checked':''}>${esc(title(v))}</label>`).join('')}</div></div>`;
 const list=key=>[...new Set(items.map(p=>p[key]).filter(Boolean))].sort();
 openPanel('filters','Filters',`<form class="scroll stack" id="filters">
 ${number('Maximum frame price (₹)','price',filters.price||'',1,false,'min="1" placeholder="Any price"')}
 <p class="muted small">Frame prices exclude lenses and delivery. Ask AI to set an all-in budget.</p>
 <label class="check"><input type="checkbox" name="stock" ${filters.stock?'checked':''}>In stock when catalog loaded</label>
 ${pick('size','Frame size',['extra narrow','narrow','medium','wide','extra wide'])}
 ${pick('rim','Frame type',list('rim'))}
 ${pick('material','Material',list('material'))}
 ${pick('colour','Colour',list('colour'))}
 ${pick('brand','Brand',list('brand'))}
 </form><div class="bottom row">${button('resetFilters','Reset')}<button type="submit" form="filters" class="primary">Apply filters</button></div>`);
 $('#filters').onchange=e=>{
  if(!e.target.closest('.choice'))return;
  $$('#filters input[name="'+e.target.name+'"]').forEach(el=>{
   if(el!==e.target)el.checked=false;
   el.closest('label').classList.toggle('active',el.checked);
  });
 };
 $('#filters').onsubmit=e=>{
  e.preventDefault();filters=Object.fromEntries([...new FormData(e.target)].filter(([,v])=>v));
  closePanel();resetGrid(true);
 };
}
function mini(p,amount=''){
 if(!p)return `<div class="mini"><span class="imageStage">${photo(p)}</span><div class="info">${amount}</div></div>`;
 return `<div class="mini"><span class="imageStage">${photo(p,false,false)}</span><div class="info"><b>${esc(title(p.brand))}</b><span class="spec">${esc(spec(p))}</span>${amount}</div></div>`;
}
function wishlist(){
 const list=items.filter(p=>saved.has(p.product_id));
 const cards=list.map(p=>`<div class="between"><button class="full" style="justify-content:start" data-action="product" data-value="${esc(p.product_id)}">${mini(p,priceMarkup(p))}</button><button class="iconbtn" aria-label="Remove from wishlist" data-action="save" data-value="${esc(p.product_id)}">${icon('trash',18)}</button></div>`).join('');
 openPanel('wishlist','Wishlist',`<div class="scroll stack">${cards||`<div class="empty">${icon('heart',38)}<h3>Save your favourites</h3><p>Tap the heart on any frame to keep it here.</p>${button('close','Explore frames')}</div>`}</div>`);
}

const lensLabel=k=>k==='plano'?'Zero power':'Single vision';
const duration=ms=>{const s=Math.max(0,Math.ceil(ms/1000));return Math.floor(s/60)+':'+String(s%60).padStart(2,'0')};
function amounts(c){
 const p=c.pricing;
 const row=(k,v,cl='')=>`<div class="between ${cl}"><span>${k}</span><span>${v}</span></div>`;
 return `<div class="totals">${row('Frame',rupees(p.frame_paise))}${row(lensLabel(c.lens_kind)+' lenses',rupees(p.lens_paise))}
 ${row(c.blue_cut?'Blue-cut coating':'No extra coating',rupees(p.blue_cut_paise))}
 ${row('Delivery',p.delivery_paise?rupees(p.delivery_paise):'Free')}
 ${row(p.offer==='member10'?'Existing member offer':p.offer==='save100'?'Frame offer':'Discount', (p.discount_paise?'− ':'')+rupees(p.discount_paise),p.discount_paise?'teal':'')}
 ${row('Total payable',rupees(p.total_paise),'total')}</div>`;
}
function checks(c,sample=false){
 return `<div class="verified"><strong>${icon('shield',18)}Verified match</strong>
 ${c.fit.width_mm} mm frame · ${!sample&&fitSource==='photo_scale'?'Photo-estimated fit · ':''}${c.rx_checked?'Prescription checked':'Zero power'}<br>
 In stock · ${esc(c.node)} · ${esc(title(c.city))} by ${dateLabel(c.delivery_date)}<br>
 <span class="tiny">SKU ${esc(c.product_id)}</span></div>`;
}
function actionFor(q){
 return `<div class="stack" data-quote="${q.quote_id}"><button class="primary full" data-action="add" data-value="${q.quote_id}">${icon('bag',18)} Add to cart · ${rupees(q.cart.pricing.total_paise)}</button><span class="quoteTime"></span></div>`;
}
function remember(q,request){
 q.until=Date.now()+q.seconds_left*1000;q.request=request;quotes.set(q.quote_id,q);
}
function recordCart(h){
 held=h?{...h,until:Date.now()+h.seconds_left*1000}:null;counts();
}
function tick(){
 voiceUI.expire();refreshChoices();
 $$('[data-quote]').forEach(el=>{
  const token=el.dataset.quote,q=quotes.get(token);
  const b=el.querySelector('button'), l=el.querySelector('.quoteTime');
  if(!q||!b||!l)return;
  const left=q.until-Date.now();
  if(q.superseded){
   b.textContent='Revisit this request';b.dataset.action='recheck';b.disabled=false;l.textContent='Previous request · Check the price and stock again.';
  }else if(left<=0){
   b.textContent='Verify again';b.dataset.action='recheck';b.disabled=false;l.textContent='Quote expired. Please check the current price and stock.';
  }else l.textContent='Demo quote valid for '+duration(left)+' · No membership added';
 });
 if(held){
  const remaining=held.until-Date.now();
  if($('#cartTimer'))$('#cartTimer').textContent=duration(remaining);
  if(remaining<=0){
   const expired=held.cart;
   recordCart(null);
   if(view==='cart')renderCart(expired);
  }
 }
}
setInterval(tick,500);
let detailSeq=0;
function detail(p,coated=category==='blue'&&!search){
 if(!p)return;
 product=p;blue=coated&&p.classification==='eyeframe';

 const measures=[['width_mm','Frame'],['bridge_mm','Bridge'],['lens_mm','Lens'],['temple_mm','Temple']];
 const at=held&&held.cart.product_id===p.product_id;
 openPanel('detail','Frame details',`<div class="scroll details">
 <div class="gallery"><div class="imageStage" id="mainPic">${photo(p,true,false)}${saveButton(p.product_id)}</div>

 <p class="muted small" style="margin:13px 0">${esc(p.name)} · SKU ${esc(p.product_id)} · Illustration</p>
 <div class="specGrid">${measures.map(([k,label])=>`<div><span>${label}</span><b>${p[k]?p[k]+' mm':'—'}</b></div>`).join('')}</div>
 </div><div class="stack">
 <div><h3>${esc(title(p.brand))}</h3><p class="muted">${esc(spec(p))} · ${esc(title(p.material))}</p></div>
 <div class="between">${priceMarkup(p)}<span class="small muted">Frame only</span></div>
 <div class="block between"><div><h4>${lensLabel(user.lens_kind)} · ${user.width_mm} mm</h4><p class="muted small">Demo profile · ${esc(title(user.city))}</p></div>${button('profile','Edit profile','','textlink')}</div>
 ${p.classification==='eyeframe'?`<label class="check"><input type="checkbox" id="coating" ${blue?'checked':''} ${p.blue_cut&&!at?'':'disabled'}>Blue-cut coating <span class="muted small">${p.blue_cut?'(+₹400)':'Unavailable'}</span></label>`:''}
 <div id="verification" aria-live="polite"></div>
 </div></div>`,'center');
 if($('#coating'))$('#coating').onchange=e=>{blue=e.target.checked;verifyDetail()};
 verifyDetail();
}
async function verifyDetail(){
 const el=$('#verification'),p=product,seq=++detailSeq;
 if(held&&held.cart.product_id===p.product_id){
  if($('#coating'))$('#coating').checked=held.cart.blue_cut;
  el.innerHTML=checks(held.cart)+amounts(held.cart)+button('cart','View reserved pair','','primary');return;
 }
 const request={product_id:p.product_id,text:(p.classification==='eyeframe'?'Eyeglasses':'Sunglasses')+' in '+user.city+(blue?', blue-cut':'')};
 el.innerHTML='<p class="muted">Checking your fit, stock and delivery…</p>';
 try{
  const q=await api('quote',request);
  if(seq!==detailSeq||!el.isConnected)return;
  proposals.clear();
  if(q.status==='cart'){
   remember(q,request); el.innerHTML=checks(q.cart)+amounts(q.cart)+actionFor(q); tick();
  }else{
   const mismatch=q.reason==='fit_or_style'?'This frame does not match the measured size or face-shape rules for your profile.':q.message;
   el.innerHTML=`<div class="warn"><strong>Unable to verify this pair</strong>${esc(mismatch||q.questions?.join(' '))}</div>${button('chat','Find another pair','','primary')}`;
  }
 }catch(e){el.innerHTML=`<div class="error">${esc(e.message)}</div>${button('recheck','Try again')}`}
}
async function addToBag(btn,key){
 if(held){renderCart();notify('Remove the current pair before adding another.');return}
 btn.disabled=true;
 try{
  const res=await api('cart',{quote_id:key});recordCart(res.cart);renderCart(null,true);
 }catch(e){
  if(quotes.has(key))quotes.get(key).until=0;
  if(e.recovery&&quotes.has(key))showRecovery(key,e.recovery);
  else if(e.status===409&&quotes.get(key)?.guided&&view==='chat'&&e.message.includes('offer changed')){
   message(e.message);
   await Assistant.send('Refresh options');
  }else notify(e.message);
  tick();
 }finally{btn.disabled=false}
}
async function showCart(){
 try{recordCart((await api('cart')).cart);renderCart(null,true);if(!held)voiceUI.say({kind:'empty',text:'Your cart is empty.'})}catch(e){notify(e.message)}
}
function renderCart(expired=null,announce=false){
 const c=held?.cart;
 if(!c){
  openPanel('cart','Your cart',`<div class="scroll"><div class="empty">${icon('bag',42)}
   <h3>${expired?'Your hold has expired':'Your cart is empty'}</h3>
   <p>${expired?'Check the price and stock again to reserve this frame.':'Select a frame or ask AI to find a pair for your profile.'}</p>
   ${expired?button('expired','Verify this pair again',expired.product_id,'primary'):button('chat','Ask Lenskart AI','','primary')}
   ${button('close','Keep browsing','','textlink')}</div></div>`);
  if(expired)blue=expired.blue_cut;
  return;
 }
 openPanel('cart','Verified cart',`<div class="scroll stack">
 <div class="verified"><strong>${icon('shield',18)}Pair reserved for <span id="cartTimer">${duration(held.until-Date.now())}</span></strong>One pair held in the demo inventory.</div>
 ${mini(byId[c.product_id],`<span class="small">${lensLabel(c.lens_kind)}${c.blue_cut?' · Blue-cut':''}</span>`)}
 <div class="block stack">
 <div class="feature">${icon('check')}<div><b>Demo fit and lens checks passed</b><p class="small muted">${c.fit.measured_width_mm} mm ${held.sample?'sample shopper width':fitSource==='photo_scale'?'estimated width':'profile width'} · ${c.fit.width_mm} mm frame · ${esc(title(c.fit.face_shape))} face</p></div></div>
 <div class="feature">${icon('pin')}<div><b>${esc(title(c.city))} by ${dateLabel(c.delivery_date)}</b><p class="small muted">${esc(c.node)} · ${c.eta_days} days · Demo delivery</p></div></div>
 </div>
 <div class="block stack"><div class="between"><h3>Price breakdown</h3>${voiceUI.readButton("cart")}</div>${amounts(c)}</div>
 <p class="small muted">All demo charges included. No membership added. This reservation doesn’t place an order or take payment.</p>
 <div class="between">${button('release',icon('trash',16)+' Remove pair','','textlink editPair')}${evidenceLink()}</div>
 </div><div class="bottom">${button('close','Continue shopping','','primary')}</div>`);
 voiceUI.cart(announce);
}
let profileFrom='',fitSource=null;
function profilePanel(){
 if(held){renderCart();notify('Remove your reserved pair before editing your profile.');return}
 profileFrom=view;
 const r=user.rx||{},sv=user.lens_kind==='single_vision';
 const eye=(key,label)=>`<b>${label}</b>`+['sph','cyl','axis'].map(n=>
  `<input name="${key}${n}" type="number" aria-label="${label} ${n.toUpperCase()}" step="${n==='axis'?1:0.25}" value="${esc(r[key]?.[n])}" ${n==='axis'?'min="0" max="180" placeholder="—"':'required'}>`).join('');
 openPanel('profile','My fit & lenses',`<form class="scroll stack" id="profileForm" autocomplete="off">
  <button class="fitEntry" type="button" data-action="scanFit">
   <img src="/assets/fit-sample.png" alt=""><span><strong>Find my fit from a photo</strong><small>Check face shape &amp; width on this device</small></span>
   ${icon('scan',25)}</button>
  <p class="muted small">Demo profile · Use fictional prescription details. Saving clears earlier quotes.</p>
  ${field('Delivery city','city',['pune','mumbai','bengaluru','delhi','chennai','hyderabad','kolkata'],user.city)}
  <div class="fields">${number('Face width (mm)','width_mm',user.width_mm,.5,true,'min="126" max="200"')}${field('Face shape','face_shape',['oval','round','square','heart','oblong','diamond','rectangle'],user.face_shape)}</div>
  <div id="photoReview" hidden>
   <p id="sourceNote" class="small"></p>
   <label class="check"><input type="checkbox" id="confirmPhoto">I’ve checked my face shape and width.</label>
  </div>
  ${field('Lens type','lens_kind',['single_vision','plano'],user.lens_kind).replace('>Plano<','>Zero power<')}
  <fieldset id="rxFields" class="stack" style="border:0;padding:0;margin:0;min-width:0" ${sv?'':'hidden disabled'}>
    <div class="rx"><b>Eye</b><b>SPH</b><b>CYL</b><b>AXIS</b>${eye('right','Right')}${eye('left','Left')}</div>
    <p class="muted small">For a non-zero cylinder, enter an axis from 1 to 180. Astigmatism is checked from both CYL values.</p>
    ${number('Binocular PD (mm)','pd_mm',r.pd_mm,.1,true,'min="1"')}
  </fieldset>
  <label class="check"><input type="checkbox" name="member" ${user.member?'checked':''}>Simulate an existing membership</label>
  <p class="muted small">This tests eligible discounts only. No membership will be purchased.</p>
  ${button('preset','Restore demo values','','textlink editPair')}
  <div id="profileError" role="alert" class="error" hidden></div>
 </form><div class="bottom"><button form="profileForm" type="submit" class="primary">Save profile</button></div>`,'side',profileFrom==='chat'?'chat':profileFrom==='detail'?'detailBack':'');
 const form=$('#profileForm');
 FitUI.bind(form,fitSource);
 form.lens_kind.onchange=()=>{$('#rxFields').hidden=$('#rxFields').disabled=form.lens_kind.value!=='single_vision'};
 form.onsubmit=async e=>{
  e.preventDefault();
  const vals=Object.fromEntries(new FormData(form));
  const next={city:vals.city,width_mm:+vals.width_mm,face_shape:vals.face_shape,lens_kind:vals.lens_kind,member:!!vals.member};
  if(next.lens_kind==='single_vision'){
   const readEye=k=>({sph:+vals[k+'sph'],cyl:+vals[k+'cyl'],axis:vals[k+'axis']===''?null:+vals[k+'axis']});
   const right=readEye('right'),left=readEye('left');
   next.rx={right,left,pd_mm:+vals.pd_mm,astigmatism:!!(right.cyl||left.cyl)};
  }
  try{
   if(form.dataset.fitSource){
    next.fit_source=form.dataset.fitSource;
    next.fit_confirmed=form.querySelector('#confirmPhoto').checked;
   }
   const result=await api('profile',{profile:next});
   user=result.profile;fitSource=result.fit_source;lastCart=null;counts();
   proposals.clear();quotes.forEach(q=>q.until=0);renderGrid();
   if(profileFrom==='detail')detail(product,blue);
   else if(profileFrom==='chat'){Assistant.profileSaved()}
   else closePanel();
   notify('Demo profile saved');
  }catch(e){const error=$('#profileError');if(error){error.hidden=false;error.textContent=e.message;error.scrollIntoView({block:'nearest'})}}
 };
}

// Chat is session-local. A follow-up always displays the full request being verified.
let messages=[],busy=false,lastText='',lastCart=null,draft='',chatVersion=0,awaitingStyle=false;
const chips=ids=>`<div class="quick">${ids.map(i=>button('prompt',esc(['Black rectangle + blue-cut · Pune by Friday','Blue-cut under ₹2,000','Wide fit under ₹1,500','Round frames under ₹2,000','Black frames under ₹400','How much does blue-cut cost?'][i]),i,'')).join('')}</div>`;
function message(text,type='bot',extra='',speech=null){
 messages.push(`<div class="bubble ${type}">${esc(text)}${extra}</div>`);
 if(view==='chat')renderMessages();
 if(type!=='you'&&type!=='context')voiceUI.chatReply(text,speech);
}
function renderMessages(){if(view==='chat')Assistant.render()}
function openChat(){Assistant.open()}
function quickQuestion(text){
 const t=text.toLowerCase().replace(/[?!.]+$/,'').trim();
 if(/^(?:(?:please )?(?:show|open|view|check)(?: me)? (?:my |the )?(?:verified )?cart|my cart)$/.test(t)){
  showCart();return true;
 }
 if(/^(?:please )?(?:add (?:it|this|this pair|these glasses) to (?:my |the )?cart|reserve (?:it|this pair)|remove (?:it|this pair)(?: from (?:my |the )?cart)?)$/.test(t)){
  message('To change the cart, tap Add to cart on a verified quote or Remove pair in the cart.','bot','',{kind:'clarify',text:'Please use the cart buttons to confirm a change.'});return true;
 }
 if(/^(hi|hello|hey|help|suggest something|how does this work|what can you do)$/.test(t)){
  message('Try a colour, frame shape, all-in budget and delivery city. I can check one pair at a time.','bot',chips([0,1,3]));return true;
 }
 if(/^(?:(?:what(?: is|['’]s)|find|detect|scan|check|measure|how (?:do|can) i (?:find|check|measure)) (?:my )?face(?: shape| type| width)?|i (?:do not|don['’]?t) know my face shape|photo fit|face scan)$/.test(t)){
  message('I can estimate your face shape from one photo. Include a ruler next to your face for a width estimate, or enter the width yourself.','bot','<div class="quick">'+button('findFit','Find my face shape','','')+'</div>');return true;
 }
 if(/^(what is my (size|fit|profile)|my profile|what size am i|how do i (change|edit) my (size|profile|prescription))$/.test(t)){
  message(`Your demo profile uses a ${user.width_mm} mm width, ${user.face_shape} face shape and ${lensLabel(user.lens_kind).toLowerCase()} lenses. You can edit these before verifying. Save fictional details only.`,'bot',`<div class="quick">${button('profile','Edit profile','','')}</div>`);return true;
 }
 if(/^(what is|explain|what are) blue[ -]?cut( lenses)?$/.test(t)){
  message('Blue-cut is an optional coating. In this demo it adds ₹400 and one processing day. Your lens power stays separate.');return true;
 }
 if(/^(why|why this( one)?|why this frame|why did you pick this|what about delivery|delivery|(?:what is the |tell me the |read the )?price breakdown|how much is it|how much)$/.test(t)&&lastCart){
  const c=lastCart;
  const costs=/price|how much/.test(t);
  const spoken=costs?{kind:'breakdown',cart:c,text:EyewearVoice.breakdown(c)}:
   {kind:'answer',text:'The previous quote passed fit and lens checks. Estimated demo delivery to '+title(c.city)+' by '+dateLabel(c.delivery_date)+'. The quoted total was '+rupees(c.pricing.total_paise)+'.'};
  message(`The last match has a ${c.fit.width_mm} mm frame for your ${c.fit.measured_width_mm} mm profile width. It passed fit, lens and availability checks, with quoted delivery to ${title(c.city)} by ${dateLabel(c.delivery_date)}. The quoted total was ${rupees(c.pricing.total_paise)}.`,'bot','<div class="block">'+amounts(c)+'</div>',spoken);return true;
 }
 return false;
}
function followup(text){
 if(!lastText)return text;
 let previous=lastText;
 const clause=text.replace(/^(?:and |also |make it |what about |change (?:it )?to |instead |now )/i,'').replace(/[?!.]+$/,'').trim();
 if(/^(?:with |add |without |no )?blue[ -]?cut(?: lenses)?$/i.test(clause)){
  previous=previous.replace(/\b(?:(?:no|without|with|add) )?blue[ -]?cut(?: lenses)?\b/gi,' ');
 }else if(/^(?:under|below|up to|at most|less than) *(?:rs\.?|inr|₹)? *[\d.,]+k?$/i.test(clause)){
  previous=previous.replace(/\b(?:under|below|up to|at most|less than) *(?:rs\.?|inr|₹)? *[\d,]+(?:\.\d+)?k?/ig,' ');
 }else if(/^(?:in |to )?(pune|delhi|mumbai|chennai|hyderabad|kolkata|bengaluru|bangalore)$/i.test(clause)){
  previous=previous.replace(/\b(?:delivered |deliver )?(?:in |to )?(pune|delhi|mumbai|chennai|hyderabad|kolkata|bengaluru|bangalore)\b/ig,' ');
 }else if(/^(by (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|today)|(?:within|in) \d+ (?:calendar )?days?)$/i.test(clause)){
  previous=previous.replace(/\b(?:by (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|today)|(?:within|in) \d+ (?:calendar )?days?)\b/ig,' ');
 }else if(/^(black|brown|green|red|blue|gold|grey|transparent)$/i.test(clause)){
  previous=previous.replace(/\b(?:black|brown|green|red|blue|gold|grey|transparent)\b(?![ -]cut)/ig,' ');
 }else return text;
 return previous.replace(/[,\s.]+$/,'').replace(/\s+/g,' ').replace(/, +,/g,',')+', '+clause;
}
async function ask(raw,refine=true,memory=null,pin=null){
 if(busy)return;
 Assistant.legacy();
 if(view!=='chat')openChat();
 const text=raw.trim();
 if(!text)return;
 voiceUI.beforeAsk();
 message(text,'you');if(quickQuestion(text))return;
 const priorText=lastText,priorCart=lastCart;
 // Keyboard dictation can also leave spoken numbers as words.
 const terms=/\b(?:one|two|three|four|five|six|seven|eight|nine|ten|hundred|thousand|rupees?)\b/i.test(text)?normalizeSpoken(text):text;
 const request={text:refine&&!awaitingStyle?followup(terms):terms};
 if(!refine||!priorText)request.new_search=true;
 if(memory)request.memory_sku=memory;
 if(pin)request.product_id=pin;
 if(request.text!==text)message('Updated request · '+request.text,'context');
 lastText=request.text;lastCart=null;
 const version=++chatVersion;
 busy=true;renderMessages();
 try{
  const q=await api('quote',request);
  if(version!==chatVersion)return;
  if(q.status==='answer'){lastText=priorText;lastCart=priorCart;message(q.message);return}
  awaitingStyle=!!q.awaiting_style;
  if(q.combined_text){
   lastText=request.text=q.combined_text;
   message('Updated request · '+lastText,'context');
  }
  // Keep previous recommendations for comparison. Recheck before reusing one.
  proposals.clear();
  quotes.forEach(old=>old.superseded=true);
  if(q.status==='cart'){
   quoteMessage(q,request);
  }else if(q.options?.length){
   showProposals(q,request);
  }else if(q.status==='clarify'){
   let suggestion;
   if(ai&&!memory&&q.questions.some(v=>v.includes('unsupported'))){
    try{suggestion=(await api('rephrase',request)).suggestion}catch{}
    if(version!==chatVersion)return;
   }
   if(suggestion){
    message('Did you mean “'+suggestion+'”?','bot',`<div class="quick">${button('suggestion','Yes, check this',suggestion,'')}</div>`);
   }else message(q.questions.join(' '),'bot',`<div class="quick">${button('editRequest','Edit request','','')}${button('profile','My fit & lenses','','')}</div>`,{kind:'clarify',text:q.questions.join(' ')});
  }else{
   const sun=/sun[ -]?glasses/i.test(request.text)&&user.lens_kind!=='plano';
   const explanation=sun?'This demo supports zero-power sunglasses only. If you need prescription sunglasses, I can’t verify that combination.':q.message;
   message(explanation,'bot',
     `<div class="quick">${button('editRequest','Edit request','','')}${button('profile','Review profile','','')}</div>`,{kind:'no_match',reason:q.reason,text:explanation});
  }
 }catch(e){if(version===chatVersion)message(e.message,'bot',`<div class="quick">${button('repeat','Try again','','')}</div>`,{kind:'error',text:'I couldn’t verify that request. Please try again.'})}
 finally{if(version===chatVersion){busy=false;renderMessages()}}
}
function about(){
 openPanel('about','How verification works',`<div class="scroll stack"><p>Every cart passes the Python verifier. Only the selected frame and fulfilment location can be reserved.</p>
 <h3>Getting started</h3><p>Say “I want sunglasses” or “I need glasses for coding”. Answer only what’s missing. Tap a detail at the top to edit it. Ask “Why #1?” or “Compare 1 and 2” before choosing a frame.</p>
 <h3>Match percentages</h3><p>Each checked frame earns up to 50 points for width, 30 for price and 20 for delivery. A higher score helps compare options. We show fewer than five whenever fewer qualify.</p>
 <h3>Fit and prescription</h3><p>We compare the width you confirm, frame dimensions, size and face shape, then check both eyes, PD and coating against demo lens limits. Items without complete measurements cannot be added.</p>
 <h3>All-in price</h3><p>Frame price plus zero-power (₹0) or single-vision lenses (₹300), optional blue-cut (₹400), delivery and the best eligible discount. No membership is added.</p>
 <h3>Stock and delivery</h3><p>Demo availability and routes are checked when quoting and reserving. Your cart holds one pair for up to two minutes. There is no payment or real delivery.</p>
 <div class="notice">Track 04 shopping prototype. Fit rules and simulated lab capabilities are illustrative. This is not a clinical fitting or an official checkout.</div></div>`,'center narrow');
}
const actions={
 close:closePanel,category:v=>{category=v;clearFilters();$('#shop').scrollIntoView({behavior:'smooth'})},
 searchToggle:()=>{$('.head').classList.toggle('searching');if($('.head').classList.contains('searching'))$('#searchText').focus()},
 shape:v=>{const x=$('#shapes').scrollLeft;shape=v;resetGrid();$('#shapes').scrollLeft=x},
 filters:filterPanel,resetFilters:()=>{$('#filters').querySelectorAll('input').forEach(i=>{if(i.type==='checkbox')i.checked=false;else i.value=''});$$('.choice.active').forEach(l=>l.classList.remove('active'))},
 unset:k=>{if(k==='search')clearSearch();else delete filters[k];resetGrid()},clear:clearFilters,more:()=>{show+=12;renderGrid()},
 save:id=>{
  saved.has(id)?saved.delete(id):saved.add(id);
  try{localStorage.setItem(catalogKey('frame-saves'),JSON.stringify([...saved]))}catch{}
  counts();$$('.save').filter(b=>b.dataset.value===id).forEach(b=>b.outerHTML=saveButton(id));
  if(view==='wishlist')wishlist();else notify(saved.has(id)?'Saved to wishlist':'Removed from wishlist');
 },
 wishlist,product:id=>detail(byId[id]),detailBack:()=>detail(product,blue),expired:id=>detail(byId[id],blue),

 add:(key,btn)=>addToBag(btn,key),
 recheck:key=>{if(view==='detail')verifyDetail();else if(quotes.get(key)?.guided)Assistant.send('Refresh options');else if(quotes.has(key))ask(quotes.get(key).request.text,false,null,quotes.get(key).request.product_id)},
 cart:showCart,release:async()=>{await api('cart',null,'DELETE');recordCart(null);renderCart();voiceUI.say({kind:'released',text:'Your demo reservation was released.'});notify('Reservation released')},
 findFit:()=>{profilePanel();if(view==='profile')FitUI.open()},
 scanFit:()=>FitUI.open(),
 profile:profilePanel,preset:()=>{
  const f=$('#profileForm');
  const def={width_mm:139,face_shape:'oval',city:'pune',lens_kind:'single_vision',rightsph:-2,rightcyl:-1,rightaxis:90,leftsph:-1.5,leftcyl:0,leftaxis:'',pd_mm:63};
  Object.entries(def).forEach(([k,v])=>f.elements[k].value=v);
  FitUI.reset(f);f.member.checked=false;f.lens_kind.onchange();
 },
 chat:openChat,heroPrompt:(v,b)=>Assistant.send(b.textContent,true),prompt:v=>Assistant.send(prompts[+v],true),suggestion:v=>ask(v,false),
 resetChat:()=>Assistant.reset(),
 editRequest:()=>{voiceUI.stop();if(!lastText){$('#chatText').focus();notify('Send a request first.');return}
  $('#chatText').value=lastText;$('#chatText').oninput();$('#chatText').focus()},
 repeat:()=>{if(lastText)ask(lastText,false)},about
};
document.addEventListener('click',async e=>{
 const btn=e.target.closest('[data-action]');if(!btn||btn.disabled)return;
 if(!user&&btn.dataset.action!=='about'){notify('Connecting to the Python server…');return}
 try{await actions[btn.dataset.action]?.(btn.dataset.value,btn)}catch(error){notify(error.message)}
});
$('#search').onsubmit=e=>{
 e.preventDefault();search=$('#searchText').value.trim();filters={};shape='';resetGrid(true);
};
$('#searchText').oninput=e=>{if(!e.target.value){search='';resetGrid()}};
$('#orderBy').onchange=e=>{order=e.target.value;resetGrid()};
$('#ask').onsubmit=e=>{
 e.preventDefault();if(!user)return;
 const t=$('#askText').value.trim();$('#askText').value='';
 if(t)Assistant.send(t,true);else openChat();
};
async function init(){
 try{
  const state=await api('state');
  items=state.products;
  for(const p of items)byId[p.product_id]=p;
  if(!items.some(p=>p.classification===category)&&items.some(p=>p.classification==='sunglasses'))category='sunglasses';
  try{saved=new Set(JSON.parse(localStorage.getItem(catalogKey('frame-saves'))||'[]').filter(id=>byId[id]))}catch{}
  user=state.profile;fitSource=state.fit_source;ai=state.ai_enabled;recordCart(state.cart);renderGrid();
  if(location.hash!=='#shop')openChat();
 }catch(e){
  $('#grid').innerHTML='<div class="empty"><h3>Store connection unavailable</h3><p>Start the Python server and visit its local address. Opening index.html directly won’t load the catalog.</p><a class="textlink" href="/">Retry connection</a></div>';
 }finally{document.body.classList.remove('booting')}
}
window.addEventListener('DOMContentLoaded',init);
