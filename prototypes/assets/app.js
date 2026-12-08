/* financeer prototype helpers. Fake data only. State lives in sessionStorage. */
var App = (function () {
  var KEY = 'financeer-proto-v2';
  var MONTHS = [{v:'2026-12',l:'December 2026'},{v:'2026-11',l:'November 2026'},{v:'2026-10',l:'October 2026'}];
  var MN = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  var PAGES = {transactions:[],budget:[],categories:[],settings:[]};
  var S, _id = 0;

  function esc(s){return String(s).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];});}
  function money(n){return '$'+Math.abs(n).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});}
  function signed(n){return (n<0?'-':'+')+money(n);}
  function fdate(d){var p=d.split('-');return MN[+p[1]-1]+' '+(+p[2]);}
  function keyOf(o){return o.split(/\s+/).filter(function(w){return !/\d/.test(w);}).join(' ');}
  function t(date,orig,name,amt,cat,o){o=o||{};return {id:++_id,date:date,orig:orig,name:name,amt:amt,cat:cat||null,note:o.note||'',pending:!!o.p,manual:!!o.m,saved:!!o.s,pf:'',ch:'',ad:''};}

  function seed(){
    var PAY='ACME ROBOTICS PAYROLL PPD ID 9283746', AMZ=function(x){return 'AMZN MKTP US*'+x+' AMZN.COM/BILL WA';};
    var tx=[
      t('2026-10-01','ONLINE PMT MAPLE COURT APTS RENT','Rent - Maple Court',-1450,'Rent',{m:1}),
      t('2026-10-03',PAY,'Acme Robotics paycheck',2850,'Paycheck',{s:1}),
      t('2026-10-04','POS DEBIT TRADER JOES #0412 PORTLAND OR',"Trader Joe's",-86.42,'Groceries',{s:1}),
      t('2026-10-05','WALGREENS #3321 PORTLAND OR','Walgreens',-18.30,'Medical',{s:1}),
      t('2026-10-06','SQ *BLUE BEAN COFFEE 4421 PORTLAND OR','Blue Bean Coffee',-6.75,'Dining out',{s:1}),
      t('2026-10-08','VENMO PAYMENT 1039482','Venmo',-45,'Dining out',{m:1,note:'Dinner split with Sam'}),
      t('2026-10-09',AMZ('2K4LM9'),'Amazon',-34.99,null),
      t('2026-10-11','SHELL OIL 5744 PORTLAND OR','Shell',-48.10,'Transportation',{s:1}),
      t('2026-10-13','NETFLIX.COM LOS GATOS CA','Netflix',-15.49,'Entertainment',{s:1}),
      t('2026-10-16','SAFEWAY #2231 PORTLAND OR','Safeway',-62.18,'Groceries',{s:1}),
      t('2026-10-17',PAY,'Acme Robotics paycheck',2850,'Paycheck',{s:1}),
      t('2026-10-18','VENMO PAYMENT 1044120','Venmo',-120,null),
      t('2026-10-20','COSTCO WHSE #1186 BEAVERTON OR','Costco',-143.77,null),
      t('2026-10-22','ZELLE PAYMENT TO J SMITH CONF 8832','Zelle - J Smith',-75,null),
      t('2026-10-24','CHIPOTLE 1892 PORTLAND OR','Chipotle',-12.84,null),
      t('2026-10-27','KAISER PERMANENTE COPAY','Kaiser copay',-40,'Medical',{s:1}),
      t('2026-10-29','DOORDASH*PHO HOUSE 8774','DoorDash - Pho House',-38.20,'Dining out',{s:1}),
      t('2026-10-30','SPOTIFY USA 8821','Spotify',-10.99,'Entertainment',{s:1}),
      t('2026-11-01','ONLINE PMT MAPLE COURT APTS RENT','Rent - Maple Court',-1450,'Rent',{m:1}),
      t('2026-11-02','SAFEWAY #2231 PORTLAND OR','Safeway',-71.55,'Groceries',{s:1}),
      t('2026-11-03',PAY,'Acme Robotics paycheck',2850,'Paycheck',{s:1}),
      t('2026-11-05','POS DEBIT TRADER JOES #0412 PORTLAND OR',"Trader Joe's",-94.10,'Groceries',{s:1}),
      t('2026-11-06','VENMO PAYMENT 1047730','Venmo',-22.50,'Entertainment',{m:1,note:'Movie tickets'}),
      t('2026-11-07','SQ *BLUE BEAN COFFEE 4421 PORTLAND OR','Blue Bean Coffee',-7.25,'Dining out',{s:1}),
      t('2026-11-08','DOORDASH*PHO HOUSE 8774','DoorDash - Pho House',-41.60,'Dining out',{s:1}),
      t('2026-11-10',AMZ('5H8RT2'),'Amazon',-58.20,null),
      t('2026-11-12','SHELL OIL 5744 PORTLAND OR','Shell',-44.85,'Transportation',{s:1}),
      t('2026-11-13','NETFLIX.COM LOS GATOS CA','Netflix',-15.49,'Entertainment',{s:1}),
      t('2026-11-14','CHIPOTLE 1892 PORTLAND OR','Chipotle',-11.95,null),
      t('2026-11-15','DOORDASH*PHO HOUSE 8802','DoorDash - Pho House',-33.90,'Dining out',{s:1}),
      t('2026-11-17',PAY,'Acme Robotics paycheck',2850,'Paycheck',{s:1}),
      t('2026-11-18','COSTCO WHSE #1186 BEAVERTON OR','Costco',-171.20,null),
      t('2026-11-19','ZELLE PAYMENT TO J SMITH CONF 7712','Zelle - J Smith',-75,null),
      t('2026-11-20','TRIMET MOBILE TICKET 77120','TriMet',-5,'Transportation',{s:1}),
      t('2026-11-21','WALGREENS #3321 PORTLAND OR','Walgreens',-23.40,'Medical',{s:1}),
      t('2026-11-22','SQ *BLUE BEAN COFFEE 4421 PORTLAND OR','Blue Bean Coffee',-6.50,'Dining out',{s:1}),
      t('2026-11-23','LUNA BISTRO 2210 PORTLAND OR','Luna Bistro',-64.80,'Dining out',{m:1,note:'Anniversary'}),
      t('2026-11-24','SAFEWAY #2231 PORTLAND OR','Safeway',-58.90,'Groceries',{s:1}),
      t('2026-11-26','VENMO PAYMENT 1049002','Venmo',-35,null),
      t('2026-11-28',AMZ('9D3KL1'),'Amazon',-112.60,'Shopping',{m:1,note:'Winter jacket'}),
      t('2026-11-29','SPOTIFY USA 8821','Spotify',-10.99,'Entertainment',{s:1}),
      t('2026-12-01','ONLINE PMT MAPLE COURT APTS RENT','Rent - Maple Court',-1450,'Rent',{m:1}),
      t('2026-12-02','POS DEBIT TRADER JOES #0412 PORTLAND OR',"Trader Joe's",-91.30,'Groceries',{s:1}),
      t('2026-12-03',PAY,'Acme Robotics paycheck',2850,'Paycheck',{s:1}),
      t('2026-12-04','VENMO PAYMENT 1051877','Venmo',-60,null),
      t('2026-12-04',AMZ('7P1XQ2'),'Amazon',-27.45,null),
      t('2026-12-05','SQ *BLUE BEAN COFFEE 4421 PORTLAND OR','Blue Bean Coffee',-5.50,'Dining out',{s:1,p:1}),
      t('2026-12-05','SHELL OIL 5744 PORTLAND OR','Shell',-52,'Transportation',{s:1,p:1}),
      t('2026-12-06','CHIPOTLE 1892 PORTLAND OR','Chipotle',-13.10,null),
      t('2026-12-06','NETFLIX.COM LOS GATOS CA','Netflix',-15.49,'Entertainment',{s:1}),
      t('2026-12-06','ZELLE PAYMENT TO J SMITH CONF 9921','Zelle - J Smith',-30,null)
    ];
    /* fake Plaid extras: suggested category, payment channel, authorized date (only some transactions have them) */
    var EX=[[/PAYROLL/,'Transfer > Payroll','other'],[/TRADER JOES/,'Food and Drink > Groceries','in store'],[/NETFLIX/,'Entertainment > Streaming','online'],
      [/AMZN/,'General Merchandise > Online Marketplaces','online'],[/VENMO/,'Transfer > Account Transfer','other'],[/SHELL OIL/,'Transportation > Gas','in store'],
      [/CHIPOTLE/,'Food and Drink > Restaurants','in store'],[/SPOTIFY/,'Entertainment > Music','online']];
    tx.forEach(function(x){EX.some(function(e){if(e[0].test(x.orig)){x.pf=e[1];x.ch=e[2];return true;}});});
    [['2026-10-09','Amazon','2026-10-08'],['2026-10-20','Costco','2026-10-19'],['2026-11-14','Chipotle','2026-11-13'],['2026-12-04','Amazon','2026-12-03'],['2026-12-05','Shell','2026-12-04'],['2026-11-26','Venmo','2026-11-25']].forEach(function(a){
      tx.forEach(function(x){if(x.date===a[0]&&x.name===a[1])x.ad=a[2];});});
    var saved=[]; tx.forEach(function(x){if(x.saved&&x.cat&&!saved.some(function(s){return s.key===keyOf(x.orig);}))saved.push({key:keyOf(x.orig),cat:x.cat});});
    return {tx:tx,saved:saved,nick:{},groups:['Needs','Wants'],cats:[
      {name:'Paycheck',type:'Income',group:null,budget:0},
      {name:'Rent',type:'Spending',group:'Needs',budget:1450},
      {name:'Groceries',type:'Spending',group:'Needs',budget:400},
      {name:'Transportation',type:'Spending',group:'Needs',budget:120},
      {name:'Medical',type:'Spending',group:'Needs',budget:100},
      {name:'Dining out',type:'Spending',group:'Wants',budget:150},
      {name:'Shopping',type:'Spending',group:'Wants',budget:120},
      {name:'Entertainment',type:'Spending',group:'Wants',budget:60},
      {name:'Gifts',type:'Spending',group:null,budget:50}
    ],log:[],recent:['Groceries','Dining out'],nextLog:1};
  }
  function load(){try{S=JSON.parse(sessionStorage.getItem(KEY));}catch(e){S=null;} if(!S)S=seed();}
  function dn(x){return S.nick[keyOf(x.orig)]||x.name;}
  function keyCount(x){return S.tx.filter(function(o){return keyOf(o.orig)===keyOf(x.orig);}).length;}
  function save(){try{sessionStorage.setItem(KEY,JSON.stringify(S));}catch(e){}}
  function notify(){save();if(api.onChange)api.onChange();}
  function byId(id){return S.tx.filter(function(x){return x.id===+id;})[0];}
  function monthTx(m){return S.tx.filter(function(x){return x.date.indexOf(m)===0;}).sort(function(a,b){return a.date<b.date?1:a.date>b.date?-1:b.id-a.id;});}
  function sameKey(a,b){return a.id!==b.id && keyOf(a.orig)===keyOf(b.orig);}
  function others(x,cat){return S.tx.filter(function(o){return sameKey(x,o)&&!o.manual&&o.cat!==cat;});}
  function skipped(x,cat){return S.tx.filter(function(o){return sameKey(x,o)&&o.manual&&o.cat!==cat;});}

  /* ---------- changes + undo ---------- */
  function setCategory(id,cat,scope){
    var x=byId(id); if(x.cat===cat)return;
    var targets=[x]; if(scope==='all')targets=targets.concat(others(x,cat));
    var bulk=scope==='all';
    var rec={id:S.nextLog++,time:new Date().toLocaleTimeString([],{hour:'numeric',minute:'2-digit'}),bulk:bulk,undone:false,
      text:bulk?'Set <b>'+esc(cat)+'</b> on <b>'+targets.length+'</b> transactions like <code>'+esc(keyOf(x.orig))+'</code>'
               :'Set <b>'+esc(cat)+'</b> on <b>'+esc(dn(x))+'</b> ('+fdate(x.date)+')',
      toast:bulk?esc(cat)+' applied to '+targets.length+' transactions':esc(cat)+' set on '+esc(dn(x)),
      items:targets.map(function(o){return {id:o.id,cat:o.cat,manual:o.manual,saved:o.saved};})};
    if(bulk){var key=keyOf(x.orig), sv=S.saved.filter(function(s){return s.key===key;})[0];
      rec.sv={key:key,prev:sv?sv.cat:null}; if(sv)sv.cat=cat; else S.saved.push({key:key,cat:cat});}
    targets.forEach(function(o){o.cat=cat;if(bulk){o.saved=true;o.manual=false;}else{o.manual=true;o.saved=false;}});
    S.recent=[cat].concat(S.recent.filter(function(c){return c!==cat;})).slice(0,4);
    S.log.unshift(rec); notify();
    toast(rec.toast,function(){undo(rec.id);});
  }
  function undo(logId){
    var r=S.log.filter(function(x){return x.id===logId;})[0]; if(!r||r.undone)return;
    r.items.forEach(function(it){var o=byId(it.id);o.cat=it.cat;o.manual=it.manual;o.saved=it.saved;});
    if(r.sv){var sv=S.saved.filter(function(s){return s.key===r.sv.key;})[0];
      if(r.sv.prev===null)S.saved=S.saved.filter(function(s){return s.key!==r.sv.key;}); else if(sv)sv.cat=r.sv.prev;}
    r.undone=true; notify(); toast('Change undone',null,true);
  }
  var toastTimer;
  var fadeTimer;
  function toast(msg,undoFn,brief){
    var el=document.getElementById('toastLite'); if(!el){el=document.createElement('div');el.id='toastLite';document.body.appendChild(el);}
    el.className='toast-lite'; el.innerHTML='<span>'+msg+'</span>'+(undoFn?'<button class="btn btn-warning btn-sm">Undo</button>':'')+'<button class="btn btn-sm btn-outline-light border-0" aria-label="Close">&times;</button>';
    var bs=el.querySelectorAll('button');
    if(undoFn){bs[0].onclick=function(){el.className='d-none';undoFn();};bs[1].onclick=function(){el.className='d-none';};}else{bs[0].onclick=function(){el.className='d-none';};}
    clearTimeout(toastTimer); clearTimeout(fadeTimer);
    if(brief){el.innerHTML='<span>'+msg+'</span>';toastTimer=setTimeout(function(){el.className='toast-lite fade-out';},1400);fadeTimer=setTimeout(function(){el.className='d-none';},1900);return;}
    toastTimer=setTimeout(function(){el.className='d-none';},undoFn?15000:3500);
  }
  document.addEventListener('click',function(e){var b=e.target.closest&&e.target.closest('[data-undo]');if(b)undo(+b.getAttribute('data-undo'));});
  function renderLog(el){
    if(!S.log.length){el.innerHTML='<div class="p-3 text-muted">No changes yet. Change a category and it shows up here with an Undo button.</div>';return;}
    el.innerHTML='<ul class="list-group list-group-flush">'+S.log.map(function(r){
      return '<li class="list-group-item d-flex align-items-center gap-2'+(r.undone?' text-muted':'')+'"><span class="badge '+(r.bulk?'text-bg-primary':'text-bg-secondary')+'">'+(r.bulk?'Bulk':'Single')+'</span><div class="flex-grow-1">'+r.text+'<div class="small text-muted">'+r.time+'</div></div>'+
      (r.undone?'<span class="badge text-bg-light border text-muted">Undone</span><button class="btn btn-sm btn-outline-dark" disabled>Undo</button>':'<button class="btn btn-sm btn-outline-dark" data-undo="'+r.id+'">Undo</button>')+'</li>';}).join('')+'</ul>';
  }

  /* ---------- "Just this one / Also apply" step ---------- */
  var modalEl, modalCb=null;
  function ensureModal(){
    if(modalEl)return;
    var d=document.createElement('div');
    d.innerHTML='<div class="modal fade" id="scopeModal" tabindex="-1"><div class="modal-dialog modal-dialog-centered"><div class="modal-content"><div class="modal-header"><h5 class="modal-title">How should this apply?</h5><button type="button" class="btn-close" data-bs-dismiss="modal"></button></div><div class="modal-body"></div></div></div></div>';
    document.body.appendChild(d.firstChild); modalEl=document.getElementById('scopeModal');
    modalEl.addEventListener('hidden.bs.modal',function(){if(modalCb){var c=modalCb;modalCb=null;if(c.onCancel)c.onCancel();}});
  }
  function scopeEl(x,cat,oth,skip,finish){
    var N=oth.length, uid='sc'+Math.random().toString(36).slice(2,7), key=keyOf(x.orig), risky=/venmo|zelle/i.test(x.orig);
    var el=document.createElement('div'); el.className='scope-step';
    function li(o){return '<li class="list-group-item d-flex justify-content-between small py-1"><span>'+fdate(o.date)+' &middot; '+esc(dn(o))+'</span><span>'+signed(o.amt)+' <span class="text-muted">now: '+(o.cat?esc(o.cat):'none')+'</span></span></li>';}
    el.innerHTML=
      '<p class="mb-2">Set <b>'+esc(dn(x))+'</b> ('+signed(x.amt)+', '+fdate(x.date)+') to <span class="badge text-bg-dark">'+esc(cat)+'</span></p>'+
      (risky?'<div class="alert alert-warning py-2 small">Venmo and Zelle payments share a name but are usually different things. "Just this one" is usually right.</div>':'')+
      '<div class="form-check mb-2"><input class="form-check-input" type="radio" name="'+uid+'" id="'+uid+'a" checked><label class="form-check-label" for="'+uid+'a"><b>Just this one</b></label></div>'+
      '<div class="form-check"><input class="form-check-input" type="radio" name="'+uid+'" id="'+uid+'b"><label class="form-check-label" for="'+uid+'b"><b>Also apply to the '+N+' other'+(N>1?'s':'')+' like it</b><div class="small text-muted">Creates a saved categorization for <code>'+esc(key)+'</code></div></label></div>'+
      '<div class="ms-4 mt-2"><ul class="list-group preview dim">'+oth.map(function(o,i){return i<3?li(o):li(o).replace('<li class="','<li data-more class="d-none ');}).join('')+'</ul>'+
      (N>3?'<button type="button" class="btn btn-link btn-sm p-0 mt-1 showall">Show all '+N+'</button>':'')+
      (skip.length?'<div class="small text-muted mt-1">'+skip.length+' with the same key you set individually will not be changed.</div>':'')+'</div>'+
      '<div class="d-flex gap-2 justify-content-end mt-3"><button type="button" class="btn btn-outline-secondary cancel">Cancel</button><button type="button" class="btn btn-primary apply">Apply</button></div>';
    var rb=el.querySelector('#'+uid+'b'), ra=el.querySelector('#'+uid+'a'), pv=el.querySelector('.preview');
    function sync(){pv.classList.toggle('dim',!rb.checked);} rb.onchange=sync; ra.onchange=sync;
    var sa=el.querySelector('.showall'); if(sa)sa.onclick=function(){el.querySelectorAll('[data-more]').forEach(function(n){n.classList.remove('d-none');});sa.remove();};
    el.querySelector('.apply').onclick=function(){finish(rb.checked?'all':'one');};
    el.querySelector('.cancel').onclick=function(){finish(null);};
    return el;
  }
  function askScope(id,cat,o){
    o=o||{}; var x=byId(id);
    if(x.cat===cat){if(o.onCancel)o.onCancel();return;}
    var oth=others(x,cat);
    if(!oth.length){setCategory(id,cat,'one');if(o.onDone)o.onDone();return;}
    var skip=skipped(x,cat);
    if(o.container){
      var el=scopeEl(x,cat,oth,skip,function(scope){o.container.innerHTML='';if(scope){setCategory(id,cat,scope);if(o.onDone)o.onDone();}else if(o.onCancel)o.onCancel();});
      o.container.innerHTML=''; o.container.appendChild(el); return;
    }
    ensureModal(); var m=bootstrap.Modal.getOrCreateInstance(modalEl);
    var body=modalEl.querySelector('.modal-body'); body.innerHTML='';
    body.appendChild(scopeEl(x,cat,oth,skip,function(scope){
      if(scope){modalCb=null;m.hide();setCategory(id,cat,scope);if(o.onDone)o.onDone();}else{m.hide();}
    }));
    modalCb={onCancel:o.onCancel}; m.show();
  }

  /* ---------- category helpers ---------- */
  function catGroups(){
    var out=[{label:'Income',cats:S.cats.filter(function(c){return c.type==='Income'&&!c.archived;}).map(function(c){return c.name;})}];
    S.groups.concat([null]).forEach(function(g){out.push({label:g||'No group',cats:S.cats.filter(function(c){return c.type==='Spending'&&!c.archived&&(c.group||null)===g;}).map(function(c){return c.name;})});});
    return out.filter(function(g){return g.cats.length;});
  }
  function chipClass(name){
    var c=S.cats.filter(function(c){return c.name===name;})[0];
    if(!name||!c)return 'chip-none'; if(c.type==='Income')return 'chip-income';
    var i=S.groups.indexOf(c.group); return i<0?'chip-g2':'chip-g'+(i%2);
  }
  function optionsHTML(sel){
    return catGroups().map(function(g){return '<optgroup label="'+esc(g.label)+'">'+g.cats.map(function(c){return '<option'+(c===sel?' selected':'')+'>'+esc(c)+'</option>';}).join('')+'</optgroup>';}).join('');
  }
  function renameCat(a,b){S.cats.forEach(function(c){if(c.name===a)c.name=b;});S.tx.forEach(function(x){if(x.cat===a)x.cat=b;});S.recent=S.recent.map(function(c){return c===a?b:c;});S.saved.forEach(function(s){if(s.cat===a)s.cat=b;});save();}
  function deleteCat(a){S.cats=S.cats.filter(function(c){return c.name!==a;});S.tx.forEach(function(x){if(x.cat===a)x.cat=null;});S.recent=S.recent.filter(function(c){return c!==a;});S.saved=S.saved.filter(function(s){return s.cat!==a;});save();}
  function catTxCount(a){return S.tx.filter(function(x){return x.cat===a;}).length;}
  function catExists(n){return S.cats.some(function(c){return c.name.toLowerCase()===n.toLowerCase();});}
  function archiveCat(a,v){S.cats.forEach(function(c){if(c.name===a)c.archived=v;});save();}
  function addCategory(name,type,group){
    if(group&&S.groups.indexOf(group)<0)S.groups.push(group);
    S.cats.push({name:name,type:type,group:type==='Income'?null:(group||null),budget:0}); save();
  }
  function groupOptions(sel){return '<option value="__new">+ New group</option><option value=""'+(sel?'':' selected')+'>No group</option>'+S.groups.map(function(g){return '<option'+(sel===g?' selected':'')+'>'+esc(g)+'</option>';}).join('');}
  function setNick(x,v){var k=keyOf(x.orig); v=(v||'').trim(); if(v&&v!==x.name)S.nick[k]=v; else delete S.nick[k]; notify();}
  function deleteSaved(key){S.saved=S.saved.filter(function(s){return s.key!==key;});S.tx.forEach(function(x){if(keyOf(x.orig)===key)x.saved=false;});save();}
  function renameGroup(a,b){S.groups=S.groups.map(function(g){return g===a?b:g;});S.cats.forEach(function(c){if(c.group===a)c.group=b;});save();}
  function deleteGroup(a){S.groups=S.groups.filter(function(g){return g!==a;});S.cats.forEach(function(c){if(c.group===a)c.group=null;});save();}
  function armDelete(btn,fn,label){
    btn.addEventListener('click',function(){
      if(btn.dataset.armed){fn();return;}
      btn.dataset.armed=1; var old=btn.innerHTML; btn.innerHTML=label||'Really delete?'; btn.classList.add('btn-danger'); btn.classList.remove('btn-outline-danger');
      setTimeout(function(){if(!document.body.contains(btn))return;delete btn.dataset.armed;btn.innerHTML=old;btn.classList.remove('btn-danger');btn.classList.add('btn-outline-danger');},3000);
    });
  }

  /* ---------- budget numbers (pending excluded everywhere) ---------- */
  function budget(m){
    var tx=monthTx(m).filter(function(x){return !x.pending;}), spent={}, mi=0, mo=0, un=0, unN=0;
    tx.forEach(function(x){
      if(x.amt>0)mi+=x.amt; else mo-=x.amt;
      if(x.amt<0&&x.cat)spent[x.cat]=(spent[x.cat]||0)-x.amt;
      if(x.amt<0&&!x.cat){un-=x.amt;unN++;}
    });
    var groups=S.groups.concat([null]).map(function(g){
      var cats=S.cats.filter(function(c){return c.type==='Spending'&&(c.group||null)===g&&(!c.archived||spent[c.name]>0);}).map(function(c){return {name:c.name,planned:c.budget||0,spent:spent[c.name]||0};});
      return {name:g||'No group',cats:cats,planned:cats.reduce(function(a,c){return a+c.planned;},0),spent:cats.reduce(function(a,c){return a+c.spent;},0)};
    }).filter(function(g){return g.cats.length;});
    var P=0,Sp=0; groups.forEach(function(g){P+=g.planned;Sp+=g.spent;});
    return {groups:groups,moneyIn:mi,moneyOut:mo,uncat:un,uncatN:unN,planned:P,spent:Sp,pendingN:monthTx(m).filter(function(x){return x.pending;}).length};
  }
  function bar(spent,planned,lg){
    var pct=planned>0?Math.min(100,spent/planned*100):(spent>0?100:0), cls=spent>planned?'bar-over':(planned>0&&spent/planned>=.9?'bar-warn':'bg-success');
    return '<div class="progress'+(lg?' lg':'')+'" role="progressbar" aria-valuenow="'+Math.round(pct)+'" aria-valuemin="0" aria-valuemax="100"><div class="progress-bar '+cls+'" style="width:'+pct+'%"></div></div>';
  }
  function status(spent,planned){
    if(spent>planned)return '<span class="over-text">Over by '+money(spent-planned)+'</span>';
    return '<span class="text-muted">'+money(planned-spent)+' left</span>';
  }
  function moneyCards(b,noBudget){
    var w=noBudget?'col-md-6':'col-md-4';
    return '<div class="row g-3 mb-3">'+
     '<div class="'+w+'"><div class="card money-card"><div class="card-body"><div class="text-muted small">Money in</div><div class="num amount-in">'+money(b.moneyIn)+'</div></div></div></div>'+
     '<div class="'+w+'"><div class="card money-card"><div class="card-body"><div class="text-muted small">Money out</div><div class="num">'+money(b.moneyOut)+'</div></div></div></div>'+
     (noBudget?'':'<div class="col-md-4"><div class="card money-card"><div class="card-body"><div class="text-muted small">Spending budget (Spending categories only)</div><div class="num">'+money(b.spent)+' <span class="fs-6 text-muted">of '+money(b.planned)+'</span></div>'+bar(b.spent,b.planned)+'</div></div></div>')+'</div>'+
     (b.pendingN?'<div class="small text-muted mb-3">'+b.pendingN+' pending transaction(s) not counted in any total.</div>':'');
  }

  /* ---------- page chrome ---------- */
  function monthGet(){return sessionStorage.getItem('financeer-month')||MONTHS[0].v;}
  function monthSelect(sel,cb){
    sel.innerHTML=MONTHS.map(function(m){return '<option value="'+m.v+'"'+(m.v===monthGet()?' selected':'')+'>'+m.l+'</option>';}).join('');
    sel.onchange=function(){sessionStorage.setItem('financeer-month',sel.value);cb(sel.value);};
  }
  function page(section,file){
    var links=[['transactions','Transactions','transactions.html'],['budget','Budget','budget.html'],['categories','Categories','categories.html']];
    if(!document.getElementById('biCss')){var lk=document.createElement('link');lk.id='biCss';lk.rel='stylesheet';lk.href='https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css';document.head.appendChild(lk);}
    var h='<div class="proto-bar text-center py-1">PROTOTYPE with fake data. Nothing is saved to a server. <a href="index.html">All screens</a> &middot; <a href="#" id="resetDemo">Reset demo data</a></div>'+
      '<nav class="navbar navbar-expand navbar-dark bg-dark"><div class="container-fluid px-4"><a class="navbar-brand" href="index.html">financeer</a><ul class="navbar-nav">'+
      links.map(function(l){return '<li class="nav-item"><a class="nav-link'+(l[0]===section?' active':'')+'" href="'+l[2]+'">'+l[1]+'</a></li>';}).join('')+'<li class="nav-item"><a class="nav-link'+(section==='settings'?' active':'')+'" href="settings.html" aria-label="Settings" title="Settings" data-bs-toggle="tooltip" data-bs-title="Settings"><i class="bi bi-gear-fill" aria-hidden="true"></i></a></li></ul></div></nav>';
    var v=PAGES[section]; if(v.length){h+='<div class="bg-white border-bottom"><div class="container-fluid px-4 py-2 d-flex gap-2 align-items-center"><span class="small text-muted">Design option:</span>'+
      v.map(function(p){return '<a class="btn btn-sm '+(p[0]===file?'btn-dark':'btn-outline-dark')+'" href="'+p[0]+'">'+p[1]+'</a>';}).join('')+'</div></div>';}
    document.getElementById('nav').innerHTML=h;
    if(window.bootstrap)document.querySelectorAll('#nav [data-bs-toggle="tooltip"]').forEach(function(n){new bootstrap.Tooltip(n,{placement:'bottom'});});
    document.getElementById('resetDemo').onclick=function(e){e.preventDefault();sessionStorage.removeItem(KEY);location.reload();};
  }

  /* ---------- transactions shared table ---------- */
  function txRows(list,catCell,open){
    return list.map(function(x){
      var n=S.tx.filter(function(o){return sameKey(x,o);}).length;
      var src=x.manual?'Set by you for this transaction only (never overwritten)':x.saved?'Set by a saved categorization':x.cat?'Categorized':'No category yet';
      return '<tr class="tx-row'+(x.pending?' tx-pending':'')+'" data-id="'+x.id+'">'+
       '<td><button class="btn btn-sm btn-link p-0 toggle" data-id="'+x.id+'" title="Show original bank description">'+(open[x.id]?'&#9662;':'&#9656;')+'</button></td>'+
       '<td class="text-nowrap text-muted">'+fdate(x.date)+'</td>'+
       '<td><span class="fw-medium">'+esc(dn(x))+'</span>'+(x.pending?' <span class="badge text-bg-secondary">pending</span>':'')+(x.saved&&!x.pending?' <span class="saved-note" title="Category came from a saved categorization">saved</span>':'')+'</td>'+
       '<td><input class="form-control form-control-sm note-input" data-id="'+x.id+'" value="'+esc(x.note)+'" placeholder="Add a note"></td>'+
       '<td>'+catCell(x)+'</td>'+
       '<td class="text-end amount'+(x.amt>0?' amount-in':'')+'">'+signed(x.amt)+'</td></tr>'+
       '<tr class="detail'+(open[x.id]?'':' d-none')+'"><td></td><td colspan="5"><div>Original bank description: <code>'+esc(x.orig)+'</code></div><div>Matching key: <code>'+esc(keyOf(x.orig))+'</code> <span class="text-muted">(original with words containing digits removed; '+n+' other transaction'+(n===1?'':'s')+' share it)</span></div>'+
       (x.pf?'<div>Plaid\'s suggested category: <b>'+esc(x.pf)+'</b></div>':'')+(x.ch?'<div>Payment channel: <b>'+esc(x.ch)+'</b></div>':'')+(x.ad&&x.ad!==x.date?'<div>Authorized date: <b>'+fdate(x.ad)+'</b></div>':'')+
       '<div class="text-muted">'+src+'</div>'+
       '<div class="mt-2 d-flex align-items-center gap-2"><label class="small fw-semibold" for="nick'+x.id+'">Display name</label><input id="nick'+x.id+'" class="form-control form-control-sm nick-input" style="max-width:260px" data-id="'+x.id+'" value="'+esc(S.nick[keyOf(x.orig)]||'')+'" placeholder="'+esc(x.name)+'"><button type="button" class="btn btn-sm btn-outline-secondary nick-save" data-id="'+x.id+'">Save</button></div>'+
       '<div class="form-text">'+(keyCount(x)===1?'Shown on the 1 transaction with this description':'Shown on all '+keyCount(x)+' transactions with this description')+'</div></td></tr>';
    }).join('');
  }
  function txPage(opts){
    var root=document.getElementById('app'), onlyNeeds=/[?&]needs=1\b/.test(location.search), open={};
    root.innerHTML=
      '<div class="d-flex flex-wrap align-items-center gap-3 mb-3"><h1 class="h4 m-0">Transactions</h1><select id="monthSel" class="form-select w-auto"></select>'+
      '<button id="needsBtn" class="btn btn-outline-warning text-dark">Needs a category <span id="needsCount" class="badge text-bg-warning">0</span></button><span class="flex-grow-1"></span><a href="#recent" class="btn btn-outline-dark">Recent changes</a></div>'+
      '<div class="card mb-4"><div class="table-responsive"><table class="table table-hover mb-0"><thead><tr><th style="width:30px"></th><th>Date</th><th>Name</th><th>Note</th><th>Category</th><th class="text-end">Amount</th></tr></thead><tbody id="tbody"></tbody></table></div></div>'+
      '<div class="card mb-5" id="recent"><div class="card-header fw-semibold">Recent changes</div><div id="logBody"></div></div>';
    var sel=document.getElementById('monthSel'), tb=document.getElementById('tbody');
    function render(){
      var m=monthGet(), list=monthTx(m), needs=list.filter(function(x){return !x.cat&&!x.pending;});
      document.getElementById('needsCount').textContent=needs.length;
      document.getElementById('needsBtn').classList.toggle('active',onlyNeeds);
      var shown=onlyNeeds?needs:list;
      tb.innerHTML=shown.length?txRows(shown,opts.catCell,open):'<tr><td colspan="6" class="text-center text-muted py-4">'+(onlyNeeds?'Nothing needs a category in this month.':'No transactions.')+'</td></tr>';
      renderLog(document.getElementById('logBody'));
      if(opts.afterRender)opts.afterRender();
    }
    monthSelect(sel,render);
    document.getElementById('needsBtn').onclick=function(){onlyNeeds=!onlyNeeds;render();};
    tb.addEventListener('click',function(e){var b=e.target.closest('.toggle');if(b){open[b.dataset.id]=!open[b.dataset.id];render();}});
    function saveNick(el){setNick(byId(el.dataset.id),el.value);}
    tb.addEventListener('keydown',function(e){if(e.key==='Enter'&&e.target.classList.contains('nick-input')){saveNick(e.target);}});
    tb.addEventListener('click',function(e){var b=e.target.closest('.nick-save');if(b){saveNick(b.parentNode.querySelector('.nick-input'));}});
    tb.addEventListener('change',function(e){if(e.target.classList.contains('nick-input')){saveNick(e.target);return;}if(e.target.classList.contains('note-input')){byId(e.target.dataset.id).note=e.target.value;save();toast('Note saved');}});
    api.onChange=render; render();
    if(opts.bind)opts.bind(tb,render);
    return render;
  }

  function mountRecent(el){renderLog(el);}
  load();
  var api={MONTHS:MONTHS,state:function(){return S;},save:save,esc:esc,money:money,signed:signed,fdate:fdate,keyOf:keyOf,byId:byId,monthTx:monthTx,others:others,
    setCategory:setCategory,undo:undo,toast:toast,askScope:askScope,catGroups:catGroups,chipClass:chipClass,optionsHTML:optionsHTML,
    renameCat:renameCat,catTxCount:catTxCount,catExists:catExists,archiveCat:archiveCat,addCategory:addCategory,groupOptions:groupOptions,setNick:setNick,deleteSaved:deleteSaved,keyCount:keyCount,dn:dn,deleteCat:deleteCat,renameGroup:renameGroup,deleteGroup:deleteGroup,armDelete:armDelete,budget:budget,bar:bar,status:status,moneyCards:moneyCards,
    monthGet:monthGet,monthSelect:monthSelect,page:page,txPage:txPage,renderLog:renderLog,onChange:null,PAGES:PAGES};
  return api;
})();
