
'use strict';
/* =====================================================================
   Архивариус 2 – интерфейс разбора архива (один файл, без сборки и внешних библиотек).
   Данные: /api/app/* (app_api.py) и прежние /api/decide, /api/bulk, /api/detail, /api/preview, /api/thumb, /api/similar, /api/folders.
   Код в основном поддерживает ИИ: всё состояние – в объекте S, каждый экран – функция v_<имя>() → HTML,
   действия – data-a="…" и одна функция act(). Клавиши – keydown внизу.
   ===================================================================== */
const $=(s,r=document)=>r.querySelector(s), $$=(s,r=document)=>[...r.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const ic=(n,c='')=>`<svg class="i ${c}"><use href="#i-${n}"/></svg>`;
const fmtN=n=>(+n||0).toLocaleString('ru-RU');
const plural=(n,a,b,c)=>{const m=n%10,h=n%100;return fmtN(n)+' '+(m===1&&h!==11?a:m>=2&&m<=4&&(h<12||h>14)?b:c)};
const debounce=(f,ms)=>{let t;return(...a)=>{clearTimeout(t);t=setTimeout(()=>f(...a),ms)}};
const isMobile=()=>matchMedia('(max-width:860px)').matches;

const TYPES=new Set(['Акт','Анкета','Анонс','Афиша','Благодарность','Благословение','Буклет','Диплом','Доверенность','Договор','Допсоглашение','Заявка','Заявление','Инструкция','Информписьмо','Книга','Концепция','Новость','Обращение','Определение','Отзыв','Отчёт','Письмо','План','Положение','Послание','Постановление','Презентация','Приглашение','Приказ','Программа','Протокол','Распоряжение','Рапорт','Резолюция','Решение','Смета','Согласие','Список','Справка','Статья','Сценарий','Указ','Устав','Финансовый','Характеристика','Ходатайство','Циркуляр','Прошение','Методический-материал','Шаблон','Фото']);
const LANES=[
 {id:'check',t:'Проверка файлов',c:'var(--fa)',d:'Битые, пустые, с кракозябрами в имени – сначала посмотреть сам файл.'},
 {id:'sure',t:'Уверенные',c:'var(--good)',d:'Уверенность не ниже порога и без замечаний – можно принять пачкой.'},
 {id:'group',t:'Обычные',c:'var(--ac)',d:'Замечаний нет, но уверенность ниже порога.'},
 {id:'review',t:'Спорные',c:'var(--warn)',d:'Есть предупреждения – посмотрите «Почему» и решите.'},
 {id:'hard',t:'Трудные',c:'var(--bad)',d:'Серьёзные замечания проверки или модели не согласны. Начните отсюда.'},
 {id:'other',t:'Другие проекты',c:'#8b5cf6',d:'Проект, приходы, личное – файлы не молодёжного отдела.'}
];
const PARK={id:'parked',t:'Отложенные',c:'var(--fa)',d:'Файлы, которые вы отложили («Позже») или оставили как есть. «Вернуть» – снова в разбор.'};
const LANE=Object.fromEntries(LANES.concat([PARK]).map(l=>[l.id,l]));
const CODE={date:'Дата ≠ исходной',prochee:'«Прочее» убрано',booklet:'Тип «Буклет»',year:'Год ≠ папка',direction:'Вх / Исх',folder_direction:'Папка Вх/Исх',temple:'Храм в отчёте',
 disagree:'Модели спорят',learned:'Ваш урок',photo_group:'Фото этого часа'};
const LVL={bad:['!','Ошибка'],warn:['?','Проверить'],fix:['✓','Исправлено кодом'],ok:['✓','В порядке']};
function EX(){return !S.settings||S.settings.exec_now!==false}
/* надписи зависят от настройки «Переносить сразу»: выключена – решения только записываются */
function MV(){return EX()?{verb:'Перенести',acc:'Принять и перенести',save:'Сохранить и перенести',sure:'Перенести все уверенные',done:'Перенесено'}:{verb:'Принять',acc:'Принять (перенос – позже)',save:'Сохранить решение',sure:'Принять все уверенные',done:'Решение записано'}}
const DEC={move:'Перенесено',quarantine:'Удалено (в карантин)',defer:'Отложено',leave:'Оставлено на месте',undo:'Отменено',rename:'Имя принято'};
const GRP={none:'Без групп – только по порядку',src:'Группы: исходная папка',dst:'Группы: предложенная папка'};
const MODELS={gemma:'Gemma',qwen:'Qwen',haiku:'Haiku',cloud:'Sonnet',recheck:'Повторный разбор',final:'Итог'};
const ACCENTS={blue:['#0f74d0','#4a9df0','#3b82f6','#06b6d4'],violet:['#6d4ee0','#9d86f5','#7c3aed','#ec4899'],teal:['#0b7069','#3cc3b4','#0d9488','#22c55e'],
 amber:['#a35a00','#e8a33c','#f59e0b','#ef4444'],rose:['#c2255c','#f0709b','#e11d48','#f97316'],graphite:['#37352f','#d6d5d2','#57534e','#a8a29e']};
const VIEWS={overview:'Обзор',review:'Разбор',photos:'Фото',dupes:'Повторы',inbox:'Загрузки',journal:'Журнал и откат',lessons:'Уроки ИИ',rules:'Правила для ИИ',shortcuts:'Ярлыки Вх/Исх',links:'Связи',structure:'Структура',settings:'Настройки'};

const S={items:[],byKey:new Map(),settings:{},stats:null,groups:null,view:'overview',lane:'sure',sel:new Set(),focus:-1,filter:'',sort:localStorage.getItem('arh.sort')||'pct_desc',
 peek:null,folders:null,undo:[],loading:true,limit:150,inbox:null,dupes:null,dupeRule:'hint',journal:null,lessons:null,shortcuts:null,uploads:[],rules:null,ruleTab:'rules',preview:null,version:null,sortPath:'',sortEtalon:null,
 grp:localStorage.getItem('arh.grp2')||'none',scAll:{},pgOpen:{},dupeGone:new Set(),photoMode:localStorage.getItem('arh.pmode')||'groups',dupeLimit:60,sortInfo:null,sortModel:'',sortRec:true,ruleDirty:false};

/* ---------- сеть ---------- */
async function api(path,body){
  try{
    const r=await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const t=await r.text();let j;try{j=JSON.parse(t)}catch(e){j={error:t.slice(0,300)||('HTTP '+r.status)}}
    if(r.status===401&&j&&j.login){location.href=j.login+'?next='+encodeURIComponent(location.pathname);return {error:'нужен вход'}}
    if(!r.ok&&j&&!j.error&&!Array.isArray(j))j.error='HTTP '+r.status;
    return j;
  }catch(e){return {error:'Нет связи с программой на ПК ('+e.message+')'}}
}

/* ---------- загрузка данных ---------- */
async function load(soft){
  const d=await api('/api/app/items');
  if(d.error){S.loading=false;render();toast('Не удалось загрузить список: '+d.error,'bad');return}
  const keep=new Map(S.items.map(i=>[i.key,i]));
  S.items=d.items.map(i=>{const o=keep.get(i.key);if(o){for(const k of ['_choice','_name','_folder','_edited'])if(o[k]!==undefined)i[k]=o[k]}
    i._parked=i.decision&&['defer','leave'].includes(i.decision.decision)?i.decision.decision:'';return i});
  S.byKey=new Map(S.items.map(i=>[i.key,i]));
  S.settings=d.settings||{};S.loading=false;applyLook();
  if(!soft)S.stats=null;
  render();
}
async function loadStats(){S.stats=await api('/api/app/stats');if(S.view==='overview')render()}

/* ---------- вид и тема ---------- */
function look(){return Object.assign({theme:'system',accent:'blue',density:'comfortable',style:'notion'},S.settings||{},JSON.parse(localStorage.getItem('arh.look')||'{}'))}
function applyLook(){
  const L=look();const dark=L.theme==='dark'||(L.theme==='system'&&matchMedia('(prefers-color-scheme: dark)').matches);
  const h=document.documentElement;h.dataset.theme=dark?'dark':'light';h.dataset.style=L.style||'notion';h.dataset.density=L.density||'comfortable';
  const a=ACCENTS[L.accent]||ACCENTS.blue;
  h.style.setProperty('--ac',dark?a[1]:a[0]);h.style.setProperty('--act',dark?a[1]:a[0]);h.style.setProperty('--g1',a[2]);h.style.setProperty('--g2',a[3]);
  h.style.setProperty('--acs',`color-mix(in srgb, ${dark?a[1]:a[0]} ${dark?22:11}%, ${dark?'#202020':'#ffffff'})`);
  if(L.accent==='graphite')h.style.setProperty('--onac',dark?'#191919':'#ffffff');else h.style.removeProperty('--onac');
  $('meta[name=theme-color]').content=getComputedStyle(h).getPropertyValue('--bg').trim()||'#fff';
  $$('[data-a=theme] use').forEach(u=>u.setAttribute('href',dark?'#i-sun':'#i-moon'));
}
function setLook(k,v){const L=JSON.parse(localStorage.getItem('arh.look')||'{}');L[k]=v;localStorage.setItem('arh.look',JSON.stringify(L));S.settings[k]=v;applyLook();
  api('/api/app/settings',{[k]:v})}
matchMedia('(prefers-color-scheme: dark)').addEventListener('change',applyLook);

/* ---------- элементы ---------- */
function curPath(it){return [it.root,(it.folder||'').replace(/^\/+|\/+$/g,'')].filter(Boolean).join('/')}
function extOf(n){const m=/\.([^.]+)$/.exec(n||'');return m?m[1].toLowerCase():''}
function ficon(it){
  const e=extOf(it.name);
  if(it.step==='photo'||['jpg','jpeg','png','heic','webp','gif'].includes(e))return `<div class="fic img"><img loading="lazy" alt="" src="/api/thumb?key=${encodeURIComponent(it.key)}" onerror="this.remove()"></div>`;
  const c=e==='pdf'?'pdf':/^docx?$|^odt$|^rtf$|^txt$/.test(e)?'doc':/^xlsx?$|^ods$|^csv$/.test(e)?'xls':/^pptx?$|^odp$/.test(e)?'ppt':'';
  return `<div class="fic ${c}">${esc((e||'?').slice(0,4).toUpperCase())}</div>`;
}
function nameHTML(n){
  if(!n)return '<span class="faint">имя не предложено</span>';
  const m=/(\.[^.]{1,6})$/.exec(n);const ext=m?m[1]:'';const base=ext?n.slice(0,-ext.length):n;
  return base.split('_').map(p=>{let c='';
    if(/^(19|20)\d{2}(-\d{2}){0,2}(--?[\d-]+)?$/.test(p))c='p-date';else if(/^Исх(-\d+)?$/.test(p))c='p-out';else if(/^Вх(-\d+)?$/.test(p))c='p-in';
    else if(TYPES.has(p))c='p-type';else if(['для','из','скан'].includes(p)||/^\(около-/.test(p))c='p-rel';
    return `<span class="${c}">${esc(p)}</span>`}).join('<span class="p-sep">_</span>')+`<span class="p-ext">${esc(ext)}</span>`;
}
function crumbs(f,isNew,full){
  const ps=(f||'').split('/').filter(Boolean);
  if(!ps.length)return '<span class="faint">папка не выбрана</span>';
  const show=!full&&ps.length>4?['…',...ps.slice(-3)]:ps;
  return `<span class="crumbs" title="${esc(f)}">${show.map(esc).join('<i class="chev">›</i>')}</span>${isNew?'<span class="badge">новая</span>':''}`;
}
function ring(p,big){
  if(p==null||p==='')return `<span class="ring na ${big?'big':''}" title="нет оценки">—</span>`;
  const r=15,c=2*Math.PI*r,off=c*(1-Math.max(0,Math.min(100,p))/100);
  const cls=p>=95?'hi':p>=80?'ok':p>=60?'mid':'lo';
  return `<span class="ring ${cls} ${big?'big':''}" title="Уверенность ${p}%"><svg viewBox="0 0 36 36"><circle cx="18" cy="18" r="${r}" class="bg"/><circle cx="18" cy="18" r="${r}" class="fg" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}"/></svg><b>${p}</b></span>`;
}
function chips(q){return ((q&&q.checks)||[]).filter(c=>c.level!=='ok').map(c=>`<span class="chip ${c.level}" title="${esc(c.msg)}">${esc(CODE[c.code]||c.code)}</span>`).join('')}

/* ---------- предложение для файла (с учётом выбранного варианта и правки) ---------- */
function variantOf(it){const k=it._choice||it.rec||'final';return it[k]||it.final||{}}
const changed=it=>!!(it._edited||(it._choice&&it._choice!==it.rec));
function qOf(it){return changed(it)?(it._q||{checks:[]}):(it.q||{})}
function prop(it){
  const v=variantOf(it),q=it.q||{},cq=changed(it)?it._q:null;
  return {name:it._name??(it.named&&it.named.name?it.named.name:(cq?cq.name:(changed(it)?(v.name||''):(q.name||v.name||'')))),
    folder:it._folder??(cq&&cq.folder_fix?cq.folder_fix:(!changed(it)&&q.folder_fix?q.folder_fix:(v.folder||''))),
    pct:changed(it)?(cq?cq.pct:null):(q.pct??v.pct),isNew:!!v.new,from:it._choice||it.rec||'final'};
}
async function recheck(it){ // живая проверка после выбора варианта или папки: та же проверка кодом, что и у модели
  const p=prop(it),v=variantOf(it);const base=it._choice&&it._choice!==it.rec?v.pct:(it.q||{}).model_pct;
  const r=await api(`/api/app/check?key=${encodeURIComponent(it.key)}&name=${encodeURIComponent(p.name)}&folder=${encodeURIComponent(p.folder)}&root=${encodeURIComponent(it.root||'')}&pct=${base??''}`);
  if(!r.error){it._q=r;softRender()}
}
const live=()=>S.items.filter(i=>!i._done&&!i._parked);
const parked=()=>S.items.filter(i=>i._parked&&!i._done);
function prop0(it){ // исходное предложение – без вашего выбора варианта и правок (13.12: «поменял модель – файл пропал из вида»)
  const v=it[it.rec||'final']||it.final||{},q=it.q||{};
  return {name:it.named&&it.named.name?it.named.name:(q.name||v.name||''),folder:q.folder_fix||v.folder||'',pct:q.pct??v.pct}}
const gkey=i=>S.grp==='dst'?(prop0(i).folder||''):S.grp==='src'?curPath(i):'';
function counts(){const c={};for(const i of live())c[i.lane]=(c[i.lane]||0)+1;return c}
function laneItems(){
  const f=S.filter.trim().toLowerCase();
  let a=S.lane==='parked'?parked():live().filter(i=>i.lane===S.lane&&i.step!=='photo');
  if(f)a=a.filter(i=>(i.name+' '+prop(i).name+' '+prop(i).folder+' '+prop0(i).name+' '+prop0(i).folder+' '+(i.folder||'')).toLowerCase().includes(f));
  const P=i=>prop0(i).pct??-1;
  if(S.sort==='pct')a.sort((x,y)=>P(x)-P(y));else if(S.sort==='pct_desc')a.sort((x,y)=>P(y)-P(x));
  else if(S.sort==='folder')a.sort((x,y)=>prop0(x).folder.localeCompare(prop0(y).folder,'ru'));else if(S.sort==='name')a.sort((x,y)=>x.name.localeCompare(y.name,'ru'));
  else if(S.sort==='date')a.sort((x,y)=>(y.modified||'').localeCompare(x.modified||''));
  if(S.grp!=='none'){ // группы: порядок групп – по первому файлу в выбранной сортировке, внутри группы – та же сортировка
    const ord=new Map();a.forEach((x,i)=>{const k=gkey(x);if(!ord.has(k))ord.set(k,i)});
    a=a.map((x,i)=>[x,i]).sort((p,q)=>ord.get(gkey(p[0]))-ord.get(gkey(q[0]))||p[1]-q[1]).map(p=>p[0])}
  return a;
}

/* =====================================================================
   Экраны
   ===================================================================== */
function render(){
  renderNav();renderTabbar();
  const v=$('#view');
  const fn={overview:v_overview,review:v_review,photos:v_photos,dupes:v_dupes,inbox:v_inbox,journal:v_journal,lessons:v_lessons,rules:v_rules,shortcuts:v_shortcuts,links:v_links,structure:v_structure,settings:v_settings}[S.view]||v_overview;
  v.innerHTML=fn();
  $('#mTitle').textContent=S.view==='review'?(LANE[S.lane]||{}).t||'Разбор':VIEWS[S.view];
  document.title=(S.view==='overview'?'':VIEWS[S.view]+' · ')+'Архивариус';
  renderBulk();renderPeek();after();
}
function after(){ // догрузка данных экрана
  phAfter();
  if(S.view==='overview'&&!S.stats)loadStats();
  if(S.view==='photos'&&!S.groups)api('/api/app/photo_groups').then(g=>{S.groups=Array.isArray(g)?g:[];render()});
  if(S.view==='photos'&&!S.projects&&!S.projLoading){S.projLoading=true;api('/api/app/storages/projects').then(r=>{S.projects=(r&&r.projects)||[];S.projLoading=false;if(S.view==='photos')softRender()})}
  if(S.view==='dupes'&&!S.dupes)api('/api/app/dupes').then(d=>{S.dupes=Array.isArray(d)?d:[];S.dupes.forEach(g=>{g._keep=g.keep});render()});
  if(S.view==='inbox'&&!S.inbox)loadInbox();
  if(['overview','journal'].includes(S.view)&&!S.pend)api('/api/app/pending_exec').then(d=>{S.pend=d&&!d.error?d:{keys:[],count:0};render()});
  if(S.view==='journal'&&!S.journal)api('/api/app/journal').then(d=>{S.journal=Array.isArray(d)?d:[];render()});
  if(S.view==='lessons'&&!S.lessons)api('/api/app/lessons').then(d=>{S.lessons=Array.isArray(d)?d:[];render()});
  if(S.view==='rules'&&!S.rules)api('/api/app/prompts').then(d=>{S.rules=d;render()});
  if(S.view==='settings'&&!S.version)checkVersion();
  if(S.view==='settings'&&!S.sched&&!S._scL){S._scL=1;schedLoad(true)}
  ai24After();
  if(S.view==='shortcuts'&&!S.shortcuts)api('/api/app/shortcuts/plan').then(d=>{S.shortcuts=d;render()});
}
function renderNav(){
  const c=counts();const pend=live().filter(i=>i.step!=='photo').length;
  const ni=(v,icon,t,n,extra='')=>`<button class="ni ${S.view===v&&!extra?'on':''}" data-go="${v}">${ic(icon)}${t}${n!=null?`<span class="n">${fmtN(n)}</span>`:''}</button>`;
  let h=ni('overview','home','Обзор');
  h+=`<button class="ni ${S.view==='review'?'on':''}" data-go="review">${ic('list')}Разбор<span class="n">${fmtN(pend)}</span></button>`;
  for(const l of LANES)h+=`<button class="ni lsub ${S.view==='review'&&S.lane===l.id?'on':''}" data-go="review/${l.id}"><span class="dot" style="background:${l.c}"></span>${l.t}<span class="n">${fmtN(c[l.id]||0)}</span></button>`;
  const np=parked().length;
  if(np||S.lane==='parked')h+=`<button class="ni lsub ${S.view==='review'&&S.lane==='parked'?'on':''}" data-go="review/parked"><span class="dot" style="background:${PARK.c}"></span>${PARK.t}<span class="n">${fmtN(np)}</span></button>`;
  h+=ni('photos','image','Фото',c.photo||0)+ni('dupes','copy','Повторы',S.dupes?dupeGroups().length:null)+ni('inbox','upload','Загрузки');
  h+='<div class="nsec">Архив</div>'+ni('journal','history','Журнал и откат')+ni('shortcuts','link','Ярлыки Вх/Исх')+ni('links','link','Связи',S.ln?S.ln.pending_total+S.ln.misplaced_total:null)+ni('structure','folder','Структура')+ni('lessons','spark','Уроки ИИ')+ni('rules','text','Правила для ИИ')+ni('settings','gear','Настройки');
  $('#nav').innerHTML=h;
  $('#sideMode').textContent=EX()?'переносит сразу':'только решения'+(S.pend&&S.pend.count?' · ждут '+fmtN(S.pend.count):'');
}
function renderTabbar(){
  const c=counts();const hard=(c.hard||0);
  const b=(v,icon,t,on,extra='')=>`<button class="${on?'on':''}" data-go="${v}">${ic(icon)}<span>${t}</span>${extra}</button>`;
  const cnt=(n,t)=>n?`<span class="cnt" title="${t}">${n>99?'99+':n}</span>`:'';
  $('#tabbar').innerHTML=b('overview','home','Обзор',S.view==='overview')+b('review','list','Разбор',S.view==='review',cnt(hard,'трудных'))
   +`<button class="up" data-a="pick" aria-label="Загрузить файлы"><span class="plus">${ic('plus','l')}</span><span>Загрузить</span></button>`
   +b('photos','image','Фото',S.view==='photos',cnt(c.photo||0,'фото ждут решения'))+`<button class="${['dupes','inbox','journal','lessons','rules','shortcuts','links','structure','settings'].includes(S.view)?'on':''}" data-a="moreSheet">${ic('menu')}<span>Ещё</span></button>`;
}

/* ---------- Обзор ---------- */
function greet(){const h=new Date().getHours();return h<5?'Доброй ночи':h<12?'Доброе утро':h<18?'Добрый день':'Добрый вечер'}
function v_overview(){
  const st=S.stats,c=counts(),sure=c.sure||0;
  const pend=live().length;
  let h=`<div class="top"><div><h1>${greet()}${S.settings.user_name?', '+esc(S.settings.user_name):''}</h1><p class="sub">${S.loading?'Загружаю…':`Ждут решения <b>${plural(pend,'файл','файла','файлов')}</b> · трудных ${fmtN(c.hard||0)} · фото ${fmtN(c.photo||0)}`}</p></div><div class="sp"></div>
   <button class="btn" data-a="pick">${ic('upload')}Загрузить файлы</button></div>`;
  if(S.version&&S.version.newer)h+=`<div class="suggest" style="margin-bottom:12px"><span class="t">${ic('bolt')} Доступна новая версия <b>${esc(S.version.latest.tag)}</b> (у вас ${esc(S.version.version)}).</span><button class="btn sm" data-go="settings">Подробнее</button></div>`;
  h+=pendBanner();
  if(sure)h+=`<div class="hero"><div class="logo"><img src="/app/icon-64.png" alt="" width="28" height="28">${ic('bolt')}</div><div class="t"><b>${plural(sure,'уверенный файл','уверенных файла','уверенных файлов')} ${EX()?'можно перенести сразу':'можно принять пачкой'}</b><div class="muted">Уверенность от ${S.settings.auto_threshold||95}% и без единого замечания проверки. ${EX()?'Каждый перенос записывается в журнал и отменяется.':'Решения запишутся, а перенос на Диске – кнопкой «Перенести сейчас».'}</div></div>
   <button class="btn" data-go="review/sure">Посмотреть</button><button class="btn pri" data-a="moveSure">${MV().verb}</button></div>`;
  if(!st)return h+'<div class="skel" style="height:96px"></div><div class="skel" style="height:220px"></div>';
  if(st.error)return h+`<div class="card">Статистика не загрузилась: ${esc(st.error)}</div>`;
  const done=st.decided||0,all=Math.max(1,(st.decided||0)+(st.pending||0));
  h+=`<div class="kpis">
   <div class="kpi"><div class="l">${ic('folder')}Всего файлов в архиве</div><div class="v">${fmtN(st.total_files)}</div><div class="s">во всех дисках индекса</div></div>
   <div class="kpi"><div class="l">${ic('spark')}Разобрано ИИ</div><div class="v">${fmtN(st.analyzed)}</div><div class="s">документов ${fmtN(st.docs)} · фото ${fmtN(st.photos)}</div></div>
   <div class="kpi"><div class="l">${ic('check')}Решено вами</div><div class="v">${fmtN(st.decided)}</div><div class="s">${Math.round(done/all*100)}% от разобранного${st.deferred?` · отложено ${fmtN(st.deferred)}`:''}${st.named?` · только имя: ${fmtN(st.named)}`:''}</div></div>
   <div class="kpi"><div class="l">${ic('arrow')}Перенесено</div><div class="v">${fmtN(st.moved)}</div><div class="s">с журналом и откатом</div></div>
   <div class="kpi"><div class="l">${ic('box')}Ещё в «Разобрать»</div><div class="v">${fmtN(st.unsorted_left)}</div><div class="s">файлов в папках разбора</div></div></div>
   <div style="margin:14px 0 2px" class="prog" title="Решено ${done} из ${all}"><i style="width:${(done/all*100).toFixed(1)}%"></i></div>
   <div class="faint" style="font-size:12px">Решено ${fmtN(done)} из ${fmtN(all)}</div>`;
  h+=`<h2>Что разобрать</h2><div class="lanes">`+LANES.map(l=>`<button class="lane" data-go="review/${l.id}"><div class="t"><span class="ni" style="padding:0;min-height:0;width:auto"><span class="dot" style="background:${l.c}"></span></span>${l.t}<span class="c">${fmtN(c[l.id]||0)}</span></div><div class="d">${l.d}</div></button>`).join('')+`</div>`;
  const conf=st.confidence||{};const ord=['95–100','80–94','60–79','< 60','нет'];
  const days=(st.per_day||[]);const yrs=(st.years||[]).filter(y=>+y[0]>=2005);
  h+=`<div class="grid2" style="margin-top:22px">
   <div class="card"><h3>Действия с файлами за 30 дней <span class="muted">переносы, карантин, откаты · ${fmtN(days.reduce((a,d)=>a+d[1],0))}</span></h3>${barChart(days,d=>{const p=d.split('-');return p[2]+'.'+p[1]})}</div>
   <div class="card"><h3>Файлы по году изменения <span class="muted">старые и новые</span></h3>${barChart(yrs,y=>"'"+String(y).slice(2),true)}</div>
   <div class="card"><h3>Уверенность нерешённых <span class="muted">после проверки кодом</span></h3>${hbars(ord.filter(k=>conf[k]).map(k=>[k==='нет'?'без оценки':k+'%',conf[k]]))}</div>
   <div class="card"><h3>Диски <span class="muted">файлов</span></h3>${hbars((st.drives||[]).slice(0,8))}</div></div>
   <div class="grid2" style="margin-top:12px">
   <div class="card"><h3>${ic('image')}Фото по времени съёмки</h3><div class="muted">Групп одного события: <b>${fmtN(st.photo_groups)}</b>. Фото, которые модель отнесла не туда, куда остальные этого часа: <b>${fmtN(st.photo_dissent)}</b>.</div><button class="btn sm" style="margin-top:10px" data-go="photos">Открыть фото</button></div>
   <div class="card"><h3>${ic('spark')}Уроки из ваших правок</h3><div class="muted">Правил, которые ИИ вывел из ваших ручных исправлений: <b>${fmtN(st.lessons_total??st.lessons)}</b>, включено <b>${fmtN(st.lessons)}</b>. Неверные можно выключить по одному.</div><button class="btn sm" style="margin-top:10px" data-go="lessons">Открыть уроки</button></div></div>`;
  return h;
}
function barChart(data,label,allLabels){
  if(!data.length)return '<div class="faint">нет данных</div>';
  const max=Math.max(1,...data.map(d=>+d[1]||0));
  const bars=data.map(d=>{const v=+d[1]||0;return `<div class="cb" data-tip="${esc(label(d[0]))}: ${fmtN(v)}"><i class="${v?'':'z'}" style="height:${v?Math.max(2,v/max*100).toFixed(1)+'%':''}"></i></div>`}).join('');
  const ax=allLabels&&data.length<=24?`<div class="cax all">${data.map(d=>`<span>${esc(label(d[0]))}</span>`).join('')}</div>`:`<div class="cax"><span>${esc(label(data[0][0]))}</span><span>${esc(label(data[data.length-1][0]))}</span></div>`;
  return `<div class="chart"><span class="cmax">макс. ${fmtN(max)}</span><div class="cbars" role="img" aria-label="столбцы: ${data.length}">${bars}</div>${ax}</div>`;
}
function hbars(rows){
  if(!rows.length)return '<div class="faint">нет данных</div>';
  const max=Math.max(1,...rows.map(r=>+r[1]||0));
  return `<div class="hbars">${rows.map(r=>`<div class="hb" data-tip="${esc(r[0])}: ${fmtN(r[1])}"><span class="hl">${esc(r[0]||'—')}</span><span class="ht"><i style="width:${(r[1]/max*100).toFixed(1)}%"></i></span><b>${fmtN(r[1])}</b></div>`).join('')}</div>`;
}

/* ---------- Разбор ---------- */
function v_review(){
  if(S.rvSrc){S._list=[];return s25Review()}  // 2.5.0: «Разбор» хранилища (ai25.js)
  const c=counts();const L=LANE[S.lane]||LANES[0];
  const a=laneItems();S._list=a;
  const np=parked().length;
  let h=`<div class="top"><div><h1>Разбор</h1></div><div class="sp"></div>
   <button class="btn ghost sm hide-m" data-a="help">${ic('key')}Клавиши</button></div>
   <div class="tabs" role="tablist">${LANES.map(l=>`<button class="tab ${l.id===S.lane?'on':''}" role="tab" data-go="review/${l.id}">${l.t}<span class="n">${fmtN(c[l.id]||0)}</span></button>`).join('')}${np||S.lane==='parked'?`<button class="tab ${S.lane==='parked'?'on':''}" role="tab" data-go="review/parked">${PARK.t}<span class="n">${fmtN(np)}</span></button>`:''}</div>
   <div class="tools">${s25SrcSelect()}<div class="search">${ic('search')}<input class="inp" id="flt" placeholder="Найти по имени или папке" value="${esc(S.filter)}"></div>
    <select class="inp" id="sort" style="width:auto;height:32px" aria-label="Сортировка">${[['pct_desc','Сначала уверенные'],['pct','Сначала сомнительные'],['folder','По предложенной папке'],['name','По имени'],['date','Новые файлы']].map(o=>`<option value="${o[0]}" ${S.sort===o[0]?'selected':''}>${o[1]}</option>`).join('')}</select>
    <select class="inp" id="grp" style="width:auto;height:32px" aria-label="Группировка" title="Группировать файлы">${Object.entries(GRP).map(([k,v])=>`<option value="${k}" ${S.grp===k?'selected':''}>${v}</option>`).join('')}</select>
    <button class="btn sm ghost" data-a="selAll">Выбрать все</button>
    ${S.lane==='sure'&&a.length?`<button class="btn sm pri" data-a="moveSure">${ic('bolt')}${MV().sure}</button>`:''}</div>
   <div class="lanehint">${esc(L.d)}</div>`;
  if(S.loading)return h+'<div class="skel"></div>'.repeat(6);
  if(!a.length)return h+`<div class="empty"><div class="e">✨</div><b>${S.filter?'Ничего не нашлось':'Здесь пусто'}</b><div>${S.filter?'Попробуйте другое слово.':'Все файлы этой группы решены. Загляните в соседние вкладки.'}</div></div>`;
  const gn={};if(S.grp!=='none')a.forEach(x=>{const k=gkey(x);gn[k]=(gn[k]||0)+1});
  let prev=null,rows='';
  a.slice(0,S.limit).forEach((it,i)=>{
    if(S.grp!=='none'){const k=gkey(it);if(k!==prev){prev=k;const n=gn[k];
      rows+=`<div class="lgh" data-gk="${esc(k)}"><div class="t">${ic('folder')}${k?crumbs(k,false,true):'<span class="faint">папка не выбрана</span>'}</div><span class="muted">${plural(n,'файл','файла','файлов')}</span>
       <button class="btn sm ghost" data-a="gSel">Выбрать</button>${S.lane!=='parked'?`<button class="btn sm" data-a="gAccept">${ic('check')}Принять все ${n}</button>`:''}</div>`}}
    rows+=rowHTML(it,i)});
  h+=`<div class="list ${S.sel.size?'selecting':''}" id="list">${rows}</div>`;
  if(a.length>S.limit)h+=`<button class="btn more" data-a="moreRows">Показать ещё ${fmtN(Math.min(150,a.length-S.limit))} из ${fmtN(a.length-S.limit)}</button>`;
  return h;
}
function rowHTML(it,i){
  const p=prop(it);const cur=curPath(it);
  return `<div class="row ${S.sel.has(it.key)?'sel':''} ${i===S.focus?'focus':''} ${S.peek===it.key?'open':''}" data-k="${esc(it.key)}" data-i="${i}">
   <button class="cbx" data-a="sel" aria-label="Выбрать">${ic('check')}</button>${ficon(it)}
   <div class="rm" data-a="open"><div class="rold" title="${esc(cur)}">${esc(it.name)} <span class="arrow">·</span> ${esc(cur)}</div>
    <div class="rnew">${nameHTML(p.name)}</div>
    <div class="rfold">${ic('folder')}${crumbs(p.folder,p.isNew)}</div>
    <div class="rchips">${it.failed?`<span class="chip bad" title="${esc(it.failed.note)}">Не перенесено: ${esc(it.failed.note.slice(0,80))}</span>`:''}${it._parked?`<span class="chip">${it._parked==='leave'?'Оставлен как есть':'Отложен'}</span>`:''}${it.named?'<span class="chip ok" title="Файл уже переименован, папка ещё не выбрана">Имя принято · место под вопросом</span>':''}${it._edited?'<span class="chip fix">Ваша правка</span>':''}${it._choice&&it._choice!==it.rec?`<span class="chip">${esc(MODELS[it._choice]||it._choice)}</span>`:''}${chips(qOf(it))}</div></div>
   ${ring(p.pct)}
   <div class="ract"><button class="ib ok" data-a="accept" title="${MV().acc} (Enter)">${ic('check')}<span>Принять</span></button><button class="ib" data-a="edit" title="Изменить имя или папку (E)">${ic('edit')}<span>Изменить</span></button>${it._parked?`<button class="ib" data-a="unpark" title="Вернуть в разбор">${ic('undo')}<span>Вернуть</span></button>`:`<button class="ib" data-a="defer" title="Отложить (S)">${ic('clock')}<span>Позже</span></button>`}<button class="ib del" data-a="del" title="Удалить: файл уйдёт в карантин, вернуть можно из журнала (Q)">${ic('trash')}<span>Удалить</span></button><button class="ib" data-a="menu" title="Ещё действия" aria-label="Ещё">${ic('more')}</button></div></div>`;
}

/* ---------- Фото ---------- */
// 2.4 А: разрыв – любое число минут; группы можно соединять, перетаскивать файлы и группы (свой механизм на pointer events,
// без нативного drag), выделять рамкой и кликами с Ctrl/Shift, задавать место и код мероприятия; режим «Хранилище фото».
const gapText=m=>{m=Math.round(+m)||0;const d=Math.floor(m/1440),h=Math.floor(m%1440/60),n=m%60;return [d?d+' сут':'',h?h+' ч':'',n||!m?n+' мин':''].filter(Boolean).join(' ')};
function gapCtl(){const v=+S.settings.photo_gap_min||90;
  const q=[[30,'30 мин'],[60,'1 ч'],[90,'1,5 ч'],[180,'3 ч'],[360,'6 ч'],[720,'12 ч'],[1440,'1 сут'],[2880,'2 сут'],[4320,'3 сут']];
  return `<div class="gapctl"><label for="gapIn">Разрыв между снимками одного события</label><input class="inp" type="number" id="gapIn" min="1" max="43200" step="1" value="${v}" inputmode="numeric" aria-label="Разрыв в минутах"><span>мин</span><button class="btn sm" data-a="gapApply">Пересчитать</button><span class="faint" id="gapTxt">${esc(gapText(v))}</span><span class="gq">${q.map(x=>`<button class="chip ${x[0]===v?'on':''}" data-a="gapQuick" data-v="${x[0]}">${x[1]}</button>`).join('')}</span></div>`}
const liveMem=g=>g.members.filter(m=>S.byKey.has(m.key)&&!S.byKey.get(m.key)._done&&!S.byKey.get(m.key)._parked);
const visKeys=g=>g?liveMem(g).map(m=>m.key):[];
function visGroups(){return (S.groups||[]).filter(g=>liveMem(g).length)}
function projChip(g){const P=S.projects||[];if(!P.length)return '';
  const cur=g.project||'',sug=!cur&&g.project_suggested?P.find(p=>p.id===g.project_suggested):null;
  return `<span class="pproj" style="display:inline-flex;gap:6px;align-items:center;flex-wrap:wrap"><select class="inp" data-pgproj="${esc(g.id)}" aria-label="Проект группы" title="Проект задаёт папку фото группы" style="height:28px;max-width:200px">${cur?'':'<option value="">проект не выбран</option>'}${P.map(p=>`<option value="${esc(p.id)}" ${p.id===cur?'selected':''}>${esc(p.name)}</option>`).join('')}</select>${sug?`<button class="btn sm" data-a="pgProjOk" data-p="${esc(sug.id)}" title="Модель предлагает этот проект по снимкам группы">Утвердить: ${esc(sug.name)}</button>`:''}</span>`}
function evTitle(g){if(g.title)return g.title;const f=g.place||g.winner_folder||'';
  const seg=f.split('/').filter(Boolean).reverse().find(s=>!/^(19|20)\d{2}$/.test(s)&&!/^(Фото|Фотографии|Photo)$/i.test(s));
  return seg?seg.replace(/^\d{4}-\d{2}-\d{2}[_ ]+/,'').replace(/-/g,' '):''}
function v_photos(){
  const photos=live().filter(i=>i.step==='photo');
  const store=S.photoMode==='store';
  let h=`<div class="top"><div><h1>Фото</h1><p class="sub">${store?'Хранилище фото: папки «ГГГГ-ММ-ДД_КОД_Название» с файлами по стандарту имён. Сначала сухой запуск – он ничего не меняет.':'Снимки одного события – одна группа. Группа собирается по времени съёмки (EXIF или имя камеры), из любых папок и с любых телефонов. Группы можно поправить руками – правки хранятся отдельно и переживают пересчёт.'}</p></div><div class="sp"></div>
   <div class="seg" role="tablist" aria-label="Режим">${[['groups','Группы'],['store','Хранилище фото']].map(o=>`<button class="${(S.photoMode||'groups')===o[0]?'on':''}" data-a="phMode" data-v="${o[0]}" role="tab">${o[1]}</button>`).join('')}</div>
   <button class="btn ghost sm hide-m" data-a="help">${ic('key')}Клавиши</button></div>`;
  if(!S.groups)return h+'<div class="skel" style="height:180px"></div>';
  if(store)return `<div id="photoView">${h}${v_pstore()}</div>`;
  h+=gapCtl();
  h+=`<div class="legend"><span><i style="background:rgba(0,0,0,.45)">✓</i>папка как у остальных фото события</span><span><i style="background:#c47f00">!</i>модель отнесла к другому событию</span><span><i style="background:var(--fix)">↺</i>уже переложено в папку большинства</span><span><i style="background:var(--good);border-radius:6px;width:auto;padding:0 4px">имя ✓</i>имя принято, место под вопросом</span></div>
   <p class="faint" style="font-size:12.5px;margin:6px 0">Выделение: зажмите кнопку мыши на пустом месте и проведите рамкой по миниатюрам; Ctrl – добавить к выбранным, Shift – от прежнего клика до этого. Перенос: возьмите миниатюру (или выбранные) либо значок ⋮⋮ группы и бросьте в другую группу или в «Новая группа». На телефоне – отметьте снимки и нажмите «В группу…».</p>
   <div class="pnew" data-newgroup>${ic('plus')} Новая группа – бросьте сюда файлы или целую группу</div>`;
  const vgAll=visGroups(),lim=S.pgLimit||25,vg=vgAll.slice(0,lim);
  const inGroup=new Set();let gh='';const order=[];
  vgAll.forEach(g=>liveMem(g).forEach(m=>inGroup.add(m.key)));
  for(const g of vg){
    const mem=liveMem(g);mem.forEach(m=>inGroup.add(m.key));
    const gi=vgAll.indexOf(g),prev=vgAll[gi-1],next=vgAll[gi+1];
    const dis=mem.filter(m=>!m.agree&&!m.fixed).length,fixd=mem.filter(m=>m.fixed).length,named=mem.filter(m=>S.byKey.get(m.key).named).length;
    const d=new Date((g.start||'').replace(' ','T'));const ds=!g.start?'Без времени съёмки':isNaN(d)?g.start:d.toLocaleDateString('ru-RU',{day:'numeric',month:'long',year:'numeric'});
    const tm=!g.start?'':g.end&&g.end.length>5?', '+esc(g.start.slice(11))+' – '+esc(g.end):g.start.slice(11)===g.end?', в '+esc(g.end):', '+esc(g.start.slice(11))+'–'+esc(g.end);
    const open=S.pgOpen[g.id];const nsel=mem.filter(m=>S.sel.has(m.key)).length;
    const nbr=x=>x?(x.start?new Date(x.start.replace(' ','T')).toLocaleDateString('ru-RU',{day:'numeric',month:'short'}):'без времени')+', '+liveMem(x).length+' фото':'';
    gh+=`<div class="pgroup ${g.manual?'man':''}" data-g="${esc(g.id)}"><div class="pgh"><button class="pgrip" title="Перетащите всю группу в другую группу" aria-label="Перетащить группу">⋮⋮</button><div class="t"><b>${esc(ds)}${tm}</b> <span class="muted">· ${mem.length} фото${named?` · имён принято ${named}`:''}${nsel?` · выбрано ${nsel}`:''}</span>
      <div class="pplace">${ic('pin')}<span class="muted">Место:</span> ${crumbs(g.winner_folder)}${g.place?'':(g.mixed?' <span class="chip warn">смешанная – решите сами</span>':` <span class="faint">· ${g.share}% снимков</span>`)}
       ${g.manual?`<span class="chip" title="Группа правилась руками и не меняется при пересчёте">${g.merged?'объединена':'закреплена вручную'}</span>`:''}${g.code?`<span class="chip ok" title="Код мероприятия">${esc(g.code)}</span>`:''}${projChip(g)}</div>
      ${dis?`<div style="font-size:13px;color:var(--warn);margin-top:2px">${dis} фото модель отнесла к другому событию</div>`:''}${fixd?`<div style="font-size:13px;color:var(--fix);margin-top:2px">${fixd} фото уже переложены в папку большинства – проверьте</div>`:''}</div></div>
      <div class="pact">
      ${prev?`<button class="btn sm" data-a="pgJoinPrev" title="Присоединить к предыдущей группе: ${esc(nbr(prev))}">↑ К предыдущей</button>`:''}${next?`<button class="btn sm" data-a="pgJoinNext" title="Присоединить к следующей группе: ${esc(nbr(next))}">К следующей ↓</button>`:''}
      <button class="btn sm" data-a="pgSelAll">${ic('check')}${nsel===mem.length?'Снять выделение':'Выделить всю группу'}</button>
      <button class="btn sm" data-a="pgPlace" title="Папка для всех файлов группы: поиск по существующим или своя">${ic('folder')}Место…</button>
      ${g.manual?`<button class="btn sm ghost" data-a="pgRelease" title="Снять ручную правку: группа снова собирается по времени">Вернуть автоматически</button>`:''}
      <button class="btn sm ghost" data-a="pgToggle" aria-expanded="${!!open}">${open?'Скрыть имена':'Показать имена'}</button>
      ${dis?`<button class="btn sm" data-a="pgAlign">Как остальные (${dis})</button>`:''}
      ${named<mem.length?`<button class="btn sm" data-a="pgNames" title="Переименовать фото на месте, а папку выбрать позже">${ic('text')}Принять только имена</button>`:''}
      <button class="btn sm" data-a="pgDel" title="Все фото группы – в карантин, вернуть можно из журнала">${ic('trash')}Удалить группу</button>
      <button class="btn sm pri" data-a="pgAccept">${ic('check')}Принять группу</button></div>
      <div class="thumbs">${mem.slice(0,(S.pgAll||{})[g.id]?mem.length:60).map(m=>{const it=S.byKey.get(m.key);const cls=m.fixed?'fixd':m.agree?'agr':'dis';const i=order.length;order.push(it);const p=prop(it);
        return `<div class="th ${cls} ${it.named?'named':''} ${it.failed?'dis':''}" data-k="${esc(m.key)}" data-i="${i}" data-a="open" title="${esc(m.time)}\n${esc(p.name)}\n→ ${esc(p.folder)}${it.photo_desc&&it.photo_desc.seen?'\nВидно: '+esc(it.photo_desc.seen):''}${it.failed?'\nНе перенесено: '+esc(it.failed.note):''}"><img draggable="false" loading="lazy" alt="" src="/api/thumb?key=${encodeURIComponent(m.key)}" onerror="this.style.opacity=0"><button class="cbx" data-a="sel" aria-label="Выбрать">${ic('check')}</button><button class="del" data-a="del" title="Удалить это фото (в карантин)" aria-label="Удалить фото">${ic('trash')}</button><span class="flag">${m.fixed?'↺':m.agree?'✓':'!'}</span><span class="tb">${esc(m.time.slice(11,16))}</span></div>`}).join('')}${mem.length>60&&!(S.pgAll||{})[g.id]?`<button class="btn sm ghost" data-a="pgAll" style="align-self:center">Показать все ${mem.length} (сейчас 60)</button>`:''}</div>
      ${open?`<div class="pnames">${mem.map(m=>{const it=S.byKey.get(m.key);const p=prop(it);return `<div><span class="faint">${esc(m.time.slice(11,16))}</span><span class="rnew">${nameHTML(p.name)}<span class="faint" style="display:block">${it.named?'имя принято · ':''}${esc(p.folder)}</span>${it.photo_desc&&it.photo_desc.seen?`<span class="faint" style="display:block;font-size:12.5px">Видно: ${esc(it.photo_desc.seen)}</span>`:''}</span><button class="btn sm ghost" data-a="pgEdit" data-k="${esc(m.key)}">${ic('edit')}</button></div>`}).join('')}</div>`:''}</div>`;
  }
  h+=gh||'<div class="muted" style="margin:8px 0 16px">Групп по времени съёмки нет.</div>';
  if(vgAll.length>lim)h+=`<div style="margin:8px 0 16px"><button class="btn" data-a="pgMoreGroups">Показать ещё групп: ${vgAll.length-lim} из ${vgAll.length}</button></div>`;
  const rest=photos.filter(p=>!inGroup.has(p.key));
  const off=order.length;
  if(rest.length)h+=`<h2>Без группы по времени <span class="muted" style="font-weight:400">${rest.length}</span></h2><p class="sub">Время съёмки неизвестно (скриншоты, фото из Telegram) или снимок один в своём событии. Любой из них можно бросить в группу.</p><div class="list ${S.sel.size?'selecting':''}" id="list">${rest.slice(0,S.limit).map((it,i)=>rowHTML(it,off+i)).join('')}</div>`;
  S._list=order.concat(rest);
  return `<div id="photoView" class="${S.sel.size?'selecting':''}">${h}</div>`;
}

/* ---------- Повторы ---------- */
// 2.4 А: правила «какой оставить» считает сервер (dupe_rules.py) – одно место для окна и тестов; фильтры, сортировка,
// сравнение рядом, подсветка отличий, «оставить по правилу» для группы и для всех групп на странице, «удалить всю группу».
const DRULES={hint:'Подсказка Архивариуса',big:'Самый большой файл',res:'Лучшее разрешение',old:'Самый старый',new:'Самый новый',long:'Самое длинное имя',short:'Самое короткое имя',main:'Лежит в «основной» папке',sorted:'Лежит в разобранной папке',shortpath:'Самый короткий путь'};
const DSORT={hint:'Как нашёл Архивариус',save:'Больше экономия места',size:'Крупнее файлы',copies:'Больше копий',folder:'Папка А→Я'};
const dupeLeft=g=>g.files.filter(f=>!S.dupeGone.has(f.key)&&!(S.byKey.get(f.key)||{})._done);
const dupeGroups=()=>(S.dupes||[]).filter(g=>dupeLeft(g).length>=2);
const dq=()=>S.dq||(S.dq={text:'',copies:2,size:0,sort:'hint'});
function dupeFiltered(){const q=dq(),t=q.text.trim().toLowerCase().replace(/ё/g,'е');
  let gs=dupeGroups().filter(g=>{const l=dupeLeft(g);if(l.length<q.copies)return false;if(q.size&&Math.max(...l.map(f=>+f.size||0))<q.size)return false;
    return !t||l.some(f=>(f.name+' '+curPath(f)).toLowerCase().replace(/ё/g,'е').includes(t))});
  const save=g=>dupeLeft(g).filter(f=>f.key!==g._keep).reduce((a,f)=>a+(+f.size||0),0);
  const big=g=>Math.max(...dupeLeft(g).map(f=>+f.size||0));
  if(q.sort==='save')gs=gs.slice().sort((a,b)=>save(b)-save(a));
  else if(q.sort==='size')gs=gs.slice().sort((a,b)=>big(b)-big(a));
  else if(q.sort==='copies')gs=gs.slice().sort((a,b)=>dupeLeft(b).length-dupeLeft(a).length);
  else if(q.sort==='folder')gs=gs.slice().sort((a,b)=>curPath(dupeLeft(a)[0]).localeCompare(curPath(dupeLeft(b)[0]),'ru'));
  return gs}
async function applyDupeRule(force,scope){ // scope – группы, к которым применить (по умолчанию все); возвращает число групп, где выбор человека сохранён
  if(!S.dupes)return 0;let kept=0;const gs=scope||S.dupes;
  let picks=null;if(S.dupeRule!=='hint'){const r=await api('/api/app/dupes/pick',{rule:S.dupeRule,main:S.settings.dupe_main_folder||''});if(!r||!r.ok){toast('Правило не применилось: '+((r&&r.error)||''),'bad');return 0}picks=r.picks}
  for(const g of gs){if(g._manual&&!force){kept++;continue}
    g._keep=picks&&picks[String(g.group)]?picks[String(g.group)]:g.keep;g._manual=false}
  return kept}
function dupeFileHTML(g,f){const gone=S.dupeGone.has(f.key)||(S.byKey.get(f.key)||{})._done;const it={key:f.key,name:f.name,step:/\.(jpe?g|png|heic|webp|gif)$/i.test(f.name)?'photo':''};const keep=g._keep===f.key;const df=g.diff||{};
  const res=f.w&&f.h?`${f.w}×${f.h}`:'';const cmp=(g._cmp||[]).includes(f.key);
  return `<div class="dfile ${keep?'keep':''} ${gone?'gone':''}" data-k="${esc(f.key)}"><label class="cmpbox" title="Отметить для сравнения (две штуки)"><input type="checkbox" data-a="dupeCmp" ${cmp?'checked':''}></label><span data-a="dupeView" title="Рассмотреть">${ficon(it)}</span><div class="t"><div><b class="${df.name?'dif':''}" style="word-break:break-word">${esc(f.name)}</b></div><div class="p">${esc(curPath(f))}</div><div class="faint"><span class="${df.size?'dif':''}">${fmtSize(f.size)}</span> · <span class="${df.modified?'dif':''}">${esc((f.modified||'').slice(0,10))||'дата?'}</span>${res?` · <span class="${df.res?'dif':''}">${res}</span>`:''}</div></div>
   <div class="op">${gone?'<span class="chip">убран</span>':`<button class="radio ${keep?'on':''}" data-a="dupeKeep" data-k="${esc(f.key)}" aria-pressed="${keep}">${keep?'Оставить':'Оставить этот'}</button>${keep?'':'<span class="chip warn">→ в карантин</span>'}`}
   <button class="btn sm ghost" data-a="dupeView">${ic('eye')}Рассмотреть</button></div></div>`}
function v_dupes(){
  let h=`<div class="top"><div><h1>Повторы</h1><p class="sub">Похожие фото (по виду картинки и времени). В каждой группе остаётся один файл – выберите его сами или правилом, остальные уходят в карантин: не удаляются и возвращаются из журнала. Отличающиеся размер, дата и разрешение подсвечены.</p></div></div>`;
  if(!S.dupes)return h+'<div class="skel" style="height:120px"></div>';
  const all=dupeGroups();
  if(!all.length)return h+'<div class="empty"><div class="e">🧹</div><b>Повторов не найдено</b></div>';
  const q=dq();const fl=dupeFiltered();const page=fl.slice(0,S.dupeLimit||60);
  const extra=g=>dupeLeft(g).filter(f=>f.key!==g._keep).length;
  const nExtra=page.reduce((a,g)=>a+extra(g),0);
  h+=`<div class="tools dtools"><span class="muted">Правило:</span><select class="inp" id="drule" style="width:auto;height:32px">${Object.entries(DRULES).map(([k,v])=>`<option value="${k}" ${S.dupeRule===k?'selected':''}>${v}</option>`).join('')}</select>
    ${S.dupeRule==='main'?`<input class="inp" id="dmain" style="width:260px;height:32px" placeholder="Основная папка, например Основной архив/Фото" value="${esc(S.settings.dupe_main_folder||'')}" title="Файл из этой папки (или внутри неё) остаётся">`:''}
    <button class="btn sm" data-a="dupeRuleAll" title="Выбрать файл по правилу в каждой группе, ничего не удаляя">Применить ко всем группам на странице (${page.length})</button>
    <span class="faint" style="font-size:12px">ваш выбор в группе «Применить» не трогает; «Выбрать заново» – перезапишет</span><span style="flex:1"></span>
    <button class="btn sm" data-a="dupeRuleForce" title="Перезаписать и ваш выбор в группах на странице">Выбрать заново по правилу</button>
    <button class="btn sm" data-a="dupeAll">${ic('box')}Убрать лишние в группах на странице (${nExtra})</button></div>
   <div class="tools dtools"><input class="inp" id="dtext" style="width:220px;height:32px" placeholder="Фильтр: имя или папка" value="${esc(q.text)}">
    <label class="faint">Копий не меньше <select class="inp" id="dcop" style="width:auto;height:32px">${[2,3,4,5].map(n=>`<option ${q.copies===n?'selected':''}>${n}</option>`).join('')}</select></label>
    <label class="faint">Файл не меньше <select class="inp" id="dsiz" style="width:auto;height:32px">${[[0,'любой'],[100e3,'100 КБ'],[1e6,'1 МБ'],[5e6,'5 МБ'],[20e6,'20 МБ']].map(o=>`<option value="${o[0]}" ${q.size===o[0]?'selected':''}>${o[1]}</option>`).join('')}</select></label>
    <label class="faint">Порядок <select class="inp" id="dsort" style="width:auto;height:32px">${Object.entries(DSORT).map(([k,v])=>`<option value="${k}" ${q.sort===k?'selected':''}>${v}</option>`).join('')}</select></label>
    <span class="faint">Групп: ${fl.length}${fl.length!==all.length?' из '+all.length:''}</span></div>`;
  if(!fl.length)return h+'<div class="empty"><div class="e">🔎</div>По фильтру групп нет.</div>';
  h+=page.map(g=>{const left=dupeLeft(g);const out=extra(g);const sv=left.filter(f=>f.key!==g._keep).reduce((a,f)=>a+(+f.size||0),0);const nc=(g._cmp||[]).filter(k=>left.some(f=>f.key===k)).length;
   return `<div class="dgroup" data-g="${esc(g.group)}"><div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap"><b>${plural(left.length,'файл','файла','файлов')}</b><span class="muted" style="font-size:12.5px">подсказка: ${esc(g.why)}${g._manual?' · выбрано вами':''} · лишние ${fmtSize(sv)}</span><span style="flex:1"></span>
    <button class="btn sm" data-a="dupeCompare" ${left.length>=2?'':'disabled'} title="Две отмеченные галочкой (или первые две) рядом">Сравнить${nc===2?' отмеченные':''}</button>
    <button class="btn sm" data-a="dupeRuleOne" title="Оставить файл по правилу «${esc(DRULES[S.dupeRule])}»">Оставить по правилу</button>
    <button class="btn sm" data-a="dupeOne" ${out?'':'disabled'}>Лишние – в карантин (${out})</button>
    <button class="btn sm danger" data-a="dupeWhole" title="В карантин все файлы группы, не останется ни одного">Удалить всю группу</button></div>
   <div class="dfiles">${g.files.map(f=>dupeFileHTML(g,f)).join('')}</div></div>`}).join('');
  if(fl.length>page.length)h+=`<div style="text-align:center;margin:12px"><button class="btn" data-a="dupeMore">Показать ещё (${fl.length-page.length})</button></div>`;
  return h;
}
function dupeImg(f,big){return /\.(jpe?g|png|heic|webp|gif)$/i.test(f.name)?`<img class="bigprev" draggable="false" alt="" title="Нажмите, чтобы увеличить" onclick="this.classList.toggle('zoom')" src="/api/thumb?key=${encodeURIComponent(f.key)}${big?'&big=1':''}">`:''}
function dupeFull(el,key){ // превью показывается сразу из уже загруженной миниатюры, затем подменяется крупным кадром
  if(!el)return;const im=new Image();im.onload=()=>{if(el.isConnected)el.src=im.src};im.src='/api/thumb?key='+encodeURIComponent(key)+'&big=1'}
function dupeView(f){
  const isImg=/\.(jpe?g|png|heic|webp|gif)$/i.test(f.name);const drv=f.id&&!/^sbx|^sandbox/.test(f.id);
  openModal(`<div class="dlg" style="max-width:760px"><div class="dh"><b style="word-break:break-word">${esc(f.name)}</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   ${isImg?dupeImg(f,false):'<div id="dvText"><div class="skel" style="height:160px"></div></div>'}
   <div class="where" style="margin-top:10px"><div><b>Где лежит:</b> ${esc(curPath(f))}</div><div>${fmtSize(f.size)}${f.w?` · ${f.w}×${f.h}`:''} · изменён ${esc((f.modified||'').slice(0,10))}</div></div></div>
   <div class="df"><button class="btn" data-a="openFile" data-k="${esc(f.key)}" data-id="${esc(f.id||'')}" title="В программе по умолчанию на этом компьютере">${ic('eye')}Открыть файл</button>${LOCALWIN?`<button class="btn ghost" data-a="revealFile" data-k="${esc(f.key)}">${ic('folder')}Показать в папке</button>`:''}${drv?`<button class="btn ghost" data-a="openDrive" data-k="${esc(f.key)}" data-id="${esc(f.id)}" title="В браузере по умолчанию">${ic('link')}На Google Диске</button>`:''}<span class="sp"></span><button class="btn" data-a="closeModal">Закрыть</button></div></div>`);
  if(isImg)dupeFull($('.bigprev'),f.key);
  else api('/api/preview?key='+encodeURIComponent(f.key)).then(d=>{const e=$('#dvText');if(e)e.innerHTML=d&&d.text?`<div class="prev">${esc(d.text)}</div>`:'<div class="faint">Текста нет.</div>'});
}
function dupeCompare(g,ks){ // два файла рядом, отличающееся подсвечено
  const fs=ks.map(k=>g.files.find(f=>f.key===k)).filter(Boolean);if(fs.length<2){toast('Нужно два файла','warn');return}
  const [a,b]=fs;const rows=[['Имя',f=>esc(f.name),a.name!==b.name],['Папка',f=>esc(curPath(f)),curPath(a)!==curPath(b)],['Размер',f=>fmtSize(f.size)+' ('+fmtN(f.size)+' Б)',a.size!==b.size],
    ['Изменён',f=>esc((f.modified||'').slice(0,19).replace('T',' '))||'—',(a.modified||'')!==(b.modified||'')],['Разрешение',f=>f.w?`${f.w}×${f.h}`:'—',(a.w*a.h)!==(b.w*b.h)]];
  openModal(`<div class="dlg" style="max-width:1000px"><div class="dh"><b>Сравнение рядом</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db"><div class="cmp">${fs.map(f=>`<div data-k="${esc(f.key)}">${dupeImg(f,false)||'<div class="faint">Не картинка – превью нет.</div>'}<div style="text-align:center;margin-top:8px"><button class="radio ${g._keep===f.key?'on':''}" data-a="dupeKeepCmp" data-g="${esc(g.group)}" data-k="${esc(f.key)}">${g._keep===f.key?'Оставить':'Оставить этот'}</button></div></div>`).join('')}</div>
   <table class="cmpt"><tbody>${rows.map(r=>`<tr class="${r[2]?'d':''}"><th>${r[0]}</th><td>${r[1](a)}</td><td>${r[1](b)}</td></tr>`).join('')}</tbody></table><p class="faint" style="font-size:12.5px">Жёлтым подсвечено то, что различается. Этот экран ничего не меняет, пока вы не нажмёте «Оставить этот» и затем «Лишние – в карантин».</p></div>
   <div class="df"><span class="sp"></span><button class="btn" data-a="closeModal">Закрыть</button></div></div>`);
  $$('.cmp img').forEach((im,i)=>dupeFull(im,fs[i].key));
}
function fmtSize(b){b=+b||0;return b>1e6?(b/1e6).toFixed(1)+' МБ':b>1e3?Math.round(b/1e3)+' КБ':b+' Б'}

/* ---------- Загрузки ---------- */
const RUNNING=st=>!/готово|ошибка|остановлено/.test(st||'');
async function loadInbox(){const d=await api('/api/app/inbox');S.inbox=d;if(S.view==='inbox')softRender();
  clearTimeout(S._inT);
  if(d&&d.batches&&d.batches.some(b=>b.job&&RUNNING(b.job.state)))S._inT=setTimeout(()=>{if(S.view==='inbox')loadInbox()},3000)}
function pvProp(r){const p=Object.assign({},r.proposal||{});if(r.q){p.name=r.q.name||p.name;if(r.q.folder_fix)p.folder=r.q.folder_fix;if(r.q.pct!=null)p.pct=r.q.pct}return p}
function v_inbox(){
  const root=(S.inbox&&S.inbox.root)||S.settings.inbox_folder||'';
  let h=`<div class="top"><div><h1>Загрузки</h1><p class="sub">Перетащите файлы в любое место окна – они лягут на Диск в «${esc(root.split('/').slice(-1)[0]||'Загрузки')}», потом ИИ предложит имя и папку. С телефона – кнопка «Загрузить».</p></div></div>
   <div class="dz" data-a="pick">${ic('upload')}<b>Перетащите файлы сюда или нажмите, чтобы выбрать</b><span>Можно сразу пачку из «Загрузок». Папка: ${esc(root)}</span></div>
   ${sortCard()}`;
  if(S.uploads.length)h+=`<div class="card" style="margin-top:12px">${S.uploads.map(u=>`<div class="upl"><span style="min-width:0;flex:2;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(u.name)}</span><span class="bar"><i style="width:${u.p}%"></i></span><span class="faint" style="width:70px;text-align:right">${u.err?'<span style="color:var(--bad)">ошибка</span>':u.p>=100?'готово':u.p+'%'}</span></div>`).join('')}</div>`;
  if(!S.inbox)return h+'<div class="skel" style="height:120px;margin-top:12px"></div>';
  if(S.inbox.error)return h+`<div class="card" style="margin-top:12px">Не удалось прочитать папку загрузок: ${esc(S.inbox.error)}</div>`;
  const hid=S.inbox.hidden||0;
  if(S.inbox.batches.length||hid)h+=`<div class="tools" style="margin-top:12px"><span class="muted" style="font-size:13px">«Убрать из разбора» снимает файл или папку с разбора, файлы остаются на месте. «Удалить» – файл в карантин, вернуть можно из журнала.</span><span class="sp" style="flex:1"></span>
    ${hid?`<button class="btn sm ghost" data-a="ibShow">Показать скрытые (${hid})</button>`:''}${S.inbox.batches.length?`<button class="btn sm" data-a="ibClearAll">${ic('x')}Очистить список</button>`:''}</div>`;
  if(!S.inbox.batches.length)return h+'<div class="empty"><div class="e">📥</div>Загрузок пока нет.</div>';
  for(const b of S.inbox.batches){
    const job=b.job;const its=b.items||[];const run=job&&RUNNING(job.state);
    const left=its.filter(r=>!r.decision||r.decision.decision==='undo');
    h+=`<h2 id="ib-${esc(b.id||b.batch)}" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">${b.external||b.drive?ic('folder'):''}<span>${esc(b.batch)}</span> <span class="muted" style="font-weight:400;font-size:13px">${job&&job.created?esc(job.created)+' · ':''}${plural(job&&!b.files.length?(job.total||its.length):b.files.length,'файл','файла','файлов')}${job?' · '+esc(job.state||''):''}</span><span class="sp" style="flex:1"></span>
      ${job&&run?`<button class="btn sm" data-a="pvStop" data-job="${esc(job.id)}">Остановить</button>`:''}${job&&/остановлено|ошибка/.test(job.state||'')?`<button class="btn sm" data-a="pvResume" data-job="${esc(job.id)}">Продолжить</button>`:''}
      ${job&&!run&&left.length>1?`<button class="btn sm pri" data-a="pvAll" data-job="${esc(job.id)}">${ic('check')}${EX()?(b.external&&b.copy?'Скопировать':'Перенести'):'Принять'} все ${left.length}</button>`:''}
      ${job?((run||(b.pending&&b.pending.length))?`<button class="btn sm ghost" data-a="pvSkipAll" data-job="${esc(job.id)}" title="Неразобранные файлы остаются на месте и в разбор не попадут. Если разбор идёт – остановится после текущего файла">Убрать папку из разбора</button>`:''):(run?'':`<button class="btn sm ghost" data-a="ibHide" data-id="${esc(b.id||b.batch)}" title="Спрятать пачку из списка, файлы остаются где были">Убрать из списка</button>`)}</h2>`;
    if(run){const dn=job.done||0,tt=job.total||0;h+=`<div class="jprog"><b>ИИ разбирает: ${dn} из ${tt||'?'}</b><span class="bar"><i style="width:${tt?Math.round(dn*100/tt):3}%"></i></span></div>`}
    if(job&&job.note)h+=`<div class="faint" style="font-size:12px;margin:-4px 0 8px">${esc(job.note)}</div>`;
    if(b.external&&job.menu==='rename')h+=`<div class="where" style="margin:-2px 0 8px"><div><b>Из проводника, «Переименовать»:</b> ${esc(b.folder)}</div><div>Файлы остаются в своей папке. «Только имя» в окне «Изменить» переименует файл на месте, отмена – из «Журнала».</div></div>`;
    else if(b.external)h+=`<div class="where" style="margin:-2px 0 8px"><div><b>Откуда:</b> ${esc(b.folder)}</div><div><b>Куда:</b> ${esc(b.etalon||'архив на Google Диске')} – по дереву его папок</div><div><b>Оригиналы:</b> ${b.copy?'остаются на месте (файлы копируются)':'уходят из исходной папки (файлы переносятся)'}</div></div>`;
    else if(job)h+=`<div class="where" style="margin:-2px 0 8px"><div><b>Откуда:</b> ${esc(b.folder)}</div><div><b>Куда:</b> архив на Google Диске; файлы переносятся внутри Диска (ссылки на них сохраняются)</div></div>`;
    if(!job){h+=`<div class="card"><div class="iblist">${b.files.map(f=>`<div class="ibf">${ficon({key:'',name:f})}<span class="n" title="${esc(f)}">${esc(f)}</span><button class="ib del" data-a="ibDel" data-b="${esc(b.batch)}" data-n="${esc(f)}" title="Удалить без разбора: в карантин, вернуть можно из журнала">${ic('trash')}<span>Удалить</span></button></div>`).join('')}</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px"><button class="btn pri" data-a="analyze" data-b="${esc(b.batch)}">${ic('spark')}Разобрать (ИИ)</button>${b.files.length>1?`<button class="btn" data-a="ibDelAll" data-b="${esc(b.batch)}">${ic('trash')}Удалить все ${b.files.length}</button>`:''}</div></div>`;continue}
    if(b.pending&&b.pending.length)h+=`<div class="faint" style="font-size:12px;margin:6px 0">Ещё не разобраны (${b.pending.length}):</div><div class="list">`+b.pending.map(rel=>{const nm=rel.split('/').pop();return `<div class="row"><span class="cbx" aria-hidden="true" style="visibility:hidden"></span>${ficon({key:'',name:nm})}<div class="rm"><div class="rold" title="${esc(rel)}">${esc(nm)}</div><div class="rfold">${esc(rel)}</div></div><div class="ract"><button class="ib" data-a="pvSkip" data-job="${esc(job.id)}" data-rel="${esc(rel)}" title="Файл остаётся на месте, модель его не разбирает">${ic('x')}<span>Убрать из разбора</span></button></div></div>`}).join('')+`</div>`;
    if(!its.length&&!(b.pending&&b.pending.length)){h+=`<div class="card muted">${run?`Первые предложения появятся здесь, как только ИИ закончит первый файл. Страница обновляется сама.`:`Файлов для разбора нет${job.note?': '+esc(job.note):''}.`}</div>`;continue}
    if(run)h+=`<div class="faint" style="font-size:12px;margin-bottom:6px">Готовые можно принимать, не дожидаясь конца.</div>`;
    h+=`<div class="list">`+its.map(r=>{const p=pvProp(r);const d=r.decision;const done=d&&d.decision!=='undo';const how=d&&d.exec&&d.exec.how;
      const st=!done?'':d.exec&&d.exec.planned?['warn','Решение записано – перенос кнопкой «Перенести сейчас»']:d.exec&&d.exec.ok===false?['bad','Не выполнено: '+(d.exec.note||'')]:d.decision==='quarantine'?['ok',d.exec&&d.exec.how==='skip'?'Не берём в архив':'Удалено (в карантин)']:['ok',how==='copy'?'Скопировано':'Перенесено'];
      return `<div class="row" data-job="${esc(job.id)}" data-pk="${esc(r.pkey)}"><span class="cbx" aria-hidden="true" style="visibility:hidden"></span>${ficon({key:'',name:r.name})}
       <div class="rm"><div class="rold" title="${esc(r.src||r.rel||r.name)}">Оригинал: ${esc(r.rel||r.name)}</div><div class="rnew">${nameHTML(p.name||r.name)}</div><div class="rfold">${ic('folder')}${job.menu==='rename'&&!p.folder&&!(done&&d.exec&&d.exec.to)?'<span class="faint">остаётся в своей папке</span>':crumbs(done&&d.exec&&d.exec.to?d.exec.to.split('/').slice(0,-1).join('/'):p.folder)}</div>
       ${p.why?`<div class="faint" style="font-size:12px;margin-top:3px">${esc(p.why)}</div>`:''}${r.q&&r.q.checks.length&&!done?`<div class="rchips">${chips(r.q)}</div>`:''}${st?`<div class="rchips"><span class="chip ${st[0]}">${esc(st[1])}</span></div>`:''}</div>
       ${ring(p.pct)}<div class="ract">${done?`<button class="ib" data-a="pvUndo" title="Отменить">${ic('undo')}<span>Отменить</span></button>`:`<button class="ib ok" data-a="pvAccept" title="${EX()?'Принять и выполнить':'Принять (перенос – позже)'}">${ic('check')}<span>Принять</span></button><button class="ib" data-a="pvEdit" title="Изменить">${ic('edit')}<span>Изменить</span></button><button class="ib del" data-a="pvQuar" title="${b.external?'Не брать в архив':'Удалить: в карантин, вернуть можно из журнала'}">${ic('trash')}<span>${b.external?'Не брать':'Удалить'}</span></button>`}</div></div>`}).join('')+`</div>`;
  }
  return h;
}

/* ---------- Журнал ---------- */
function v_journal(){
  let h=`<div class="top"><div><h1>Журнал и откат</h1><p class="sub">Все действия с файлами на Диске: переносы и переименования из «Разбора» и «Фото», копии и переносы из «Загрузок» и перебора папок, карантин, ярлыки. «Отменить» возвращает файл на прежнее место с прежним именем. Ничего не удаляется: «карантин» – это папка. Отложенные файлы – в «Разбор → Отложенные».</p></div><div class="sp"></div><button class="btn" data-a="reloadJournal">${ic('history')}Обновить</button></div>`;
  h+=pendBanner();
  if(!S.journal)return h+'<div class="skel" style="height:200px"></div>';
  if(!S.journal.length)return h+'<div class="empty"><div class="e">📜</div>Журнал пуст.</div>';
  const OP={move:'перенос',rename:'переименование',quarantine:'карантин',undo:'отмена',back:'возврат на место',leave:'на место',copy:'копия в архив',shortcut:'ярлык'};
  h+=`<table class="tbl"><thead><tr><th>Когда</th><th>Действие</th><th>Было</th><th class="hide-m">Стало</th><th></th></tr></thead><tbody>`+S.journal.map(j=>`<tr><td class="faint" style="white-space:nowrap">${esc((j.ts||'').replace('T',' ').slice(0,16))}</td><td>${esc(OP[j.op]||j.op||'')}${j.src==='private'?'<div class="faint" style="font-size:11.5px">загрузки</div>':''}</td><td class="w">${esc(j.from)}</td><td class="w hide-m">${esc(j.to)}</td>
   <td>${j.latest?`<button class="btn sm ghost" data-a="jUndo" data-k="${esc(j.key)}" ${j.src==='private'?`data-job="${esc(j.job)}" data-pk="${esc(j.pkey)}"`:''}${j.src==='inbox'?`data-inbox="${esc(j.inbox_to)}"`:''}>${ic('undo')}Отменить</button>`:''}</td></tr>`).join('')+`</tbody></table>`;
  return h;
}
function pendBanner(){return S.pend&&S.pend.count?`<div class="suggest" style="margin-bottom:12px"><span class="t">${ic('clock')} Решений записано, но файлы ещё не перенесены: <b>${fmtN(S.pend.count)}</b>${EX()?'':' (настройка «Переносить сразу» выключена)'}.</span><button class="btn sm pri" data-a="execPending">Перенести сейчас</button></div>`:''}

/* ---------- Уроки ---------- */
function sortCard(){
  const et=S.sortEtalon!==null?S.sortEtalon:(S.settings.etalon||'');
  const inf=S.sortInfo;const copy=S.settings.sort_copy!==false;const onDrive=inf&&inf.on_drive&&!et;
  const where=!inf||!S.sortPath?'':!inf.exists?`<div class="where" style="color:var(--bad)">Папка не найдена: ${esc(S.sortPath)}</div>`
   :`<div class="where"><div><b>${onDrive?'Папка на Google Диске':'Папка на компьютере'}</b> · файлов: ${inf.files>=5000?'5000+':fmtN(inf.files)}${S.sortRec?'':` (без подпапок: ${fmtN(inf.top_files)})`}</div>
     <div><b>Куда лягут файлы:</b> ${et?esc(et)+' – по дереву папок этой папки':'архив на Google Диске – по дереву его папок'}</div>
     <div><b>Оригиналы:</b> ${onDrive?'файлы переносятся и переименовываются внутри Диска (ссылки сохраняются, всё отменяется из журнала)':copy?'остаются на месте – в архив кладутся копии':'уходят из исходной папки – файлы переносятся'}</div>
     <div><b>Когда:</b> ИИ только предлагает имя и папку; файлы трогаются, когда вы нажимаете «Принять»${EX()?'':' и потом «Перенести сейчас»'}.</div></div>`;
  return `<div class="card" style="margin-top:12px"><div style="display:flex;gap:10px;align-items:flex-start"><div class="logo" style="flex:none">${ic('folder')}</div><div style="flex:1;min-width:0">
   <b>Разобрать любую папку</b><div class="muted" style="font-size:13px;margin:2px 0 10px">Флешка, папка «от коллеги», старый архив в беспорядке: ИИ предложит каждому файлу имя и место по образцу вашего архива. Вы проверяете и принимаете как обычно.</div>
   <div class="frow"><label>Что разобрать</label><div class="pick"><input class="inp" id="sortPath" placeholder="например, D:\\Флешка\\Документы" value="${esc(S.sortPath)}"><button class="btn" data-a="fsPick" data-t="sortPath">Выбрать…</button></div></div>
   ${where}
   <details class="more" ${S._sortMore?'open':''} id="sortMore"><summary>Ещё: куда класть, оригиналы, подпапки, модель</summary>
    <div class="frow" style="margin-top:8px"><label>Куда класть (эталон)</label><div class="pick"><input class="inp" id="sortEtalon" placeholder="пусто – архив на Google Диске" value="${esc(et)}"><button class="btn" data-a="fsPick" data-t="sortEtalon">Выбрать…</button></div>
     <div class="faint" style="font-size:12px;margin-top:4px">По дереву папок этой папки ИИ выбирает место, и файлы кладутся в неё. Пусто – ваш архив на Google Диске. По умолчанию берётся из «Настроек».</div></div>
    <div class="opts"><div class="faint" style="font-size:12px">Оригиналы${onDrive?' (для папки на Google Диске – всегда перенос внутри Диска)':''}</div>
     <label class="opt ${copy?'on':''}"><input type="radio" name="sortCopy" value="1" ${copy?'checked':''} ${onDrive?'disabled':''}><span><b>Копировать</b><small>Исходная папка не меняется, в архив кладутся копии. Безопасно для флешки и чужих папок.</small></span></label>
     <label class="opt ${!copy?'on':''}"><input type="radio" name="sortCopy" value="0" ${!copy?'checked':''} ${onDrive?'disabled':''}><span><b>Переносить</b><small>Файлы уходят из исходной папки в архив. Отмена возвращает их обратно.</small></span></label>
     <label class="chk"><input type="checkbox" id="sortRec" ${S.sortRec?'checked':''}> Со всеми подпапками</label>
     <div class="frow"><label>Модель</label><select class="inp" id="sortModel" style="max-width:340px">${[['','Как в программе (Gemma, быстрее)'],['qwen3.8:27b','Qwen – внимательнее, примерно в 4 раза медленнее']].map(o=>`<option value="${o[0]}" ${S.sortModel===o[0]?'selected':''}>${o[1]}</option>`).join('')}</select>
      <div class="faint" style="font-size:12px;margin-top:4px">Работает на ПК, файлы не уходят в интернет. Архивы zip, rar и 7z распаковываются, их содержимое разбирается как обычные файлы.</div></div></div>
   </details>
   <div style="margin-top:12px"><button class="btn pri" data-a="sortFolder">${ic('spark')}Разобрать папку</button></div></div></div></div>`}
function fsPick(target){
  S._fsT=target;const cur=(target==='schFolder'?schedAbs():($('#'+target)||{}).value)||'';
  api('/api/app/fs?path='+encodeURIComponent(cur)).then(d=>{if(d.error&&cur)api('/api/app/fs?path=').then(fsPickDraw);else fsPickDraw(d)})}
function fsPickDraw(d){
  {S._fs=d;const items=(d.dirs||[]).map(x=>`<button class="ni" data-a="fsGo" data-p="${esc(d.path?(d.path.replace(/[\\/]+$/,'')+'\\'+x):x)}">${ic('folder')}${esc(x)}</button>`).join('')||'<div class="faint" style="padding:8px">Подпапок нет.</div>';
   openModal(`<div class="dlg"><div class="dh"><b>Выберите папку</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
    <div class="muted" style="font-size:13px;word-break:break-all;margin-bottom:8px">${d.path?esc(d.path)+(d.files!=null?` · файлов: ${d.files>=2000?'2000+':d.files}`:''):'Диски компьютера'}</div>
    ${d.error?`<div class="chip bad">${esc(d.error)}</div>`:''}
    ${d.path?`<button class="ni" data-a="fsGo" data-p="${esc(d.parent||'')}">${ic('back')}Выше</button>`:''}
    <div style="max-height:46vh;overflow:auto">${items}</div></div>
    <div class="df"><button class="btn" data-a="closeModal">Отмена</button><button class="btn pri" data-a="fsChoose" ${d.path?'':'disabled'}>Выбрать эту папку</button></div></div>`)}}
function sortInfo(){const p=S.sortPath;if(!p){S.sortInfo=null;softRender();return}
  api('/api/app/sort_info?path='+encodeURIComponent(p)).then(d=>{if(S.sortPath===p){S.sortInfo=d;if(S.view==='inbox')softRender()}})}
async function sortFolder(a){
  const path=$('#sortPath').value.trim(),et=($('#sortEtalon')||{value:S.sortEtalon??S.settings.etalon??''}).value.trim(),copy=S.settings.sort_copy!==false;
  if(!path){toast('Укажите папку, которую разобрать','bad');return}
  S.sortPath=path;S.sortEtalon=et;a.disabled=true;a.textContent='Запускаю…';
  const r=await api('/api/app/sort_folder',{path,etalon:et,copy,recursive:S.sortRec,model:S.sortModel});
  if(r.error){toast('Не запустилось: '+r.error,'bad');a.disabled=false;a.innerHTML=ic('spark')+'Разобрать папку';return}
  toast('Разбор начат – прогресс ниже, в списке «Загрузок»');a.disabled=false;a.innerHTML=ic('spark')+'Разобрать папку';
  S._focusIb='job:'+r.id;await loadInbox();focusIb()}
function focusIb(){const id=S._focusIb;if(!id)return;const e=document.getElementById('ib-'+id);if(!e)return;S._focusIb=null;
  e.scrollIntoView({behavior:'smooth',block:'start'});e.classList.add('flash')}
function v_rules(){
  let h=`<div class="top"><div><h1>Правила для ИИ</h1><p class="sub">Здесь виден и правится весь текст, который получают модели. Каждое сохранение кладёт прежнюю версию в историю – её можно вернуть одним нажатием.</p></div></div>`;
  const R=S.rules;if(!R)return h+'<div class="skel" style="height:240px"></div>';
  if(R.error)return h+`<div class="card">${esc(R.error)}</div>`;
  const tabs=R.prompts.map(p=>[p.id,p.title]).concat([['lessons','Уроки из правок'],['preview','Что уходит в модель']]);
  h+=`<div class="seg" style="margin-bottom:12px;flex-wrap:wrap">${tabs.map(t=>`<button class="${S.ruleTab===t[0]?'on':''}" data-a="ruleTab" data-v="${t[0]}">${esc(t[1])}</button>`).join('')}</div>`;
  h+=`<div class="muted" style="font-size:13px;margin-bottom:10px">${esc(R.note)}</div>`;
  if(S.ruleTab==='lessons')return h+`<div class="card"><div class="muted" style="font-size:13px;margin-bottom:8px">Этот блок собирается сам из ваших ручных правок. Включать и выключать уроки – на странице <a href="#/lessons">Уроки ИИ</a>.</div><pre class="prompt">${esc(R.lessons||'Уроков пока нет.')}</pre></div>`;
  if(S.ruleTab==='preview'){const P=S.preview;
    return h+`<div class="card"><div class="muted" style="font-size:13px;margin-bottom:8px">Пример для одного файла из разбора${P&&P.name?`: <b>${esc(P.name)}</b>`:''}${P&&P.tokens?` · около ${fmtN(P.tokens)} токенов`:''}. Сначала общая часть (правила, уроки, формат ответа), потом задание по файлу.</div>
     ${P?`<h4 class="faint">Общая часть</h4><pre class="prompt">${esc(P.system)}</pre><h4 class="faint" style="margin-top:10px">Задание по файлу</h4><div class="muted" style="font-size:13px;margin:2px 0 6px">Это пример того, что получает модель по одному файлу: <b>key</b> – внутренний идентификатор файла, дальше его имя, текст, соседние файлы и кандидаты-папки.</div><pre class="prompt">${esc(P.user)}</pre>`:'<div class="skel" style="height:200px"></div>'}</div>`}
  const p=R.prompts.find(x=>x.id===S.ruleTab)||R.prompts[0];
  if(p.draft){const d=p.draft_chars-p.chars;h+=`<div class="card" style="border-color:var(--acc);margin-bottom:12px"><div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap"><div style="flex:1;min-width:240px"><b>Готова новая редакция этих правил – пока не действует</b><div class="muted" style="font-size:13px">${fmtN(p.draft_chars)} знаков ≈ ${fmtN(p.draft_tokens)} токенов (сейчас ${fmtN(p.chars)}; ${d<0?'короче на '+fmtN(-d):'длиннее на '+fmtN(d)}). Что изменено – сравните с нынешним текстом ниже (раздел «Выученное из ваших правок» появляется после кнопки «Встроить уроки в правила» на странице «Уроки ИИ»). Включите, когда согласуете: нынешние правила сохранятся в истории, их можно вернуть.</div></div>
   <button class="btn" data-a="ruleDraftShow">${S.ruleDraftShow?'Скрыть новую редакцию':'Показать новую редакцию'}</button><button class="btn pri" data-a="ruleUseDraft" data-id="${p.id}">${ic('check')}Включить новую редакцию</button></div>
   ${S.ruleDraftShow?`<pre class="prompt" style="margin-top:10px">${esc(p.draft)}</pre>`:''}</div>`}
  h+=`<div class="card"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px"><b>${esc(p.title)}</b><span class="faint" style="font-size:12px">${esc(p.used_by)} · ${fmtN(p.chars)} знаков ≈ ${fmtN(p.tokens)} токенов · файл ${esc(p.file)}</span></div>
   <textarea class="inp prompt-ed" id="ruleText" spellcheck="false">${esc(p.text)}</textarea>
   <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap"><button class="btn pri" data-a="ruleSave" data-id="${p.id}">${ic('check')}Сохранить</button>
    ${p.history.length?`<select class="inp" id="ruleHist" style="max-width:260px"><option value="">История: ${p.history.length}</option>${p.history.map(x=>`<option value="${esc(x.id)}">${esc(x.time)}</option>`).join('')}</select><button class="btn" data-a="ruleRestore" data-id="${p.id}">${ic('undo')}Вернуть эту версию</button>`:''}</div>
   <div class="faint" style="font-size:12px;margin-top:8px">Новые правила действуют со следующего разбора. Длинные правила – дороже в облачных моделях и медленнее на ПК.</div></div>`;
  return h}
function updWatch(){api('/api/app/update/status').then(d=>{const b=$('#updProg');const pc=d.total?Math.round(100*d.done/d.total):0;
  if(b)b.innerHTML=d.error?`<span style="color:var(--bad)">Не получилось: ${esc(d.error)}</span>`:d.started?'Установщик запущен – программа сейчас закроется и откроется после установки.':d.busy?`Скачиваю установщик: ${pc}%<div class="aibar"><i style="width:${pc}%"></i></div>`:'';
  if(d.busy||d.started)setTimeout(updWatch,1000)}).catch(()=>{})}
function checkVersion(force){api('/api/app/version'+(force?'?force=1':'')).then(v=>{S.version=v&&!v.error?v:(v||{});if(S.view==='settings'||S.view==='overview')softRender()})}
function v_lessons(){
  let h=`<div class="top"><div><h1>Уроки ИИ</h1><p class="sub">Правила, которые программа вывела из ваших ручных правок (имя, тип, метка Вх/Исх, папка): правка, повторённая хотя бы дважды, становится уроком. Включённые уроки проверка применяет сразу, а модели получают их в подсказке – текст «Модель получает» ниже. Выключите то, что выведено неверно.</p></div><div class="sp"></div><button class="btn" data-a="rebuildLessons" data-tip="Заново прочитать ваши ручные правки и пересчитать уроки">${ic('spark')}Пересобрать из правок</button><button class="btn" data-a="ai24Embed" data-tip="Черновик «Правил для ИИ» с разделом уроков">${ic('text')}Встроить уроки в правила</button></div>
   <div class="card" style="margin-bottom:12px;font-size:13px"><div><b>Пересобрать из правок</b> – программа заново читает все ваши ручные правки (журнал <span class="faint">user_examples.jsonl</span> и решения <span class="faint">decisions.jsonl</span>) и пересчитывает по ним уроки. Результат записывается в <span class="faint">learned_rules.json</span>; что вы уже включили или выключили, сохраняется. Файлы она не трогает. Нажимайте после того, как поработали в «Разборе» и вручную поправили много имён и папок: повторяющиеся правки станут новыми уроками.</div>
   <div style="margin-top:8px"><b>Встроить уроки в правила</b> – собирает черновик «Правил для ИИ» с разделом «Выученное из ваших правок». Черновик можно прочитать, поправить и включить кнопкой «Включить новую редакцию» (прежние правила сохранятся в истории). Сейчас уроки и без этого сами попадают в подсказку модели; встроенные в правила становятся постоянным текстом, и тогда автоматическая подстановка этих же уроков отключается, чтобы они не повторялись. Новые уроки после встраивания попадут в правила только при следующем нажатии.</div></div>`;
  if(S.lessons&&S.lessons.length){const on=S.lessons.filter(r=>r.on!==false).length;h+=`<div class="muted" style="margin:-4px 0 10px">Всего уроков: <b>${S.lessons.length}</b>, включено: <b>${on}</b>. В подсказку модели идут первые 12 включённых.</div>`}
  if(!S.lessons)return h+'<div class="skel" style="height:160px"></div>';
  if(!S.lessons.length)return h+'<div class="empty"><div class="e">🌱</div>Пока мало правок для правил: нужно хотя бы два одинаковых исправления.</div>';
  const K={replace:'исправляет имя',cap:'снижает уверенность',hint:'подсказка модели'};
  return h+S.lessons.map(r=>`<div class="lesson"><button class="switch ${r.on!==false?'on':''}" data-a="lessonToggle" data-id="${esc(r.id)}" role="switch" aria-checked="${r.on!==false}" aria-label="Включить правило"></button>
   <div class="t"><div><b>${esc(r.msg||r.id)}</b></div><div class="muted" style="font-size:12.5px">${esc(K[r.kind]||r.kind)}${r.redirect?' и предлагает папку':''} · ваших правок: ${r.count||0}${r.cap?' · потолок уверенности '+r.cap+'%':''}</div>
   ${r.ai?`<div class="ex"><span class="faint">Модель получает:</span> ${esc(r.ai)}</div>`:''}${(r.examples||[]).length?`<div class="ex">Например: ${r.examples.slice(0,3).map(esc).join(' · ')}</div>`:''}</div></div>`).join('');
}

/* ---------- Ярлыки ---------- */
function driveLink(id){return id&&!/^sbx|^sandbox/.test(id)?`https://drive.google.com/file/d/${encodeURIComponent(id)}/view`:''}
function v_shortcuts(){
  const st=S.settings;
  let h=`<div class="top"><div><h1>Ярлыки во «Входящие» и «Исходящие»</h1><p class="sub">Оригинал документа лежит в своём деле (мероприятие, учреждение, отчёты), а в «Документы/Входящие» и «Документы/Исходящие» кладётся настоящий ярлык Google Диска на него – по годам. Так журнал входящих и исходящих собирается сам. Ярлык открывается в браузере и на телефоне и не ломается, когда оригинал переносят.</p></div></div>`;
  if(!S.shortcuts)return h+'<div class="skel" style="height:160px"></div>';
  if(S.shortcuts.error)return h+`<div class="card">Не удалось составить план: ${esc(S.shortcuts.error)}</div>`;
  const pl=S.shortcuts.plan||[];const nw=pl.filter(p=>!p.exists);
  h+=`<div class="hero"><div class="logo"><img src="/app/icon-64.png" alt="" width="28" height="28">${ic('link')}</div><div class="t"><b>${plural(nw.length,'новый ярлык','новых ярлыка','новых ярлыков')}</b><div class="muted">Уже созданы: ${fmtN(pl.length-nw.length)}. Исходящие с номером называются «Исх-209_…» и стоят ${st.journal_sort_out==='number'?'по порядку номеров':'по дате'}.</div></div><button class="btn pri" data-a="scApply" ${nw.length?'':'disabled'}>Создать ярлыки</button></div>`;
  const by={};for(const p of pl)(by[p.parent]=by[p.parent]||[]).push(p);
  for(const [par,ps] of Object.entries(by)){const all=S.scAll[par];const show=all?ps:ps.slice(0,40);
    h+=`<h2 style="font-size:14px;display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span class="faint" style="font-weight:400">Папка журнала:</span> ${crumbs(par,false,true)} <span class="muted" style="font-weight:400">${plural(ps.length,'ярлык','ярлыка','ярлыков')}</span></h2>
     <div class="card" style="padding:4px 12px">${show.map(p=>{const lk=driveLink(p.id);return `<div class="scrow"><div><b style="word-break:break-word">${ic('link')} ${esc(p.shortcut_name)}</b></div>
       <div class="l"><span>${p.exists?'Ярлык лежит в':'Ярлык появится в'}</span><span>${esc(p.parent)}</span><span>Ведёт на файл</span><span>${esc(p.file)}${lk?` · <a href="${lk}" target="_blank" rel="noopener">открыть оригинал</a>`:''}</span></div>
       <div class="s">${p.exists?`<span class="chip ok" title="Создан ${esc((p.created||'').replace('T',' ').slice(0,16))}">создан</span>`:'<span class="chip">будет создан</span>'}</div></div>`}).join('')}
     ${ps.length>show.length?`<button class="btn sm ghost" style="margin:8px 0" data-a="scMore" data-p="${esc(par)}">Показать все ${ps.length}</button>`:''}</div>`}
  if(!pl.length)h+='<div class="empty"><div class="e">🔗</div>Документов с меткой Вх или Исх вне журнала нет.</div>';
  return h;
}

/* ---------- Настройки ---------- */
function pathsCard(){
  const P=S.paths;if(!P)return '<div class="set"><div class="d">Загружаю папки…</div></div>';
  const row=(k,t,d,extra='')=>`<div class="set"><div><b>${t}</b></div><div class="d">${d}<br><span class="faint" style="font-size:12px">Сейчас: ${esc(P[k].value||'не задано')} · ${esc(P[k].source)}</span></div><div class="c" style="min-width:340px"><div class="pick"><input class="inp" id="path_${k}" value="${esc(P[k].value||'')}"><button class="btn" data-a="fsPick" data-t="path_${k}">Выбрать…</button>${extra}</div></div></div>`;
  return row('data_dir','Папка данных','Индекс, решения, журналы и настройки. При смене папки данные сами не переезжают – перенесите их вручную.')
    +row('mount','Общие диски Google','Папка «Общие диски» на этом компьютере. Пусто – программа найдёт её сама.','<button class="btn" data-a="pathsDetect">Найти автоматически</button>')
    +row('ai_dir','Папка ИИ на компьютере','Нужна только для локального ИИ. Если не используете – оставьте пустой.')
    +`<div class="set"><div><b>Сохранить папки</b></div><div class="d">${P.restart_needed?'Сохранено. Чтобы папки применились, закройте программу и откройте её снова.':'Изменения применятся после перезапуска программы.'}</div><div class="c"><button class="btn pri" data-a="pathsSave">Сохранить</button></div></div>`;
}
function v_settings(){
  if(!S.ai&&!S._aiL){S._aiL=1;aiLoad().then(()=>{if(S.view==='settings')softRender()})}
  if(!S.auth&&!S._auL){S._auL=1;authLoad()}
  if(!S.menuSt&&!S._mnL&&LOCALWIN){S._mnL=1;api('/api/app/menu/status').then(d=>{S.menuSt=d;if(S.view==='settings')softRender()})}
  const s=S.settings,L=look();
  if(!S.paths&&!S._pthL){S._pthL=1;api('/api/app/paths').then(d=>{S.paths=d;if(S.view==='settings')softRender()})}
  const tog=(k,t,d)=>`<div class="set"><div><b>${t}</b></div><div class="d">${d}</div><div class="c"><button class="switch ${s[k]!==false&&s[k]?'on':''}" data-a="setTog" data-k="${k}" role="switch" aria-label="${esc(t)}"></button></div></div>`;
  const num=(k,t,d,min,max,step=1,suf='%')=>`<div class="set"><div><b>${t}</b></div><div class="d">${d}</div><div class="c"><input type="range" class="rng" min="${min}" max="${max}" step="${step}" value="${s[k]??''}" data-set="${k}"><b style="width:48px;text-align:right" id="v_${k}">${s[k]??''}${suf}</b></div></div>`;
  return `<div class="top"><div><h1>Настройки</h1><p class="sub">Сохраняются сразу.</p></div><div class="sp"></div><button class="btn pri" data-a="tour">${ic('eye')}Как это работает</button></div>
  <h2>Папки программы</h2>
  ${pathsCard()}
  <h2>Вид</h2>
  <div class="set"><div><b>Тема</b></div><div class="d">«Как в системе» следует настройке Windows или Android.</div><div class="c"><div class="seg">${[['system','Как в системе'],['light','Светлая'],['dark','Тёмная']].map(o=>`<button class="${L.theme===o[0]?'on':''}" data-a="look" data-k="theme" data-v="${o[0]}">${o[1]}</button>`).join('')}</div></div></div>
  <div class="set"><div><b>Стиль</b></div><div class="d">Notion – по умолчанию. Остальные варианты – в <a href="/app/styles" target="_blank">галерее стилей</a>.</div><div class="c"><div class="seg">${[['notion','Notion'],['apple','iOS'],['linear','Linear'],['icon','Иконопись']].map(o=>`<button class="${L.style===o[0]?'on':''}" data-a="look" data-k="style" data-v="${o[0]}">${o[1]}</button>`).join('')}</div></div></div>
  <div class="set"><div><b>Акцент</b></div><div class="d">Цвет кнопок и градиента.</div><div class="c swatches">${Object.entries(ACCENTS).map(([k,a])=>`<button class="sw ${L.accent===k?'on':''}" style="background:linear-gradient(135deg,${a[2]},${a[3]})" data-a="look" data-k="accent" data-v="${k}" aria-label="${k}"></button>`).join('')}</div></div>
  <div class="set"><div><b>Плотность списка</b></div><div class="d">«Плотно» – больше файлов на экране.</div><div class="c"><div class="seg">${[['comfortable','Свободно'],['compact','Плотно']].map(o=>`<button class="${L.density===o[0]?'on':''}" data-a="look" data-k="density" data-v="${o[0]}">${o[1]}</button>`).join('')}</div></div></div>
  <h2>Уверенность и проверки</h2>
  ${num('auto_threshold','Порог «уверенных»','С этой уверенности и без замечаний файл попадает во вкладку «Уверенные» – их можно принять пачкой.',80,100)}
  ${num('cap_year','Потолок при несовпадении года','Если год в имени не совпадает с годом папки.',30,90)}
  ${num('cap_disagree','Потолок, когда модели спорят','Gemma, Qwen и Haiku предлагают разные папки.',40,95)}
  ${tog('autofix_direction','Исправлять Вх/Исх по тексту','Если шапка, подпись или адресат ясно говорят о направлении – метка в имени исправляется сама (видно в «Почему»).')}
  ${tog('skip_programs','Не разбирать программы и служебные файлы','Установщики, exe и dll, кэш, логи и ini-файлы скрываются из разбора. Они остаются на месте и не переносятся. Выключите, если нужно разобрать и их.')}
  ${tog('autofix_temple','Добавлять храм в отчёты благочиний','«…_из_Храм-Святителя-Николая…» вместо благочиния, если храм назван в тексте.')}
  <div class="set"><div><b>Разрыв между фото одного события</b></div><div class="d">Снимки ближе этого интервала – одна группа. Любое число минут (до 30 суток), группы пересчитываются сразу.</div><div class="c" style="min-width:300px">${gapCtl()}</div></div>
  <div class="set"><div><b>Хранилище фото</b></div><div class="d">Папка для раскладки фото по мероприятиям (например E:\\Pictures from Google Photos). Пусто – режим выключен. Работа с ним – в разделе «Фото» → «Хранилище фото».</div><div class="c" style="min-width:300px;display:flex;gap:6px"><input class="inp" id="stPath" value="${esc(s.photo_store||'')}" placeholder="E:\\Pictures from Google Photos"><button class="btn" data-a="stPathSave">Сохранить</button></div></div>
  <h2>Перенос на Диске</h2>
  ${tog('exec_now','Переносить сразу','Включено – при «Принять» файл сразу переносится и переименовывается на Диске, с журналом и откатом. Выключено – решения только записываются (в «Разборе», «Фото» и «Загрузках»), а файлы переносятся кнопкой «Перенести сейчас» на «Обзоре».')}
  <div class="set"><div><b>Папка загрузок</b></div><div class="d">Куда кладутся файлы, перетащенные в окно или загруженные с телефона.</div><div class="c" style="min-width:280px"><input class="inp" data-settext="inbox_folder" value="${esc(s.inbox_folder||'')}"></div></div>
  <div class="set"><div><b>Порядок исходящих в журнале</b></div><div class="d">Ярлыки «Исх-209_…» по номеру или по дате.</div><div class="c"><div class="seg">${[['number','По номеру'],['date','По дате']].map(o=>`<button class="${s.journal_sort_out===o[0]?'on':''}" data-a="setVal" data-k="journal_sort_out" data-v="${o[0]}">${o[1]}</button>`).join('')}</div></div></div>
  <h2>Перебор папки и эталон</h2>
  <div class="set"><div><b>Разобрать любую папку</b></div><div class="d">Флешка, чужая папка, старый архив: форма с выбором папки, места, оригиналов и модели – в «Загрузках».</div><div class="c"><button class="btn" data-go="inbox">${ic('folder')}Открыть</button></div></div>
  ${LOCALWIN?`<div class="set"><div><b>Меню проводника</b></div><div class="d">Правой кнопкой по файлам: «Архивариус: на разбор» (выделите сразу несколько – уйдут одной партией), «Архивариус: переименовать» (имя на месте), а по папке – «Архивариус: разобрать папку». В Windows 11 – в «Показать дополнительные параметры» (Shift+F10). Результат – в «Загрузках».
    <div class="frow" style="margin-top:8px"><label>Модель для меню</label><select class="inp" id="menuModel" style="max-width:340px">${[['','Как в программе (Gemma, быстрее)'],['qwen3.8:27b','Qwen – внимательнее, примерно в 4 раза медленнее']].map(o=>`<option value="${o[0]}" ${(s.menu_model||'')===o[0]?'selected':''}>${o[1]}</option>`).join('')}</select></div></div>
    <div class="c">${S.menuSt&&S.menuSt.installed?`<span class="chip ok">${ic('check')}Добавлено</span><button class="btn sm ghost" data-a="menuInstall" data-on="0">Убрать</button>`:`<button class="btn" data-a="menuInstall" data-on="1">${ic('plus')}Добавить в меню</button>`}</div></div>`:''}
  <div class="set"><div><b>Как к вам обращаться</b></div><div class="d">Имя на главной странице. Можно оставить пустым.</div><div class="c" style="min-width:200px"><input class="inp" data-settext="user_name" value="${esc(s.user_name||'')}"></div></div>
  <div class="set"><div><b>Эталон архива</b></div><div class="d">Папка, по образцу которой раскладываются файлы при переборе. Пусто – архив на Google Диске.</div><div class="c" style="min-width:280px"><div class="pick"><input class="inp" id="setEtalon" data-settext="etalon" value="${esc(s.etalon||'')}"><button class="btn" data-a="fsPick" data-t="setEtalon">Выбрать…</button></div></div></div>
  ${tog('sort_copy','Копировать, а не переносить','При переборе папки с компьютера файлы копируются в архив, исходная папка остаётся как была. Для папки на самом Google Диске файлы всегда переносятся внутри Диска.')}
  <div class="set"><div><b>Главный диск архива</b></div><div class="d">Папки без названия диска считаются папками этого диска.</div><div class="c" style="min-width:220px"><input class="inp" data-settext="main_root" value="${esc(s.main_root||'')}"></div></div>
  <h2>Хранилища</h2>
  ${ai24StoragesCard()}
  <h2>Плановая обработка</h2>
  ${schedCard()}
  <h2>ИИ</h2>
  <div class="set" id="setAI"><div><b>Кто разбирает файлы</b></div><div class="d" id="aiNow">${aiNowText()}</div><div class="c"><button class="btn pri" data-a="aiWizard">${ic('spark')}Настроить ИИ</button></div></div>
  <h2>Доступ из интернета</h2>
  <div class="set" id="setWeb"><div><b>Вход с телефона по паролю</b></div><div class="d">${webText()}</div><div class="c">${webBtns()}</div></div>
  <h2>Обновления</h2>
  <div class="set"><div><b>Версия ${esc((S.version||{}).version||'')}</b></div><div class="d">${S.version&&S.version.newer?`Доступна <b>${esc(S.version.latest.tag)}</b> от ${esc((S.version.latest.published||'').slice(0,10))}. <a href="${esc(S.version.latest.page)}" target="_blank" rel="noopener">Что нового</a>`:S.version&&S.version.latest?'У вас последняя версия.':S.version&&S.version.error?'Не удалось проверить: '+esc(S.version.error):S.version&&!S.version.repo?'Проверка обновлений выключена.':'Проверяю…'}${S.version&&S.version.newer&&!S.version.frozen?'<br><span class="faint">Эта копия запущена из рабочей папки с исходным кодом и обновляется вместе с ней – установщик нужен только для других компьютеров.</span>':''}<div id="updProg"></div></div>
   <div class="c">${S.version&&S.version.newer&&S.version.installer&&S.version.frozen?`<button class="btn pri" data-a="installUpdate">${ic('upload')}Установить</button>`:''}<button class="btn" data-a="checkUpdate">Проверить</button></div></div>
  <div class="set"><div><b>Репозиторий обновлений</b></div><div class="d">Где искать новые версии. Пусто – Feoodor/arhivarius; «нет» – не проверять. Программа раз в 6 часов спрашивает только номер последнего выпуска; о вас ничего не передаётся.</div><div class="c" style="min-width:220px"><input class="inp" data-settext="update_repo" placeholder="Feoodor/arhivarius" value="${esc(s.update_repo||'')}"></div></div>
  <h2>Про программу</h2>
  <div class="muted" style="font-size:13px">Работает на ПК отдела, файлы не уходят в интернет. Локальный ИИ – Ollama (одна модель на видеокарте за раз). Haiku используется для повторной проверки, если вход в Claude выполнен. Адрес для телефона в той же сети – этот же, с IP компьютера.</div>`;
}

/* ---------- Плановая обработка (Настройки) ---------- */
const SCH_FMT=t=>{const m=/^(\d{4})-(\d\d)-(\d\d)T(\d\d:\d\d)/.exec(t||'');return m?m[3]+'.'+m[2]+' '+m[4]:''};
function schedLoad(task){
  return api('/api/app/schedule'+(task?'?task=1':'')).then(d=>{
    if(d.error){S.sched={error:d.error}}else{if(!S.sched||S.sched.error||!S._sfDirty)S.sf=Object.assign({},d.settings);if(S.sched&&S.sched.task&&!d.task)d.task=S.sched.task;S.sched=d}
    if(S.view==='settings')schedRedraw();
    clearTimeout(S._scT);if(S.view==='settings'&&S.sched&&S.sched.state&&S.sched.state.running)S._scT=setTimeout(()=>schedLoad(false),5000)})}
function schedRedraw(){const e=$('#schedCard');if(e)e.innerHTML=schedInner()}
function schedAbs(){const d=S.sched||{},f=S.sf||{};return d.mount?(d.mount.replace(/[\\/]+$/,'')+'\\'+(f.folder||'').replace(/\//g,'\\')):''}
function schedStateText(st){
  if(!st)return '';
  if(st.running)return `<b>Идёт сейчас</b> (с ${esc(SCH_FMT(st.started))}, лимит ${fmtN(st.budget_minutes)} мин): обработано ${st.mode==='storages'?plural(st.processed||0,'единица работы','единицы работы','единиц работы'):plural(st.processed||0,'файл','файла','файлов')}${st.queue_total?' из '+fmtN(st.queue_total):''}.${st.stop_requested?' Остановка после текущего файла…':''}`;
  if(!st.reason)return 'Запусков ещё не было.';
  const ok=['время вышло','очередь пуста','готово'].includes(st.reason),skipped=st.reason==='пропущено пользователем';
  return `Последний запуск ${esc(SCH_FMT(st.started))}${st.manual?' (вручную)':''}: обработано ${st.mode==='storages'?plural(st.processed||0,'единица работы','единицы работы','единиц работы'):plural(st.processed||0,'файл','файла','файлов')}, в очереди осталось ${fmtN(st.queue_left||0)}. Остановка: <span class="chip ${ok?'ok':st.reason==='занято'||st.reason==='нечего разбирать'||skipped?'warn':'bad'}">${esc(st.reason)}</span>${st.note?' <span class="faint">'+esc(st.note)+'</span>':''}`}
function schedEstHtml(){
  const d=S.sched,e=S.schedEst||d,q=e.queue,es=e.estimate,f=S.sf;
  if(S.schErr)return `<span class="chip bad">${esc(S.schErr)}</span>`;
  if(!q)return '';
  if(f.mode==='storages')return `В очереди хранилищ <b>${plural(q.total,'единица работы','единицы работы','единиц работы')}</b> (текст, картинки, эмбеддинги, решения моделью). Скорость считается грубо: ≈ ${fmtN(es.sec_per_file)} с на единицу (${esc(es.speed_source)}); за ${fmtN(f.budget_minutes)} мин успеет около <b>${fmtN(es.fits)}</b>${es.runs_needed&&es.runs_needed>1?`, на всю очередь понадобится запусков: ${fmtN(es.runs_needed)}`:''}.`;
  return `В очереди <b>${plural(q.total,'файл','файла','файлов')}</b>${q.total?` (ещё не разобрано ${fmtN(q.new)}, с замечаниями ${fmtN(q.flagged)}, к повтору ${fmtN(q.old)})`:''}. За ${fmtN(f.budget_minutes)} мин успеет около <b>${fmtN(es.fits)}</b>${es.runs_needed&&es.runs_needed>1?`; на всю очередь понадобится запусков: ${fmtN(es.runs_needed)}`:''}.
   <div class="faint" style="font-size:12px;margin-top:2px">Скорость ≈ ${fmtN(es.sec_per_file)} с на файл (${esc(es.speed_source)}). Решённое вами пропускается${q.human_skipped?' ('+fmtN(q.human_skipped)+')':''}, прежние ответы не стираются: новый ответ появится в таблице как вариант «Повторный разбор».</div>`}
function schedInner(){
  const d=S.sched;
  if(!d)return '<div class="muted">Загружаю…</div>';
  if(d.error)return `<div class="muted">Не удалось загрузить: ${esc(d.error)}</div>`;
  const f=S.sf||d.settings,st=d.state||{},run=!!st.running,s0=d.settings;
  const weeks=f.redo_after_days?Math.max(1,Math.round(f.redo_after_days/7)):4;
  const task=d.task?(d.task.registered?`<span class="chip ok">${ic('check')}Задача Windows создана</span>`:`<span class="chip">Задача Windows не создана</span>`):'';
  return `<div style="display:flex;gap:10px;align-items:flex-start"><div class="logo" style="flex:none">${ic('clock')}</div><div style="flex:1;min-width:0">
   <b>Плановая обработка локальной моделью</b> ${s0.enabled&&s0.every_days?`<span class="chip ok">по расписанию: каждые ${s0.every_days===1?'день':fmtN(s0.every_days)+' дн.'} в ${esc(s0.start_time)}</span>`:'<span class="chip">только вручную</span>'} ${task}
   <div class="muted" style="font-size:13px;margin-top:2px">Пока вы не работаете, компьютер сам разбирает файлы выбранной папки моделью на видеокарте, не дольше заданного времени. Ничего не переносится: ответы ждут вашего «Принять» в «Разборе». Файлы не уходят в интернет.</div>
   <div class="frow"><label>Какую папку обрабатывать (папка архива на Google Диске)</label><div class="pick"><input class="inp" id="schFolder" data-sch="folder" value="${esc(f.folder||'')}" placeholder="${esc(s0.folder||'')}"><button class="btn" data-a="schPick">Выбрать…</button></div></div>
   <div class="frow"><label>Сколько минут компьютер может мощно поработать</label><div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap"><input class="inp" type="number" min="${d.limits.budget_minutes[0]}" max="${d.limits.budget_minutes[1]}" style="width:90px" data-sch="budget_minutes" value="${esc(f.budget_minutes)}">
     ${[30,60,90,180].map(v=>`<button class="btn sm ${+f.budget_minutes===v?'pri':''}" data-a="schMin" data-v="${v}">${v}</button>`).join('')}<span class="faint" style="font-size:12px">мин. Видеокарта в это время занята, компьютер может работать медленнее.</span></div></div>
   <div class="frow"><label>Регулярность</label><div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap">Повторять каждые <input class="inp" type="number" min="0" max="${d.limits.every_days[1]}" style="width:70px" data-sch="every_days" value="${esc(f.every_days)}"> дн. в <input class="inp" type="time" style="width:110px" data-sch="start_time" value="${esc(f.start_time)}"><span class="faint" style="font-size:12px">0 – только по кнопке. Компьютер должен быть включён, вы – войти в Windows.</span></div></div>
   <div class="frow"><label>Повтор старого</label>
    <label class="chk" style="margin-top:0"><input type="checkbox" data-sch="redo_chk" ${f.redo_after_days?'checked':''}> Пройтись заново по тому, что проверялось больше <input class="inp" type="number" min="1" max="520" style="width:64px;height:28px" data-sch="redo_weeks" value="${weeks}" ${f.redo_after_days?'':'disabled'}> нед. назад</label>
    <label class="chk"><input type="checkbox" data-sch="redo_on_new_rules" ${f.redo_on_new_rules?'checked':''}> …и по тому, что решалось по прежним правилам (до последней правки правил для ИИ; у старых записей редакция неизвестна)</label></div>
   <div class="frow"><label>Что брать первым</label><div style="display:flex;gap:8px;flex-wrap:wrap"><select class="inp" style="max-width:240px" data-sch="priority">${d.priorities.map(o=>`<option ${f.priority===o?'selected':''}>${esc(o)}</option>`).join('')}</select>
     <select class="inp" style="max-width:300px" data-sch="model" title="Модель">${[['','Как в программе: '+esc(d.model)],['gemma4:26b-a4b','Gemma – быстрее'],['qwen3.8:27b','Qwen – внимательнее, примерно в 4 раза медленнее']].map(o=>`<option value="${o[0]}" ${(f.model||'')===o[0]?'selected':''}>${o[1]}</option>`).join('')}</select></div></div>
   ${ai24SchedExtra(f,d,st,run)}
   <div class="suggest" style="margin-top:12px;display:block"><div id="schEst">${schedEstHtml()}</div></div>
   ${d.busy&&!run&&(f.mode||'files')!=='links'?`<div class="muted" style="font-size:13px;margin-top:8px">${ic('clock')} Сейчас модель занята: ${esc(d.busy)}. Запуск начнётся, когда освободится.</div>`:''}
   <div style="margin-top:10px;font-size:13px">${schedStateText(Object.assign({},st,{stop_requested:st.stop_requested}))}${ai24SchedLinks(st)}</div>
   <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px">
    <button class="btn pri" data-a="schSave">${ic('check')}${+f.every_days?'Сохранить и включить расписание':'Сохранить (только вручную)'}</button>
    ${run?`<button class="btn danger" data-a="schStop">Остановить</button>`:`<button class="btn" data-a="schRun" ${d.busy&&!d.sandbox&&(f.mode||'files')!=='links'?'disabled title="модель занята"':''}>${ic('spark')}Запустить сейчас</button>`}
    ${s0.enabled?`<button class="btn ghost" data-a="schOff">Выключить расписание</button>`:''}</div>
   ${d.sandbox?'<div class="faint" style="font-size:12px;margin-top:6px">Песочница: модель и планировщик Windows не запускаются, команда только собирается.</div>':''}
  </div></div>`}
function schedCard(){return `<div class="card" id="schedCard" style="margin:8px 0 4px">${schedInner()}</div>`}
const schedEstimate=debounce(()=>{
  api('/api/app/schedule/estimate',S.sf).then(r=>{
    if(r.error){S.schErr=r.error}else{S.schErr='';S.schedEst=r}
    const e=$('#schEst');if(e)e.innerHTML=schedEstHtml()})},400);
function schedEdit(el){
  const k=el.dataset.sch,f=S.sf;if(!f)return;
  if(k==='redo_chk'){f.redo_after_days=el.checked?(f.redo_after_days||28):0;S._sfDirty=true;schedRedraw();schedEstimate();return}
  if(k==='redo_weeks'){f.redo_after_days=Math.max(1,parseInt(el.value)||1)*7}
  else if(k==='redo_on_new_rules'){f.redo_on_new_rules=el.checked}
  else if(k==='budget_minutes'||k==='every_days'){f[k]=el.value===''?'':parseInt(el.value)}
  else if(k==='folder'){let v=el.value.trim();const m=(S.sched||{}).mount||'';
    if(m&&v.toLowerCase().startsWith(m.toLowerCase().replace(/[\\/]+$/,''))){v=v.slice(m.replace(/[\\/]+$/,'').length).replace(/^[\\/]+/,'').replace(/\\/g,'/');el.value=v}
    f.folder=v}
  else f[k]=el.value;
  S._sfDirty=true;if(k==='every_days')schedRedraw();schedEstimate()}
async function schedPost(extra,okMsg){
  const body=Object.assign({},S.sf,extra||{});
  const r=await api('/api/app/schedule',body);
  if(r.settings){S.sched.settings=r.settings;S.sf=Object.assign({},r.settings);S._sfDirty=false}
  if(r.error&&!r.settings){toast(r.error,'bad');return false}
  if(r.error)toast(r.error,'warn');else toast(okMsg+(r.task&&r.task.simulated?' (песочница: задача Windows не создавалась)':''));
  S.sched.task=undefined;schedLoad(true);return !r.error}
function schedActs(a){return {
  schPick:()=>fsPick('schFolder'),
  schMin:()=>{S.sf.budget_minutes=+a.dataset.v;S._sfDirty=true;schedRedraw();schedEstimate()},
  schSave:()=>schedPost({enabled:+S.sf.every_days>0},+S.sf.every_days>0?'Расписание включено':'Сохранено: запуск только вручную'),
  schOff:()=>schedPost({enabled:false},'Расписание выключено'),
  schRun:async()=>{a.disabled=true;const r=await api('/api/app/schedule/run',{minutes:S.sf.budget_minutes,folder:S.sf.folder});
    if(!r.ok){toast(r.error||'Не запустилось','bad');a.disabled=false;return}
    toast(r.simulated?'Песочница: запуск не выполнялся (модель не запускается)':'Запущено: компьютер работает не дольше '+S.sf.budget_minutes+' мин');schedLoad(false)},
  schStop:async()=>{const r=await api('/api/app/schedule/stop',{});toast(r.ok?r.note:(r.error||'Не получилось'),r.ok?'':'bad');schedLoad(false)},
 }}

/* ---------- Боковой просмотр ---------- */
function renderPeek(){
  const app=$('#app'),pk=$('#peek');
  const it=S.peek&&S.byKey.get(S.peek);
  if(!it){app.classList.remove('peeking');pk.innerHTML='';return}
  app.classList.add('peeking');
  const p=prop(it),q=qOf(it);const cur=curPath(it);
  // варианты: одинаковые (имя + папка) склеиваем – «Gemma, Итог»
  const vs=[],seenV={};
  for(const m of [it.rec||'final','final','cloud','gemma','qwen','haiku','recheck']){const v=it[m];if(!v||v.name===undefined)continue;
    const sig=(v.name||'')+'|'+(v.folder||'');if(seenV[sig]){if(!seenV[sig].ms.includes(m))seenV[sig].ms.push(m);continue}
    seenV[sig]={m,ms:[m]};vs.push(seenV[sig])}
  const why=(q.checks||[]);
  let calc='';if(q.model_pct!=null)calc=`<div class="calc">Модель: <b>${q.model_pct}%</b> → после проверки кодом: <b>${q.pct??'—'}%</b>${q.pct!==q.model_pct?' (по самому строгому замечанию)':''}</div>`;
  const pg=why.find(c=>c.fix_folder),pb=why.find(c=>c.back_folder);
  pk.innerHTML=`<div class="pk"><div class="pkh"><button class="ib" data-a="closePeek" aria-label="Закрыть">${ic(isMobile()?'back':'x')}</button><div class="t">${esc(it.name)}</div>
   <button class="ib" data-a="prevItem" title="Предыдущий (K)" aria-label="Предыдущий">↑</button><button class="ib" data-a="nextItem" title="Следующий (J)" aria-label="Следующий">↓</button></div>
   <div style="display:flex;gap:12px;align-items:flex-start;margin-top:6px">${ring(p.pct,true)}<div style="min-width:0;flex:1">
    <div class="pkname">${nameHTML(p.name)}</div><div class="pkfold">${ic('folder')}${crumbs(p.folder,p.isNew,true)}</div></div></div>
   ${q.changed&&!it._choice&&!it._edited?`<div class="faint" style="font-size:12px;margin-top:6px">Модель предлагала: ${esc(q.orig)}</div>`:''}
   ${it.named?`<div class="suggest"><span class="t">${ic('check')} Имя принято${EX()?' – файл уже переименован на месте':''}. Осталось выбрать папку и нажать «Принять».</span><button class="btn sm" data-a="unname">Отменить имя</button></div>`:''}
   ${it._parked?`<div class="suggest"><span class="t">${it._parked==='leave'?'Файл оставлен как есть.':'Файл отложен.'} Его можно принять отсюда или вернуть в разбор.</span><button class="btn sm" data-a="unpark">Вернуть в разбор</button></div>`:''}
   <div class="pkacts"><button class="btn pri" data-a="accept">${ic('check')}Принять</button><button class="btn" data-a="edit">${ic('edit')}Изменить</button>
    ${it.named?'':`<button class="btn" data-a="nameOnly" title="Переименовать сейчас на месте, а папку выбрать позже – файл останется в разборе">${ic('text')}Имя сейчас, папку потом</button>`}
    ${it._parked?'':`<button class="btn" data-a="defer">${ic('clock')}Позже</button>`}<button class="btn danger" data-a="del" title="Файл уйдёт в карантин, вернуть можно из журнала">${ic('trash')}Удалить</button><button class="btn ghost" data-a="menu">${ic('more')}</button></div>
   ${pg&&pg.fix_folder&&pg.fix_folder!==p.folder?`<div class="suggest"><span class="t">${esc(pg.code==='photo_group'?'Как другие фото этого часа:':pg.code==='year'?'Папка нужного года:':pg.code==='learned'?'Вы обычно переносите такие файлы сюда:':'Предлагаю папку:')} <b>${esc(pg.fix_folder)}</b>${pg.fix_folder_new?' <span class="badge">новая</span>':''}</span><button class="btn sm" data-a="useFolder" data-f="${esc(pg.fix_folder)}">Взять</button></div>`:''}
   ${pb&&pb.back_folder&&pb.back_folder!==p.folder?`<div class="suggest"><span class="t">Если модель была права – её папка: <b>${esc(pb.back_folder)}</b></span><button class="btn sm" data-a="useFolder" data-f="${esc(pb.back_folder)}">Вернуть</button></div>`:''}
   <div class="sec"><h4>Почему ${p.pct!=null?p.pct+'%':'такая оценка'}</h4><div class="why">${why.length?why.map(c=>`<div class="wl ${c.level}"><span class="ico">${LVL[c.level][0]}</span><div>${esc(c.msg)}</div>${c.cap?`<span class="cap">не выше ${c.cap}%</span>`:''}</div>`).join(''):'<div class="wl ok"><span class="ico">✓</span><div>Проверка кодом замечаний не нашла.</div></div>'}</div>${calc}</div>
   ${vs.length>1?`<div class="sec"><h4>Варианты моделей</h4><div class="vars">${vs.map(g=>{const m=g.m,v=it[m];const on=g.ms.includes(it._choice||it.rec||'final')&&!it._edited;
     return `<button class="var ${on?'on':''}" data-a="choose" data-m="${m}"><span class="m">${esc(g.ms.map(x=>MODELS[x]||x).join(', '))}${g.ms.includes(it.rec)?' · рекомендую':''}</span><span class="vn">${esc(v.name||'—')}</span><span class="vf">${esc(v.folder||'')}</span><span class="vp" title="Оценка самой модели – до проверки кодом. Кольцо вверху – после проверки.">${v.pct!=null?'модель '+v.pct+'%':''}</span></button>`}).join('')}</div></div>`:''}
   <div class="sec"><h4>Сейчас</h4><div style="font-size:13px"><div class="w" style="word-break:break-word"><b>${esc(it.name)}</b></div><div class="muted" style="word-break:break-word">${esc(cur)}</div><div class="faint">${fmtSize(it.size)}${it.modified?' · изменён '+esc(it.modified.slice(0,10)):''}</div></div></div>
   ${it.photo_desc?`<div class="sec"><h4>Что на фото</h4><div id="pkPhoto" style="font-size:13px"><div style="white-space:pre-wrap">${esc(it.photo_desc.seen||'Описания нет.')}</div><div class="faint">Загружаю подробности…</div></div></div>`:''}
   <div class="sec"><h4>${ic('eye')}Просмотр</h4>${openBtns(it.key,it.id)}<div id="pkPrev"><div class="skel" style="height:120px"></div></div></div>
   <div class="sec" id="pkSimW" hidden><h4>Похожие нерешённые</h4><div id="pkSim"></div></div>
   <div class="sec"><h4>Пояснения моделей</h4><div id="pkDet"><div class="skel" style="height:60px"></div></div></div></div>`;
  const k=it.key;
  api('/api/preview?key='+encodeURIComponent(k)).then(d=>{if(S.peek!==k)return;const e=$('#pkPrev');if(!e)return;
    e.innerHTML=d.kind==='image'?`<img class="bigprev previmg" draggable="false" alt="" title="Нажмите, чтобы увеличить" onclick="this.classList.toggle('zoom')" src="/api/thumb?key=${encodeURIComponent(k)}&big=1" onerror="this.src='${esc(d.thumb)}'">`+(d.text?`<div class="prev" style="margin-top:6px">${esc(d.text)}</div>`:''):(d.text?`<div class="prev">${esc(d.text)}</div>`:'<div class="faint">Текста нет.</div>')});
  api('/api/similar?key='+encodeURIComponent(k)+'&folder='+encodeURIComponent(p.folder)).then(d=>{if(S.peek!==k||!Array.isArray(d))return;
    const sm=d.filter(x=>S.byKey.has(x.key)&&!S.byKey.get(x.key)._done).slice(0,8);if(!sm.length)return;$('#pkSimW').hidden=false;
    $('#pkSim').innerHTML=sm.map(x=>`<div class="sim"><div class="t"><div>${esc(x.name)}</div><div class="faint">${esc(x.why)}</div></div><button class="btn sm" data-a="simSame" data-k="${esc(x.key)}" title="Принять этот файл с его именем в ту же папку, что выбрана сейчас">${EX()?'Перенести':'Принять'} туда же</button></div>`).join('')+
      `<button class="btn sm" style="margin-top:8px" data-a="simAll">Все ${sm.length} – туда же…</button>`;S._sim=sm.map(x=>x.key)});
  api('/api/detail?key='+encodeURIComponent(k)).then(d=>{if(S.peek!==k)return;const ph=$('#pkPhoto');
    if(ph&&d.photo_desc){const pd=d.photo_desc;ph.innerHTML=`<div style="white-space:pre-wrap">${esc(pd.seen||'Описания нет.')}</div>${pd.reason?`<div class="faint" style="white-space:pre-wrap;margin-top:6px">Почему такая папка: ${esc(pd.reason)}</div>`:''}${pd.event||pd.date?`<div class="faint" style="margin-top:4px">${[pd.event,pd.date].filter(Boolean).map(esc).join(' · ')}</div>`:''}`}
    const e=$('#pkDet');if(!e)return;
    const ms=(d.models||[]).filter(m=>m.why);e.innerHTML=ms.length?ms.map(m=>`<div class="model"><b>${esc(m.model)}</b>${m.confidence!=null?` <span class="faint">· ${esc(m.confidence)}${/\d$/.test(String(m.confidence))?'%':''}</span>`:''}<div style="white-space:pre-wrap;margin-top:2px">${esc(m.why)}</div>${m.alt?`<div class="faint">Запасная папка: ${esc(m.alt)}</div>`:''}</div>`).join(''):'<div class="faint">Пояснений нет.</div>'});
}
function openPeek(k){if(!S.byKey.has(k))return;const was=S.peek;S.peek=k;if(!was&&isMobile())history.pushState({peek:1},'');
  const i=(S._list||[]).findIndex(x=>x.key===k);if(i>=0)S.focus=i;renderPeek();markRows()}
function closePeek(fromPop){if(!S.peek)return;S.peek=null;renderPeek();markRows();if(!fromPop&&isMobile()&&history.state&&history.state.peek)history.back()}
window.addEventListener('popstate',e=>{if(S._afterPop){const r=S._afterPop;S._afterPop=null;r();return}
  if($('#modal').classList.contains('on')){closeModal();return}if(S.peek&&!(e.state&&e.state.peek))closePeek(true)});
function markRows(){$$('#view .row[data-i], #view .th[data-i]').forEach(r=>{const i=+r.dataset.i;r.classList.toggle('focus',i===S.focus);r.classList.toggle('open',r.dataset.k===S.peek);r.classList.toggle('sel',S.sel.has(r.dataset.k))});
  const l=$('#list');if(l)l.classList.toggle('selecting',S.sel.size>0);const pv=$('#photoView');if(pv)pv.classList.toggle('selecting',S.sel.size>0)}

/* ---------- панель выбранных ---------- */
function renderBulk(){
  const b=$('#bulk');const n=S.sel.size;
  if(!n){b.classList.remove('on');return}
  b.innerHTML=`<b>Выбрано ${n}</b><button class="btn sm pri" data-a="bAccept">${ic('check')}Принять</button><button class="btn sm" data-a="bFolder">${ic('folder')}В папку…</button><button class="btn sm" data-a="bName" title="Переименовать на месте, папку выбрать позже">${ic('text')}Только имя</button><button class="btn sm" data-a="bDefer">${ic('clock')}Позже</button><button class="btn sm" data-a="bQuar">${ic('trash')}Удалить</button>${S.view==='photos'&&S.photoMode!=='store'?phBulk():''}<button class="btn sm" data-a="bClear" aria-label="Снять выбор">${ic('x')}</button>`;
  b.classList.add('on');
}

/* =====================================================================
   Действия
   ===================================================================== */
async function decide(keys,decision,opts={}){
  const recs=[];
  for(const k of keys){const it=S.byKey.get(k);if(!it||it._done)continue;
    const b={key:k,decision};
    if(decision==='move'){const p=prop(it);
      if(!p.folder&&!opts.rename_only){toast(`«${it.name}»: не выбрана папка – нажмите «Изменить»`,'warn');continue}
      Object.assign(b,{folder:opts.folder||p.folder,new_name:p.name,from:p.from,choice:it._edited?'manual':p.from,edited:!!it._edited});
      if(opts.folder&&opts.folder!==p.folder){b.edited=true;b.choice='manual'}
      if(opts.rename_only){b.rename_only=true;b.choice='fix_name'}}
    if(decision==='rename'){const p=prop(it);if(!p.name){toast(`«${it.name}»: имя не предложено – нажмите «Изменить»`,'warn');continue}
      if(it.named&&it.named.name===p.name)continue;
      Object.assign(b,{new_name:p.name,from:p.from,choice:'fix_name',edited:!!it._edited})}
    recs.push(b)}
  if(!recs.length)return;
  const exec=EX();
  const list=S._list||[];const firstIdx=list.findIndex(x=>x.key===recs[0].key);
  const PARKS=['defer','leave'];const prevState=new Map(recs.map(b=>{const it=S.byKey.get(b.key);return [b.key,{named:it.named,_parked:it._parked}]}));
  for(const b of recs){const it=S.byKey.get(b.key);S.sel.delete(b.key);
    if(decision==='rename')it.named={name:b.new_name};else if(PARKS.includes(decision)&&S.lane!=='parked')it._parked=decision;else it._done=decision}
  // фокус и просмотр – на следующий файл (после «Только имя» остаёмся на том же: осталось выбрать папку)
  const gone=x=>x._done||(x._parked&&S.lane!=='parked');
  const nextKey=decision!=='rename'&&S.peek&&recs.some(b=>b.key===S.peek)?((list.slice(firstIdx+1).find(x=>!gone(x))||list.find(x=>!gone(x)))||{}).key:S.peek;
  S.peek=nextKey||null;
  const keyset=recs.map(b=>b.key);S.undo.push(keyset);
  softRender(firstIdx);
  const r=recs.length===1?[await api('/api/decide',{...recs[0],exec})]:await api('/api/bulk',{items:recs,exec});
  const arr=Array.isArray(r)?r:[r];S.pend=null;S.journal=null;S.stats=null;
  const got=new Set(arr.filter(x=>x&&x.key&&!x.error).map(x=>x.key));
  const lost=keyset.filter(k=>!got.has(k));
  if(lost.length){lost.forEach(k=>{const it=S.byKey.get(k);if(it){it._done=false;Object.assign(it,prevState.get(k)||{})}});softRender();
    toast((arr[0]&&arr[0].error)||`Не записано: ${lost.length}`,'bad');return}
  if(S.lane==='parked'&&PARKS.includes(decision))load(true);
  const fail=arr.filter(x=>x.exec&&x.exec.ok===false);
  if(fail.length){fail.forEach(x=>{const it=S.byKey.get(x.key);if(it){it._done=false;it._parked='';if(decision==='rename')it.named=null;it.failed={note:x.exec.note||''}}});softRender()} // не вышло на Диске – файл остаётся в списке
  arr.forEach(x=>{if(x.exec&&x.exec.ok){const it=S.byKey.get(x.key);if(it)it.failed=null}});
  const word=decision==='defer'?'Отложено':decision==='leave'?'Оставлено как есть':decision==='rename'?(exec?'Переименовано, место – позже':'Имя принято, место – позже'):exec?DEC[decision]:'Решение записано';
  const t=word+(recs.length>1?`: ${recs.length}`:` – ${(recs[0].new_name||S.byKey.get(recs[0].key).name)}`);
  const num=arr.filter(x=>x.exec&&x.exec.ok&&/добавлен номер/.test(x.exec.note||''));
  toast(fail.length?`${t}. Не выполнено на Диске: ${fail.length} (${fail[0].exec.note||''})`:t+(num.length?(num.length===1&&recs.length===1?` (${num[0].exec.note})`:`. Имя было занято у ${num.length} – добавлен номер _2, _3…`):''),fail.length?'warn':'',()=>undo(keyset));
}
async function undo(keys,msg){
  if(!keys){keys=S.undo.pop();if(!keys){toast('Нечего отменять');return}}else S.undo=S.undo.filter(u=>u!==keys);
  const r=await api('/api/bulk',{items:keys.map(k=>({key:k,decision:'undo'})),exec:true});
  if(r&&r.error){toast('Не отменилось: '+r.error,'bad');return}
  keys.forEach(k=>{const it=S.byKey.get(k);if(it){it._done=false;it._parked='';it.named=null}});S.stats=null;S.journal=null;S.pend=null;softRender();
  const bad=(Array.isArray(r)?r:[]).filter(x=>x.exec&&x.exec.ok===false);
  toast(bad.length?`Отменено частично: ${bad[0].exec.note||''}`:(msg||`Отменено: ${keys.length}`),bad.length?'warn':'');
  load(true); // файлы, решённые в прошлый раз, возвращаются в разбор
}
function softRender(focusIdx){
  const y=$('#main').scrollTop;render();$('#main').scrollTop=y;
  if(focusIdx!=null&&S._list&&S._list.length){S.focus=Math.min(Math.max(0,focusIdx),Math.min(S._list.length,S.limit)-1);markRows()}
}
function curItem(){if(S.peek)return S.byKey.get(S.peek);const l=S._list||[];return S.focus>=0?l[S.focus]:null}
function targetKeys(){return S.sel.size?[...S.sel]:(curItem()?[curItem().key]:[])}

/* ---------- окно правки ---------- */
function editDialog(it,cb){
  const p=prop(it);
  const opts=[...new Set(['final','gemma','qwen','haiku','recheck'].map(m=>it[m]&&it[m].folder).concat([(it.q||{}).folder_fix]).filter(Boolean))];
  openModal(`<div class="dlg"><div class="dh"><b>Изменить имя и папку</b><button class="ib" data-a="closeModal" aria-label="Закрыть">${ic('x')}</button></div><div class="db">
   <div class="faint" style="font-size:12.5px;word-break:break-word">${esc(it.name)}${curPath(it)?' · '+esc(curPath(it)):''}</div>
   <label class="fl" for="eName">Новое имя</label><input class="inp" id="eName" value="${esc(p.name)}" spellcheck="false" autocomplete="off">
   <div class="namepv" id="ePv">${nameHTML(p.name)}</div>
   <div class="edrow"><span class="edl">Направление</span><div class="qchips dir" id="eDir"></div></div>
   <div class="edrow"><span class="edl">Тип</span><div class="qchips" id="eTypes"></div></div>
   <div class="faint" style="font-size:12px;margin-top:4px">Направление и тип меняются отдельно: отчёт или письмо бывает и исходящим, и входящим. Дату можно поправить прямо в имени.</div>
   <label class="fl" for="eFold">Папка</label><input class="inp" id="eFold" value="${esc(p.folder)}" spellcheck="false" autocomplete="off" placeholder="Начните вводить – подскажу существующие папки">
   <div class="ac" id="eAc"></div>
   ${opts.length?`<div class="qchips">${opts.map(f=>`<button data-f="${esc(f)}" title="${esc(f)}">${esc(f.split('/').slice(-2).join(' › '))}</button>`).join('')}</div>`:''}
   <div class="live" id="eLive"></div></div>
   <div class="df"><button class="btn" data-a="eRename" title="Новое имя, файл остаётся в своей папке – и уходит из разбора">${ic('text')}Только имя</button><button class="btn" data-a="eFolderOnly" title="Перенести в выбранную папку со старым именем">${ic('folder')}Только папка</button><span class="sp"></span><button class="btn ghost" data-a="closeModal">Отмена</button><button class="btn pri" data-a="eSave">${MV().save} <kbd style="background:transparent;color:inherit;border-color:currentColor">Enter</kbd></button></div></div>`);
  const nm=$('#eName'),fd=$('#eFold'),ac=$('#eAc');let acSel=-1;
  const check=debounce(async()=>{const r=await api(`/api/app/check?key=${encodeURIComponent(it.key)}&name=${encodeURIComponent(nm.value)}&folder=${encodeURIComponent(fd.value)}&root=${encodeURIComponent(it.root||'')}`);
    const e=$('#eLive');if(!e||r.error)return;const cs=(r.checks||[]).filter(c=>c.level!=='ok');
    const fv=fd.value.trim().replace(/^\/+|\/+$/g,'');
    if(fv&&S.folders&&!S.folders.includes(fv))cs.unshift({level:'warn',msg:`Папки «${fv}» ещё нет – она будет создана при переносе`});
    e.innerHTML=cs.map(c=>`<div class="wl ${c.level}"><span class="ico">${LVL[c.level][0]}</span><div>${esc(c.msg)}${c.fix&&c.fix!==nm.value?` <button class="btn sm ghost" data-fix="${esc(c.fix)}">Исправить</button>`:''}</div></div>`).join('')||'<div class="wl ok"><span class="ico">✓</span><div>Проверка замечаний не нашла.</div></div>'},350);
  const upd=()=>{$('#ePv').innerHTML=nameHTML(nm.value);check();marks()};
  nm.addEventListener('input',upd);
  const T=['Рапорт','Прошение','Отчёт','Письмо','Приглашение','План','Положение','Сценарий','Договор','Справка','Протокол','Методический-материал'];
  const marks=()=>{const ps=nm.value.replace(/\.[^.]{1,6}$/,'').split('_');const d=(ps.find(x=>/^(Исх|Вх)(-\d+)?$/.test(x))||'').split('-')[0];const t=ps.find(x=>TYPES.has(x))||'';
    $$('#eDir button').forEach(b=>b.classList.toggle('on',b.dataset.t===d||(!d&&b.dataset.t==='')));$$('#eTypes button').forEach(b=>b.classList.toggle('on',b.dataset.t===t))};
  $('#eDir').innerHTML=[['Исх','p-out','Исходящий – составил и отправил отдел (номер не обязателен)'],['Вх','p-in','Входящий – пришёл в отдел от другой организации или человека'],['','','Без метки – внутренний или личный документ, методичка']]
    .map(([t,c,ti])=>`<button data-t="${t}" class="${c}" title="${ti}">${t||'без метки'}</button>`).join('');
  $('#eTypes').innerHTML=T.map(t=>`<button data-t="${t}">${t.replace('Методический-материал','Методичка')}</button>`).join('');
  const onChip=e=>{const t=e.target.closest('[data-t]');if(!t)return;nm.value=t.dataset.t===''?dropDir(nm.value):insertPart(nm.value,t.dataset.t);upd();nm.focus()};
  $('#eDir').addEventListener('click',onChip);$('#eTypes').addEventListener('click',onChip);
  marks();
  const showAc=async()=>{if(!S.folders){const f=await api('/api/folders');S.folders=Array.isArray(f)?f:[]}
    const qq=fd.value.toLowerCase().replace(/ё/g,'е').split(/[\s/]+/).filter(Boolean);
    if(!qq.length){ac.classList.remove('on');return}
    const res=S.folders.filter(f=>{const l=f.toLowerCase().replace(/ё/g,'е');return qq.every(w=>l.includes(w))}).sort((a,b)=>a.length-b.length).slice(0,12);
    acSel=-1;ac.innerHTML=res.map(f=>`<button data-f="${esc(f)}">${esc(f).replace(new RegExp('('+qq.map(w=>w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')).join('|')+')','gi'),'<mark>$1</mark>')}</button>`).join('');
    ac.classList.toggle('on',res.length>0)};
  fd.addEventListener('input',()=>{showAc();check()});fd.addEventListener('focus',showAc);
  fd.addEventListener('keydown',e=>{const bs=$$('button',ac);if(!ac.classList.contains('on')||!bs.length)return;
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();acSel=(acSel+(e.key==='ArrowDown'?1:-1)+bs.length)%bs.length;bs.forEach((b,i)=>b.classList.toggle('on',i===acSel));bs[acSel].scrollIntoView({block:'nearest'})}
    else if(e.key==='Enter'&&acSel>=0){e.preventDefault();e.stopPropagation();fd.value=bs[acSel].dataset.f;ac.classList.remove('on');check()}});
  $('#modal').onclick=e=>{const f=e.target.closest('[data-f]');if(f){fd.value=f.dataset.f;ac.classList.remove('on');check();return}
    const fx=e.target.closest('[data-fix]');if(fx){nm.value=fx.dataset.fix;upd();return}
    if(e.target===$('#modal'))closeModal()};
  const save=(ro,keepName)=>{const n=keepName?curName(it):nm.value.trim(),f=fd.value.trim().replace(/^\/+|\/+$/g,'');if(!n){nm.focus();return}
    if(!ro&&!f){fd.focus();toast('Укажите папку','warn');return}
    closeModal().then(()=>cb({name:n,folder:f,rename_only:ro}))};
  S._modalSave=()=>save(false);S._modalRename=()=>save(true);S._modalFolder=()=>save(false,true);
  if(!S.folders)api('/api/folders').then(f=>{S.folders=Array.isArray(f)?f:[];check()});
  setTimeout(()=>{nm.focus();const m=/\.[^.]+$/.exec(nm.value);nm.setSelectionRange(0,m?m.index:nm.value.length)},30);check();
}
const curName=it=>(it.named&&it.named.name)||it.name;
function dropDir(name){const m=/(\.[^.]{1,6})$/.exec(name);const ext=m?m[1]:'';return (ext?name.slice(0,-ext.length):name).split('_').filter(p=>!/^(Исх|Вх)(-\d+)?$/.test(p)).join('_')+ext}
function insertPart(name,t){
  const m=/(\.[^.]{1,6})$/.exec(name);const ext=m?m[1]:'';let ps=(ext?name.slice(0,-ext.length):name).split('_');
  if(t==='Исх'||t==='Вх'){const i=ps.findIndex(p=>/^(Исх|Вх)(-\d+)?$/.test(p));const num=i>=0?(ps[i].split('-')[1]||''):'';if(i>=0)ps.splice(i,1);
    const pos=/^(19|20)\d{2}/.test(ps[0]||'')?1:0;ps.splice(pos,0,t+(num?'-'+num:''))}
  else{const i=ps.findIndex(p=>TYPES.has(p));if(i>=0)ps[i]=t;else{let pos=0;while(pos<ps.length&&(/^(19|20)\d{2}/.test(ps[pos])||/^(Исх|Вх)(-\d+)?$/.test(ps[pos])))pos++;ps.splice(pos,0,t)}}
  return ps.join('_')+ext;
}
function editItem(it){const was=prop(it);editDialog(it,({name,folder,rename_only})=>{
  // «ваша правка» (и пример для обучения) – только если имя или папка правда изменились
  const changedNow=name!==was.name||(!rename_only&&folder!==was.folder);
  if(changedNow){it._name=name;if(!rename_only)it._folder=folder;it._edited=true}
  decide([it.key],'move',{rename_only})})}
function folderForMany(keys){
  const it={key:keys[0],name:`${keys.length} файлов`,root:'',folder:'',q:{}};
  openModal(`<div class="dlg"><div class="dh"><b>${EX()?'Перенести':'Назначить'} ${plural(keys.length,'файл','файла','файлов')} в одну папку</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   <div class="muted" style="font-size:13px">Имена – как предложено для каждого файла. Это решение станет примером для обучения.</div>
   <label class="fl" for="mFold">Папка</label><input class="inp" id="mFold" autocomplete="off"><div class="ac" id="mAc"></div></div>
   <div class="df"><span class="sp"></span><button class="btn" data-a="closeModal">Отмена</button><button class="btn pri" id="mGo">${MV().verb}</button></div></div>`);
  const fd=$('#mFold'),ac=$('#mAc');
  fd.addEventListener('input',async()=>{if(!S.folders){const f=await api('/api/folders');S.folders=Array.isArray(f)?f:[]}
    const qq=fd.value.toLowerCase().replace(/ё/g,'е').split(/[\s/]+/).filter(Boolean);
    const res=qq.length?S.folders.filter(f=>qq.every(w=>f.toLowerCase().replace(/ё/g,'е').includes(w))).sort((a,b)=>a.length-b.length).slice(0,12):[];
    ac.innerHTML=res.map(f=>`<button data-f="${esc(f)}">${esc(f)}</button>`).join('');ac.classList.toggle('on',res.length>0)});
  $('#modal').onclick=e=>{const f=e.target.closest('[data-f]');if(f){fd.value=f.dataset.f;ac.classList.remove('on')}if(e.target===$('#modal'))closeModal()};
  $('#mGo').onclick=()=>{const f=fd.value.trim().replace(/^\/+|\/+$/g,'');if(!f){fd.focus();return}
    keys.forEach(k=>{const x=S.byKey.get(k);if(x){x._folder=f;x._edited=true}});closeModal().then(()=>decide(keys,'move'))};
  S._modalSave=()=>$('#mGo').click();setTimeout(()=>fd.focus(),30);
}

/* ---------- окна, меню, тосты ---------- */
function openModal(html){const m=$('#modal');m.innerHTML=html;m.classList.add('on');m.onclick=e=>{if(e.target===m)closeModal()};S._modalSave=null;S._modalRename=null;
  if(isMobile())history.pushState({modal:1},'')}
// На телефоне окно – запись в истории (кнопка «Назад» Android закрывает его). Закрываем через history.back()
// и продолжаем только после popstate – иначе «назад» догонит следующий переход и отменит его.
function closeModal(){const m=$('#modal');if(!m.classList.contains('on'))return Promise.resolve();m.classList.remove('on');m.innerHTML='';S._modalSave=null;
  if(isMobile()&&history.state&&history.state.modal)return new Promise(r=>{S._afterPop=r;history.back();setTimeout(()=>{if(S._afterPop===r){S._afterPop=null;r()}},500)});
  return Promise.resolve()}
function confirmDlg(title,body,okText,cb,danger){
  openModal(`<div class="dlg"><div class="dh"><b>${esc(title)}</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">${body}</div>
   <div class="df"><span class="sp"></span><button class="btn" data-a="closeModal">Отмена</button><button class="btn pri ${danger?'danger':''}" id="cOk">${esc(okText)}</button></div></div>`);
  $('#cOk').onclick=()=>closeModal().then(cb);S._modalSave=()=>$('#cOk').click();setTimeout(()=>$('#cOk').focus(),30);
}
function toast(msg,kind='',onUndo){
  const t=document.createElement('div');t.className='toast '+kind;t.innerHTML=`<span class="t">${esc(msg)}</span>`+(onUndo?`<button>Отменить</button>`:'')+`<button aria-label="Закрыть" class="x">${ic('x')}</button>`;
  $('#toasts').appendChild(t);
  if(onUndo)t.querySelector('button').onclick=()=>{t.remove();onUndo()};
  t.querySelector('.x').onclick=()=>t.remove();
  // время жизни: с «Отменить» – 10 с; пока курсор или палец на тосте – не исчезает
  let life=onUndo?10000:kind==='bad'?9000:3500,tm;const arm=()=>{tm=setTimeout(()=>t.remove(),life)};
  t.addEventListener('mouseenter',()=>clearTimeout(tm));t.addEventListener('mouseleave',()=>{life=2500;arm()});arm();
  while($('#toasts').children.length>4)$('#toasts').firstChild.remove();
}
function showMenu(x,y,items){
  const m=$('#menu');m.innerHTML=items.map(i=>i==='-'?'<hr>':`<button class="${i.danger?'danger':''}" data-mi="${i.id}">${ic(i.icon||'arrow')}${esc(i.t)}${i.k?`<kbd>${i.k}</kbd>`:''}</button>`).join('');
  m.classList.add('on');const r=m.getBoundingClientRect();
  m.style.left=Math.max(8,Math.min(x,innerWidth-r.width-8))+'px';m.style.top=Math.max(8,Math.min(y,innerHeight-r.height-8))+'px';
  m.onclick=e=>{const b=e.target.closest('[data-mi]');if(!b)return;hideMenu();const f=items.find(i=>i.id===b.dataset.mi);f&&f.run()};
}
function hideMenu(){$('#menu').classList.remove('on')}
function rowMenu(it,x,y){
  const k=it.key;const p=prop(it);
  showMenu(x,y,[
   {id:'acc',t:MV().acc,icon:'check',k:'Enter',run:()=>decide([k],'move')},
   {id:'ed',t:'Изменить имя и папку',icon:'edit',k:'E',run:()=>editItem(it)},
   {id:'nm',t:'Принять только имя – папку выбрать позже',icon:'text',run:()=>decide([k],'rename')},
   {id:'ren',t:'Переименовать и оставить в этой папке насовсем',icon:'pin',run:()=>decide([k],'move',{rename_only:true})},
   {id:'op',t:'Подробности',icon:'eye',k:'Space',run:()=>openPeek(k)},'-',
   it._parked?{id:'up',t:'Вернуть в разбор',icon:'undo',run:()=>undo([k],'Возвращено в разбор')}:{id:'def',t:'Отложить',icon:'clock',k:'S',run:()=>decide([k],'defer')},
   {id:'lv',t:'Оставить как есть',icon:'pin',k:'L',run:()=>decide([k],'leave')},
   {id:'q',t:'Удалить (в карантин)',icon:'trash',k:'Q',danger:true,run:()=>decide([k],'quarantine')},'-',
   {id:'cp',t:'Копировать предложенное имя',icon:'copy',run:()=>{navigator.clipboard&&navigator.clipboard.writeText(p.name);toast('Имя скопировано')}},
   {id:'cf',t:'Копировать путь папки',icon:'folder',run:()=>{navigator.clipboard&&navigator.clipboard.writeText(p.folder);toast('Путь скопирован')}}]);
}

/* ---------- доступ из интернета: пароль задаётся только на ПК, на телефоне – вход и выход ---------- */
function authLoad(){return api('/api/app/auth').then(j=>{if(!j.error){S.auth=j;if(S.view==='settings')softRender()}return j})}
function webText(){const a=S.auth;if(!a)return 'Проверяю…';const t=a.tunnel||{};
  const addr=t.host?`Адрес: <b>https://${esc(t.host)}</b> – ${t.running?'туннель работает':'<span style="color:var(--warn)">туннель сейчас не запущен</span>'}.`:'Адрес в интернете ещё не настроен.';
  return `${addr} ${a.set?`Пароль задан${a.sessions?`, входов с других устройств: ${a.sessions}`:''}. На этом компьютере пароль не спрашивается.`:'Пароль не задан – из интернета программа не откроется.'}${a.remote?' Вы зашли через интернет.':''}`}
function webBtns(){const a=S.auth;if(!a)return '';
  if(a.remote)return `<button class="btn" data-a="webLogout">Выйти на этом устройстве</button>`;
  return `<button class="btn ${a.set?'':'pri'}" data-a="webPass">${a.set?'Сменить пароль':'Задать пароль'}</button>${a.set?`<button class="btn ghost" data-a="webClear">Закрыть доступ</button>`:''}`}
function webPass(){
  openModal(`<div class="dlg" style="width:min(420px,100%)"><div class="dh"><b>Пароль для входа из интернета</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   <p style="margin-top:0" class="muted">Этот пароль спросит страница входа на телефоне или в чужом браузере. Не короче 8 знаков. Хранится только его зашифрованный отпечаток; новый пароль сбрасывает все прежние входы.</p>
   <input class="inp" id="wp1" type="password" autocomplete="new-password" placeholder="Новый пароль">
   <input class="inp" id="wp2" type="password" autocomplete="new-password" placeholder="Ещё раз" style="margin-top:8px">
   <div id="wpErr" class="ainote" style="display:none;color:var(--bad)"></div>
   <div style="display:flex;justify-content:flex-end;margin-top:12px"><button class="btn pri" id="wpGo">Сохранить</button></div></div></div>`);
  setTimeout(()=>$('#wp1')&&$('#wp1').focus(),50);
  const err=m=>{const b=$('#wpErr');b.style.display='block';b.textContent=m};
  $('#wpGo').onclick=async()=>{const a=$('#wp1').value,b=$('#wp2').value;
    if(a.length<8){err('Не короче 8 знаков');return} if(a!==b){err('Пароли не совпадают');return}
    const r=await api('/api/app/auth/set',{password:a});$('#wp1').value=$('#wp2').value='';
    if(!r.ok){err(r.error||'не сохранилось');return}
    closeModal();toast('Пароль сохранён');authLoad()};
}

/* ---------- мастер «Настроить ИИ»: ИИ на компьютере (Ollama) или облачный по ключу API ---------- */
const AIP={ollama:'ИИ на этом компьютере',openrouter:'OpenRouter (облачный, по ключу)',gemini:'Google Gemini (облачный, по ключу)',opencode_app:'OpenCode (подключения из приложения)',custom:'Свой адрес (OpenAI-совместимый)'};
function aiNowText(){const a=S.ai;if(!a)return 'ИИ на этом компьютере (Ollama) или облачный по ключу API.';
  return `Сейчас: <b>${esc(AIP[a.provider]||a.provider)}</b>${a.model?` · ${esc(a.model)}`:''}. ${a.provider==='ollama'?esc(a.ollama.note):''}`}
async function aiLoad(hw){const j=await api('/api/app/ai'+(hw?'?hw=1':''));if(!j.error)S.ai=j;return j}
async function aiWizard(step){
  const a=S.ai&&!step?S.ai:await aiLoad(!S.ai);if(a.error){toast('Не получилось: '+a.error,'warn');return}
  const hw=a.hw||{},ol=a.ollama||{};
  const gpu=(hw.gpus||[]).map(g=>esc(g.name)+(g.vram?` (${g.vram} ГБ)`:'')).join(', ')||'не определилась';
  openModal(`<div class="dlg"><div class="dh"><b>Настроить ИИ</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   <p style="margin-top:0">ИИ читает документ и предлагает имя и папку. Его можно запускать на этом компьютере или в облаке по ключу API.</p>
   <div class="ainote"><b>Ваш компьютер:</b> память ${hw.ram||'?'} ГБ, видеокарта: ${gpu}.<br>${esc(hw.verdict||'')}</div>
   <div class="aiopt">
    <button class="${hw.local_ok?'rec':''}" data-ai="ollama"><b>На этом компьютере</b><small>Бесплатно, документы не уходят в интернет. Нужна видеокарта NVIDIA от 6 ГБ.${hw.local_ok?' Рекомендую.':''}</small></button>
    <button class="${hw.local_ok?'':'rec'}" data-ai="gemini"><b>Google Gemini</b><small>Есть бесплатный уровень с дневным лимитом. Подходит для пробы.</small></button>
    <button data-ai="opencode_app"><b>OpenCode</b><small>Использует подключения, которые вы уже настроили в приложении OpenCode (например, Anthropic). Ключ здесь не нужен.</small></button>
    <button data-ai="openrouter"><b>OpenRouter</b><small>Сотни моделей, платите только за разобранное: около 1–3 $ за тысячу документов.</small></button>
     <button data-ai="custom"><b>Свой адрес</b><small>Любой сервер с OpenAI-совместимым адресом: другой компьютер в сети (http://192.168.x.x:1234/v1) или облачный сервис.</small></button>
   </div>
   <div class="ainote">Сейчас выбрано: <b>${esc(AIP[a.provider]||a.provider)}</b>${a.model?' · '+esc(a.model):''}.</div></div></div>`);
  $$('[data-ai]').forEach(b=>b.onclick=()=>b.dataset.ai==='ollama'?aiLocal():b.dataset.ai==='custom'?aiCustom():b.dataset.ai==='opencode_app'?aiOpencode():aiCloud(b.dataset.ai));
}
async function openFile(key,id,reveal){ // файл – в программе по умолчанию на этом ПК (os.startfile, без браузера); нет на месте – на Google Диске браузером по умолчанию
  if(LOCALWIN){const r=await api('/api/app/openfile?key='+encodeURIComponent(key)+(reveal?'&reveal=1':''));
    if(r&&r.ok){toast(r.revealed?(reveal?'Показал файл в папке':'Это программа или скрипт – показал в папке, сам не запускаю'):'Открываю файл…');return}
    if(r&&r.can_drive&&!reveal){toast('Файла нет на месте – открываю на Google Диске','warn');openDrive(key);return}
    toast((r&&r.error)||'Файл не открылся','bad');return}
  if(id&&!/^sbx|^sandbox/.test(id))window.open('https://drive.google.com/file/d/'+encodeURIComponent(id)+'/view','_blank','noopener');
  else toast('Открыть файл можно на компьютере с программой','warn')}
const openBtns=(key,id)=>`<div class="obtns"><button class="btn sm" data-a="openFile" data-k="${esc(key)}" data-id="${esc(id||'')}">${ic('eye')}Открыть файл</button>${LOCALWIN?`<button class="btn sm ghost" data-a="revealFile" data-k="${esc(key)}">${ic('folder')}Показать в папке</button>`:''}</div>`;
function aiOpen(url){api('/api/app/open?url='+encodeURIComponent(url)).then(r=>{if(!r||!r.ok)window.open(url,'_blank','noopener')})}
async function aiLocal(){
  const a=await aiLoad(),hw=a.hw||{},ol=a.ollama||{};const have=ol.models||[];
  // уже скачанная проверенная модель лучше рекомендации «по видеокарте»: она у вас уже работает
  const KD=['qwen3.8:27b','gemma4:26b-a4b','gemma4:12b','gemma4:e4b'],KV=['gemma4:26b-a4b','gemma4:12b','gemma4:e4b'];
  const rec=KD.find(m=>have.includes(m))||hw.local_model||'gemma4:e4b',recv=KV.find(m=>have.includes(m))||hw.local_vision||rec;const pl=a.pull||{};
  openModal(`<div class="dlg"><div class="dh"><button class="ib" data-a="aiBack">${ic('back')}</button><b>ИИ на этом компьютере</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   ${ol.running?`<p style="margin-top:0">Ollama работает. ${have.length?'Установлены модели: <b>'+have.map(esc).join(', ')+'</b>.':'Моделей пока нет.'}</p>`:
   `<p style="margin-top:0">Для ИИ на компьютере нужна бесплатная программа <b>Ollama</b>. Она ставится как обычная программа, терминал не нужен.</p>
    <ol class="steps"><li>Нажмите «Скачать Ollama» – откроется её сайт. Скачайте установщик для Windows и запустите его.</li>
    <li>После установки Ollama работает сама (значок ламы у часов).</li><li>Вернитесь сюда и нажмите «Проверить снова».</li></ol>
    <div style="display:flex;gap:8px"><button class="btn pri" data-a="aiGetOllama">Скачать Ollama</button><button class="btn" data-a="aiRecheck">Проверить снова</button></div>`}
   ${ol.running?`<p><b>Рекомендую:</b> ${esc(rec)}${recv!==rec?` и ${esc(recv)} для фото`:''}${have.includes(rec)?' – уже скачаны.':` (около ${hw.local_size||'?'} ГБ на диске).`}
     ${hw.local_ok?'':' Видеокарта слабая или не определилась: модель будет работать медленно.'}</p>
    <label class="muted" style="font-size:13px">Модель для документов</label>
    <select class="inp" id="aiLm">${[...new Set([...have.filter(m=>!/embed|bge/.test(m)),rec])].map(m=>`<option ${m===(a.provider==='ollama'&&a.model||rec)?'selected':''}>${esc(m)}</option>`).join('')}</select>
    <label class="muted" style="font-size:13px;display:block;margin-top:8px">Модель для фото (должна понимать картинки)</label>
    <select class="inp" id="aiLv">${[...new Set([...have.filter(m=>!/embed|bge|qwen3\.8/.test(m)),recv])].map(m=>`<option ${m===(a.provider==='ollama'&&a.vision||recv)?'selected':''}>${esc(m)}</option>`).join('')}</select>
    <div id="aiPull" class="ainote" style="display:${pl.busy||pl.error?'block':'none'}"></div>
    <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap"><button class="btn" data-a="aiPullGo">Скачать выбранные модели</button><span class="sp" style="flex:1"></span><button class="btn pri" data-a="aiUseLocal">Использовать</button></div>
    <p class="faint" style="font-size:12px">Скачивание идёт в фоне через Ollama, окно можно закрыть. Одновременно на видеокарте держится одна модель.</p>`:''}
  </div></div>`);
  if(pl.busy)aiPullWatch();
}
function aiPullWatch(){clearTimeout(S._aiPullT);const box=$('#aiPull');if(!box)return;
  api('/api/app/ai/pull').then(p=>{const b=$('#aiPull');if(!b)return;b.style.display='block';
    const pc=p.total?Math.round(100*p.done/p.total):0;
    b.innerHTML=p.error?`Не получилось скачать ${esc(p.model)}: ${esc(p.error)}`:p.busy?`Скачиваю ${esc(p.model)}: ${esc(p.status)} ${p.total?pc+'%':''}<div class="aibar"><i style="width:${pc}%"></i></div>`:`${esc(p.model)}: ${esc(p.status||'готово')}`;
    if(p.busy)S._aiPullT=setTimeout(aiPullWatch,1500);else if(S._aiQueue&&S._aiQueue.length){api('/api/app/ai/pull',{model:S._aiQueue.shift()}).then(()=>setTimeout(aiPullWatch,800))}else if(!p.error)aiLoad().then(()=>toast('Модель скачана'))})}
async function aiOpencode(){
  const a=await aiLoad(),oc=await api('/api/app/ai/oc').catch(()=>null)||{running:false,note:'нет связи с программой',models:[]};
  const cur=a.provider==='opencode_app'?a.model:'';
  openModal(`<div class="dlg"><div class="dh"><button class="ib" data-a="aiBack">${ic('back')}</button><b>OpenCode</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   ${oc.running?`<p style="margin-top:0">OpenCode работает. Модели ниже – из подключений, которые вы настроили в самом OpenCode (например, Anthropic). Ключи здесь не нужны и не сохраняются.</p>
    <label class="muted" style="font-size:13px">Модель для разбора</label>
    <select class="inp" id="ocModel">${(oc.models||[]).map(m=>`<option value="${esc(m.id)}" ${m.id===cur?'selected':''}>${esc(m.name)} · ${esc(m.id.split(':')[0])}</option>`).join('')||'<option value="">Подключённых моделей нет – подключите провайдера в OpenCode</option>'}</select>
    <div id="ocRes" class="ainote" style="display:none"></div>
    <div style="display:flex;gap:8px;margin-top:12px"><button class="btn" id="ocTest">Проверить</button><span class="sp" style="flex:1"></span><button class="btn pri" id="ocUse">Использовать</button></div>`
   :`<p style="margin-top:0">${esc(oc.note||'OpenCode не запущен.')}</p><p class="faint" style="font-size:12px">Откройте приложение OpenCode на этом компьютере: его сервис работает в фоне.</p><button class="btn" id="ocRecheck">Проверить снова</button>`}
  </div></div>`);
  if(!oc.running){$('#ocRecheck').onclick=aiOpencode;return}
  $('#ocTest').onclick=async()=>{const v=$('#ocModel').value,box=$('#ocRes');box.style.display='block';box.textContent='Проверяю…';
    const r=await api('/api/app/ai/test',{p:'opencode_app',model:v});box.textContent=(r&&r.note)||'Нет ответа'};
  $('#ocUse').onclick=async()=>{const v=$('#ocModel').value;if(!v){toast('Выберите модель','warn');return}
    const r=await api('/api/app/ai/use',{p:'opencode_app',model:v,vision:v});
    if(r&&r.ok){toast('Разбор будет через OpenCode: '+v);closeModal()}else toast((r&&r.error)||'Не сохранилось','bad')};
}
const GUIDE={
 gemini:{t:'Google Gemini',price:'Бесплатный уровень: несколько запросов в минуту и ограничение в день – хватает на десятки или сотни файлов в день. Когда лимит кончится, программа подождёт и продолжит.',
  steps:['Нажмите «Открыть Google AI Studio» и войдите своим аккаунтом Google.','Нажмите «Create API key» (Создать ключ API). Если попросит проект – выберите любой или создайте новый.','Нажмите на значок копирования рядом с ключом.','Вернитесь сюда, вставьте ключ в поле ниже и нажмите «Сохранить и проверить».'],
  privacy:'На бесплатном уровне Google может использовать присланные тексты для улучшения своих сервисов. Документы с личными данными лучше разбирать ИИ на компьютере или на платном уровне.',open:'Открыть Google AI Studio'},
 openrouter:{t:'OpenRouter',price:'Есть бесплатные модели (в списке отмечены как бесплатные) – для пробы, с дневным лимитом. Платные: платите только за разобранное. Рекомендую DeepSeek V4.1 Flash: хорошо понимает русский, читает фото, около 2–3 $ за тысячу документов. Самая дешёвая из толковых – Qwen 4 35B (меньше 1 $ за тысячу), но проверьте её на десятке файлов.',
  steps:['Нажмите «Открыть OpenRouter» и зарегистрируйтесь (Sign up) – можно через Google.','Пополните счёт: Settings → Credits → Add credits, карта. Для начала хватит 5 $.','Откройте Settings → Keys → Create key, дайте ключу любое имя и скопируйте его (он показывается один раз).','Вернитесь сюда, вставьте ключ в поле ниже и нажмите «Сохранить и проверить».'],
  privacy:'Тексты документов уходят выбранной модели через OpenRouter. Для документов с личными данными надёжнее ИИ на компьютере.',open:'Открыть OpenRouter'}};
function aiCustom(){const a=S.ai||{};
  openModal(`<div class="dlg"><div class="dh"><button class="ib" data-a="aiBack">${ic('back')}</button><b>Свой адрес ИИ</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   <p style="margin-top:0">Подойдёт любой сервер с OpenAI-совместимым адресом chat/completions: например LM Studio на другом компьютере в сети или облачный сервис, который даёт такой адрес.</p>
   <label class="muted" style="font-size:13px">Адрес (с /v1, если сервер его использует)</label><input class="inp" id="cuBase" value="${esc(a.custom_base||'')}" placeholder="http://192.168.1.20:1234/v1">
   <label class="muted" style="font-size:13px;display:block;margin-top:8px">Модель для документов</label><input class="inp" id="cuModel" value="${esc(a.model||'')}" placeholder="имя модели на сервере">
   <label class="muted" style="font-size:13px;display:block;margin-top:8px">Ключ API (если нужен; сохраняется только на этом компьютере)</label><input class="inp" id="cuKey" type="password" placeholder="необязательно">
   <div style="display:flex;gap:8px;margin-top:12px"><span class="sp" style="flex:1"></span><button class="btn pri" data-a="aiCustomSave">Сохранить и проверить</button></div>
   <p class="faint" style="font-size:12px">Ключ и адрес сохраняются на этом компьютере. Используйте только свои серверы и доверенные сервисы.</p></div></div>`);
}
async function aiCloud(pv){
  const a=await aiLoad();const g=GUIDE[pv],P=a.providers[pv];
  openModal(`<div class="dlg"><div class="dh"><button class="ib" data-a="aiBack">${ic('back')}</button><b>${esc(g.t)}</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   <p style="margin-top:0">${esc(g.price)}</p>
   <ol class="steps">${g.steps.map(x=>`<li>${esc(x)}</li>`).join('')}</ol>
   <button class="btn" id="aiSite">${esc(g.open)}</button>
   <div class="ainote">${esc(g.privacy)}</div>
   <label class="muted" style="font-size:13px">Ключ API ${a.keys[pv]?'<span class="chip ok">сохранён</span>':''}</label>
   <div class="pick"><input class="inp" id="aiKey" type="password" autocomplete="off" placeholder="${a.keys[pv]?'ключ сохранён – вставьте новый, чтобы заменить':'вставьте ключ сюда (Ctrl+V)'}"><button class="btn" id="aiSave">Сохранить и проверить</button></div>
   <div id="aiRes" class="ainote" style="display:none"></div>
   <div id="aiModels" style="margin-top:10px">${a.keys[pv]?'<div class="skel" style="height:34px"></div>':''}</div>
   <div style="display:flex;gap:8px;margin-top:12px"><button class="btn ghost" id="aiForget" ${a.keys[pv]?'':'disabled'}>Удалить ключ</button><span class="sp" style="flex:1"></span><button class="btn pri" id="aiUse" ${a.keys[pv]?'':'disabled'}>Использовать</button></div>
   <p class="faint" style="font-size:12px">Ключ хранится только на этом компьютере, в папке данных программы, и никуда не передаётся, кроме самого сервиса.</p></div></div>`);
  $('#aiSite').onclick=()=>aiOpen(P.keys_url);
  const res=(ok,msg)=>{const b=$('#aiRes');b.style.display='block';b.innerHTML=(ok?'✓ ':'✗ ')+esc(msg);b.style.color=ok?'var(--good)':'var(--bad)'};
  const loadModels=async()=>{const box=$('#aiModels');if(!box)return;const m=await api('/api/app/ai/models?p='+pv);
    if(m.error){box.innerHTML=`<div class="faint">Список моделей не загрузился: ${esc(m.error)}</div>`;return}
    const cur=a.provider===pv&&a.model||P.model;
    box.innerHTML=`<label class="muted" style="font-size:13px">Модель</label><select class="inp" id="aiM">${m.models.map(x=>`<option value="${esc(x.id)}" ${x.id===cur?'selected':''}>${x.note?'★ '+esc(x.note):esc(x.name)}${x.per1000!=null?` · ≈${x.per1000} $ за 1000 документов`:''}${x.image?'':' · без фото'}</option>`).join('')}</select><div class="faint" style="font-size:12px;margin-top:4px">★ – проверенные варианты. Цена – грубая оценка: документ около 15 тыс. токенов вместе с правилами.</div>`};
  if(a.keys[pv])loadModels();
  $('#aiSave').onclick=async()=>{const k=$('#aiKey').value.trim();if(!k){res(false,'Вставьте ключ');return}
    const s=await api('/api/app/ai/key',{p:pv,key:k});if(s.error||s.ok===false){res(false,s.error||'не сохранилось');return}
    $('#aiKey').value='';res(true,'Ключ сохранён, проверяю…');const t=await api('/api/app/ai/test',{p:pv,model:($('#aiM')||{}).value||P.model});
    res(t.ok,t.ok?'Работает: '+t.note:t.note||t.error);$('#aiUse').disabled=false;$('#aiForget').disabled=false;loadModels()};
  $('#aiForget').onclick=()=>api('/api/app/ai/forget',{p:pv}).then(()=>{toast('Ключ удалён');if(a.provider===pv)api('/api/app/ai/use',{p:'ollama'}).then(()=>aiLoad());aiCloud(pv)});
  $('#aiUse').onclick=async()=>{const m=($('#aiM')||{}).value||P.model;const t=await api('/api/app/ai/test',{p:pv,model:m});
    if(!t.ok){res(false,t.note||t.error);return}
    const u=await api('/api/app/ai/use',{p:pv,model:m,vision:m});if(u.error||u.ok===false){res(false,u.error);return}
    await aiLoad();closeModal();toast('Готово: файлы теперь разбирает '+g.t+' · '+m);if(S.view==='settings')render()};
}

/* ---------- руководство «Как это работает»: пошаговый показ, куда нажать и зачем ---------- */
const TOUR=[
 {t:'Добро пожаловать',x:'Архивариус разбирает документы и фото на Google Диске: даёт каждому файлу понятное имя и кладёт в нужную папку. Предлагает ИИ, решаете вы.',w:'Ничего не удаляется насовсем: всё, что убрано, лежит в карантине, а любой перенос можно отменить в «Журнале».'},
 {go:'overview',q:'[data-go="overview"]',t:'Обзор',x:'Сколько файлов разобрано, сколько ждёт, что сделано за последние дни.',w:'Начинайте отсюда: видно, где больше всего работы.'},
 {go:'review',q:'[data-go="review"]',t:'Разбор',x:'Список файлов с предложением ИИ: новое имя (зелёным) и папка. Вкладки ниже делят файлы по уверенности: «Уверенные» можно принимать пачкой, «Проверить» – по одному.',w:'Кольцо справа – уверенность после проверки кодом: год, направление, папка, ваши прошлые правки.'},
 {go:'review',q:'#list .row .ract',t:'Действия с файлом',x:'«Принять» – перенести и переименовать как предложено. «Изменить» – поправить имя или папку. «Позже» – отложить. «Удалить» – убрать в карантин. «⋯» – остальное.',w:'Клавиши: Enter – принять, E – изменить, S – позже, Q – удалить, J/K – следующий/предыдущий.'},
 {go:'review',q:'#list .row .rm',t:'Подробности',x:'Нажмите на файл – справа откроется карточка: текст или картинка, почему такая оценка, варианты разных моделей и подсказка папки.',w:'Если вы поправили имя или папку, программа запомнит это и в следующий раз предложит так же (раздел «Уроки ИИ»).'},
 {go:'photos',q:'[data-go="photos"]',t:'Фото',x:'Снимки собраны в группы по времени съёмки: один час – одно событие. «Принять группу» – вся группа в одну папку, «Удалить группу» – вся в карантин. Наведите на снимок – появится корзина.',w:'Имя фото – дата и что изображено: 2025-10-15_Установка-Креста.jpg.'},
 {go:'dupes',q:'[data-go="dupes"]',t:'Повторы',x:'Одинаковые и очень похожие файлы. В каждой группе отметьте, какой оставить; остальные – в карантин.',w:'Так архив не разрастается копиями.'},
 {go:'inbox',q:'[data-go="inbox"]',t:'Загрузки',x:'Перетащите сюда файлы или выберите любую папку (флешку, старый архив) – ИИ предложит имя и место каждому файлу.',w:'Удобно для новых документов: не нужно самому думать, куда их положить.'},
 {go:'journal',q:'[data-go="journal"]',t:'Журнал и откат',x:'Все действия с файлами: что, откуда и куда. Любое можно отменить, в том числе удаление.',w:'Это страховка: ошибиться не страшно.'},
 {go:'shortcuts',q:'[data-go="shortcuts"]',t:'Ярлыки Вх/Исх',x:'Входящие и исходящие письма получают ярлык в «Входящие/ГГГГ» или «Исходящие/ГГГГ». Сам файл лежит в папке своего дела.',w:'Журнал писем по годам без копий файлов.'},
 {go:'lessons',q:'[data-go="lessons"]',t:'Уроки ИИ',x:'Правила, которые программа вывела из ваших правок: «такие файлы вы обычно кладёте сюда». Любое можно выключить.',w:'ИИ учится на ваших решениях, а не только на общих правилах.'},
 {go:'rules',q:'[data-go="rules"]',t:'Правила для ИИ',x:'Текст инструкции, по которой ИИ называет и раскладывает файлы. Можно править; прежние редакции хранятся в истории.',w:'Хотите другой порядок – меняйте правило один раз, а не каждый файл.'},
 {go:'settings',q:'#setAI',t:'Подключение ИИ',x:'Здесь выбирается, кто разбирает файлы: ИИ на этом компьютере (бесплатно, нужна мощная видеокарта) или облачный по ключу API (Google Gemini – бесплатно, OpenRouter – копейки).',w:'Кнопка «Настроить ИИ» проведёт по шагам и проверит подключение.'},
 {q:'[data-a="palette"]',t:'Поиск и команды',x:'Ctrl+K – найти файл по имени или открыть любой раздел.',w:'Это руководство всегда можно открыть снова: «Настройки → Как это работает».'}];
let TI=-1;
function tour(i=0){TI=i;closeModal().then(()=>tourStep())}
function tourEnd(){TI=-1;['tourHi','tourTip'].forEach(id=>{const e=document.getElementById(id);e&&e.remove()});removeEventListener('keydown',tourKey,true);removeEventListener('resize',tourPlace)}
function tourKey(e){if(TI<0)return;if(e.key==='Escape'){e.preventDefault();e.stopPropagation();tourEnd()}else if(e.key==='ArrowRight'||e.key==='Enter'){e.preventDefault();e.stopPropagation();tourNext(1)}else if(e.key==='ArrowLeft'){e.preventDefault();e.stopPropagation();tourNext(-1)}}
function tourNext(d){const n=TI+d;if(n<0)return;if(n>=TOUR.length){tourEnd();toast('Руководство пройдено. Открыть снова – «Настройки → Как это работает».');return}TI=n;tourStep()}
function tourStep(){
  const st=TOUR[TI];
  if(st.go&&S.view!==st.go.split('/')[0])go(st.go);
  addEventListener('keydown',tourKey,true);addEventListener('resize',tourPlace);
  setTimeout(()=>{
    let tip=document.getElementById('tourTip');if(!tip){tip=document.createElement('div');tip.id='tourTip';tip.setAttribute('role','dialog');document.body.appendChild(tip)}
    tip.innerHTML=`<h3>${esc(st.t)}</h3><p>${esc(st.x)}</p>${st.w?`<p class="why"><b>Зачем:</b> ${esc(st.w)}</p>`:''}
     <div class="tf"><span class="n">${TI+1} из ${TOUR.length}</span><button class="btn sm ghost" id="tSkip">Закончить</button>${TI?'<button class="btn sm" id="tBack">Назад</button>':''}<button class="btn sm pri" id="tNext">${TI===TOUR.length-1?'Готово':'Далее'}</button></div>`;
    tip.querySelector('#tSkip').onclick=tourEnd;tip.querySelector('#tNext').onclick=()=>tourNext(1);const b=tip.querySelector('#tBack');if(b)b.onclick=()=>tourNext(-1);
    tourPlace();tip.querySelector('#tNext').focus()},st.go?320:30);
}
function tourPlace(){
  if(TI<0)return;const st=TOUR[TI];const tip=document.getElementById('tourTip');if(!tip)return;
  let el=st.q&&[...document.querySelectorAll(st.q)].find(e=>e.offsetParent!==null&&e.getBoundingClientRect().width>0);
  let hi=document.getElementById('tourHi');
  if(!el){hi&&hi.remove();tip.style.left='50%';tip.style.top='50%';tip.style.transform='translate(-50%,-50%)';
    if(!document.getElementById('tourDim')){}return}
  el.scrollIntoView({block:'nearest'});const r=el.getBoundingClientRect();
  if(!hi){hi=document.createElement('div');hi.id='tourHi';document.body.appendChild(hi)}
  Object.assign(hi.style,{left:r.left-4+'px',top:r.top-4+'px',width:r.width+8+'px',height:r.height+8+'px'});
  tip.style.transform='';const tw=tip.offsetWidth,th=tip.offsetHeight,W=innerWidth,H=innerHeight;
  let x=r.right+14,y=r.top;if(x+tw>W-8){x=Math.max(8,Math.min(W-tw-8,r.left));y=r.bottom+14;if(y+th>H-8)y=Math.max(8,r.top-th-14)}
  tip.style.left=x+'px';tip.style.top=Math.max(8,Math.min(H-th-8,y))+'px';
}

/* ---------- палитра команд (Ctrl+K) ---------- */
function palette(){
  openModal(`<div class="dlg pal"><input class="inp" id="pq" placeholder="Команда, раздел или имя файла…" autocomplete="off"><div class="res" id="pr"></div></div>`);
  const cmds=[...Object.entries(VIEWS).map(([v,t])=>({t:'Открыть: '+t,k:'раздел',run:()=>go(v)})),...LANES.map(l=>({t:'Разбор: '+l.t,k:'вкладка',run:()=>go('review/'+l.id)})),
   {t:'Загрузить файлы',k:'действие',run:()=>$('#filepick').click()},{t:MV().sure,k:'действие',run:moveSure},
   {t:'Как это работает – руководство',k:'помощь',run:()=>tour(0)},{t:'Настроить ИИ',k:'действие',run:()=>aiWizard()},{t:'Сменить тему',k:'вид',run:toggleTheme},{t:'Отменить последнее',k:'Z',run:()=>undo()},{t:'Горячие клавиши',k:'?',run:help},{t:'Галерея стилей',k:'вид',run:()=>open('/app/styles','_blank')}];
  let sel=0,res=[];
  const draw=()=>{const q=$('#pq').value.toLowerCase().trim();
    res=cmds.filter(c=>!q||c.t.toLowerCase().includes(q));
    if(q.length>1)res=res.concat(live().filter(i=>(i.name+' '+prop(i).name).toLowerCase().includes(q)).slice(0,12).map(i=>({t:i.name,k:(LANE[i.lane]||{}).t||'фото',run:()=>{if(i.step==='photo')go('photos');else go('review/'+i.lane);setTimeout(()=>openPeek(i.key),50)}})));
    sel=Math.min(sel,Math.max(0,res.length-1));
    $('#pr').innerHTML=res.map((c,i)=>`<button class="${i===sel?'on':''}" data-i="${i}">${esc(c.t)}<span class="k">${esc(c.k)}</span></button>`).join('')||'<div class="faint" style="padding:12px">Ничего не найдено</div>'};
  $('#pq').addEventListener('input',()=>{sel=0;draw()});
  $('#pq').addEventListener('keydown',e=>{if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();sel=(sel+(e.key==='ArrowDown'?1:-1)+res.length)%Math.max(1,res.length);draw()}
    else if(e.key==='Enter'&&res[sel]){e.preventDefault();e.stopPropagation();const c=res[sel];closeModal().then(c.run)}});
  $('#pr').addEventListener('click',e=>{const b=e.target.closest('[data-i]');if(b){const c=res[+b.dataset.i];closeModal().then(c.run)}});
  draw();setTimeout(()=>$('#pq').focus(),30);
}
function help(){openModal(`<div class="dlg"><div class="dh"><b>Горячие клавиши</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db"><table class="help">
 ${[['J / K или ↓ / ↑','следующий / предыдущий файл'],['Enter',EX()?'принять и перенести':'принять (перенос – позже)'],['E','изменить имя и папку'],['Пробел','подробности'],['X','выбрать файл'],['Shift + X','выбрать все'],['S','отложить'],['L','оставить как есть'],['Q','в карантин'],['Z','отменить последнее'],['Фото: Ctrl + A','выбрать все снимки на экране'],['Фото: N','выбранные – в новую группу'],['Фото: G','выбранные – в группу из списка'],['Фото: Ctrl / Shift + клик','добавить к выбору / выбрать диапазон'],['Фото: рамка','зажать мышь на пустом месте и провести по снимкам'],['Фото: Esc','отменить перетаскивание или рамку'],['1–6','вкладки разбора'],['/','поиск в списке'],['Ctrl + K','поиск и команды'],['Esc','закрыть']].map(r=>`<tr><td><kbd>${r[0]}</kbd></td><td>${r[1]}</td></tr>`).join('')}
 </table><p class="muted" style="font-size:13px">На телефоне: смахните карточку вправо – принять, влево – отложить. Долгое нажатие – меню.</p></div></div>`)}
function moreSheet(){
  const it=(v,icon,t)=>`<button class="ni" data-go="${v}" style="min-height:48px;font-size:15px">${ic(icon,'l')}${t}</button>`;
  openModal(`<div class="dlg"><div class="dh"><b>Ещё</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">${it('dupes','copy','Повторы')+it('inbox','upload','Загрузки')+it('journal','history','Журнал и откат')+it('shortcuts','link','Ярлыки Вх/Исх')+it('links','link','Связи')+it('structure','folder','Структура')+it('lessons','spark','Уроки ИИ')+it('rules','text','Правила для ИИ')+it('settings','gear','Настройки')}</div></div>`);
}
function toggleTheme(){const d=document.documentElement.dataset.theme==='dark';setLook('theme',d?'light':'dark')}
function go(h){closeModal().then(()=>{if(location.hash==='#/'+h)route();else location.hash='#/'+h})}
function moveSure(){
  const a=live().filter(i=>i.lane==='sure');if(!a.length){toast('Уверенных файлов нет');return}
  confirmDlg(`${MV().verb} ${plural(a.length,'уверенный файл','уверенных файла','уверенных файлов')}?`,`<p class="muted" style="margin-top:0">Уверенность от ${S.settings.auto_threshold||95}% и ни одного замечания проверки. ${EX()?'Всё записывается в журнал и отменяется одной кнопкой.':'Решения запишутся; перенос на Диске – потом, кнопкой «Перенести сейчас» на «Обзоре».'}</p>
   <div class="prev" style="max-height:220px">${a.slice(0,30).map(i=>esc(prop(i).name)+'\n   → '+esc(prop(i).folder)).join('\n')}${a.length>30?'\n… и ещё '+(a.length-30):''}</div>`,`${MV().verb} ${a.length}`,()=>decide(a.map(i=>i.key),'move'));
}

/* ---------- загрузка файлов ---------- */
async function uploadFiles(files){
  files=[...files].filter(f=>f.size>=0);if(!files.length)return;
  const d=new Date(),pad=n=>String(n).padStart(2,'0');const batch=`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}`;
  if(S.view!=='inbox')go('inbox');
  S.uploads=files.map(f=>({name:f.name,p:0}));render();
  let ok=0,lastErr='';
  for(let i=0;i<files.length;i++){const f=files[i];
    try{await xhrUpload(`/api/app/upload?name=${encodeURIComponent(f.name)}&batch=${encodeURIComponent(batch)}`,f,p=>{S.uploads[i].p=p;drawUploads()});ok++;S.uploads[i].p=100}
    catch(e){S.uploads[i].err=true;lastErr=e.message}
    drawUploads()}
  toast(`Загружено ${ok} из ${files.length}. Нажмите «Разобрать», чтобы ИИ предложил имена.`+(lastErr?' Ошибка: '+lastErr:''),ok<files.length?'warn':'');
  S.inbox=null;loadInbox();
}
function xhrUpload(url,file,onp){return new Promise((res,rej)=>{const x=new XMLHttpRequest();x.open('POST',url);x.upload.onprogress=e=>{if(e.lengthComputable)onp(Math.round(e.loaded/e.total*100))};
  x.onload=()=>{let j=null;try{j=JSON.parse(x.responseText)}catch(_){}
     if(x.status<300&&!(j&&j.ok===false))res(x.responseText);else rej(new Error(j&&j.error?j.error:x.status))};x.onerror=()=>rej(new Error('сеть'));x.send(file)})}
function drawUploads(){if(S.view==='inbox'){const y=$('#main').scrollTop;render();$('#main').scrollTop=y}}
let dragN=0;
// 2.4: файл из проводника принимается только на вкладке «Загрузки»; на остальных экранах бросок ничего не разбирает
// (но и не даёт браузеру открыть файл вместо программы). Миниатюры из окна «вытащить» нельзя – нативный drag отключён.
addEventListener('dragenter',e=>{if(![...(e.dataTransfer||{}).types||[]].includes('Files'))return;e.preventDefault();if(S.view!=='inbox')return;dragN++;$('#drop').classList.add('on')});
addEventListener('dragover',e=>{if([...(e.dataTransfer||{}).types||[]].includes('Files'))e.preventDefault()});
addEventListener('dragleave',e=>{if(--dragN<=0){dragN=0;$('#drop').classList.remove('on')}});
addEventListener('drop',e=>{e.preventDefault();dragN=0;$('#drop').classList.remove('on');const fs=e.dataTransfer&&e.dataTransfer.files;if(!fs||!fs.length)return;
  if(S.view==='inbox')uploadFiles(fs);else toast('Файлы из проводника принимаются только на вкладке «Загрузки». Здесь ничего не разбирается.','warn')});
$('#filepick').addEventListener('change',e=>{uploadFiles(e.target.files);e.target.value=''});

/* ---------- единый обработчик кликов ---------- */
const LOCALWIN=/^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
document.addEventListener('click',async e=>{
  if(!e.target.closest('#menu'))hideMenu();
  // внешние ссылки (Диск, GitHub): окно программы – с чистым профилем, поэтому открываем их в обычном браузере на этом ПК
  const ext=e.target.closest('a[href^="https://"]');
  if(ext&&LOCALWIN){e.preventDefault();const r=await api('/api/app/open?url='+encodeURIComponent(ext.href));if(!r||!r.ok)window.open(ext.href,'_blank','noopener');return}
  const g=e.target.closest('[data-go]');if(g){e.preventDefault();go(g.dataset.go);return}
  const a=e.target.closest('[data-a]');if(!a)return;
  const A=a.dataset.a;const row=a.closest('[data-k],[data-pk]');const it=row&&S.byKey.get(row.dataset.k);
  const run={
   palette,help,moreSheet,closeModal,theme:toggleTheme,moveSure,tour:()=>tour(0),aiWizard:()=>aiWizard(),
   webPass,webLogout:()=>api('/auth/logout',{}).then(()=>location.href='/login'),webClear:()=>confirmDlg('Закрыть доступ из интернета?','<p class="muted">Пароль удалится, все входы с телефонов сбросятся. На этом компьютере всё работает как раньше.</p>','Закрыть',async()=>{await api('/api/app/auth/clear',{});toast('Доступ из интернета закрыт');authLoad()}),
   aiBack:()=>aiWizard(1),aiRecheck:()=>aiLoad(true).then(()=>aiLocal()),aiGetOllama:()=>aiOpen('https://ollama.com/download/windows'),
   aiPullGo:()=>{const l=$('#aiLm').value,v=$('#aiLv').value;const have=(S.ai.ollama.models||[]);const q=[l,v].filter((m,i,arr)=>arr.indexOf(m)===i&&!have.includes(m));if(!q.length){toast('Эти модели уже скачаны');return}S._aiQueue=q.slice(1);api('/api/app/ai/pull',{model:q[0]}).then(()=>setTimeout(aiPullWatch,600))},
   aiCustomSave:async()=>{const base=($('#cuBase')||{}).value||'',model=($('#cuModel')||{}).value||'',key=($('#cuKey')||{}).value||'';
    const r=await api('/api/app/ai/custom',{base,model,key});if(!r||r.error||r.ok===false){toast('Не сохранено: '+((r&&(r.error||r.note))||''),'bad');return}
    const t2=await api('/api/app/ai/test',{p:'custom',model:model||null});
    toast(t2&&t2.ok?'Свой адрес подключён: ответ получен':'Адрес сохранён, но проверка не прошла: '+((t2&&(t2.error||t2.note))||'нет ответа'),t2&&t2.ok?'':'warn');S.ai=null;closeModal();aiLoad().then(()=>{});render()},
  aiUseLocal:()=>{const l=$('#aiLm').value,v=$('#aiLv').value;const have=(S.ai.ollama.models||[]);if(!have.includes(l)||!have.includes(v)){toast('Сначала скачайте модель: «Скачать выбранные модели»','warn');return}api('/api/app/ai/use',{p:'ollama',model:l,vision:v}).then(u=>{if(u.error||u.ok===false){toast(u.error||'не сохранилось','warn');return}aiLoad().then(()=>{closeModal();toast('Готово: ИИ работает на этом компьютере · '+l);if(S.view==='settings')render()})})},
   pick:()=>$('#filepick').click(),
   closePeek:()=>closePeek(),
   open:()=>{if(it){if(S.view==='photos'&&(e.ctrlKey||e.metaKey)){toggleSel(it.key);S._anchor=it.key;return}
     if(S.view==='photos'&&e.shiftKey&&S._anchor){rangeSel(S._anchor,it.key);return}
     if(S.sel.size){toggleSel(it.key);S._anchor=it.key;return}S._anchor=it.key;openPeek(it.key)}},
   sel:()=>it&&toggleSel(it.key),
   selAll:()=>{(S._list||[]).slice(0,S.limit).forEach(i=>S.sel.add(i.key));markRows();renderBulk()},
   accept:()=>{const x=it||(S.peek&&S.byKey.get(S.peek));x&&decide([x.key],'move')},
   edit:()=>{const x=it||(S.peek&&S.byKey.get(S.peek));x&&editItem(x)},
   defer:()=>{const x=it||(S.peek&&S.byKey.get(S.peek));x&&decide([x.key],'defer')},
   nameOnly:()=>{const x=it||(S.peek&&S.byKey.get(S.peek));x&&decide([x.key],'rename')},
   unname:()=>{const x=it||(S.peek&&S.byKey.get(S.peek));x&&confirmDlg('Отменить принятое имя?',`<p class="muted" style="margin-top:0">${EX()?'Файл получит прежнее имя.':'Решение об имени снимется.'} Предложение ИИ останется – его можно принять заново.</p>`,'Отменить имя',()=>undo([x.key]))},
   unpark:()=>{const x=it||(S.peek&&S.byKey.get(S.peek));x&&undo([x.key],'Возвращено в разбор: '+x.name)},
   gSel:()=>{const gk=a.closest('[data-gk]').dataset.gk;(S._list||[]).filter(x=>gkey(x)===gk).forEach(x=>S.sel.add(x.key));markRows();renderBulk()},
   gAccept:()=>{const gk=a.closest('[data-gk]').dataset.gk;const xs=(S._list||[]).filter(x=>gkey(x)===gk);const nf=xs.filter(x=>!prop(x).folder).length;
     confirmDlg(`${MV().verb} ${plural(xs.length,'файл','файла','файлов')} из этой папки?`,`<p class="muted" style="margin-top:0">${esc(gk)}</p>${nf?`<p class="muted">У ${nf} нет предложенной папки – они останутся в списке.</p>`:''}<div class="prev" style="max-height:240px">${xs.slice(0,40).map(x=>esc(prop(x).name)+'\n   → '+esc(prop(x).folder||'папка не выбрана')).join('\n')}${xs.length>40?'\n… и ещё '+(xs.length-40):''}</div>`,`${MV().verb} ${xs.length-nf}`,()=>decide(xs.filter(x=>prop(x).folder).map(x=>x.key),'move'))},
   menu:()=>{const x=it||(S.peek&&S.byKey.get(S.peek));if(x){const r=a.getBoundingClientRect();rowMenu(x,r.left-180,r.bottom+4)}},
   moreRows:()=>{S.limit+=150;softRender()},
   choose:()=>{const x=S.byKey.get(S.peek);if(!x)return;x._choice=a.dataset.m;delete x._name;delete x._folder;delete x._q;x._edited=false;softRender();if(changed(x))recheck(x)},
   useFolder:()=>{const x=S.byKey.get(S.peek);if(!x)return;x._name=prop(x).name;x._folder=a.dataset.f;x._edited=true;delete x._q;softRender();recheck(x);toast('Папка выбрана – проверьте и нажмите «Принять»')},
   prevItem:()=>step(-1),nextItem:()=>step(1),
   simSame:()=>{const x=S.byKey.get(a.dataset.k),me=S.byKey.get(S.peek);if(!x||!me)return;x._folder=prop(me).folder;x._edited=true;decide([x.key],'move')},
   simAll:()=>{const me=S.byKey.get(S.peek);if(!me)return;const f=prop(me).folder;const ks=(S._sim||[]).filter(k=>S.byKey.has(k)&&!S.byKey.get(k)._done);
     confirmDlg(`${MV().verb} ${plural(ks.length,'похожий файл','похожих файла','похожих файлов')} в ту же папку?`,`<p class="muted" style="margin-top:0">Папка: <b>${esc(f)}</b>. Имена – как предложено для каждого файла.</p><div class="prev" style="max-height:200px">${ks.map(k=>esc(prop(S.byKey.get(k)).name)).join('\n')}</div>`,`${MV().verb} ${ks.length}`,()=>{ks.forEach(k=>{const x=S.byKey.get(k);x._folder=f;x._edited=true});decide(ks,'move')})},
   del:()=>{const x=it||(S.peek&&S.byKey.get(S.peek));x&&decide([x.key],'quarantine')},
   pgDel:()=>{const gid=a.closest('[data-g]').dataset.g;const gr=S.groups.find(x=>x.id===gid);if(!gr)return;
     const ks=gr.members.map(m=>m.key).filter(k=>S.byKey.has(k)&&!S.byKey.get(k)._done);
     confirmDlg(`Удалить ${plural(ks.length,'фото','фото','фото')} этой группы?`,`<p class="muted" style="margin-top:0">${EX()?'Снимки переедут в папку «_Карантин_Архивариус» на своём диске.':'Решение запишется; в карантин снимки переедут после «Перенести сейчас».'} Насовсем ничего не удаляется: вернуть можно из журнала.</p>`,'Удалить',()=>decide(ks,'quarantine').then(()=>render()),true)},
   bAccept:()=>decide([...S.sel],'move'),bDefer:()=>decide([...S.sel],'defer'),bFolder:()=>folderForMany([...S.sel]),bName:()=>decide([...S.sel],'rename'),
   bQuar:()=>confirmDlg(`Удалить ${plural(S.sel.size,'файл','файла','файлов')}?`,`<p class="muted">${EX()?'Файлы переедут в папку «_Карантин_Архивариус» на своём диске.':'Решение запишется; в «_Карантин_Архивариус» файлы переедут после «Перенести сейчас».'} Насовсем ничего не удаляется: вернуть можно из журнала.</p>`,'Удалить',()=>decide([...S.sel],'quarantine'),true),
   bClear:()=>{S.sel.clear();markRows();renderBulk()},
   menuInstall:async()=>{const on=a.dataset.on==='1';const r=await api('/api/app/menu/install',{on});if(r.error){toast('Не получилось: '+r.error,'bad');return}S.menuSt=r;softRender();toast(on?'Пункты добавлены в меню проводника':'Пункты убраны из меню проводника')},
   eSave:()=>S._modalSave&&S._modalSave(),eRename:()=>S._modalRename&&S._modalRename(),eFolderOnly:()=>S._modalFolder&&S._modalFolder(),
   pgProjOk:()=>{const gid=a.closest('[data-g]').dataset.g;setGroupProject(gid,a.dataset.p)},
   pgAlign:()=>{const gid=a.closest('[data-g]').dataset.g;const gr=S.groups.find(x=>x.id===gid);if(!gr)return;
     gr.members.filter(m=>!m.agree&&!m.fixed).forEach(m=>{const x=S.byKey.get(m.key);if(x){x._folder=gr.winner_folder;x._edited=true;m.agree=true;m.fixed=true}});render();toast('Папка заменена на папку большинства – проверьте и нажмите «Принять группу»')},
   pgAccept:()=>{const gid=a.closest('[data-g]').dataset.g;const gr=S.groups.find(x=>x.id===gid);if(!gr)return;
     const ks=gr.members.map(m=>m.key).filter(k=>S.byKey.has(k)&&!S.byKey.get(k)._done&&!S.byKey.get(k)._parked);const dis=gr.members.filter(m=>!m.agree&&!m.fixed).length;
     const go2=()=>decide(ks,'move').then(()=>render());
     dis?confirmDlg('В группе есть несогласные фото',`<p class="muted">${dis} фото модель отнесла к другому событию. Принять их как есть или сначала нажать «Как остальные»? Можно и иначе: «Принять только имена» – папку решите позже.</p>`,'Принять как есть',go2):go2()},
   pgMoreGroups:()=>{S.pgLimit=(S.pgLimit||25)+25;render()},
  pgAll:()=>{const gid=a.closest('[data-g]').dataset.g;S.pgAll=S.pgAll||{};S.pgAll[gid]=true;softRender()},
  pgToggle:()=>{const gid=a.closest('[data-g]').dataset.g;S.pgOpen[gid]=!S.pgOpen[gid];softRender()},
   pgNames:()=>{const gid=a.closest('[data-g]').dataset.g;const gr=S.groups.find(x=>x.id===gid);if(!gr)return;
     const xs=gr.members.map(m=>S.byKey.get(m.key)).filter(x=>x&&!x._done&&!x._parked&&!x.named);
     confirmDlg(`Принять имена ${plural(xs.length,'фото','фото','фото')}?`,`<p class="muted" style="margin-top:0">${EX()?'Фото переименуются там, где лежат.':'Имена запишутся, переименование – кнопкой «Перенести сейчас».'} Папка останется под вопросом – группа никуда не денется, место выберете потом («Принять группу» или по одному).</p><div class="prev" style="max-height:240px">${xs.map(x=>esc(x.name)+'\n   → '+esc(prop(x).name)).join('\n')}</div>`,`Принять имена (${xs.length})`,()=>decide(xs.map(x=>x.key),'rename').then(()=>render()))},
   pgEdit:()=>{const x=S.byKey.get(a.dataset.k);x&&editItem(x)},
   drule:()=>{},
   ibHide:async()=>{await api('/api/app/inbox/hide',{id:a.dataset.id});toast('Убрано из списка – файлы на месте');loadInbox()},
   ibClearAll:()=>confirmDlg('Очистить список загрузок?','<p class="muted" style="margin-top:0">Все пачки пропадут с этого экрана. Файлы останутся там, где лежат, принятые решения сохранятся. Вернуть список – «Показать скрытые».</p>','Очистить список',async()=>{await api('/api/app/inbox/hide',{all:true});toast('Список очищен');loadInbox()}),
   ibShow:async()=>{await api('/api/app/inbox/hide',{show:true});loadInbox()},
   ibDel:async()=>{const r=await api('/api/app/inbox/delete',{batch:a.dataset.b,name:a.dataset.n});toast(r&&r.ok?'Удалено в карантин – вернуть можно из журнала':'Не удалилось: '+((r&&(r.error||r.note))||''),r&&r.ok?'':'bad');S.journal=null;loadInbox()},
   ibDelAll:()=>confirmDlg('Удалить все файлы пачки без разбора?','<p class="muted" style="margin-top:0">Файлы уйдут в карантин своего диска («_Карантин_Архивариус»). Вернуть любой можно из «Журнала и отката».</p>','Удалить все',async()=>{const r=await api('/api/app/inbox/delete',{batch:a.dataset.b,all:true});toast(r&&r.ok?`Удалено в карантин: ${r.deleted.length}`:'Не удалилось: '+((r&&(r.error||r.note))||''),r&&r.ok?'':'bad');S.journal=null;loadInbox()}),
   openFile:()=>openFile(a.dataset.k,a.dataset.id),revealFile:()=>openFile(a.dataset.k,'',true),
   analyze:async()=>{a.disabled=true;a.textContent='Запускаю…';const r=await api('/api/app/inbox/analyze',{batch:a.dataset.b});if(r.error)toast('Не запустилось: '+r.error,'bad');S.inbox=null;loadInbox()},
   fsPick:()=>fsPick(a.dataset.t),
    pathsSave:async()=>{const v={data_dir:($('#path_data_dir')||{}).value||'',mount:($('#path_mount')||{}).value||'',ai_dir:($('#path_ai_dir')||{}).value||''};const r=await api('/api/app/paths',v);if(r.error||r.ok===false){toast(r.error||'Не сохранилось','bad');return}S.paths=Object.assign({},S.paths,{restart_needed:true});toast(r.note||'Сохранено');softRender()},
    pathsDetect:async()=>{const d=await api('/api/app/paths');const el=$('#path_mount');if(d.mount_detected&&el){el.value=d.mount_detected;toast('Нашла: '+d.mount_detected)}else toast('Общие диски не найдены – выберите папку вручную','bad')},
   fsGo:()=>api('/api/app/fs?path='+encodeURIComponent(a.dataset.p||'')).then(d=>closeModal().then(()=>fsPickDraw(d))),
   fsChoose:()=>{const p=(S._fs||{}).path||'';closeModal().then(()=>{const el=$('#'+S._fsT);if(el){el.value=p;el.dispatchEvent(new Event('change',{bubbles:true}))}if(S._fsT==='sortPath')S.sortPath=p;if(S._fsT==='sortEtalon')S.sortEtalon=p})},
   sortFolder:()=>sortFolder(a),
   ruleTab:()=>{const sw=()=>{S.ruleDirty=false;S.ruleTab=a.dataset.v;if(S.ruleTab==='preview'&&!S.preview)api('/api/app/prompts/preview').then(d=>{S.preview=d;render()});render()};
     S.ruleDirty?confirmDlg('Правка не сохранена','<p class="muted" style="margin-top:0">Если перейти на другую вкладку, изменения в тексте правил пропадут.</p>','Перейти без сохранения',sw,true):sw()},
   ruleSave:async()=>{const r=await api('/api/app/prompts/save',{id:a.dataset.id,text:$('#ruleText').value});if(r.error){toast(r.error,'bad');return}S.ruleDirty=false;toast('Правила сохранены, прежняя версия – в истории');S.rules=null;S.preview=null;render()},
   ruleDraftShow:()=>{const t=$('#ruleText'),v=t&&t.value;S.ruleDraftShow=!S.ruleDraftShow;render();const t2=$('#ruleText');if(t2&&S.ruleDirty&&v!=null)t2.value=v},
   ruleUseDraft:()=>confirmDlg('Включить новую редакцию правил?','<p class="muted">Модели начнут получать её со следующего разбора. Нынешний текст сохранится в истории – его можно вернуть кнопкой «Вернуть эту версию».</p>'+(S.ruleDirty?'<p><b>Несохранённые правки в окне редактора пропадут.</b></p>':''),'Включить',async()=>{const r=await api('/api/app/prompts/use_draft',{id:a.dataset.id});if(r.error){toast(r.error,'bad');return}S.ruleDirty=false;S.ruleDraftShow=false;toast('Новая редакция включена, прежняя – в истории');S.rules=null;S.preview=null;render()}),
   ruleRestore:()=>{const hid=($('#ruleHist')||{}).value;if(!hid){toast('Выберите версию в истории');return}
     confirmDlg('Вернуть эту версию правил?','<p class="muted">Текущий текст тоже сохранится в истории.</p>','Вернуть',async()=>{const r=await api('/api/app/prompts/restore',{id:a.dataset.id,hist:hid});if(r.error){toast(r.error,'bad');return}toast('Версия возвращена');S.rules=null;S.preview=null;render()})},
   checkUpdate:()=>{S.version=null;checkVersion(true);toast('Проверяю обновления…')},
   installUpdate:()=>confirmDlg('Скачать и установить новую версию?','<p class="muted">Установщик скачается с GitHub и запустится, программа закроется на время установки и откроется заново. Данные и настройки сохранятся.</p>','Установить',async()=>{const r=await api('/api/app/update/install',{});if(!r.ok){toast('Не получилось: '+(r.note||r.error||''),'bad');return}updWatch()}),
   pvAccept:()=>pvDecide(row,'move'),pvUndo:()=>pvDecide(row,'undo'),pvQuar:()=>pvDecide(row,'quarantine'),
   pvStop:async()=>{await api('/api/private/stop',{job:a.dataset.job});toast('Разбор остановится после текущего файла');loadInbox()},
   pvSkipAll:async()=>{await api('/api/private/skip',{job:a.dataset.job,all:true});toast('Папка убрана из разбора – файлы на месте');loadInbox()},
   pvSkip:async()=>{await api('/api/private/skip',{job:a.dataset.job,rel:a.dataset.rel});toast('Убрано из разбора – файл на месте');loadInbox()},
   pvResume:async()=>{const r=await api('/api/private/resume',{job:a.dataset.job});if(r.error)toast('Не продолжилось: '+r.error,'bad');loadInbox()},
   pvAll:()=>{const b=S.inbox.batches.find(x=>x.job&&x.job.id===a.dataset.job);if(!b)return;const its=b.items.filter(r=>(!r.decision||r.decision.decision==='undo')&&(b.job.menu==='rename'||pvProp(r).folder));
     const cp=b.external&&b.copy;const verb=EX()?(cp?'Скопировать':'Перенести'):'Принять';
     confirmDlg(`${verb} ${plural(its.length,'файл','файла','файлов')}?`,`<p class="muted" style="margin-top:0">Имена и папки – как предложено (с исправлениями проверки). ${EX()?(cp?'Оригиналы остаются на месте.':'Всё записывается в журнал и отменяется.'):'Решения запишутся, выполнение – кнопкой «Перенести сейчас».'}</p><div class="prev" style="max-height:240px">${its.slice(0,40).map(r=>{const p=pvProp(r);return esc(p.name||r.name)+'\n   → '+esc(p.folder)}).join('\n')}${its.length>40?'\n… и ещё '+(its.length-40):''}</div>`,`${verb} ${its.length}`,async()=>{
       const res=await api('/api/private/decide',{job:b.job.id,exec:EX(),items:its.map(r=>{const p=pvProp(r);return {pkey:r.pkey,decision:'move',name:p.name||r.name,folder:p.folder}})});
       const arr=Array.isArray(res)?res:[];const bad=arr.filter(d=>d.error||(d.exec&&d.exec.ok===false));
       toast(bad.length?`Готово ${arr.length-bad.length}, не получилось ${bad.length}: ${bad[0].error||bad[0].exec.note}`:`${EX()?(cp?'Скопировано':'Перенесено'):'Решений записано'}: ${arr.length}`,bad.length?'warn':'');S.pend=null;S.journal=null;loadInbox()})},
   scMore:()=>{S.scAll[a.dataset.p]=true;softRender()},
   pvEdit:()=>{const j=row.dataset.job,pk=row.dataset.pk;const b=S.inbox.batches.find(b=>b.job&&b.job.id===j);const r=b&&b.items.find(x=>x.pkey===pk);if(!r)return;
     const p=Object.assign({},r.proposal||{});if(r.q){p.name=r.q.name||p.name;if(r.q.folder_fix)p.folder=r.q.folder_fix}
     const fake={key:'',name:r.name,root:'',folder:'',q:{},final:{name:p.name||r.name,folder:p.folder||''}};
     editDialog(fake,v=>pvDecide(row,'move',v))},
   reloadJournal:()=>{S.journal=null;S.pend=null;render()},
   execPending:()=>{const n=S.pend&&S.pend.count||0;if(!n)return;confirmDlg(`Перенести ${plural(n,'файл','файла','файлов')} на Диске?`,'<p class="muted" style="margin-top:0">Выполнятся записанные решения: перенос и переименование, «только имя», карантин, решения «Загрузок». Каждое действие попадёт в журнал и отменяется.</p>',`Перенести ${n}`,async()=>{const r=await api('/api/exec_pending',{keys:S.pend.keys,private:S.pend.private||[]});const arr=Array.isArray(r)?r:[];const bad=arr.filter(x=>x.exec&&x.exec.ok===false);toast(bad.length?`Перенесено ${arr.length-bad.length}, не получилось ${bad.length}: ${bad[0].exec.note}`:`Перенесено: ${arr.length}`,bad.length?'warn':'');S.pend=null;S.journal=null;S.stats=null;load(true)})},
   jUndo:()=>confirmDlg('Отменить это действие?','<p class="muted">Файл вернётся на прежнее место с прежним именем.</p>','Отменить действие',async()=>{
     if(a.dataset.inbox){const r=await api('/api/app/inbox/restore',{to:a.dataset.inbox});toast(r&&r.ok?'Файл вернулся в «Загрузки»':'Не отменилось: '+((r&&r.error)||''),r&&r.ok?'':'bad');S.inbox=null}
     else if(a.dataset.job){const r=await api('/api/private/decide',{job:a.dataset.job,items:[{pkey:a.dataset.pk,decision:'undo'}]});const d=Array.isArray(r)?r[0]:r;
       toast(d&&!d.error&&!(d.exec&&d.exec.ok===false)?'Отменено':'Не отменилось: '+((d&&(d.error||(d.exec||{}).note))||''),d&&!d.error?'':'bad');S.inbox=null}
     else await undo([a.dataset.k]);S.journal=null;render()}),
   rebuildLessons:async()=>{S.lessons=null;render();const r=await api('/api/app/lessons/rebuild',{});S.lessons=Array.isArray(r)?r:[];S.stats=null;load(true);toast('Уроки пересобраны: '+S.lessons.length)},
   lessonToggle:async()=>{const id=a.dataset.id;const on=!a.classList.contains('on');a.classList.toggle('on',on);await api('/api/app/lessons/toggle',{id,on});const r=S.lessons.find(x=>x.id===id);if(r)r.on=on;S.stats=null;load(true);toast(on?'Правило включено':'Правило выключено')},
   scApply:()=>{const nw=(S.shortcuts.plan||[]).filter(p=>!p.exists);
     confirmDlg(`Создать ${nw.length} ярлыков на Google Диске?`,`<p class="muted" style="margin-top:0">Ярлыки появятся в папках «Входящие» и «Исходящие» по годам. Оригиналы останутся на месте. Это изменение на Диске – его видят все, у кого есть доступ к папке. Удалить ярлыки можно в любой момент, файлы при этом не пострадают.</p>`,'Создать ярлыки',async()=>{
       toast('Создаю ярлыки…');const r=await api('/api/app/shortcuts/apply',{keys:[]});if(r.error){toast('Не получилось: '+r.error,'bad');return}
       const ok=r.filter(x=>x.ok).length,bad=r.filter(x=>!x.ok);toast(`Создано ярлыков: ${ok}`+(bad.length?`, не вышло: ${bad.length} (${bad[0].note})`:''),bad.length?'warn':'');S.shortcuts=null;render()})},
   look:()=>{setLook(a.dataset.k,a.dataset.v);render()},
   setTog:async()=>{const k=a.dataset.k;const v=!a.classList.contains('on');a.classList.toggle('on',v);S.settings[k]=v;if(k==='exec_now')S.pend=null;S.stats=null;await api('/api/app/settings',{[k]:v});load(true)},
   setVal:async()=>{S.settings[a.dataset.k]=a.dataset.v;await api('/api/app/settings',{[a.dataset.k]:a.dataset.v});render()},
   ...schedActs(a),
   ...phActs(a,e),
   ...ai24Acts(a),
   ...ai25Acts(a),
  }[A];
  if(run){e.preventDefault();run()}
});
async function dupeQuar(ks){ // повторы есть не только в разборе: решение пишется напрямую по ключу индекса
  if(!ks.length)return;
  const exec=EX();const r=await api('/api/bulk',{items:ks.map(k=>({key:k,decision:'quarantine'})),exec});
  const arr=Array.isArray(r)?r:[];const ok=arr.filter(x=>x&&x.key&&!(x.exec&&x.exec.ok===false));
  ok.forEach(x=>{S.dupeGone.add(x.key);const it=S.byKey.get(x.key);if(it)it._done='quarantine'});
  const bad=ks.length-ok.length;S.stats=null;S.journal=null;S.pend=null;S.undo.push(ok.map(x=>x.key));
  toast(r&&r.error?'Не получилось: '+r.error:`${exec?'Удалено в карантин':'Решение «удалить» записано'}: ${ok.length}`+(bad?`, не вышло: ${bad}${arr.find(x=>x.exec&&x.exec.ok===false)?' ('+arr.find(x=>x.exec&&x.exec.ok===false).exec.note+')':''}`:''),bad||(r&&r.error)?'warn':'',ok.length?()=>{undo(ok.map(x=>x.key)).then(()=>{ok.forEach(x=>S.dupeGone.delete(x.key));render()})}:null);
  render();
}
async function pvDecide(row,decision,v){
  const j=row.dataset.job,pk=row.dataset.pk;const b=S.inbox.batches.find(b=>b.job&&b.job.id===j);const r=b&&b.items.find(x=>x.pkey===pk);if(!r)return;
  const p=pvProp(r);const nm=v?v.name:(p.name||r.name);
  const res=await api('/api/private/decide',{job:j,exec:EX(),items:[{pkey:pk,decision,name:nm,folder:v?(v.rename_only?'':v.folder):(p.folder||'')}]});
  const d=Array.isArray(res)?res[0]:res;S.pend=null;S.journal=null;
  if(!d||d.error)toast('Не получилось: '+((d&&d.error)||res.error),'bad');
  else{const ex=d.exec||{};
    toast(decision==='undo'?'Отменено':ex.ok===false?'Не выполнено: '+ex.note:ex.planned?'Решение записано: '+nm:decision==='quarantine'?(ex.how==='skip'?'Не берём в архив: ':'В карантин: ')+r.name:(ex.how==='copy'?'Скопировано: ':'Перенесено: ')+nm,ex.ok===false?'warn':'')}
  loadInbox();
}
function toggleSel(k){S.sel.has(k)?S.sel.delete(k):S.sel.add(k);markRows();renderBulk()}
function step(d){const l=S._list||[];if(!l.length)return;S.focus=Math.max(0,Math.min(Math.min(l.length,S.limit)-1,(S.focus<0&&d>0?-1:S.focus)+d));
  markRows();const r=$(`#list .row[data-i="${S.focus}"]`);r&&r.scrollIntoView({block:'nearest'});if(S.peek)openPeek(l[S.focus].key)}

document.addEventListener('contextmenu',e=>{const row=e.target.closest('#list .row[data-k]');if(!row)return;const it=S.byKey.get(row.dataset.k);if(!it)return;e.preventDefault();
  S.focus=+row.dataset.i;markRows();rowMenu(it,e.clientX,e.clientY)});
document.addEventListener('input',e=>{
  if(e.target.id==='flt'){S.filter=e.target.value;S.focus=-1;const pos=e.target.selectionStart;softRender();const f=$('#flt');f.focus();f.setSelectionRange(pos,pos)}
  if(e.target.id==='ruleText')S.ruleDirty=true;
  if(e.target.id==='dtext'){dq().text=e.target.value;const pos=e.target.selectionStart;S.dupeLimit=60;softRender();const f=$('#dtext');if(f){f.focus();f.setSelectionRange(pos,pos)}}
  if(e.target.id==='gapIn'){const t=$('#gapTxt');if(t)t.textContent=gapText(e.target.value)}
  if(e.target.dataset.set){const k=e.target.dataset.set,v=+e.target.value;S.settings[k]=v;const o=$('#v_'+k);if(o)o.textContent=v+(k==='photo_gap_min'?' мин':'%');saveSetting(k,v)}
});
const saveSetting=debounce((k,v)=>api('/api/app/settings',{[k]:v}).then(()=>{S.groups=null;load(true)}),500);
document.addEventListener('change',e=>{
  if(e.target.dataset&&e.target.dataset.pgproj!==undefined){setGroupProject(e.target.dataset.pgproj,e.target.value);return}
  if(e.target.id==='sort'){S.sort=e.target.value;localStorage.setItem('arh.sort',S.sort);softRender()}
  if(e.target.id==='grp'){S.grp=e.target.value;localStorage.setItem('arh.grp2',S.grp);softRender()}
  if(e.target.id==='drule')dupeRuleChange(e.target.value);
  if(e.target.id==='dmain'){S.settings.dupe_main_folder=e.target.value.trim();api('/api/app/settings',{dupe_main_folder:S.settings.dupe_main_folder}).then(()=>dupeRuleChange('main'))}
  if(e.target.id==='dcop'){dq().copies=+e.target.value;render()}
  if(e.target.id==='dsiz'){dq().size=+e.target.value;render()}
  if(e.target.id==='dsort'){dq().sort=e.target.value;render()}
  if(e.target.id==='sortPath'){S.sortPath=e.target.value.trim();sortInfo()}
  if(e.target.id==='menuModel'){S.settings.menu_model=e.target.value;api('/api/app/settings',{menu_model:e.target.value}).then(()=>toast('Модель для меню проводника сохранена'))}
  if(e.target.id==='sortEtalon'){S.sortEtalon=e.target.value.trim();softRender()}
  if(e.target.name==='sortCopy'){const v=e.target.value==='1';S.settings.sort_copy=v;api('/api/app/settings',{sort_copy:v});softRender()}
  if(e.target.dataset.sch){schedEdit(e.target)}
  if(e.target.id==='sortRec'){S.sortRec=e.target.checked;softRender()}
  if(e.target.id==='sortModel'){S.sortModel=e.target.value}
  if(e.target.dataset.settext){const k=e.target.dataset.settext;S.settings[k]=e.target.value;api('/api/app/settings',{[k]:e.target.value}).then(()=>toast('Сохранено'))}
});

document.addEventListener('toggle',e=>{if(e.target.id==='sortMore')S._sortMore=e.target.open},true);
/* ---------- клавиатура ---------- */
document.addEventListener('keydown',e=>{
  const typing=/INPUT|TEXTAREA|SELECT/.test((e.target||{}).tagName||'');
  if((e.ctrlKey||e.metaKey)&&(e.key==='k'||e.key==='K'||e.key==='л'||e.key==='Л')){e.preventDefault();$('#modal').classList.contains('on')?closeModal():palette();return}
  if(e.key==='Escape'){if($('#menu').classList.contains('on'))return hideMenu();const ac=$('.ac.on');if(ac){ac.classList.remove('on');return}if($('#modal').classList.contains('on'))return closeModal();if(S.peek)return closePeek();if(S.sel.size){S.sel.clear();markRows();renderBulk()}return}
  if($('#modal').classList.contains('on')){if(e.key==='Enter'&&!e.shiftKey&&S._modalSave&&e.target.tagName!=='TEXTAREA'){const ac=$('.ac.on');if(ac&&e.target.closest('.dlg')&&$$('button.on',ac).length)return;e.preventDefault();S._modalSave()}return}
  if(typing){if(e.key==='Enter'&&e.target.id==='flt'){e.target.blur();step(1)}return}
  if(e.ctrlKey||e.metaKey||e.altKey)return;
  // русская раскладка: о=j, л=k, у=e, ч=x, ы=s, д=l, й=q, я=z
  const key={'о':'j','л':'k','у':'e','ч':'x','ы':'s','д':'l','й':'q','я':'z','О':'J','Л':'K','Ч':'X'}[e.key]||e.key;
  const lane=LANES.findIndex((l,i)=>String(i+1)===key);
  if(lane>=0){go('review/'+LANES[lane].id);return}
  if(key==='?'||(key===','&&e.shiftKey)){help();return}
  if(key==='/'){const f=$('#flt');if(f){e.preventDefault();f.focus()}return}
  if(key==='z'||key==='Z'){undo();return}
  if(!['review','photos'].includes(S.view))return;
  const it=curItem();
  if(key==='j'||key==='ArrowDown'){e.preventDefault();step(1)}
  else if(key==='k'||key==='ArrowUp'){e.preventDefault();step(-1)}
  else if(key==='Enter'&&it){e.preventDefault();decide(targetKeys(),'move')}
  else if(key===' '&&it){e.preventDefault();S.peek===it.key?closePeek():openPeek(it.key)}
  else if(key==='e'&&it){e.preventDefault();editItem(it)}
  else if(key==='x'&&it){toggleSel(it.key)}
  else if(key==='X'){(S._list||[]).slice(0,S.limit).forEach(i=>S.sel.add(i.key));markRows();renderBulk()}
  else if(key==='s'&&it){decide(targetKeys(),'defer')}
  else if(key==='l'&&it){decide(targetKeys(),'leave')}
  else if(key==='q'&&it){decide(targetKeys(),'quarantine')}
});

/* ---------- смахивание на телефоне ---------- */
let sw=null;
document.addEventListener('touchstart',e=>{const r=e.target.closest('#list .row[data-k]');if(!r||e.target.closest('.ract'))return;const t=e.touches[0];sw={r,x:t.clientX,y:t.clientY,dx:0,lock:null}},{passive:true});
document.addEventListener('touchmove',e=>{if(!sw)return;const t=e.touches[0];const dx=t.clientX-sw.x,dy=t.clientY-sw.y;
  if(sw.lock===null&&(Math.abs(dx)>8||Math.abs(dy)>8))sw.lock=Math.abs(dx)>Math.abs(dy)*1.3;
  if(!sw.lock)return;sw.dx=dx;sw.r.style.transform=`translateX(${dx}px)`;sw.r.style.transition='none';
  sw.r.style.background=dx>60?'var(--goods)':dx<-60?'var(--warns)':''},{passive:true});
document.addEventListener('touchend',()=>{if(!sw)return;const {r,dx,lock}=sw;sw=null;r.style.transition='transform .18s';r.style.transform='';r.style.background='';
  if(!lock)return;const it=S.byKey.get(r.dataset.k);if(!it)return;if(dx>90)decide([it.key],'move');else if(dx<-90)decide([it.key],'defer')});

/* ---------- подсказки графиков ---------- */
document.addEventListener('mouseover',e=>{const t=e.target.closest('[data-tip]');const tip=$('#tip');if(!t){tip.classList.remove('on');return}
  tip.textContent=t.dataset.tip;tip.classList.add('on');const r=t.getBoundingClientRect();const w=tip.offsetWidth;
  tip.style.left=Math.max(6,Math.min(innerWidth-w-6,r.left+r.width/2-w/2))+'px';tip.style.top=Math.max(6,r.top-30)+'px'});

/* =====================================================================
   2.4 А: фото и повторы – действия, перетаскивание, хранилище фото
   ===================================================================== */
// Нативное перетаскивание отключено полностью: миниатюру нельзя «вытащить» из окна, а файл из проводника, брошенный
// в окно, не запускает разбор нигде, кроме вкладки «Загрузки». Внутреннее перемещение – свой механизм на pointer events.
document.addEventListener('dragstart',e=>e.preventDefault(),true);
new MutationObserver(ms=>{for(const m of ms)for(const n of m.addedNodes){if(n.nodeType!==1)continue;if(n.tagName==='IMG')n.draggable=false;if(n.querySelectorAll)n.querySelectorAll('img').forEach(i=>{i.draggable=false})}}).observe(document.body,{childList:true,subtree:true});
document.addEventListener('click',e=>{if(S._noClick&&performance.now()-S._noClick<350){e.preventDefault();e.stopPropagation();S._noClick=0}},true); // клик после перетаскивания/рамки – не клик

async function setGroupProject(gid,pid){const g=groupById(gid);if(!g)return;
  await pmOp({op:'meta',id:gid,keys:visKeys(g),project:pid||''},pid?'Проект группы сохранён: папка фото – из настроек этого проекта':'Проект группы снят')}
async function pmOp(op,okMsg){ // правка ручных групп; файлы на диске не трогаются
  const y=$('#main').scrollTop;
  const r=await api('/api/app/photo_manual',op);
  if(!r||!r.ok){toast('Не получилось: '+((r&&r.error)||''),'bad');return false}
  S.sel.clear();await reloadPhotos(y);if(okMsg)toast(okMsg);return true}
async function reloadPhotos(y){ // группы и строки перечитываются, позиция прокрутки сохраняется
  const g=await api('/api/app/photo_groups');S.groups=Array.isArray(g)?g:[];await load(true);if(y!=null)$('#main').scrollTop=y}
async function setGap(v){
  v=Math.round(+v);if(!(v>=1)){toast('Введите число минут, больше нуля','warn');return}
  if(v>43200){v=43200;toast('Больше 30 суток нельзя – поставил 43 200 мин','warn')}
  const r=await api('/api/app/settings',{photo_gap_min:v});if(!r||r.error){toast('Не сохранилось: '+((r&&r.error)||''),'bad');return}
  S.settings.photo_gap_min=r.photo_gap_min;await reloadPhotos($('#main').scrollTop);toast(`Разрыв ${gapText(r.photo_gap_min)} – группы пересчитаны`)}
function rangeSel(a,b){const ks=$$('#photoView .th[data-k]').map(x=>x.dataset.k);const i=ks.indexOf(a),j=ks.indexOf(b);if(i<0||j<0)return;
  ks.slice(Math.min(i,j),Math.max(i,j)+1).forEach(k=>S.sel.add(k));markRows();renderBulk()}
function groupById(id){return (S.groups||[]).find(g=>g.id===id)}
const allKeys=g=>g.members.map(m=>m.key);
function placeDialog(g){
  const keys=visKeys(g);
  openModal(`<div class="dlg"><div class="dh"><b>Место / мероприятие группы</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   <div class="muted" style="font-size:13px">Папка применяется ко всем ${plural(keys.length,'файлу','файлам','файлам')} группы: она станет папкой при «Принять группу». Сами файлы на диске не двигаются, пока вы не примете.</div>
   <label class="fl" for="plF">Папка – начните вводить, чтобы найти существующую, или впишите свою</label><input class="inp" id="plF" autocomplete="off" value="${esc(g.place||g.winner_folder||'')}"><div class="ac" id="plAc"></div>
   ${g.model_folder?`<div class="faint" style="font-size:12.5px;margin-top:6px">Предложение по снимкам: ${esc(g.model_folder)}</div>`:''}</div>
   <div class="df">${g.place?'<button class="btn ghost" id="plClear">Убрать выбор</button>':''}<span class="sp"></span><button class="btn" data-a="closeModal">Отмена</button><button class="btn pri" id="plGo">Применить к группе</button></div></div>`);
  const fd=$('#plF'),ac=$('#plAc');
  const find=async()=>{if(!S.folders){const f=await api('/api/folders');S.folders=Array.isArray(f)?f:[]}
    const qq=fd.value.toLowerCase().replace(/ё/g,'е').split(/[\s/]+/).filter(Boolean);
    const res=qq.length?S.folders.filter(f=>qq.every(w=>f.toLowerCase().replace(/ё/g,'е').includes(w))).sort((a,b)=>a.length-b.length).slice(0,12):[];
    ac.innerHTML=res.map(f=>`<button data-f="${esc(f)}">${esc(f)}</button>`).join('');ac.classList.toggle('on',res.length>0)};
  fd.addEventListener('input',find);
  $('#modal').onclick=e=>{const f=e.target.closest('[data-f]');if(f){fd.value=f.dataset.f;ac.classList.remove('on')}if(e.target===$('#modal'))closeModal()};
  const save=place=>closeModal().then(()=>pmOp({op:'meta',id:g.id,keys:allKeys(g),place},place?'Место группы: '+place:'Выбор места снят'));
  $('#plGo').onclick=()=>{const f=fd.value.trim().replace(/^\/+|\/+$/g,'');if(!f){fd.focus();return}save(f)};
  const c=$('#plClear');if(c)c.onclick=()=>save('');
  S._modalSave=()=>$('#plGo').click();setTimeout(()=>{fd.focus();fd.select()},30)}
function groupPicker(keys){ // «В группу…»: выбор группы из списка (для телефона и для тех, кто не любит перетаскивать)
  const vg=visGroups().filter(g=>!keys.every(k=>g.members.some(m=>m.key===k)));
  openModal(`<div class="dlg"><div class="dh"><b>Переместить ${plural(keys.length,'фото','фото','фото')} в группу</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   <button class="ni" style="min-height:44px;width:100%;text-align:left" data-pick="new">${ic('plus')}Новая группа</button>
   ${vg.map(g=>`<button class="ni" style="min-height:44px;width:100%;text-align:left" data-pick="${esc(g.id)}"><span><b>${esc((g.start||'без времени').slice(0,16))}</b> · ${liveMem(g).length} фото<br><span class="faint">${esc(g.winner_folder||'место не выбрано')}</span></span></button>`).join('')}</div></div>`);
  $('#modal').onclick=e=>{const b=e.target.closest('[data-pick]');if(b){const to=b.dataset.pick,t=to==='new'?null:groupById(to);closeModal().then(()=>pmOp({op:'move',keys,to,to_keys:t?allKeys(t):[]},'Перенесено в группу: '+keys.length))}if(e.target===$('#modal'))closeModal()}}

/* --- рамка выделения и перетаскивание (pointer events) --- */
const DR={p:null,ghost:null,band:null,raf:0};
document.addEventListener('pointerdown',e=>{
  if(S.view!=='photos'||S.photoMode==='store'||e.button!==0)return;
  const pv=$('#photoView');if(!pv||!pv.contains(e.target))return;
  const t=e.target;if(t.closest('button:not(.pgrip),input,select,textarea,a,label,.pnames,.ac,.gapctl,.pact'))return;
  const grip=t.closest('.pgrip'),row=t.closest('.row[data-k]'),th=t.closest('.th[data-k]')||(row&&t.closest('.fic')?row:null);
  let kind,keys=[],gid='';
  if(grip){kind='group';gid=grip.closest('[data-g]').dataset.g;keys=visKeys(groupById(gid))}
  else if(th){kind='file';const k=th.dataset.k;keys=S.sel.has(k)?[...S.sel]:[k]}
  else if(e.pointerType==='mouse'){kind='band'}
  else return;
  if(kind!=='band'&&!keys.length)return;
  DR.p={kind,keys,gid,x:e.clientX,y:e.clientY,cx:e.clientX,cy:e.clientY,sy:e.clientY+$('#main').scrollTop,started:false,mod:e.ctrlKey||e.metaKey||e.shiftKey,base:new Set(S.sel),el:grip||th};
});
document.addEventListener('pointermove',e=>{const p=DR.p;if(!p)return;
  if(!p.started){if(Math.hypot(e.clientX-p.x,e.clientY-p.y)<6)return;p.started=true;document.body.classList.add('dragging');const sl=getSelection&&getSelection();sl&&sl.removeAllRanges&&sl.removeAllRanges();dragStart(p)}
  p.cx=e.clientX;p.cy=e.clientY;dragUpdate(p);
  if(!DR.raf)DR.raf=requestAnimationFrame(autoScroll)});
function dragStart(p){
  if(p.kind==='band'){const b=document.createElement('div');b.className='rband';document.body.appendChild(b);DR.band=b;return}
  const g=document.createElement('div');g.className='dghost';
  const im=p.kind==='group'?$(`#photoView .th[data-k="${CSS.escape(p.keys[0]||'')}"] img`):p.el&&p.el.querySelector('img');
  g.innerHTML=(im?`<img draggable="false" alt="" src="${esc(im.src)}">`:'')+`<b>${p.kind==='group'?'группа · ':''}${p.keys.length}</b>`;document.body.appendChild(g);DR.ghost=g}
function dropTarget(p){const el=document.elementFromPoint(p.cx,p.cy);return el&&el.closest('.pgroup,.pnew')}
function dragUpdate(p){
  if(p.kind==='band'){const sc=$('#main');const x1=Math.min(p.x,p.cx),x2=Math.max(p.x,p.cx),ya=p.sy-sc.scrollTop,y1=Math.min(ya,p.cy),y2=Math.max(ya,p.cy);
    DR.band.style.cssText=`left:${x1}px;top:${y1}px;width:${x2-x1}px;height:${y2-y1}px`;
    const next=p.mod?new Set(p.base):new Set();
    $$('#photoView .th[data-k]').forEach(el=>{const r=el.getBoundingClientRect();if(r.right>=x1&&r.left<=x2&&r.bottom>=y1&&r.top<=y2)next.add(el.dataset.k)});
    S.sel=next;markRows();renderBulk();return}
  DR.ghost.style.transform=`translate(${p.cx+12}px,${p.cy+12}px)`;
  $$('.dropok').forEach(x=>x.classList.remove('dropok'));
  const tg=dropTarget(p);if(tg&&!(p.kind==='group'&&tg.dataset.g===p.gid)&&!(p.kind==='group'&&tg.classList.contains('pnew')))tg.classList.add('dropok')}
function autoScroll(){DR.raf=0;const p=DR.p;if(!p||!p.started)return;
  const sc=$('#main'),r=sc.getBoundingClientRect();const d=p.cy<r.top+50?-18:p.cy>r.bottom-50?18:0;
  if(d){sc.scrollTop+=d;dragUpdate(p);DR.raf=requestAnimationFrame(autoScroll)}}
function dragEnd(){DR.p=null;document.body.classList.remove('dragging');if(DR.ghost){DR.ghost.remove();DR.ghost=null}if(DR.band){DR.band.remove();DR.band=null}$$('.dropok').forEach(x=>x.classList.remove('dropok'));if(DR.raf){cancelAnimationFrame(DR.raf);DR.raf=0}}
document.addEventListener('pointerup',e=>{const p=DR.p;if(!p)return;
  if(!p.started){DR.p=null;if(p.kind==='band'&&!p.mod&&S.sel.size){S.sel.clear();markRows();renderBulk()}return}
  S._noClick=performance.now();p.cx=e.clientX;p.cy=e.clientY;
  const tg=p.kind==='band'?null:dropTarget(p);dragEnd();
  if(tg)phDrop(p,tg)});
document.addEventListener('pointercancel',()=>{if(DR.p&&DR.p.started)S._noClick=performance.now();dragEnd()});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&DR.p&&DR.p.started){e.stopPropagation();S._noClick=performance.now();dragEnd()}},true);
async function phDrop(p,tg){
  const to=tg.classList.contains('pnew')?'new':tg.dataset.g;
  if(p.kind==='group'){
    if(to==='new'||to===p.gid)return;
    const a=groupById(p.gid),b=groupById(to);if(!a||!b)return;
    await pmOp({op:'merge',from:{id:a.id,keys:allKeys(a)},to:{id:b.id,keys:allKeys(b)}},'Группы объединены');return}
  const t=to==='new'?null:groupById(to);
  const keys=p.keys.filter(k=>!(t&&t.members.some(m=>m.key===k)));if(!keys.length)return;
  await pmOp({op:'move',keys,to,to_keys:t?allKeys(t):[]},to==='new'?'Новая группа создана':'Перенесено в группу: '+plural(keys.length,'фото','фото','фото'))}
document.addEventListener('keydown',e=>{ // горячие клавиши раздела «Фото»
  if(S.view!=='photos'||S.photoMode==='store'||$('#modal').classList.contains('on'))return;
  if(/INPUT|TEXTAREA|SELECT/.test((e.target||{}).tagName||'')){if(e.key==='Enter'&&e.target.id==='gapIn'){e.preventDefault();setGap(e.target.value)}return}
  const k=e.key;
  if((e.ctrlKey||e.metaKey)&&(k==='a'||k==='A'||k==='ф'||k==='Ф')){e.preventDefault();$$('#photoView .th[data-k]').forEach(x=>S.sel.add(x.dataset.k));markRows();renderBulk();return}
  if(e.ctrlKey||e.metaKey||e.altKey)return;
  if((k==='n'||k==='N'||k==='т'||k==='Т')&&S.sel.size){e.preventDefault();pmOp({op:'move',keys:[...S.sel],to:'new',to_keys:[]},'Новая группа создана')}
  else if((k==='g'||k==='G'||k==='п'||k==='П')&&S.sel.size){e.preventDefault();groupPicker([...S.sel])}});

function phBulk(){return `<button class="btn sm" data-a="bToGrp" title="G">${ic('copy')}В группу…</button><button class="btn sm" data-a="bNewGrp" title="N">${ic('plus')}В новую группу</button><button class="btn sm ghost" data-a="bRelease" title="Вернуть в автоматические группы">${ic('undo')}В авто</button>`}

/* --- действия по кнопкам --- */
function phActs(a,e){
  const gOf=()=>groupById(a.closest('[data-g]')&&a.closest('[data-g]').dataset.g);
  const joinTo=to=>{const g=gOf();if(!g||!to)return;pmOp({op:'merge',from:{id:g.id,keys:allKeys(g)},to:{id:to.id,keys:allKeys(to)}},'Группа присоединена')};
  const dg=()=>S.dupes.find(x=>String(x.group)===(a.closest('[data-g]')||{dataset:{}}).dataset.g);
  const dcfg=()=>({page:dupeFiltered().slice(0,S.dupeLimit||60)});
  return {
   phMode:()=>{S.photoMode=a.dataset.v;localStorage.setItem('arh.pmode',S.photoMode);S.sel.clear();if(S.peek)closePeek(true);render()},
   gapApply:()=>setGap(($('#gapIn')||{}).value),gapQuick:()=>{const i=$('#gapIn');if(i)i.value=a.dataset.v;setGap(a.dataset.v)},
   pgJoinPrev:()=>{const vg=visGroups(),g=gOf();joinTo(vg[vg.indexOf(g)-1])},pgJoinNext:()=>{const vg=visGroups(),g=gOf();joinTo(vg[vg.indexOf(g)+1])},
   pgSelAll:()=>{const g=gOf();if(!g)return;const ks=visKeys(g);const all=ks.every(k=>S.sel.has(k));ks.forEach(k=>all?S.sel.delete(k):S.sel.add(k));softRender()},
   pgPlace:()=>{const g=gOf();g&&placeDialog(g)},
   pgRelease:()=>{const g=gOf();g&&confirmDlg('Вернуть группу в автоматические?','<p class="muted" style="margin-top:0">Ручные правки этой группы (объединение, перенос файлов, место, код) снимутся, снимки снова соберутся по времени съёмки. Файлы на диске не меняются.</p>','Вернуть',()=>pmOp({op:'release',keys:allKeys(g)},'Группа снова автоматическая'))},
   bNewGrp:()=>pmOp({op:'move',keys:[...S.sel],to:'new',to_keys:[]},'Новая группа создана'),
   bToGrp:()=>groupPicker([...S.sel]),
   bRelease:()=>pmOp({op:'release',keys:[...S.sel]},'Файлы возвращены в автоматические группы'),
   /* хранилище фото */
   stPathSave:()=>stSettings({photo_store:($('#stPath')||{}).value||''}),
   stMode:()=>stSettings({photo_store_mode:a.dataset.v}),
   stRemember:()=>stRemember(),
   stPlan:()=>stPlan(true),
   stDry:()=>stRun(true),stDryClear:()=>{pst().dryDone='';softRender()},
   stGo:()=>stConfirm(),
   stRollback:()=>confirmDlg('Откатить эту раскладку?','<p class="muted" style="margin-top:0">Скопированные файлы будут удалены из хранилища (только если вы их не меняли), перенесённые – вернутся на прежнее место. Исходные файлы при копировании не затрагиваются.</p>','Откатить',async()=>{const r=await api('/api/app/photo_store/rollback',{batch:a.dataset.b});
      if(!r||r.ok===false||r.error){toast('Не откатилось: '+((r&&r.error)||''),'bad');return}toast(`Откатено файлов: ${r.rolled_back}`+((r.notes||[]).length?`. Не тронуто: ${r.notes.length} (${r.notes[0]})`:''),(r.notes||[]).length?'warn':'');
      S.pst=null;reloadPhotos($('#main').scrollTop)},true),
   stFind:()=>stFind(),
   /* повторы */
   dupeKeep:()=>{const gr=dg();if(gr){gr._keep=a.dataset.k;gr._manual=true;render()}},
   dupeKeepCmp:()=>{const gr=S.dupes.find(x=>String(x.group)===a.dataset.g);if(gr){gr._keep=a.dataset.k;gr._manual=true;closeModal().then(render)}},
   dupeView:()=>{const gr=dg();const f=gr&&gr.files.find(x=>x.key===a.closest('[data-k]').dataset.k);f&&dupeView(f)},
   dupeCmp:()=>{const gr=dg();if(!gr)return;const k=a.closest('[data-k]').dataset.k;let c=(gr._cmp||[]).filter(x=>x!==k);if(!(gr._cmp||[]).includes(k)){c.push(k);if(c.length>2)c=c.slice(-2)}gr._cmp=c;render()},
   dupeCompare:()=>{const gr=dg();if(!gr)return;const left=dupeLeft(gr).map(f=>f.key);let c=(gr._cmp||[]).filter(k=>left.includes(k));if(c.length<2)c=left.slice(0,2);dupeCompare(gr,c)},
   dupeRuleOne:async()=>{const gr=dg();if(!gr)return;await applyDupeRule(true,[gr]);render();toast(`Оставлен файл по правилу «${DRULES[S.dupeRule]}»`)},
   dupeRuleAll:async()=>{const k=await applyDupeRule(false,dcfg().page);render();toast(`Правило «${DRULES[S.dupeRule]}» применено к ${plural(dcfg().page.length-k,'группе','группам','группам')}`+(k?`. Ваш выбор не тронут: ${k}`:''))},
   dupeRuleForce:async()=>{await applyDupeRule(true,dcfg().page);render();toast(`Правило «${DRULES[S.dupeRule]}» применено ко всем группам на странице`)},
   dupeMore:()=>{S.dupeLimit=(S.dupeLimit||60)+60;render()},
   dupeOne:()=>{const gr=dg();if(!gr)return;const ks=dupeLeft(gr).map(f=>f.key).filter(k=>k!==gr._keep);
     confirmDlg(`Убрать ${plural(ks.length,'файл','файла','файлов')}?`,`<p class="muted">Останется: <b>${esc((gr.files.find(f=>f.key===gr._keep)||{}).name)}</b>. Остальные – в «_Карантин_Архивариус»${EX()?'':' (после «Перенести сейчас»)'}, насовсем ничего не удаляется.</p>`,'В карантин',()=>dupeQuar(ks))},
   dupeWhole:()=>{const gr=dg();if(!gr)return;const fs=dupeLeft(gr);
     confirmDlg(`Удалить всю группу (${plural(fs.length,'файл','файла','файлов')})?`,`<p class="muted" style="margin-top:0"><b>Не останется ни одного файла из этой группы</b> – все уйдут в «_Карантин_Архивариус»${EX()?'':' (после «Перенести сейчас»)'}. Насовсем ничего не стирается: вернуть можно из журнала.</p><div class="prev" style="max-height:200px">${fs.map(f=>esc(f.name)+'\n   '+esc(curPath(f))).join('\n')}</div>`,'Удалить всю группу',()=>dupeQuar(fs.map(f=>f.key)),true)},
   dupeAll:()=>{const gs=dcfg().page;const ks=gs.flatMap(g=>dupeLeft(g).map(f=>f.key).filter(k=>k!==g._keep));
     if(!ks.length){toast('Лишних файлов нет – везде остаётся по одному');return}
     confirmDlg(`Убрать ${plural(ks.length,'файл','файла','файлов')} из ${plural(gs.length,'группы','групп','групп')}?`,`<p class="muted">В каждой группе на странице остаётся отмеченный файл (правило «${esc(DRULES[S.dupeRule])}» или ваш выбор). Насовсем ничего не удаляется: вернуть можно из журнала.</p>`,'В карантин',()=>dupeQuar(ks),true)},
   openDrive:()=>openDrive(a.dataset.k),
  }}
async function openDrive(key){ // ссылка на Google Диск – браузером по умолчанию на этом ПК (не окном программы)
  const r=await api('/api/app/openfile?key='+encodeURIComponent(key)+'&drive=1');
  if(r&&r.ok)toast('Открываю в браузере…');else toast((r&&r.error)||'Не открылось','bad')}
async function dupeRuleChange(v){S.dupeRule=v;const kept=await applyDupeRule();render();if(kept)toast(`Правило применено. Группы, где вы выбрали сами, не тронуты: ${kept}`)}

/* --- Хранилище фото --- */
const pst=()=>S.pst||(S.pst={edit:{},stale:true,plan:null,loaded:false,found:null});
function phAfter(){
  if(S.view!=='photos'||S.photoMode!=='store')return;const P=pst();
  if(!P.loaded&&!P.loading){P.loading=true;
    Promise.all([api('/api/app/photo_store/status'),api('/api/app/photo_store/codes'),api('/api/app/photo_store/journal')]).then(([s,c,j])=>{
      Object.assign(P,{status:s,codes:(c&&c.codes)||[],journal:(j&&j.batches)||[],loaded:true,loading:false});if(S.view==='photos')softRender()})}
  else if(P.loaded&&S.groups&&P.stale&&!P.busy)stPlanSoon()}
function stEdit(g){const P=pst();if(P.edit[g.id])return P.edit[g.id];
  const d0=g.date||g.date_auto||String(g.start||'').slice(0,10);
  const m=(P.codes||[]).find(c=>c.date&&String(c.date).slice(0,10)===d0);
  return P.edit[g.id]={on:!!g.code,code:g.code||(m?m.code:''),title:evTitle(g)||(m?m.title:''),date:d0,autoCode:!g.code&&!!m}}
function stFolder(ed){const c=(ed.code||'').trim(),d=ed.date||'',t=(ed.title||'').replace(/[\\/:*?"<>|]/g,'-').replace(/\s+/g,' ').trim().replace(/^[ .-]+|[ .-]+$/g,'');
  if(!d||!c)return '';return [d,c].concat(t?[t]:[]).join('_')}
function stGroupsPayload(onlyOn=true){return visGroups().map(g=>({g,ed:stEdit(g)})).filter(x=>!onlyOn||x.ed.on).map(x=>({id:x.g.id,keys:visKeys(x.g),code:x.ed.code.trim(),title:x.ed.title,date:x.ed.date,project:x.g.project||''}))}
const stPlanSoon=debounce(()=>stPlan(false),350);
async function stPlan(manual){const P=pst();const gs=stGroupsPayload();P.stale=false;
  if(!gs.length){P.plan=null;if(manual)toast('Отметьте хотя бы одну группу','warn');softRender();return}
  P.busy=true;const r=await api('/api/app/photo_store/plan',{groups:gs});P.busy=false;
  P.plan=r&&r.ok?r:{error:(r&&r.error)||'не удалось построить план'};
  if(S.view==='photos'){const ae=document.activeElement;const fk=ae&&ae.dataset&&ae.dataset.st&&ae.closest('[data-g]')?{f:ae.dataset.st,g:ae.closest('[data-g]').dataset.g,pos:ae.selectionStart}:null;
    softRender();if(fk){const el=$(`.stg[data-g="${CSS.escape(fk.g)}"] [data-st="${fk.f}"]`);if(el){el.focus();try{el.setSelectionRange(fk.pos,fk.pos)}catch(_){}}}}}
async function stSettings(patch){const r=await api('/api/app/settings',patch);if(!r||r.error){toast('Не сохранилось: '+((r&&r.error)||''),'bad');return}
  Object.assign(S.settings,patch);const P=pst();P.loaded=false;P.stale=true;toast('Сохранено');softRender()}
async function stRemember(){ // запомнить коды/названия/даты в ручных группах (переживают пересчёт)
  const gs=stGroupsPayload(false).filter(x=>x.code);let n=0;
  for(const g of gs){const r=await api('/api/app/photo_manual',{op:'meta',id:g.id,keys:g.keys,code:g.code,title:g.title,date:g.date});if(r&&r.ok)n++;else{toast('Не сохранилось: '+((r&&r.error)||''),'bad');return}}
  const P=pst();P.edit={};await reloadPhotos($('#main').scrollTop);toast(`Коды запомнены в группах: ${n}`)}
function stFind(){const c=(($('#stFindIn')||{}).value||'').trim();if(!c){toast('Введите код','warn');return}
  api('/api/app/photo_store/find?code='+encodeURIComponent(c)).then(r=>{pst().found=r;softRender()})}
function stSummary(r){const t=r.totals||{};return `к раскладке ${t.ok||0} файлов (${fmtSize(t.bytes||0)}), уже лежат ${t.already||0}, нет на месте ${t.missing||0}, с проблемой ${t.problem||0}`}
async function stRun(dry){const P=pst();const gs=stGroupsPayload();if(!gs.length){toast('Отметьте хотя бы одну группу','warn');return}
  const body={groups:gs};if(!dry){body.dry=false;body.confirm=true}
  toast(dry?'Сухой запуск…':'Раскладываю…');
  const r=await api('/api/app/photo_store/apply',body);
  if(!r||r.error||r.ok===false){toast('Не получилось: '+((r&&r.error)||''),'bad');return}
  P.plan=r;if(dry){P.dryDone=stSummary(r)+(r.free_bytes!=null?`; свободно на диске ${fmtSize(r.free_bytes)}`:'');toast('Сухой запуск: ничего не изменено. '+P.dryDone);softRender();return}
  P.dryDone='';toast(`${r.mode==='copy'?'Скопировано':'Перенесено'}: ${r.done}`+(r.failed?`, не вышло ${r.failed}`:''),r.failed?'warn':'');
  await stRemember().catch(()=>{});P.loaded=false;P.edit={};S.pend=null;S.journal=null;S.stats=null;await load(true)}
function stConfirm(){const P=pst();const gs=stGroupsPayload();if(!gs.length){toast('Отметьте хотя бы одну группу','warn');return}
  if(!P.plan||!P.plan.ok){toast('Сначала построится план – подождите секунду','warn');stPlan(true);return}
  const mv=(P.plan.mode||S.settings.photo_store_mode)==='move';
  confirmDlg(mv?'Перенести фото в хранилище?':'Скопировать фото в хранилище?',`<p class="muted" style="margin-top:0">${esc(stSummary(P.plan))}.</p><p class="muted">Папка хранилища: <b>${esc(P.plan.store)}</b>.${mv?' <b>Исходные файлы будут убраны со старого места</b> (откат вернёт их).':' Исходные файлы остаются на месте.'} Всё записывается в журнал с кодом мероприятия, раскладку можно откатить.</p>`,mv?'Перенести':'Скопировать',()=>stRun(false))}
function v_pstore(){
  const P=pst(),s=S.settings,st=P.status;
  let h=`<div class="card" style="margin:12px 0"><div class="set" style="border:0;padding:0"><div><b>Папка хранилища</b><div class="d">Папка фото основного архива, например <i>E:\\Pictures from Google Photos</i>. Папка должна уже существовать. Пусто – раскладка для отдела выключена. Фото других проектов идут в папки, которые заданы у них в «Настройки → Проекты».</div></div>
    <div class="c" style="min-width:300px;display:flex;gap:6px"><input class="inp" id="stPath" value="${esc(s.photo_store||'')}" placeholder="E:\\Pictures from Google Photos"><button class="btn" data-a="stPathSave">Сохранить</button></div></div>
    ${st&&!st.ok&&s.photo_store?`<div class="chip bad" style="margin-top:8px;height:auto;padding:4px 10px;white-space:normal">${esc(st.error||'')}</div>`:''}
    <div style="margin-top:10px;display:flex;gap:10px;align-items:center;flex-wrap:wrap"><span class="muted">Режим:</span><div class="seg">${[['copy','Копировать (оригиналы остаются)'],['move','Перенести']].map(o=>`<button class="${(s.photo_store_mode||'copy')===o[0]?'on':''}" data-a="stMode" data-v="${o[0]}">${o[1]}</button>`).join('')}</div></div></div>`;
  if(!s.photo_store)return h+'<div class="empty"><div class="e">🗂</div><b>Укажите папку хранилища</b><div class="muted">Без неё раскладывать некуда. Ничего не создаётся, пока вы не запустите раскладку.</div></div>'+pjournal(P);
  if(!P.loaded)return h+'<div class="skel" style="height:120px"></div>';
  const vg=visGroups();
  h+=`<datalist id="stCodes">${(P.codes||[]).map(c=>`<option value="${esc(c.code)}">${esc((c.title||'')+' · '+c.source)}</option>`).join('')}</datalist>
   <p class="sub">Для каждой группы укажите код мероприятия – тот же, что в папке мероприятия основного архива (например СЛЕТ16; латиницей или кириллицей, без пробелов). Подсказки – из папок «Мероприятия» и из уже созданных папок хранилища${(P.codes||[]).length?` (найдено кодов: ${P.codes.length})`:' (кодов в папках пока не найдено – впишите свой)'}. Имена файлов берутся из принятого или предложенного имени по стандарту.</p>`;
  const pm=P.plan&&P.plan.ok?Object.fromEntries(P.plan.groups.map(g=>[g.id,g])):{};
  h+=vg.map(g=>{const ed=stEdit(g),keys=visKeys(g);const pg=pm[g.id];const folder=stFolder(ed);
    return `<div class="stg ${ed.on?'on':''}" data-g="${esc(g.id)}"><div class="stgh"><label class="chk"><input type="checkbox" data-st="on" ${ed.on?'checked':''}> <b>${esc((g.start||'без времени').slice(0,16))}</b> · ${plural(keys.length,'фото','фото','фото')}</label><span class="faint" style="flex:1;min-width:120px">${esc(g.winner_folder||'место не выбрано')}</span>${projChip(g)}</div>
     <div class="stf"><input class="inp" data-st="code" list="stCodes" placeholder="Код: СЛЕТ16" value="${esc(ed.code)}" style="width:130px"><input class="inp" data-st="title" placeholder="Полное название мероприятия" value="${esc(ed.title)}" style="flex:1;min-width:200px"><input class="inp" type="date" data-st="date" value="${esc(ed.date)}" style="width:150px" title="Дата начала"></div>
     <div class="thumbs" style="margin:6px 0">${liveMem(g).slice(0,24).map(m=>`<div class="th"><img draggable="false" loading="lazy" alt="" src="/api/thumb?key=${encodeURIComponent(m.key)}" onerror="this.style.opacity=0"></div>`).join('')}${liveMem(g).length>24?`<div class="faint" style="align-self:center">… ещё ${liveMem(g).length-24}</div>`:''}</div>
      <div class="stprev" data-prev>${ed.on?(folder?`Папка: <b>${esc(folder)}</b>`:'<span class="faint">нужны дата и код</span>'):'<span class="faint">группа не отмечена</span>'}</div>
     ${ed.on&&pg?`<div class="stplan">${(pg.errors||[]).map(x=>`<div class="chip bad" style="height:auto">${esc(x)}</div>`).join('')}${pg.files.slice(0,6).map(f=>`<div class="stfile"><span class="faint">${esc(f.name_old)}</span> → <b>${esc(f.name_new||'—')}</b> ${f.status!=='ok'?`<span class="chip ${f.status==='already'?'':'warn'}">${f.status==='already'?'уже лежит':f.status==='missing'?'нет файла':'проблема'}</span>`:''}${f.note&&f.status==='ok'?` <span class="faint">${esc(f.note)}</span>`:''}</div>`).join('')}${pg.files.length>6?`<div class="faint">… и ещё ${pg.files.length-6}</div>`:''}</div>`:''}</div>`}).join('')||'<div class="muted">Групп нет.</div>';
  const t=P.plan&&P.plan.ok?P.plan.totals:null;
  h+=`<div class="stbar"><span class="muted" style="flex:1;min-width:200px">${P.plan&&P.plan.error&&!P.plan.ok?`<span style="color:var(--bad)">${esc(P.plan.error)}</span>`:t?esc(stSummary(P.plan)):'Отметьте группы и укажите коды – появится план.'}${P.dryDone?`<br><span class="chip ok" style="height:auto;white-space:normal">Сухой запуск прошёл, ничего не изменено: ${esc(P.dryDone)}</span> <button class="btn sm ghost" data-a="stDryClear" title="Закрыть итог сухого запуска">Закрыть</button>`:''}</span>
    <button class="btn sm ghost" data-a="stRemember" title="Записать коды и названия в группы, чтобы они пережили пересчёт">Запомнить коды</button><button class="btn sm" data-a="stPlan">Обновить план</button><button class="btn sm" data-a="stDry" title="Проверит всё и покажет итог, ничего не создавая">Сухой запуск</button><button class="btn sm pri" data-a="stGo" ${t&&t.ok?'':'disabled'}>Разложить в хранилище</button></div>`;
  h+=`<div class="card" style="margin-top:14px"><b>Поиск по коду</b><div class="stf" style="margin-top:8px"><input class="inp" id="stFindIn" list="stCodes" placeholder="СЛЕТ16" style="width:160px"><button class="btn sm" data-a="stFind">Найти</button></div>
   ${P.found?(P.found.error?`<div class="chip bad" style="margin-top:8px">${esc(P.found.error)}</div>`:`<div style="margin-top:8px;font-size:13px">${[['Папки в хранилище',P.found.store],['Папки мероприятия отдела',P.found.events]].map(x=>`<div><b>${x[0]}:</b> ${x[1].length?x[1].map(esc).join('; '):'<span class="faint">не найдено</span>'}</div>`).join('')}<div><b>Раскладки в журнале:</b> ${P.found.batches.length?P.found.batches.map(b=>esc(b.batch+' ('+b.files+' файлов)')).join('; '):'<span class="faint">нет</span>'}</div></div>`):''}</div>`;
  return h+pjournal(P)}
function pjournal(P){const j=(P&&P.journal)||[];
  return `<h2>Журнал раскладок</h2>${j.length?`<div class="card">${j.map(b=>`<div class="upl" style="gap:10px;flex-wrap:wrap"><span style="flex:1;min-width:220px"><b>${esc(b.batch)}</b> <span class="faint">${esc((b.ts||'').replace('T',' '))} · ${b.mode==='copy'?'копирование':'перенос'} · коды: ${esc((b.codes||[]).join(', ')||'—')} · файлов ${b.files}${b.rolled_back?` (откачено ${b.rolled_back})`:''}</span></span>${b.files>b.rolled_back?`<button class="btn sm danger" data-a="stRollback" data-b="${esc(b.batch)}">Откатить</button>`:'<span class="chip">откачено</span>'}</div>`).join('')}</div>`:'<div class="muted">Раскладок пока не было.</div>'}`}
document.addEventListener('input',e=>{const f=e.target.dataset&&e.target.dataset.st;if(!f)return;
  const g=groupById(e.target.closest('[data-g]').dataset.g);if(!g)return;const ed=stEdit(g);
  ed[f]=f==='on'?e.target.checked:e.target.value;pst().stale=true;pst().dryDone='';
  const box=e.target.closest('.stg');box.classList.toggle('on',ed.on);const pv=$('[data-prev]',box),fo=stFolder(ed);
  pv.innerHTML=ed.on?(fo?`Папка: <b>${esc(fo)}</b>`:'<span class="faint">нужны дата и код</span>'):'<span class="faint">группа не отмечена</span>';stPlanSoon()});
document.addEventListener('change',e=>{if(e.target.dataset&&e.target.dataset.st==='on'){const g=groupById(e.target.closest('[data-g]').dataset.g);if(g){stEdit(g).on=e.target.checked;pst().stale=true;stPlanSoon()}}});

/* ---------- запуск ---------- */
function route(){
  const h=location.hash.replace(/^#\/?/,'');const [v,a]=h.split('/');
  const nv=VIEWS[v]?v:'overview';
  if(nv!==S.view||a!==S.lane){S.sel.clear();S.focus=-1;S.limit=150;if(S.peek)closePeek(true)}
  S.view=nv;
  if(nv==='review'){const c=counts();S.lane=LANE[a]?a:(LANES.find(l=>c[l.id])||LANES[0]).id}
  render();$('#main').scrollTop=0;
}
addEventListener('hashchange',route);
applyLook();route();load();
if('serviceWorker' in navigator)navigator.serviceWorker.register('/app/sw.js').catch(()=>{});
