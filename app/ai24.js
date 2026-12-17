/* Архивариус 2.4.0, часть «ИИ»: «Связи», «Структура», «Хранилища» (Настройки), «Пропустить сегодня» и режим плановой обработки,
   «Встроить уроки в правила». Подключается в index.html отдельным файлом, чтобы не раздувать его; использует его общие
   функции (api, esc, ic, fmtN, plural, toast, confirmDlg, openModal, closeModal, softRender, render, EX, go, fsPick). */

/* ---------- стили ---------- */
(function(){const st=document.createElement('style');st.textContent=`
.ai-pack{margin-bottom:10px}.ai-pack .ai-act{display:flex;gap:6px;flex-wrap:wrap;align-items:flex-start}
.ai-files{margin-top:10px;border-top:1px solid var(--ln);padding-top:6px;max-height:340px;overflow:auto}
.ai-f{display:grid;grid-template-columns:22px 1fr auto;gap:8px;padding:5px 2px;font-size:13px;align-items:baseline;border-bottom:1px dashed var(--ln)}
.ai-f .p{word-break:break-all;color:var(--mu);font-size:12px}
.ai-tr{display:flex;align-items:center;gap:8px;padding:3px 6px;border-radius:6px;font-size:13.5px;cursor:default}
.ai-tr:hover{background:var(--surf3)}
.ai-tr .caret{width:16px;flex:none;color:var(--mu);cursor:pointer;text-align:center;user-select:none}
.ai-tr .nm{flex:1;min-width:0;word-break:break-word}
.ai-tr.uns .nm{color:var(--warn,#a35a00)}
.ai-tr .tag{font-size:11.5px;color:var(--mu);white-space:nowrap}
.ai-tr .cnt{font-variant-numeric:tabular-nums;color:var(--mu);font-size:12.5px;white-space:nowrap}
.ai-tr.top .nm{font-weight:600}
.ai-st{display:grid;grid-template-columns:1fr auto;gap:6px 14px;padding:10px 0;border-bottom:1px solid var(--ln);align-items:center}
.ai-st .acts{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
@media(max-width:720px){.ai-st{grid-template-columns:1fr}}
`;document.head.appendChild(st)})();

const AI_ROLES=['основной архив','разбирать постоянно','эталон','только учитывать'];
const AI_ROLE_HELP={'основной архив':'сюда обычно раскладывают','разбирать постоянно':'полный локальный разбор: текст, эмбеддинги, соседи, решение модели, предложения переносов (переносите вы, кнопкой)','эталон':'образец устройства папок: читается и считается, но сам не разбирается и не переносится','только учитывать':'только имена, размеры и даты; содержимое не читается','диск отдела':'диск на Google Диске, подключён всегда'};

/* ============================ Связи ============================ */
function v_links(){
  const L=S.ln;
  let h=`<div class="top"><div><h1>Связи</h1><p class="sub">Программа ищет в архиве группы похожих по смыслу файлов и предлагает переносить их пачками: «вы положили такие файлы в эту папку – ещё несколько в очереди такие же». Ничего не переносится, пока вы сами не нажмёте «Принять пачку»; принятое идёт тем же путём, что решения в «Разборе», и записывается в журнал с отменой. Считается на компьютере, без интернета и без видеокарты.</p></div><div class="sp"></div>
   <button class="btn pri" data-a="ai24LinksRun" ${L&&L.job&&L.job.running?'disabled':''}>${ic('spark')}${L&&L.job&&L.job.running?'Считаю…':'Пересчитать связи'}</button></div>`;
  if(!L)return h+'<div class="skel" style="height:200px"></div>';
  if(L.error)return h+`<div class="card">${esc(L.error)}</div>`;
  const st=L.status||{};
  if(st.ok===false&&st.note)h+=`<div class="card" style="border-color:var(--warn,#c47a00);margin-bottom:12px"><b>${st.need==='эмбеддинги'?'Нужны эмбеддинги':'Связи не посчитаны'}</b><div class="muted" style="margin-top:4px">${esc(st.note)}</div></div>`;
  else if(st.ok){h+=`<div class="muted" style="font-size:13px;margin-bottom:10px">Последний расчёт ${esc(AI_FMT(st.ts))}: файлов в очереди ${fmtN(st.pending)}, примеров из разобранного ${fmtN(st.refs)}, пачек ${fmtN(st.packs)} за ${st.seconds} с.${st.no_embeddings?` У ${fmtN(st.no_embeddings)} файлов из «разобрать» нет эмбеддингов – они в связях не участвуют (их считает шаг 6).`:''}${st.timed_out?' Время вышло: разобрана часть очереди.':''}</div>`}
  else if(!L.packs.length)h+=`<div class="muted" style="font-size:13px;margin-bottom:10px">Расчёта ещё не было: нажмите «Пересчитать связи».</div>`;
  if(L.job&&L.job.result&&!L.job.running&&L.job.result.ok===false)h+=`<div class="chip bad" style="margin-bottom:10px">${esc(L.job.result.note||'ошибка')}</div>`;
  const pend=L.packs.filter(p=>p.kind==='pending'),mis=L.packs.filter(p=>p.kind==='misplaced');
  const tab=S.lnTab||'pending';
  h+=`<div class="seg" style="margin-bottom:12px"><button class="${tab==='pending'?'on':''}" data-a="ai24LnTab" data-v="pending">Из очереди <span class="faint">${fmtN(L.pending_total)} файлов</span></button><button class="${tab==='misplaced'?'on':''}" data-a="ai24LnTab" data-v="misplaced">Лежат не там <span class="faint">${fmtN(L.misplaced_total)}</span></button></div>`;
  const list=tab==='pending'?pend:mis;
  h+=`<div class="muted" style="font-size:13px;margin:-4px 0 10px">${tab==='pending'?'Файлы из папок «разобрать…», которые по смыслу тянутся в одну и ту же устроенную папку. Уверенность каждого файла поднимается, если группа плотная, и снижается, если файлы в ней разнородны.':'Уже разобранные файлы, которые непохожи на остальные в своей папке и ближе к другой. Это догадка по содержанию – посмотрите файлы, прежде чем переносить.'}</div>`;
  if(!list.length)return h+`<div class="empty"><div class="e">🔗</div>${st.ok?'Подходящих пачек нет.':'Пачек пока нет.'}</div>`;
  return h+list.map(aiPack).join('');
}
function AI_FMT(t){const m=/^(\d{4})-(\d\d)-(\d\d)T(\d\d:\d\d)/.exec(t||'');return m?m[3]+'.'+m[2]+' '+m[4]:''}
function aiPack(p){
  const open=!!(S.lnOpen||{})[p.id],un=((S.lnUn||{})[p.id])||new Set();
  const chosen=p.files.filter(f=>!un.has(f.key)).length;
  const cc=p.conf>=85?'ok':p.conf>=70?'':'warn';
  const ex=(p.examples||[]).slice(0,3).map(e=>`<span title="${esc(e.folder)}">«${esc(e.name)}»${e.human?' <span class="chip ok" style="height:18px;font-size:11px">ваше решение</span>':''}</span>`).join(', ');
  return `<div class="card ai-pack" data-pid="${esc(p.id)}"><div style="display:flex;gap:12px;flex-wrap:wrap;align-items:flex-start"><div style="flex:1;min-width:240px">
   <div><b>${esc(p.title)}</b> <span class="chip ${cc}">уверенность ${p.conf}%</span> <span class="chip">согласованность ${Math.round((p.coherence||0)*100)}%</span></div>
   <div class="muted" style="font-size:13px;margin-top:4px">${esc(p.why)}</div>
   <div class="faint" style="font-size:12px;margin-top:4px">Папка: <b>${esc(p.target)}</b>${ex?' · Примеры оттуда: '+ex:''}</div></div>
   <div class="ai-act"><button class="btn pri" data-a="ai24PackAccept" data-id="${esc(p.id)}">${ic('check')}Принять пачку${open&&chosen!==p.files.length?' ('+chosen+')':''}</button><button class="btn" data-a="ai24PackReject" data-id="${esc(p.id)}">${ic('x')}Отклонить</button><button class="btn ghost" data-a="ai24PackShow" data-id="${esc(p.id)}">${open?'Скрыть файлы':'Показать файлы'}</button></div></div>
   ${open?`<div class="ai-files">${p.files.map(f=>`<label class="ai-f"><input type="checkbox" data-ai24chk="${esc(p.id)}" data-k="${esc(f.key)}" ${un.has(f.key)?'':'checked'}><span>${esc(f.name)}<div class="p">${f.from?'сейчас в «'+esc(f.from)+'» (сходство с папкой '+Math.round((f.own_sim||0)*100)+'% при обычных '+Math.round((f.own_mean||0)*100)+'%)':'лежит в «'+esc(f.folder)+'»'}</div></span><span class="chip ${f.conf>=85?'ok':f.conf>=70?'':'warn'}" title="без учёта группы: ${f.base_conf}%">${f.conf}%</span></label>`).join('')}</div>`:''}</div>`;
}
function aiLinksLoad(redraw=true){
  return api('/api/app/groups').then(d=>{S.ln=d;if(S.view==='links'&&redraw)softRender();
    clearTimeout(S._lnT);if(S.view==='links'&&d.job&&d.job.running)S._lnT=setTimeout(()=>aiLinksLoad(),2500)})}
async function aiPackAccept(id){
  const p=(S.ln.packs||[]).find(x=>x.id===id);if(!p)return;
  const un=((S.lnUn||{})[id])||new Set();const keys=p.files.filter(f=>!un.has(f.key)).map(f=>f.key);
  if(!keys.length){toast('Не выбрано ни одного файла','warn');return}
  confirmDlg(`${EX()?'Перенести':'Принять'} ${plural(keys.length,'файл','файла','файлов')} в «${p.target.replace(/^[^/]+\//,'')}»?`,
   `<p class="muted" style="margin-top:0">${esc(p.why)}</p><p class="muted">${EX()?'Файлы переедут на Диске, каждый перенос запишется в журнал и отменяется кнопкой. ':'Решения запишутся, перенос на Диске – позже кнопкой «Перенести сейчас». '}Решения идут тем же путём, что и в «Разборе».</p>`,
   EX()?'Перенести':'Принять',async()=>{
    const r=await api('/api/app/groups/accept',{id,keys});
    if(r.error){toast(r.error,'bad');return}
    toast(`Принято: ${plural(r.saved,'файл','файла','файлов')}`+(r.failed&&r.failed.length?`, не вышло: ${r.failed.length}`:''),r.failed&&r.failed.length?'warn':'');
    S.pend=null;S.journal=null;S.stats=null;S.ln=null;render();aiLinksLoad();load(true)})}
async function aiPackReject(id){
  const r=await api('/api/app/groups/reject',{id});
  if(r.error){toast(r.error,'bad');return}
  toast('Отклонено: этих файлов в эту папку программа больше предлагать не будет');S.ln=null;render();aiLinksLoad()}

/* ============================ Структура ============================ */
function v_structure(){
  const T=S.st;
  let h=`<div class="top"><div><h1>Структура, которую видит ИИ</h1><p class="sub">Дерево папок так, как его получает модель при разборе: куда она может предложить перенести файл. Рядом – сколько файлов в каждой папке, какие папки устроены, а какие ещё ждут разбора. Файл ниже перегенерируется сам при запуске обработки, при смене хранилищ и по кнопке.</p></div><div class="sp"></div>
   <a class="btn" href="/api/app/structure/download" download>${ic('upload','')}Скачать (.md)</a><button class="btn" data-a="ai24Rebuild" title="Заново пересчитать дерево, предложения по структуре и уроки из правок">${ic('spark')}Пересобрать всё</button><button class="btn pri" data-a="ai24StRefresh">${ic('spark')}Обновить</button></div>`;
  if(!T)return h+'<div class="skel" style="height:240px"></div>';
  if(T.error)return h+`<div class="card">Не получилось: ${esc(T.error)}</div>`;
  const chips=(T.storages||[]).map(s=>`<span class="chip ${s.builtin||s.enabled&&s.in_structure?'ok':''}" title="${esc(s.path)}">${esc(s.name)} · ${esc(s.role)}${s.builtin?'':(s.enabled?(s.in_structure?'':' · не в структуре ИИ'):' · выключено')}</span>`).join(' ');
  h+=`<div class="card" style="margin-bottom:12px"><div class="muted" style="font-size:13px">Входят: ${chips}</div>
   <div class="muted" style="font-size:13px;margin-top:8px">Папок: <b>${fmtN(T.totals.folders)}</b> · файлов на дисках: <b>${fmtN(T.totals.files)}</b> · из них ждут разбора: <b>${fmtN(T.totals.unsorted_files)}</b> · текст для модели ≈ <b>${fmtN(T.model_tokens)}</b> токенов · файл обновлён ${esc(T.generated||'—')}</div>
   <div class="faint" style="font-size:12px;margin-top:4px">Подключить ещё одну папку – «Настройки → Хранилища». Хранилища из списка попадают сюда и (если включено «учитывать в структуре») в текст для модели отдельным блоком «только для сведения».</div></div>`;
  if(S.stProp===undefined){S.stProp=null;loadProposals()}
  if(S.stProp&&(S.stProp.add.length||S.stProp.rule.length||S.stProp.merge.length))h+=propCard(S.stProp);
  const mode=S.stMode||'tree';
  h+=`<div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:10px"><div class="seg"><button class="${mode==='tree'?'on':''}" data-a="ai24StMode" data-v="tree">Дерево</button><button class="${mode==='text'?'on':''}" data-a="ai24StMode" data-v="text">Как видит модель</button></div>`;
  if(mode==='tree')h+=`<input class="inp" id="aiStQ" placeholder="Поиск по папкам…" value="${esc(S.stQ||'')}" style="max-width:280px"><div class="seg">${[['all','Все'],['uns','Ждут разбора'],['model','Видит ИИ']].map(x=>`<button class="${(S.stF||'all')===x[0]?'on':''}" data-a="ai24StF" data-v="${x[0]}">${x[1]}</button>`).join('')}</div>`;
  h+=`</div>`;
  if(mode==='text')return h+`<div class="card"><div class="muted" style="font-size:13px;margin-bottom:8px">Это дословный текст дерева папок из задания модели (без счётчиков, папки-проведения свёрнуты). Пути копируются моделью дословно.</div>${S.stText==null?'<div class="skel" style="height:200px"></div>':`<pre class="prompt">${esc(S.stText)}</pre>`}</div>`;
  return h+`<div class="card" style="padding:8px"><div id="aiTree">${aiTreeHtml()}</div></div>`;
}
function loadProposals(){
  return api('/api/app/structure/proposals').then(d=>{if(!d||d.error){S.stProp={add:[],rule:[],merge:[]};return}
    S.stProp=d;
    const fresh=d.add.map(x=>x.folder);
    if(fresh.length)api('/api/app/structure/proposals/plan',{folders:fresh});
    if(S.view==='structure')render()})}
function propCard(P){
  const rows=[...P.rule.map(x=>`<div class="stfile">${esc(x.why)} <span class="faint">· правило для модели</span></div>`),
    ...P.merge.map(x=>`<div class="stfile">${esc(x.why)} <span class="faint">· только по вашему решению</span></div>`)].join('');
  const added=P.add.length?`<div class="muted" style="font-size:13px">Папки, которые вы создаёте часто, добавлены в план модели: ${P.add.map(x=>`<b>${esc(x.folder)}</b>`).join(', ')}</div>`:'';
  return `<div class="card" style="margin-bottom:12px"><b>Предложения по структуре</b> <span class="faint" style="font-size:12px">по ${fmtN(P.decisions)} вашим решениям</span>
    <div style="margin-top:6px">${added}${rows}</div>
    <div class="faint" style="font-size:12px;margin-top:6px">Переносы по этим предложениям программа не делает сама: объединение и правило – по вашему решению.</div></div>`}
function aiSortNodes(ns){
  const key=n=>n.path.toLowerCase().split('/');
  return ns.slice().sort((a,b)=>{const x=key(a),y=key(b);for(let i=0;i<Math.min(x.length,y.length);i++){if(x[i]!==y[i])return x[i]<y[i]?-1:1}return x.length-y.length})}
function aiTreeHtml(){
  const T=S.st;if(!T)return '';
  if(!T._sorted)T._sorted=aiSortNodes(T.nodes);
  const ns=T._sorted,q=(S.stQ||'').trim().toLowerCase(),f=S.stF||'all',openMap=S.stOpen||{};
  const hasKids=new Set();for(const n of ns){const i=n.path.lastIndexOf('/');if(i>0)hasKids.add(n.path.slice(0,i))}
  const isOpen=n=>openMap[n.path]!==undefined?openMap[n.path]:n.depth<=0;
  const byPath=new Map(ns.map(n=>[n.path,n]));
  const pass=n=>(f==='all'||(f==='uns'&&(n.unsorted||n.pending>0))||(f==='model'&&n.in_model));
  let show;
  if(q||f!=='all'){
    const keep=new Set();
    for(const n of ns){if((!q||n.path.toLowerCase().includes(q))&&pass(n)){let p=n.path;keep.add(p);while(p.lastIndexOf('/')>0){p=p.slice(0,p.lastIndexOf('/'));keep.add(p)}}}
    show=ns.filter(n=>keep.has(n.path));
  }else{
    show=ns.filter(n=>{let p=n.path;while(p.lastIndexOf('/')>0){p=p.slice(0,p.lastIndexOf('/'));const a=byPath.get(p);if(a&&!isOpen(a))return false}return true});
  }
  const forced=!!(q||f!=='all');
  const more=show.length>1500;if(more)show=show.slice(0,1500);
  if(!show.length)return '<div class="empty" style="padding:20px">Ничего не найдено.</div>';
  return show.map(n=>{
    const name=n.depth===0?n.path:n.path.slice(n.path.lastIndexOf('/')+1);
    const kid=hasKids.has(n.path);
    const caret=kid?`<span class="caret" data-a="ai24StTog" data-p="${esc(n.path)}">${forced||isOpen(n)?'▾':'▸'}</span>`:'<span class="caret"></span>';
    const tag=n.unsorted?'<span class="tag" style="color:var(--warn,#a35a00)">⏳ неразобранная</span>':(n.pending?`<span class="tag">⏳ ждут разбора внутри: ${fmtN(n.pending)}</span>`:(n.depth>0?'<span class="tag">устроенная</span>':''));
    return `<div class="ai-tr ${n.unsorted?'uns':''} ${n.depth===0?'top':''}" style="padding-left:${6+n.depth*18}px" title="${esc(n.path)}">${caret}<span class="nm">${n.kind==='storage'&&n.depth===0?ic('folder')+' ':''}${esc(name)}${n.role?` <span class="faint" style="font-size:12px">· ${esc(n.role)}</span>`:''}${n.project?` <span class="chip" title="проект">${esc(((S.projects||[]).find(p=>p.id===n.project)||{}).name||n.project)}</span>`:''}${n.note?` <span class="chip warn">${esc(n.note)}</span>`:''}</span>${tag}<button class="btn sm ghost" data-a="ai24SortNode" data-p="${esc(n.path)}" title="Разобрать эту папку (файлы внутри Диска)">Разобрать</button><span class="cnt">${fmtN(n.files)}</span><span class="tag" title="${n.in_model?'модель видит эту папку':'модель эту папку не видит (вход, карантин или слишком глубоко)'}">${n.in_model?'✓ ИИ':'○'}</span></div>`}).join('')+(more?'<div class="faint" style="padding:8px">Показаны первые 1500 строк: уточните поиск.</div>':'');
}
function aiStLoad(refresh){
  return api('/api/app/structure'+(refresh?'?refresh=1':'')).then(d=>{S.st=d;if(S.view==='structure')render()})}

/* ============================ Хранилища (Настройки) ============================ */
function ai24StoragesCard(){
  return `<div class="card" id="ai24St" style="margin:8px 0 4px">${ai24StInner()}</div>`}
function ai24StInner(){
  const D=S.stor;
  let h=`<div style="display:flex;gap:10px;align-items:flex-start"><div class="logo" style="flex:none">${ic('folder')}</div><div style="flex:1;min-width:0"><b>Хранилища</b>
   <div class="muted" style="font-size:13px;margin-top:2px">Откуда программа берёт файлы и что считает «архивом». Диски отдела на Google Диске подключены всегда. Сюда можно добавить любую папку на компьютере или внешнем диске (например, выгрузку Google Фото): программа её просканирует (имена, размеры, даты; содержимое файлов не читается) и покажет в разделе «Структура». Что именно делает программа, определяет роль: «только учитывать» – только имена, размеры и даты; «эталон» – читает файлы и считает эмбеддинги как образец для «похожих»; «разбирать постоянно» – полный локальный разбор (текст, картинки, эмбеддинги, решение модели Ollama) с предложениями переносов, которые вы принимаете в «Разборе». Всё считается на этом компьютере, в интернет ничего не уходит; секретные файлы (пароли, ключи, карты, паспорта – по имени) не читаются.</div>`;
  if(!D)return h+'<div class="muted" style="margin-top:8px">Загружаю…</div></div></div>';
  if(D.error)return h+`<div class="chip bad" style="margin-top:8px">${esc(D.error)}</div></div></div>`;
  h+=projEditorHtml();
  h+=D.storages.map(s=>{
    if(s.builtin)return `<div class="ai-st"><div><b>${esc(s.name)}</b> <span class="chip ok">${esc(s.role)}</span> <span class="chip">Google Диск</span><div class="faint" style="font-size:12px;word-break:break-all">${esc(s.path)}${s.exists?'':' · не найдено на этом компьютере'}</div></div><div class="faint" style="font-size:12px">подключён всегда</div></div>`;
    return `<div class="ai-st" data-sid="${esc(s.id)}"><div><b>${esc(s.name)}</b> <span class="chip ${s.enabled?'ok':''}">${s.enabled?'включено':'выключено'}</span> ${s.error?`<span class="chip bad">${esc(s.error)}</span>`:(s.files!=null?`<span class="chip">${plural(s.files,'файл','файла','файлов')}${s.truncated?' (не все)':''}</span>`:'<span class="chip">сканируется…</span>')}${s.scanned?` <span class="faint" style="font-size:12px">просканировано ${esc(AI_FMT(s.scanned))}</span>`:''}
     <div class="faint" style="font-size:12px;word-break:break-all">${esc(s.path)}${s.exists?'':' · папка недоступна (диск отключён?)'}</div>
     <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:6px;align-items:center"><select class="inp" style="max-width:210px;height:30px" data-ai24role="${esc(s.id)}" title="Роль">${AI_ROLES.map(r=>`<option ${s.role===r?'selected':''} title="${esc(AI_ROLE_HELP[r]||'')}">${r}</option>`).join('')}</select>
      <select class="inp" style="max-width:190px;height:30px" data-ai24proj="${esc(s.id)}" title="Проект, к которому относится хранилище">${projOpts(s.project)}</select><label class="chk" style="margin:0"><input type="checkbox" data-ai24st="${esc(s.id)}" data-f="in_structure" ${s.in_structure?'checked':''}> учитывать в структуре ИИ</label></div><div class="faint" style="font-size:12px;margin-top:4px">${esc(AI_ROLE_HELP[s.role]||'')}</div>${typeof s25StRow==='function'&&s.enabled?s25StRow(s):''}</div>
     <div class="acts"><button class="btn sm" data-a="ai24StToggle" data-id="${esc(s.id)}" data-on="${s.enabled?0:1}">${s.enabled?'Выключить':'Включить'}</button><button class="btn sm" data-a="ai24StScan" data-id="${esc(s.id)}">Пересканировать</button><button class="btn sm danger" data-a="ai24StRm" data-id="${esc(s.id)}">Убрать</button></div></div>`}).join('');
  h+=`<div style="margin-top:12px"><b style="font-size:13px">Добавить хранилище</b>
   <div class="frow"><label>Папка на компьютере</label><div class="pick"><input class="inp" id="stPath" placeholder="например, E:\\Pictures from Google Photos"><button class="btn" data-a="fsPick" data-t="stPath">Выбрать…</button></div></div>
   <div style="display:flex;gap:10px;flex-wrap:wrap"><div class="frow" style="flex:1;min-width:180px"><label>Название (можно оставить пустым)</label><input class="inp" id="stName" placeholder="по имени папки"></div>
    <div class="frow" style="flex:1;min-width:180px"><label>Роль</label><select class="inp" id="stRole">${AI_ROLES.map(r=>`<option ${r==='только учитывать'?'selected':''}>${r}</option>`).join('')}</select></div></div>
   <label class="chk"><input type="checkbox" id="stInStr" checked> учитывать в структуре, которую видит ИИ</label>
   <div class="faint" style="font-size:12px;margin-top:2px">Нельзя: диск целиком, системные папки Windows, профиль пользователя, папки внутри дисков отдела, рабочих данных и самой программы, а также вложенные друг в друга хранилища.</div>
   <div style="margin-top:10px"><button class="btn pri" data-a="ai24StAdd">${ic('plus')}Добавить хранилище</button></div>${S.stErr?`<div class="chip bad" style="margin-top:8px;height:auto;white-space:normal;padding:4px 8px">${esc(S.stErr)}</div>`:''}</div></div></div>`;
  return h}
function projOpts(cur){const P=(S.projects&&S.projects.length)?S.projects:[];return `<option value="">без проекта</option>`+P.map(p=>`<option value="${esc(p.id)}" ${cur===p.id?'selected':''}>${esc(p.name)}</option>`).join('')}
function projEditorHtml(){const P=S.projEdit||S.projects||[];return `<div class="ai-st" style="margin-bottom:10px"><div style="flex:1;min-width:0"><b>Проекты</b> <span class="faint" style="font-size:12px">к каждому проекту можно привязать сколько угодно хранилищ</span>
  <div style="margin-top:8px;display:grid;gap:6px">${P.map((p,i)=>`<div style="display:flex;gap:6px;align-items:center"><input class="inp" style="max-width:120px;height:30px" value="${esc(p.id)}" data-projid="${i}" title="Код (латиница)"><input class="inp" style="max-width:150px;height:30px" value="${esc(p.name)}" data-projname="${i}"><input class="inp" style="flex:1;min-width:160px;height:30px" value="${esc(p.photo_dir||'')}" data-projdir="${i}" placeholder="Папка фото, например E:\\Pictures from Google Photos" title="Куда раскладываются фото этого проекта (пусто – не раскладывать)"><button class="btn sm ghost" data-a="projDel" data-i="${i}">Убрать</button></div>`).join('')}</div>
  <div class="faint" style="font-size:12px;margin-top:6px">Папка фото – куда раскладываются фото группы, утверждённой за этим проектом (раздел «Фото»). Для основного архива пусто означает «Хранилище фото» из раздела «Фото».</div>
  <div style="display:flex;gap:6px;margin-top:8px"><button class="btn sm" data-a="projAdd">${ic('plus')}Добавить проект</button><button class="btn sm pri" data-a="projSave">Сохранить проекты</button></div></div></div>`}
function collectProj(){return [...document.querySelectorAll('[data-projid]')].map((el,i)=>({id:el.value.trim(),name:(document.querySelector('[data-projname="'+i+'"]')||{value:''}).value.trim(),photo_dir:(document.querySelector('[data-projdir="'+i+'"]')||{value:''}).value.trim()}))}
function aiStorLoad(){return api('/api/app/storages/projects').then(pr=>{S.projects=(pr&&pr.projects)||[]}).then(()=>api('/api/app/storages')).then(d=>{S.stor=d;const e=$('#ai24St');if(e)e.innerHTML=ai24StInner()})}
function aiStorRedraw(){const e=$('#ai24St');if(e)e.innerHTML=ai24StInner()}
async function aiStPost(path,body,okMsg){
  const r=await api('/api/app/storages/'+path,body);
  if(!r.ok){S.stErr=r.error||'Не получилось';aiStorRedraw();toast(S.stErr,'bad');return false}
  S.stErr='';S.st=null;if(okMsg)toast(okMsg);await aiStorLoad();if(typeof s25Load==='function')s25Load();
  if(path==='add'||path==='scan')setTimeout(aiStorLoad,2500),setTimeout(aiStorLoad,8000);
  return true}

/* ============================ Плановая обработка: режим и пропуск дня ============================ */
const AI_MODE_HELP={storages:'локальный разбор выбранных хранилищ (текст, картинки, эмбеддинги, решения) по порядку, пока не выйдет время; файлы не переносятся',files:'модель на видеокарте разбирает файлы по одному (как раньше)',links:'ищутся группы похожих файлов по готовым эмбеддингам, без модели и видеокарты; результат – во вкладке «Связи»',both:'сначала «по связям» (не дольше четверти времени), потом «по файлам»'};
function ai24SchedExtra(f,d,st,run){
  const modes=d.modes||{files:'по файлам',links:'по связям',both:'оба'};
  const s0=d.settings||{};
  const sk=s0.skip_until&&st.skip_active;
  let h=`<div class="frow"><label>Что делает плановый запуск</label><select class="inp" style="max-width:260px" data-sch="mode">${Object.entries(modes).map(([k,v])=>`<option value="${k}" ${(f.mode||'files')===k?'selected':''}>${esc(v)}</option>`).join('')}</select>
    <div class="faint" style="font-size:12px;margin-top:4px">${esc(AI_MODE_HELP[f.mode||'files'])}.</div></div>`;
  if(s0.enabled&&+s0.every_days){
    h+=`<div class="frow"><label>Пауза на один раз</label>${sk?`<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span class="chip warn">Ближайший запуск пропущен: ${esc(s0.skip_until.split('-').reverse().join('.'))}</span><button class="btn sm" data-a="ai24Unskip">Отменить пропуск</button></div><div class="faint" style="font-size:12px;margin-top:4px">Расписание остаётся включённым: следующий запуск после этой даты пройдёт как обычно. «Запустить сейчас» работает и в дни пропуска.</div>`
      :`<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><button class="btn sm" data-a="ai24Skip" ${run?'disabled':''}>Пропустить сегодня</button><span class="faint" style="font-size:12px">Один раз не запускаться ${st.next_run_date?'(ближайший запуск – '+esc(st.next_run_date.split('-').reverse().join('.'))+')':'до следующего запуска'}: например, если вам нужна видеокарта. Расписание не выключается.</span></div>`}</div>`;
  }
  if(typeof s25SchedStorages==='function')h+=s25SchedStorages(f,d);
  return h}
function ai24SchedLinks(st){
  const l=st&&st.links;if(!l)return '';
  return l.ok?`<div class="faint" style="font-size:12px;margin-top:4px">По связям: пачек ${fmtN(l.packs)}, файлов в них ${fmtN(l.files)} (из них «лежат не там» ${fmtN(l.misplaced)}). <a href="#/links">Открыть «Связи»</a></div>`:`<div class="faint" style="font-size:12px;margin-top:4px">По связям: ${esc(l.note||'не вышло')}</div>`}

/* ============================ Уроки: «Встроить в правила» ============================ */
async function aiEmbedLessons(a){
  a.disabled=true;
  const r=await api('/api/app/lessons/embed',{});a.disabled=false;
  if(!r.ok){toast(r.error||'Не получилось','bad');return}
  S.rules=null;S.ruleTab='rules';S.ruleDraftShow=true;
  openModal(`<div class="dlg"><div class="dh"><b>Черновик правил готов</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   <p class="muted" style="margin-top:0">В черновик «Правил для ИИ» (за основу взят текст ${esc(r.based_on)}) вписан раздел «Выученное из ваших правок»: ${plural(r.lessons,'урок','урока','уроков')}. Пока это только черновик – модели его не получают. Откройте «Правила для ИИ», прочитайте и при желании поправьте текст, затем нажмите «Включить новую редакцию»: прежние правила сохранятся в истории.</p>
   <h4 class="faint">Раздел, который будет добавлен</h4><pre class="prompt" style="max-height:40vh;overflow:auto">${esc(r.section)}</pre></div>
   <div class="df"><button class="btn" data-a="closeModal">Позже</button><button class="btn pri" data-go="rules">Открыть «Правила для ИИ»</button></div></div>`)}

/* ============================ общие действия ============================ */
function ai24Acts(a){return {
  ai24LinksRun:async()=>{const r=await api('/api/app/groups/run',{minutes:10});if(!r.ok){toast(r.error||'Не запустилось','bad');return}
    toast('Считаю связи: это работает на процессоре, видеокарта не нужна');if(!S.ln)S.ln={packs:[],status:{},pending_total:0,misplaced_total:0};S.ln.job={running:true};softRender();setTimeout(aiLinksLoad,1200)},
  ai24LnTab:()=>{S.lnTab=a.dataset.v;softRender()},
  ai24PackShow:()=>{S.lnOpen=S.lnOpen||{};S.lnOpen[a.dataset.id]=!S.lnOpen[a.dataset.id];softRender()},
  ai24PackAccept:()=>aiPackAccept(a.dataset.id),
  ai24PackReject:()=>aiPackReject(a.dataset.id),
  ai24StRefresh:async()=>{a.disabled=true;toast('Обновляю структуру и снимки хранилищ…');await aiStLoad(true);S.stText=null;toast('Структура обновлена, файл пересоздан')},
  ai24Rebuild:async()=>{a.disabled=true;toast('Пересобираю структуру, предложения и уроки…');await aiStLoad(true);S.stText=null;S.stProp=undefined;await api('/api/app/lessons/rebuild',{});S.lessons=null;toast('Пересобрано: структура, предложения и уроки');a.disabled=false;render()},
  ai24StMode:()=>{S.stMode=a.dataset.v;if(S.stMode==='text'&&S.stText==null)api('/api/app/structure/text').then(d=>{S.stText=d.text||'';if(S.view==='structure')render()});softRender()},
  ai24StF:()=>{S.stF=a.dataset.v;softRender()},
  ai24SortNode:async()=>{const p=a.dataset.p;toast('Запускаю разбор папки…');const r=await api('/api/app/structure/sort_node',{node:p});if(!r||r.error||r.ok===false){toast('Не получилось: '+((r&&(r.error||r.note))||''),'bad');return}toast('Разбор папки начат – прогресс во «Загрузках»');S._focusIb='job:'+r.id;location.hash='#/inbox';loadInbox().then(focusIb)},
  projAdd:()=>{S.projEdit=collectProj();S.projEdit.push({id:'',name:''});aiStorRedraw()},
  projDel:()=>{S.projEdit=collectProj();S.projEdit.splice(+a.dataset.i,1);aiStorRedraw()},
  projSave:async()=>{const list=collectProj();const r=await api('/api/app/storages/projects/save',{projects:list});if(!r||r.error||r.ok===false){toast('Не сохранено: '+((r&&(r.error||r.note))||''),'bad');return}S.projects=r.projects;S.projEdit=null;toast('Проекты сохранены');await aiStorLoad()},
  ai24StTog:()=>{S.stOpen=S.stOpen||{};const n=(S.st.nodes||[]).find(x=>x.path===a.dataset.p);const cur=S.stOpen[a.dataset.p]!==undefined?S.stOpen[a.dataset.p]:(n&&n.depth<=0);S.stOpen[a.dataset.p]=!cur;const e=$('#aiTree');if(e)e.innerHTML=aiTreeHtml()},
  ai24StAdd:()=>aiStPost('add',{path:$('#stPath').value.trim(),name:$('#stName').value.trim(),role:$('#stRole').value,in_structure:$('#stInStr').checked},'Хранилище добавлено, идёт сканирование'),
  ai24StRm:()=>confirmDlg('Убрать хранилище из списка?','<p class="muted">Файлы в папке не удаляются и не меняются: программа просто перестанет её учитывать.</p>','Убрать',()=>aiStPost('remove',{id:a.dataset.id},'Хранилище убрано'),true),
  ai24StToggle:()=>aiStPost('update',{id:a.dataset.id,enabled:a.dataset.on==='1'},a.dataset.on==='1'?'Включено':'Выключено'),
  ai24StScan:()=>aiStPost('scan',{id:a.dataset.id},'Сканирование запущено'),
  ai24Skip:async()=>{const r=await api('/api/app/schedule/skip',{});if(!r.ok){toast(r.error||'Не получилось','bad');return}toast('Ближайший запуск пропущен, расписание осталось включённым');schedLoad(false)},
  ai24Unskip:async()=>{const r=await api('/api/app/schedule/unskip',{});if(!r.ok){toast(r.error||'Не получилось','bad');return}toast('Пропуск отменён');schedLoad(false)},
  ai24Embed:()=>aiEmbedLessons(a),
}}
function ai24After(){
  if(S.view==='links'&&!S.ln&&!S._lnL){S._lnL=1;aiLinksLoad().then(()=>{S._lnL=0})}
  if(S.view==='structure'&&!S.st&&!S._stL){S._stL=1;aiStLoad().then(()=>{S._stL=0})}
  if(typeof ai25After==='function')ai25After();
  if(S.view==='settings'&&!S.stor&&!S._storL){S._storL=1;aiStorLoad().then(()=>{S._storL=0})}
}
document.addEventListener('input',e=>{
  if(e.target.id==='aiStQ'){S.stQ=e.target.value;const t=$('#aiTree');if(t)t.innerHTML=aiTreeHtml()}
});
document.addEventListener('change',async e=>{
  const c=e.target.dataset.ai24chk;
  if(c){S.lnUn=S.lnUn||{};const s=S.lnUn[c]=S.lnUn[c]||new Set();e.target.checked?s.delete(e.target.dataset.k):s.add(e.target.dataset.k);softRender();return}
  if(e.target.dataset.ai24proj!==undefined&&e.target.dataset.ai24proj!==''){await aiStPost('update',{id:e.target.dataset.ai24proj,project:e.target.value},'Проект сохранён');return}
  if(e.target.dataset.ai24role){await aiStPost('update',{id:e.target.dataset.ai24role,role:e.target.value},'Роль сохранена');return}
  if(e.target.dataset.ai24st){await aiStPost('update',{id:e.target.dataset.ai24st,[e.target.dataset.f]:e.target.checked},'Сохранено')}
});
