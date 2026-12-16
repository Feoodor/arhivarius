/* Архивариус 2.5.0, часть «Хранилища»: состояние разбора по каждому хранилищу (Настройки), «Разбор» хранилища (предложения моделью,
   переносы по кнопке с откатом, перенос на диск архива с подтверждением), режим «хранилище фото» (группы, коды, сухой запуск,
   раскладка и откат), выбор хранилищ в плановой обработке. Подключается в index.html после ai24.js; использует общие функции
   (api, esc, ic, fmtN, plural, toast, confirmDlg, openModal, closeModal, softRender, render, ring, go, $). */

(function(){const st=document.createElement('style');st.textContent=`
.s25-row{border-top:1px dashed var(--ln);margin-top:8px;padding-top:8px;font-size:13px}
.s25-cnt{display:flex;gap:6px;flex-wrap:wrap;margin:4px 0}
.s25-cnt .chip b{font-variant-numeric:tabular-nums}
.s25-p{display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:10px 12px;margin-bottom:8px}
.s25-p .m{flex:1;min-width:240px}
.s25-p .old{font-size:12px;color:var(--mu);word-break:break-all}
.s25-p .nw{font-weight:600;word-break:break-all}
.s25-p .fd{font-size:13px;color:var(--mu);word-break:break-all}
.s25-p .acts{display:flex;gap:6px;flex-wrap:wrap}
.s25-g{padding:10px 12px;margin-bottom:8px}
.s25-g .f{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;margin-top:8px}
.s25-g .f label{font-size:12px;color:var(--mu);display:block;margin-bottom:2px}
.s25-bar{height:7px;border-radius:4px;background:var(--ln);overflow:hidden;min-width:90px;flex:1}
.s25-bar i{display:block;height:100%;background:var(--ok,#2e7d32)}
.s25-stg{display:flex;gap:8px;align-items:center;font-size:12px;margin:2px 0}
.s25-stg .n{width:130px;flex:none}.s25-stg .v{width:150px;flex:none;color:var(--mu);text-align:right;font-variant-numeric:tabular-nums}
.s25-hint{font-size:13px;margin-top:4px}
.s25-res{padding:8px 10px;margin-bottom:6px}
.s25-fl{max-height:130px;overflow:auto;font-size:12px;color:var(--mu);margin-top:6px;word-break:break-all}
`;document.head.appendChild(st)})();

const S25_STAGE={index:'индекс',text:'текст',ocr:'OCR сканов',vision:'картинки',embed:'эмбеддинги',knn:'соседи',decide:'решение модели'};
const S25_LEVEL={full:'полный локальный разбор',ref:'эталон: образец для «похожих»',index:'только индекс и «Структура»'};
const S25_STATES=[['ждёт','Ждут решения'],['принято','Принято'],['отклонено','Отклонено'],['на месте','На месте'],['все','Все']];

function s25St(id){return ((S.st25||{}).storages||{})[id]||null}
function s25Job(){return (S.st25||{}).job||{}}
function s25Name(id){const s=((S.stor||{}).storages||[]).find(x=>x.id===id);return s?s.name:id}
function s25Fmt(t){return typeof AI_FMT==='function'?AI_FMT(t):(t||'')}
function s25Load(){
  return api('/api/app/storages25/status').then(d=>{
    if(d.error){S.st25={storages:{},job:{},error:d.error}}else S.st25=d;
    s25Redraw();
    clearTimeout(S._s25T);
    const busy=Object.values(S.st25.storages||{}).some(x=>x&&(x.loading||x.stale));
    if(((S.st25.job&&S.st25.job.running)||busy)&&(S.view==='settings'||S.view==='review'))S._s25T=setTimeout(s25Load,busy?1500:3000)})}
function s25Redraw(){
  if(S.view==='settings'&&typeof aiStorRedraw==='function')aiStorRedraw();
  else if(S.view==='review'&&S.rvSrc){const ae=document.activeElement;if(ae&&/^(INPUT|SELECT|TEXTAREA)$/.test(ae.tagName)&&$('#view').contains(ae))return;softRender()}}

/* ---------- Настройки → Хранилища: строка состояния ---------- */
function s25StRow(s){
  const x=s25St(s.id),job=s25Job();
  if(!x)return `<div class="s25-row faint">состояние разбора загружается…</div>`;
  if(x.loading)return `<div class="s25-row faint">Хранилище большое (${fmtN(x.files||0)} файлов): считаю сводку в фоне, страница не зависает. Обновится само через несколько секунд…</div>`;
  if(x.error)return `<div class="s25-row"><span class="chip bad">${esc(x.error)}</span></div>`;
  const mine=job.running&&(job.ids||[]).includes(s.id);
  let h=`<div class="s25-row"><div class="faint" style="margin-bottom:2px"><b>Что делает программа:</b> ${esc(S25_LEVEL[x.level]||'')}${x.photo?' · режим «хранилище фото»':''}</div>`;
  if(x.level==='index'){
    h+=`<div class="muted">Читаются только имена, размеры и даты файлов, содержимое не открывается. Чтобы программа читала и разбирала файлы, выберите роль «разбирать постоянно» (с предложениями переносов) или «эталон» (образец для «похожих»).</div>`;
  }else{
    h+=`<div class="s25-cnt"><span class="chip">в индексе <b>${fmtN(x.files)}</b></span><span class="chip">с текстом <b>${fmtN(x.with_text||0)}</b></span><span class="chip">с эмбеддингами <b>${fmtN(x.with_emb||0)}</b></span>`;
    if(x.level==='full'){
      if(x.images)h+=`<span class="chip">картинок <b>${fmtN(x.images)}</b></span>`;
      if(!x.photo)h+=`<span class="chip ok">решено <b>${fmtN(x.decided||0)}</b></span><span class="chip ${x.waiting?'warn':''}">ждут вашего решения <b>${fmtN(x.waiting||0)}</b></span>`;
    }
    h+=`<span class="chip ${x.queue_total?'warn':'ok'}">в очереди работы <b>${fmtN(x.queue_total||0)}</b></span>`;
    if(x.sensitive)h+=`<span class="chip" title="По имени файла или папки (пароли, ключи, токены, карты): содержимое не читается и в модель не уходит">чувствительных пропущено <b>${fmtN(x.sensitive)}</b></span>`;
    h+=`</div>`;
    h+=s25Stages(x,mine,job);
    if(x.level==='ref')h+=`<div class="faint" style="font-size:12px">Эталон сам не разбирается и не переносится: его файлы только подсказывают модели, как устроены папки в других хранилищах.</div>`;
  }
  if(x.last&&x.last.last_run)h+=`<div class="faint" style="font-size:12px">Последний разбор: ${esc(s25Fmt(x.last.last_run))}${x.last.stop?' · '+esc(x.last.stop):''}${(x.last.errors||[]).length?' · <span style="color:var(--bad,#b00020)">ошибки: '+esc(x.last.errors.join('; ').slice(0,200))+'</span>':''}</div>`;
  if(x.indexed)h+=`<div class="faint" style="font-size:12px">Индекс обновлён ${esc(s25Fmt(x.indexed))}${x.last_index&&(x.last_index.new||x.last_index.changed||x.last_index.moved||x.last_index.removed)?` (новых ${x.last_index.new}, изменённых ${x.last_index.changed}, перенесённых ${x.last_index.moved}, исчезло ${x.last_index.removed})`:''}${x.truncated?' · показаны не все файлы (лимит)':''}</div>`;
  if(mine)h+=`<div style="margin-top:4px"><span class="chip warn">идёт: ${esc(S25_STAGE[job.stage]||job.stage||'…')}${job.storage?' · '+esc(job.storage):''}${job.stage_total?' · '+fmtN(job.stage_done||0)+' из '+fmtN(job.stage_total):''}</span></div>`;
  h+=s25Hints(x);
  h+=`<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px">`;
  h+=job.running?(mine?`<button class="btn sm danger" data-a="s25Stop">Остановить</button>`:`<button class="btn sm" disabled title="сейчас идёт разбор другого хранилища">Проиндексировать сейчас</button>`)
    :`<button class="btn sm pri" data-a="s25Run" data-id="${esc(s.id)}">${ic('spark')}Проиндексировать сейчас</button>`;
  if(x.level==='full'&&(x.waiting||x.decided||x.photo))h+=`<button class="btn sm" data-a="s25Open" data-id="${esc(s.id)}">Открыть в «Разборе»${x.waiting?' ('+fmtN(x.waiting)+')':''}</button>`;
  if(x.errors_total&&!job.running)h+=`<button class="btn sm" data-a="s25Retry" data-id="${esc(s.id)}" title="Снять отметки ошибок и попробовать эти файлы заново">Повторить ошибочные (${fmtN(x.errors_total)})</button>`;
  h+=`<button class="btn sm ghost" data-a="s25Hist" data-id="${esc(s.id)}" title="Что переносилось в это хранилище и из него; откат">Переносы</button>`;
  if(x.sensitive)h+=`<button class="btn sm" data-a="s25Sens" data-id="${esc(s.id)}">Чувствительные: ${fmtN(x.sensitive)}${x.sensitive_allowed?' (+'+fmtN(x.sensitive_allowed)+' разрешено)':''}</button>`;
  h+=`<label class="chk" style="margin:0 0 0 6px"><input type="checkbox" data-ai24st="${esc(s.id)}" data-f="photo" ${x.photo?'checked':''}> хранилище фото</label>`;
  h+=`</div>`;
  if(x.level!=='index')h+=`<div class="faint" style="font-size:12px;margin-top:4px">Работает локально (Ollama) и только пока свободна видеокарта; можно остановить, повторный запуск продолжит с того же места. Файлы не меняются: переносит только вы, кнопкой в «Разборе».</div>`;
  return h+`</div>`}

/* ---------- 2.6.0: этапы с ходом и временем, ошибки, подсказки ---------- */
function s25Stages(x,mine,job){
  const st=x.stages||[];if(!st.length)return '';
  const rows=st.filter(g=>g.total>0).map(g=>{
    const pct=g.total?Math.round(100*g.done/g.total):100,run=mine&&job.stage===g.id;
    return `<div class="s25-stg"><span class="n">${run?'▶ ':''}${esc(g.title)}</span><span class="s25-bar" title="${pct}%"><i style="width:${pct}%"></i></span><span class="v">${fmtN(g.done)} из ${fmtN(g.total)}${g.pending?' · ждёт '+fmtN(g.pending):' · готово'}</span></div>`}).join('');
  let eta='';
  if(x.queue_total)eta=`<div class="faint" style="font-size:12px;margin-top:2px">${x.eta_min?'Примерно ещё '+(x.eta_min<1?'меньше минуты':x.eta_min<90?Math.round(x.eta_min)+' мин':(x.eta_min/60).toFixed(1)+' ч'):'Оценка времени появится после первого запуска'}${x.eta_min&&!x.eta_known?' (грубо: скорость пока не измерена)':''}.</div>`;
  const er=(x.errors||[]).map(e=>`<div style="font-size:12px;margin-top:3px"><span class="chip bad">${esc(e.stage)}${e.files?' · '+plural(e.count,'файл','файла','файлов'):''}</span> ${esc(e.why)}${(e.examples||[]).length?' <span class="faint">например: '+esc(e.examples.join(', ').slice(0,160))+'</span>':''}</div>`).join('');
  return `<div style="margin:6px 0">${rows}${eta}${er}</div>`}
function s25Hints(x){
  const hs=(x.hints||[]).filter(Boolean);if(!hs.length||x.loading)return '';
  return `<div style="margin-top:6px"><b style="font-size:12px">Что дальше</b>${hs.map(h=>`<div class="s25-hint">${h[0]==='ok'?'✅':h[0]==='bad'?'⛔':h[0]==='warn'?'⚠️':'•'} ${esc(h[1])}</div>`).join('')}</div>`}

/* ---------- Плановая обработка: выбор хранилищ ---------- */
function s25SchedStorages(f,d){
  if(!aiParts(f).includes('storages'))return '';
  const it=((d.storages||{}).items||[]);
  const ids=f.storage_ids&&f.storage_ids.length?f.storage_ids:null;
  const chosen=ids||it.filter(x=>x.selected).map(x=>x.id);
  const ordered=chosen.map(id=>it.find(x=>x.id===id)).filter(Boolean);
  const rest=it.filter(x=>!chosen.includes(x.id)&&x.enabled&&x.level!=='index');
  let h=`<div class="frow"><label>Какие хранилища разбирать и в каком порядке</label>`;
  if(!it.length)return h+`<div class="muted">Хранилищ нет: добавьте в «Хранилища» ниже.</div></div>`;
  h+=ordered.map((x,i)=>`<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:3px 0"><b>${i+1}.</b> <span>${esc(x.name)}</span> <span class="chip">${esc(x.role)}</span> <span class="chip ${x.queue_total?'warn':'ok'}">в очереди ${fmtN(x.queue_total)}</span>
    <button class="btn sm ghost" data-a="s25SchMove" data-id="${esc(x.id)}" data-d="-1" ${i?'':'disabled'}>↑</button><button class="btn sm ghost" data-a="s25SchMove" data-id="${esc(x.id)}" data-d="1" ${i<ordered.length-1?'':'disabled'}>↓</button><button class="btn sm ghost" data-a="s25SchTog" data-id="${esc(x.id)}" data-on="0">Убрать</button></div>`).join('');
  if(rest.length)h+=`<div class="faint" style="font-size:12px;margin-top:4px">Добавить в очередь: ${rest.map(x=>`<button class="btn sm" data-a="s25SchTog" data-id="${esc(x.id)}" data-on="1">+ ${esc(x.name)}</button>`).join(' ')}</div>`;
  h+=`<div class="faint" style="font-size:12px;margin-top:4px">${ids?'Порядок задан вами.':'Сейчас в очереди все хранилища с ролью «разбирать постоянно» и «эталон»; нажмите «Убрать» или стрелки, чтобы выбрать вручную.'} Работа считается по этапам (текст, картинки, эмбеддинги, решения): запуск идёт по порядку и останавливается, когда выйдет время.</div></div>`;
  const q=((S.sched||{}).state||{}).storages;
  if(q&&Object.keys(q).length)h+=`<div class="faint" style="font-size:12px">После последнего запуска осталось: ${Object.entries(q).map(([k,v])=>esc(s25Name(k))+' – '+fmtN(v)).join(', ')}.</div>`;
  return h}

/* ---------- «Разбор»: выбор источника ---------- */
function s25SrcSelect(){
  const sts=Object.entries((S.st25||{}).storages||{}).filter(([id,x])=>x&&x.level==='full');
  if(!sts.length&&!S.rvSrc)return '';
  return `<select class="inp" id="rvSrc" style="width:auto;height:32px" aria-label="Источник" title="Откуда файлы: архив отдела или хранилище"><option value="">Архив отдела</option>${sts.map(([id,x])=>`<option value="${esc(id)}" ${S.rvSrc===id?'selected':''}>Хранилище: ${esc(s25Name(id))}${x.waiting?' ('+fmtN(x.waiting)+')':''}</option>`).join('')}</select>`}
function s25Dlg(title,body,okText,onOk,danger){
  openModal(`<div class="dlg"><div class="dh"><b>${esc(title)}</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">${body}</div>
   <div class="df"><span class="sp"></span><button class="btn" data-a="closeModal">Отмена</button><button class="btn pri ${danger?'danger':''}" id="s25Ok">${esc(okText)}</button></div></div>`);
  $('#s25Ok').onclick=()=>{const v={};$$('[data-s25f]').forEach(e=>{v[e.dataset.s25f]=e.type==='checkbox'?e.checked:e.value});closeModal().then(()=>onOk(v))};
  S._modalSave=()=>$('#s25Ok').click()}

function s25Review(){
  const sid=S.rvSrc,x=s25St(sid)||{},nm=s25Name(sid);
  let h=`<div class="top"><div><h1>Разбор</h1><p class="sub">Хранилище «${esc(nm)}»: предложения локальной модели по файлам этой папки. Файлы переносятся только по вашей кнопке, каждый перенос записывается в журнал и откатывается. Из дерева отдела сюда ничего не попадает.</p></div><div class="sp"></div></div>
   <div class="tools">${s25SrcSelect()}`;
  if(x.photo)return h+`</div>${s25Photo()}`;
  const R=S.rv25;
  const cnt=(R&&R.counts)||{};
  h+=`<div class="seg">${S25_STATES.map(([k,t])=>`<button class="${(S.rvSt||'ждёт')===k?'on':''}" data-a="s25State" data-v="${k}">${t}${k!=='все'?' <span class="faint">'+fmtN(cnt[k]||0)+'</span>':''}</button>`).join('')}</div>
   <div class="search">${ic('search')}<input class="inp" id="s25Flt" placeholder="Найти по имени или папке" value="${esc(S.rvQ||'')}"></div><button class="btn sm" data-a="s25Search" title="Поиск по архиву и всем хранилищам">${ic('search')}Искать везде</button></div>`;
  if(x.level!=='full'){return h+`<div class="empty"><div class="e">📁</div><b>Для этого хранилища предложений нет</b><div>${x.level==='ref'?'Эталон не разбирается: его файлы служат образцом для других хранилищ.':'Роль «только учитывать» и «основной архив»: программа видит только имена, размеры и даты.'} Смените роль в «Настройки → Хранилища», чтобы включить разбор.</div></div>`}
  if(!R)return h+'<div class="skel" style="height:200px"></div>';
  if(R.error)return h+`<div class="card">${esc(R.error)}</div>`;
  const q=(S.rvQ||'').toLowerCase();
  const fl=S.rvFl||{},FQ=s25Quick();
  const act=Object.keys(fl).filter(k=>fl[k]);
  let list=R.proposals.filter(p=>(!q||(p.name+' '+p.folder+' '+p.to_folder+' '+p.new_name).toLowerCase().includes(q))&&act.every(k=>FQ[k].f(p)));
  h+=`<div style="display:flex;gap:6px;flex-wrap:wrap;margin:0 0 8px;align-items:center"><span class="faint" style="font-size:12px">Быстрые фильтры:</span>${Object.entries(FQ).map(([k,v])=>{const n=R.proposals.filter(v.f).length;return `<button class="btn sm ${fl[k]?'pri':''}" data-a="s25Fl" data-k="${k}" title="${esc(v.t)}" ${n||fl[k]?'':'disabled'}>${v.n} <span class="faint">${fmtN(n)}</span></button>`}).join('')}${act.length?'<button class="btn sm ghost" data-a="s25FlClr">Сбросить</button>':''}${act.length?`<span class="faint" style="font-size:12px">показано ${fmtN(list.length)} из ${fmtN(R.proposals.length)}</span>`:''}</div>`;
  const lim=S.rvLim||100,more=list.length>lim;list=list.slice(0,lim);
  if(!list.length)return h+`<div class="empty"><div class="e">✨</div><b>${R.total||q?'Ничего не нашлось':'Здесь пусто'}</b><div>${x.queue_total?'Часть файлов ещё не разобрана: нажмите «Проиндексировать сейчас» в «Настройки → Хранилища».':'Все файлы этого хранилища просмотрены.'}</div></div>`;
  h+=list.map(s25Row).join('');
  if(more)h+=`<button class="btn more" data-a="s25More">Показать ещё</button>`;
  return h}
function s25Quick(){return {
  sure:{n:'Уверенные ≥ 90%',t:'модель уверена: можно быстро просмотреть и принять',f:p=>(p.pct||0)>=90&&!(p.bad||[]).length},
  low:{n:'Неуверенные < 70%',t:'проверьте внимательно',f:p=>(p.pct||0)<70},
  newf:{n:'Новая папка',t:'предложена папка, которой ещё нет',f:p=>!!p.new_folder},
  warn:{n:'С замечаниями',t:'модель или проверка нашли проблему',f:p=>(p.bad||[]).length||(p.checks||[]).some(c=>c.level&&c.level!=='ok'&&c.msg)},
  uns:{n:'Из «разобрать»',t:'файл лежал в папке «разобрать…»',f:p=>!!p.unsorted},
  ren:{n:'Меняется имя',t:'предложено новое имя файла',f:p=>p.new_name&&p.new_name!==p.name},
  mv:{n:'Меняется папка',t:'файл переедет в другую папку',f:p=>p.to_folder!==p.folder}}}
function s25Crumb(p){return p?esc(p).replace(/\//g,' › '):'<i>корень хранилища</i>'}
function s25Row(p){
  const bad=(p.bad||[]).length,ch=(p.checks||[]).filter(c=>c.level&&c.level!=='ok'&&c.msg);
  const done=p.state==='принято';
  return `<div class="card s25-p" data-k="${esc(p.key)}"><div class="m"><div class="old">${esc(p.folder?p.folder+'/':'')}${esc(p.name)}</div>
   <div class="nw">${esc(p.new_name&&p.new_name!==p.name?p.new_name:p.name)}</div>
   <div class="fd">${ic('folder')} ${s25Crumb(p.to_folder)}${p.new_folder?' <span class="chip warn">новая папка</span>':''}${p.to_folder===p.folder?' <span class="chip">папка та же</span>':''}</div>
   <div style="margin-top:4px">${p.doc_type?`<span class="chip">${esc(p.doc_type)}</span> `:''}${p.unsorted?'<span class="chip">из «разобрать»</span> ':''}${bad?`<span class="chip bad" title="${esc((p.bad||[]).join('; '))}">замечания модели: ${bad}</span> `:''}${ch.map(c=>`<span class="chip ${c.level==='error'||c.level==='bad'?'bad':'warn'}" title="${esc(c.msg)}">${esc(c.msg.slice(0,60))}</span>`).join(' ')}${p.state!=='ждёт'?`<span class="chip ${done?'ok':''}">${esc(p.state)}</span>`:''}</div></div>
   ${ring(p.pct)}
   <div class="acts">${p.state==='ждёт'||p.state==='отклонено'?`<button class="btn sm pri" data-a="s25Accept" data-k="${esc(p.key)}">${ic('check')}Перенести</button><button class="btn sm" data-a="s25Edit" data-k="${esc(p.key)}">${ic('edit')}Изменить</button>`:''}
    ${p.state==='ждёт'?`<button class="btn sm" data-a="s25Reject" data-k="${esc(p.key)}">Отклонить</button>`:''}
    ${p.state==='отклонено'?`<button class="btn sm ghost" data-a="s25Reset" data-k="${esc(p.key)}">Вернуть в «ждёт»</button>`:''}
    ${done?`<button class="btn sm" data-a="s25Undo" data-k="${esc(p.key)}">${ic('undo')}Откатить</button>`:''}
    <button class="btn sm ghost" data-a="s25Arch" data-k="${esc(p.key)}" title="Перенос из хранилища на диск архива – отдельное действие с подтверждением">В архив отдела…</button></div></div>`}
function s25Prop(k){return ((S.rv25||{}).proposals||[]).find(x=>x.key===k)}

/* ---------- режим «хранилище фото» ---------- */
function s25Photo(){
  const P=S.ph25;
  if(!P)return '<div class="skel" style="height:200px"></div>';
  if(P.error)return `<div class="card">${esc(P.error)}</div>`;
  const mode=S.phMode25||'copy';
  let h=`<div class="card" style="margin-bottom:10px"><div class="muted" style="font-size:13px">Снимки хранилища описывает локальная модель зрения и группирует по времени съёмки (разрыв между снимками – ${fmtN(P.gap)} мин, настройка «Фото»). Для каждой группы предлагается папка <b>ГГГГ-ММ-ДД_КОД_Название</b> внутри этого хранилища. Код мероприятия программа не придумывает: впишите его сами или возьмите подсказку. Сначала «Сухой запуск»: он ничего не меняет.</div>
   <div class="faint" style="font-size:12px;margin-top:4px">Групп: ${fmtN(P.groups.length)} · одиночных снимков без группы: ${fmtN(P.single)} · без описания моделью: ${fmtN(P.no_description)}${P.no_description?' (запустите разбор: «Настройки → Хранилища → Проиндексировать сейчас»)':''}</div></div>`;
  h+=`<datalist id="s25Codes">${(P.codes||[]).map(c=>`<option value="${esc(c.code)}">${esc(c.title||'')}</option>`).join('')}</datalist>`;
  h+=P.groups.map(g=>`<div class="card s25-g" data-gid="${esc(g.id)}"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><b>${esc(g.start||'без времени')}${g.end?' – '+esc(g.end):''}</b><span class="chip">${plural(g.count,'снимок','снимка','снимков')}</span>${g.mixed?'<span class="chip warn">группа смешанная</span>':''}${g.skip?'<span class="chip">пропущена</span>':(g.ready?'<span class="chip ok">готова</span>':'<span class="chip warn">нужен код</span>')}</div>
    <div class="f"><div><label>Название</label><input class="inp" style="width:240px" data-s25g="title" data-id="${esc(g.id)}" value="${esc(g.title)}" placeholder="название мероприятия"></div>
     <div><label>Код</label><input class="inp" style="width:120px" list="s25Codes" data-s25g="code" data-id="${esc(g.id)}" value="${esc(g.code)}" placeholder="например DM26"></div>
     ${g.code_hint&&!g.code?`<button class="btn sm" data-a="s25PhHint" data-id="${esc(g.id)}" data-code="${esc(g.code_hint)}">подсказка: ${esc(g.code_hint)}</button>`:''}
     <div><label>Дата начала</label><input class="inp" type="date" data-s25g="date" data-id="${esc(g.id)}" value="${esc(g.date)}"></div>
     <label class="chk" style="margin:0 0 6px"><input type="checkbox" data-s25g="skip" data-id="${esc(g.id)}" ${g.skip?'checked':''}> пропустить</label></div>
    <div style="margin-top:6px">${g.folder?`${ic('folder')} <b>${esc(g.folder)}</b>`:`<span class="faint">${esc(g.error||'папка появится, когда будут заданы код и дата')}</span>`}</div>
    <div class="s25-fl">${g.files.slice(0,12).map(f=>esc(f.name)+(f.time?' ('+esc(f.time.slice(11,16))+')':'')).join(', ')}${g.files.length>12?' … ещё '+(g.files.length-12):''}</div></div>`).join('');
  if(!P.groups.length)h+=`<div class="empty"><div class="e">📷</div><b>Групп пока нет</b><div>Снимков с описанием и временем съёмки нет или они одиночные. Запустите разбор хранилища.</div></div>`;
  h+=`<div class="card" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><div class="seg"><button class="${mode==='copy'?'on':''}" data-a="s25PhMode" data-v="copy">Копировать</button><button class="${mode==='move'?'on':''}" data-a="s25PhMode" data-v="move">Переносить</button></div>
   <button class="btn" data-a="s25PhPlan">Сухой запуск</button><button class="btn pri" data-a="s25PhApply" ${P.groups.some(g=>g.ready)?'':'disabled'}>${mode==='copy'?'Скопировать по папкам':'Перенести по папкам'}</button>
   <span class="faint" style="font-size:12px">Копирование безопаснее: оригиналы остаются. Откат раскладки – ниже.</span></div>`;
  const B=S.phB25||[];
  if(B.length)h+=`<div class="card" style="margin-top:10px"><b>Раскладки (можно откатить)</b>${B.slice(0,10).map(b=>`<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:6px;font-size:13px"><span>${esc((b.ts||'').replace('T',' ').slice(0,16))} · ${b.mode==='copy'?'копирование':'перенос'} · файлов ${fmtN(b.files)}${b.rolled_back?' · откачено '+fmtN(b.rolled_back):''}</span><span class="faint">${esc((b.codes||[]).join(', '))}</span>${b.rolled_back>=b.files?'':`<button class="btn sm" data-a="s25PhRollback" data-b="${esc(b.batch)}">${ic('undo')}Откатить</button>`}</div>`).join('')}</div>`;
  return h}
function s25PhLoad(){
  return Promise.all([api('/api/app/storages25/photo?sid='+encodeURIComponent(S.rvSrc)),api('/api/app/storages25/photo/batches?sid='+encodeURIComponent(S.rvSrc))]).then(([g,b])=>{
    S.ph25=g;S.phB25=(b&&b.batches)||[];if(S.view==='review'&&S.rvSrc)softRender()})}
function s25RvLoad(){
  const sid=S.rvSrc;
  return api('/api/app/storages25/review?sid='+encodeURIComponent(sid)+'&state='+encodeURIComponent(S.rvSt||'ждёт')).then(d=>{if(sid!==S.rvSrc)return;S.rv25=d;if(S.view==='review')softRender()})}
function s25Reload(){S.rv25=null;S.ph25=null;S.st25=null;s25After()}

function ai25After(){
  if((S.view==='settings'||S.view==='review')&&!S.st25&&!S._s25L){S._s25L=1;s25Load().then(()=>{S._s25L=0})}
  if(S.view==='review'&&S.rvSrc){
    const x=s25St(S.rvSrc);
    if(x&&x.photo){if(!S.ph25&&!S._s25P){S._s25P=1;s25PhLoad().then(()=>{S._s25P=0})}}
    else if(!S.rv25&&!S._s25R){S._s25R=1;s25RvLoad().then(()=>{S._s25R=0})}}
}
function s25After(){ai25After()}

/* ---------- действия ---------- */
async function s25Post(path,body,okMsg){
  const r=await api('/api/app/storages25/'+path,body);
  if(r.error||r.ok===false){toast(r.error||r.note||'Не получилось','bad');return r}
  if(okMsg)toast(okMsg);return r}
function ai25Acts(a){return {
  s25Run:async()=>{const r=await s25Post('run',{ids:[a.dataset.id]});if(r.ok===false||r.error)return;
    toast(r.simulated?'Песочница: модели не запускаются, обновлён только индекс':'Разбор запущен: идёт на видеокарте по одному файлу, можно остановить');S.st25=null;setTimeout(s25Load,800);setTimeout(s25Load,3000)},
  s25Stop:async()=>{const r=await s25Post('stop',{},'Остановится после текущего файла');setTimeout(s25Load,1500)},
  s25Open:()=>{S.rvSrc=a.dataset.id;S.rv25=null;S.ph25=null;S.rvSt='ждёт';S.rvLim=100;go('review')},
  s25State:()=>{S.rvSt=a.dataset.v;S.rv25=null;S.rvLim=100;softRender();ai25After()},
  s25More:()=>{S.rvLim=(S.rvLim||100)+150;softRender()},
  s25Accept:async()=>{const p=s25Prop(a.dataset.k);if(!p)return;
    const r=await s25Post('accept',{sid:S.rvSrc,key:p.key,to_folder:p.to_folder,new_name:p.new_name||p.name},'Перенесено: можно откатить кнопкой «Откатить»');
    if(r.ok){s25Reload()}},
  s25Edit:()=>{const p=s25Prop(a.dataset.k);if(!p)return;
    s25Dlg('Куда перенести',`<div class="muted" style="margin-top:0;font-size:13px">Папка – путь внутри хранилища (пусто – корень). Новая папка создастся при переносе. Выйти за пределы хранилища нельзя.</div>
     <div class="frow"><label>Папка в хранилище</label><input class="inp" data-s25f="folder" value="${esc(p.to_folder)}"></div>
     <div class="frow"><label>Имя файла</label><input class="inp" data-s25f="name" value="${esc(p.new_name||p.name)}"></div>`,'Перенести',async v=>{
      const r=await s25Post('accept',{sid:S.rvSrc,key:p.key,to_folder:v.folder,new_name:v.name},'Перенесено');if(r.ok)s25Reload()})},
  s25Reject:async()=>{const r=await s25Post('reject',{sid:S.rvSrc,key:a.dataset.k});if(r.ok)s25Reload()},
  s25Reset:async()=>{const r=await s25Post('reset',{sid:S.rvSrc,key:a.dataset.k});if(r.ok)s25Reload()},
  s25Undo:async()=>{const r=await s25Post('undo',{sid:S.rvSrc,key:a.dataset.k},'Файл возвращён на прежнее место');if(r.ok)s25Reload()},
  s25Arch:()=>{const p=s25Prop(a.dataset.k);if(!p)return;
    s25Dlg('Перенос из хранилища на диск архива',`<p class="muted" style="margin-top:0">Файл «${esc(p.name)}» уйдёт из хранилища на Google Диск отдела. Это отдельное действие: оно записывается в журнал и откатывается (пока файл на месте), но на Диске его увидят все, у кого есть доступ.</p>
     <div class="frow"><label>Папка в архиве (от корня Диска)</label><input class="inp" data-s25f="dest" placeholder="Основной архив/Документы/Договоры"></div>
     <div class="frow"><label>Имя файла</label><input class="inp" data-s25f="name" value="${esc(p.new_name||p.name)}"></div>
     <label class="chk"><input type="checkbox" data-s25f="ok"> Подтверждаю перенос из хранилища на диск архива</label>`,'Перенести в архив',async v=>{
      if(!v.ok){toast('Нужно поставить галочку подтверждения','warn');return}
      const r=await s25Post('to_archive',{sid:S.rvSrc,key:p.key,dest:v.dest,new_name:v.name,confirm:true},'Файл перенесён на диск архива');if(r.ok)s25Reload()},true)},
  s25Fl:()=>{S.rvFl=Object.assign({},S.rvFl||{});S.rvFl[a.dataset.k]=!S.rvFl[a.dataset.k];S.rvLim=100;softRender()},
  s25FlClr:()=>{S.rvFl={};softRender()},
  s25Retry:async()=>{const r=await s25Post('retry_errors',{sid:a.dataset.id});if(r.ok===false||r.error)return;
    toast(r.reset||r.decide_retry?`Ошибочные файлы поставлены в очередь заново (${fmtN((r.reset||0)+(r.decide_retry||0))}); разбор запущен`:'Ошибок нет');S.st25=null;setTimeout(s25Load,800);setTimeout(s25Load,3000)},
  s25Sens:async()=>{const sid=a.dataset.id;const d=await api('/api/app/storages25/sensitive?sid='+encodeURIComponent(sid));if(d.error){toast(d.error,'bad');return}s25SensDlg(sid,d)},
  s25SensOk:async()=>{const r=await s25Post('sens_allow',{sid:a.dataset.sid,key:a.dataset.key||undefined,mask:a.dataset.mask||undefined},'Разрешено: файл будет разбираться при следующем запуске');if(r.ok===false||r.error)return;S.st25=null;s25Load();s25SensReopen(a.dataset.sid)},
  s25SensNo:async()=>{const r=await s25Post('sens_deny',{sid:a.dataset.sid,key:a.dataset.key||undefined,mask:a.dataset.mask||undefined},'Снова пропускается как чувствительное');if(r.ok===false||r.error)return;S.st25=null;s25Load();s25SensReopen(a.dataset.sid)},
  s25SensMask:()=>{const sid=a.dataset.sid;const m=($('#s25Mask')||{}).value||'';if(!m.trim()){toast('Введите маску, например *Паспортный стол*','warn');return}
    api('/api/app/storages25/sens_allow',{sid,mask:m.trim()}).then(r=>{if(r.error||r.ok===false){toast(r.error||r.note||'Не получилось','bad');return}toast('Маска добавлена: разрешено файлов '+fmtN(r.allowed_now||0)+(r.note?' · '+r.note:''));S.st25=null;s25Load();s25SensReopen(sid)})},
  s25Hist:async()=>{const sid=a.dataset.id;s25HistDlg(sid)},
  s25HistUndo:async()=>{const r=await s25Post('undo',{sid:a.dataset.sid,key:a.dataset.key},'Файл возвращён на прежнее место');if(r.ok){S.st25=null;s25Load();s25HistDlg(a.dataset.sid)}},
  s25Search:()=>s25SearchDlg(),
  s25SearchGo:()=>s25SearchRun(),
  s25ToStor:()=>s25FromArchDlg(a.dataset.key,a.dataset.name),
  s25ToArch2:()=>s25ToArchDlg(a.dataset.sid,a.dataset.key,a.dataset.name),
  s25PhHint:async()=>{const r=await s25Post('photo/group',{sid:S.rvSrc,id:a.dataset.id,code:a.dataset.code});if(r.ok){S.ph25=null;ai25After()}},
  s25PhMode:()=>{S.phMode25=a.dataset.v;softRender()},
  s25PhPlan:async()=>{const r=await api('/api/app/storages25/photo/plan',{sid:S.rvSrc,mode:S.phMode25||'copy'});
    if(r.error||r.ok===false){toast(r.error||'Не получилось','bad');return}
    const t=r.totals||{};
    s25Dlg('Сухой запуск: ничего не изменено',`<p class="muted" style="margin-top:0">${r.mode==='copy'?'Будет скопировано':'Будет перенесено'} файлов: <b>${fmtN(t.ok)}</b> (${fmtN(Math.round((t.bytes||0)/1048576))} МБ). Уже на месте: ${fmtN(t.already)}; нет файла: ${fmtN(t.missing)}; проблемы: ${fmtN(t.problem)}.${(r.skipped||[]).length?' Групп пропущено: '+fmtN(r.skipped.length)+' (нет кода или даты, либо отмечены «пропустить»).':''}</p>
     ${(r.groups||[]).map(g=>`<div><b>${esc(g.folder||'?')}</b> <span class="faint">${fmtN(g.files.length)} файлов${g.errors.length?' · '+esc(g.errors.join('; ')):''}</span></div>`).join('')}`,'Закрыть',()=>{})},
  s25PhApply:()=>{const mode=S.phMode25||'copy';
    confirmDlg(mode==='copy'?'Скопировать снимки по папкам?':'Перенести снимки по папкам?',`<p class="muted" style="margin-top:0">${mode==='copy'?'Копии появятся в папках «ГГГГ-ММ-ДД_КОД_Название» внутри хранилища; оригиналы останутся.':'Файлы переедут в папки «ГГГГ-ММ-ДД_КОД_Название» внутри хранилища; оригиналы исчезнут из прежних мест.'} Группы без кода и даты не трогаются. Откатить раскладку можно ниже, кнопкой «Откатить».</p>`,mode==='copy'?'Скопировать':'Перенести',async()=>{
      toast('Раскладываю…');const r=await api('/api/app/storages25/photo/apply',{sid:S.rvSrc,mode,confirm:true});
      if(r.error||r.ok===false){toast(r.error||'Не получилось','bad');return}
      toast(`Готово: файлов ${fmtN(r.done||0)}${r.failed?', не вышло: '+r.failed:''}`,r.failed?'warn':'');S.ph25=null;S.st25=null;ai25After()})},
  s25PhRollback:()=>confirmDlg('Откатить раскладку?','<p class="muted" style="margin-top:0">Копии будут удалены, перенесённые файлы вернутся на прежние места, если они свободны. То, что изменилось после раскладки, не трогается.</p>','Откатить',async()=>{
    const r=await s25Post('photo/rollback',{sid:S.rvSrc,batch:a.dataset.b});if(r.error||r.ok===false)return;
    toast(`Откачено файлов: ${fmtN(r.rolled_back)}${(r.notes||[]).length?'; примечаний: '+r.notes.length:''}`,(r.notes||[]).length?'warn':'');S.ph25=null;ai25After()},true),
  s25SchTog:()=>{const f=S.sf;if(!f)return;const d=S.sched||{};const base=(f.storage_ids&&f.storage_ids.length)?f.storage_ids.slice():((d.storages||{}).items||[]).filter(x=>x.selected).map(x=>x.id);
    const id=a.dataset.id;const on=a.dataset.on==='1';f.storage_ids=on?base.concat(base.includes(id)?[]:[id]):base.filter(x=>x!==id);
    S._sfDirty=true;schedRedraw();schedEstimate()},
  s25SchMove:()=>{const f=S.sf;if(!f)return;const d=S.sched||{};const l=(f.storage_ids&&f.storage_ids.length)?f.storage_ids.slice():((d.storages||{}).items||[]).filter(x=>x.selected).map(x=>x.id);
    const i=l.indexOf(a.dataset.id),j=i+(+a.dataset.d);if(i<0||j<0||j>=l.length)return;[l[i],l[j]]=[l[j],l[i]];f.storage_ids=l;S._sfDirty=true;schedRedraw();schedEstimate()},
}}
document.addEventListener('change',async e=>{
  const t=e.target;
  if(t.id==='rvSrc'){S.rvSrc=t.value;S.rv25=null;S.ph25=null;S.rvLim=100;S.rvSt='ждёт';S.sel&&S.sel.clear&&S.sel.clear();render();return}
  if(t.dataset&&t.dataset.s25g){
    const body={sid:S.rvSrc,id:t.dataset.id};body[t.dataset.s25g]=t.type==='checkbox'?t.checked:t.value;
    const r=await api('/api/app/storages25/photo/group',body);
    if(r.error||r.ok===false){toast(r.error||'Не получилось','bad');return}
    S.ph25=null;ai25After()}
});
document.addEventListener('input',e=>{
  if(e.target.id==='s25Flt'){S.rvQ=e.target.value;S.rvLim=100;const y=$('#main').scrollTop,p=e.target.selectionStart;softRender();const i=$('#s25Flt');if(i){i.focus();try{i.setSelectionRange(p,p)}catch(_){}}$('#main').scrollTop=y}
});


/* ---------- 2.6.0: чувствительные файлы («Это не секрет, разбирать») ---------- */
function s25SensReopen(sid){api('/api/app/storages25/sensitive?sid='+encodeURIComponent(sid)).then(d=>{if(!d.error&&$('#s25SensBox'))s25SensFill(sid,d)})}
function s25SensDlg(sid,d){
  openModal(`<div class="dlg" style="max-width:860px"><div class="dh"><b>Пропущено как чувствительное: ${esc(s25Name(sid))}</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db" id="s25SensBox"></div><div class="df"><span class="sp"></span><button class="btn" data-a="closeModal">Закрыть</button></div></div>`);
  s25SensFill(sid,d)}
function s25SensFill(sid,d){
  const box=$('#s25SensBox');if(!box)return;
  const fl=d.files||[];
  let h=`<p class="muted" style="margin-top:0;font-size:13px">Эти файлы программа не читает и в модель не отдаёт: по имени они похожи на пароли, ключи, токены или данные карт. Если это не секрет (например, «Паспортный стол» в названии папки), нажмите «Это не секрет, разбирать» – выбор запомнится для файла или маски. Файлы с настоящими признаками ключей (.pem, .key, .env, .kdbx, id_rsa и т.п.) разрешить нельзя никогда.</p>`;
  h+=`<div class="frow"><label>Разрешить по маске (например <code>*Договор*пароль*</code> или <code>Бланки/*</code>)</label><div style="display:flex;gap:6px"><input class="inp" id="s25Mask" placeholder="*часть имени*"><button class="btn" data-a="s25SensMask" data-sid="${esc(sid)}">Разрешить</button></div></div>`;
  if(!fl.length)h+='<div class="empty" style="padding:12px">Сейчас ничего не пропущено.</div>';
  else h+=`<div style="max-height:320px;overflow:auto">${fl.map(f=>`<div class="s25-res card" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><div style="flex:1;min-width:220px"><div style="word-break:break-all">${esc(f.rel)}</div><div class="faint" style="font-size:12px">${f.hard?esc(f.why_text||f.why):esc(f.why)+(f.why_text&&f.why_text!==f.why?': '+esc(f.why_text):'')}</div></div>${f.can_allow?`<button class="btn sm" data-a="s25SensOk" data-sid="${esc(sid)}" data-key="${esc(f.key)}">Это не секрет, разбирать</button>`:'<span class="chip bad" title="По признакам это файл ключей или секретов: разрешить нельзя">нельзя разрешить</span>'}</div>`).join('')}${d.total>fl.length?'<div class="faint">Показаны первые '+fl.length+' из '+d.total+'.</div>':''}</div>`;
  const al=d.allowed||[];const ms=d.masks||[];
  if(al.length||ms.length)h+=`<div style="margin-top:10px"><b style="font-size:13px">Разрешено вами</b>${ms.map(m=>`<div style="display:flex;gap:8px;align-items:center;font-size:13px;margin-top:4px"><span class="chip">маска</span><code>${esc(m.mask)}</code><button class="btn sm ghost" data-a="s25SensNo" data-sid="${esc(sid)}" data-mask="${esc(m.mask)}">Снова пропускать</button></div>`).join('')}${al.map(f=>`<div style="display:flex;gap:8px;align-items:center;font-size:13px;margin-top:4px;flex-wrap:wrap"><span class="chip ok">разрешён</span><span style="word-break:break-all">${esc(f.rel)}</span><span class="faint">(было: ${esc(f.was)})</span><button class="btn sm ghost" data-a="s25SensNo" data-sid="${esc(sid)}" data-key="${esc(f.key)}">Снова пропускать</button></div>`).join('')}</div>`;
  box.innerHTML=h}

/* ---------- 2.6.0: поиск по архиву и хранилищам, перенос архив ↔ хранилище ---------- */
function s25SearchDlg(){
  const sts=Object.keys((S.st25||{}).storages||{});
  openModal(`<div class="dlg" style="max-width:900px"><div class="dh"><b>Поиск по архиву и хранилищам</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db">
   <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center"><input class="inp" id="s25Q" style="flex:1;min-width:220px" placeholder="имя, папка или слова из текста" value="${esc(S.s25q||'')}">
   <select class="inp" id="s25Scope" style="width:auto"><option value="all">Везде</option><option value="archive">Только архив отдела</option>${sts.map(id=>`<option value="${esc(id)}">Хранилище: ${esc(s25Name(id))}</option>`).join('')}</select>
   <label class="chk" style="margin:0"><input type="checkbox" id="s25Txt"> искать и по тексту</label><button class="btn pri" data-a="s25SearchGo">${ic('search')}Найти</button></div>
   <div class="faint" style="font-size:12px;margin:4px 0">Ищется там, где есть индекс: имена и папки – во всех; текст – только у файлов, чей текст уже извлечён. Секретные файлы находятся только по имени.</div>
   <div id="s25Res" style="max-height:420px;overflow:auto"></div></div><div class="df"><span class="sp"></span><button class="btn" data-a="closeModal">Закрыть</button></div></div>`);
  const q=$('#s25Q');q.focus();q.onkeydown=e=>{if(e.key==='Enter')s25SearchRun()}}
async function s25SearchRun(){
  const q=($('#s25Q')||{}).value||'',box=$('#s25Res');if(!box)return;S.s25q=q;
  box.innerHTML='<div class="faint" style="padding:10px">Ищу…</div>';
  const d=await api('/api/app/storages25/search?q='+encodeURIComponent(q)+'&scope='+encodeURIComponent($('#s25Scope').value)+'&text='+($('#s25Txt').checked?1:0));
  if(!$('#s25Res'))return;
  if(d.error){box.innerHTML=`<div class="chip bad">${esc(d.error)}</div>`;return}
  let h=`<div class="faint" style="font-size:12px;margin:4px 0">Найдено ${fmtN(d.items.length)}${d.items.length>=d.limit?' (показаны первые)':''} за ${d.seconds} с${d.text?'; по тексту просмотрено '+fmtN(d.text_scanned)+' из '+fmtN(d.text_total)+(d.partial?' – время поиска вышло, уточните запрос':''):''}.</div>`;
  if(!d.items.length)h+='<div class="empty" style="padding:14px">Ничего не нашлось.</div>';
  h+=d.items.map(x=>`<div class="card s25-res"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><div style="flex:1;min-width:240px"><b style="word-break:break-all">${esc(x.name)}</b> <span class="chip ${x.src==='archive'?'':'ok'}">${esc(x.src==='archive'?'архив':'хранилище')}: ${esc(x.where)}</span> <span class="chip">${esc(x.match)}</span>${x.sensitive?' <span class="chip warn">чувствительный</span>':''}
   <div class="faint" style="font-size:12px;word-break:break-all">${esc(x.folder||'')}${x.size?' · '+fmtN(Math.round(x.size/1024))+' КБ':''}</div>${x.snippet?`<div style="font-size:12px;margin-top:2px">${esc(x.snippet)}</div>`:''}</div>
   ${x.src==='archive'?`<button class="btn sm" data-a="s25ToStor" data-key="${esc(x.key)}" data-name="${esc(x.name)}" title="Перенос с диска архива в хранилище: с подтверждением, записывается в журнал">В хранилище…</button>`:`<button class="btn sm" data-a="s25ToArch2" data-sid="${esc(x.sid)}" data-key="${esc(x.key)}" data-name="${esc(x.name)}" title="Перенос из хранилища на диск архива: с подтверждением">В архив…</button>`}</div></div>`).join('');
  box.innerHTML=h}
function s25ToArchDlg(sid,key,name){
  s25Dlg('Перенос из хранилища на диск архива',`<p class="muted" style="margin-top:0">Файл «${esc(name)}» уйдёт из хранилища на Google Диск отдела. Это отдельное действие: оно записывается в журнал и откатывается (пока файл на месте), но на Диске его увидят все, у кого есть доступ.</p>
   <div class="frow"><label>Папка в архиве (от корня Диска)</label><input class="inp" data-s25f="dest" placeholder="Основной архив/Документы/Договоры"></div>
   <div class="frow"><label>Имя файла</label><input class="inp" data-s25f="name" value="${esc(name)}"></div>
   <label class="chk"><input type="checkbox" data-s25f="ok"> Подтверждаю перенос из хранилища на диск архива</label>`,'Перенести в архив',async v=>{
    if(!v.ok){toast('Нужно поставить галочку подтверждения','warn');return}
    const r=await s25Post('to_archive',{sid,key,dest:v.dest,new_name:v.name,confirm:true},'Файл перенесён на диск архива');if(r.ok)s25Reload()},true)}
async function s25FromArchDlg(key,name){
  const sts=Object.entries((S.st25||{}).storages||{}).filter(([id,x])=>x&&x.level);
  if(!sts.length){toast('Нет подключённых хранилищ: добавьте в «Настройки → Хранилища»','warn');return}
  S._fa={key,name,sid:sts[0][0]};
  const draw=async()=>{
    const f=S._fa,x=s25St(f.sid)||{};
    const pv=await api('/api/app/storages25/from_archive/preview',{sid:f.sid,src:f.key,dest:f.dest||'',new_name:f.new_name||'',photo:f.photo||undefined,photo_ask:false});
    const box=$('#faBox');if(!box)return;
    let h=`<div class="frow"><label>В какое хранилище</label><select class="inp" id="faSid">${sts.map(([id])=>`<option value="${esc(id)}" ${id===f.sid?'selected':''}>${esc(s25Name(id))}</option>`).join('')}</select></div>`;
    if(x.photo){
      const ph=f.photo||{date:pv.date_guess||'',code:'',title:''};f.photo=ph;
      h+=`<div class="frow"><label>Хранилище фото: папка «ГГГГ-ММ-ДД_КОД_Название»</label><div style="display:flex;gap:6px;flex-wrap:wrap"><input class="inp" style="width:130px" id="faDate" placeholder="ГГГГ-ММ-ДД" value="${esc(ph.date)}"><input class="inp" style="width:110px" id="faCode" list="faCodes" placeholder="КОД" value="${esc(ph.code)}"><input class="inp" style="flex:1;min-width:160px" id="faTitle" placeholder="Название" value="${esc(ph.title)}"><datalist id="faCodes">${(pv.codes||[]).map(c=>`<option value="${esc(c.code||c)}">${esc(c.title||'')}</option>`).join('')}</datalist></div></div>`}
    else h+=`<div class="frow"><label>Папка в хранилище (пусто – корень)</label><input class="inp" id="faDest" value="${esc(f.dest||'')}"></div>`;
    h+=`<div class="frow"><label>Имя файла</label><input class="inp" id="faName" value="${esc(f.new_name||name)}"></div>`;
    if(pv.error||pv.ok===false)h+=`<div class="chip bad">${esc(pv.error||pv.note||'нельзя')}</div>`;
    else h+=`<div class="faint" style="font-size:13px;word-break:break-all">Откуда: ${esc(pv.from||'')}<br>Куда: <b>${esc(pv.to||'')}</b>${pv.renamed?' <span class="chip warn">имя занято – добавлено _2</span>':''}${pv.new_folder?' <span class="chip warn">создастся папка</span>':''}<br>Размер: ${fmtN(Math.round((pv.size||0)/1024))} КБ · свободно ${fmtN(Math.round((pv.free_bytes||0)/1048576))} МБ${pv.same_volume?' (тот же диск: переименование, место не нужно)':''} ${pv.space_ok===false?'<span class="chip bad">не хватает места</span>':''}</div>`;
    h+=`<label class="chk"><input type="checkbox" id="faOk"> Подтверждаю перенос с диска архива в хранилище</label>`;
    box.innerHTML=h;
    $('#faSid').onchange=e=>{f.sid=e.target.value;f.photo=null;f.dest='';draw()};
    const upd=()=>{if($('#faDest'))f.dest=$('#faDest').value;f.new_name=$('#faName').value===name?'':$('#faName').value;if($('#faDate'))f.photo={date:$('#faDate').value,code:$('#faCode').value,title:$('#faTitle').value}};
    $$('#faBox input.inp').forEach(i=>{i.onchange=()=>{upd();draw()}});
    f._pv=pv};
  openModal(`<div class="dlg"><div class="dh"><b>Перенос с диска архива в хранилище</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db"><p class="muted" style="margin-top:0">Файл «${esc(name)}» уйдёт с Google Диска отдела в хранилище. Все, у кого есть доступ к Диску, перестанут видеть его там. Перенос записывается в журнал и откатывается («Настройки → Хранилища → Переносы»).</p><div id="faBox">Загружаю…</div></div>
   <div class="df"><span class="sp"></span><button class="btn" data-a="closeModal">Отмена</button><button class="btn pri danger" id="faGo">Перенести в хранилище</button></div></div>`);
  await draw();
  $('#faGo').onclick=async()=>{const f=S._fa;
    if(!$('#faOk').checked){toast('Нужно поставить галочку подтверждения','warn');return}
    if(f._pv&&(f._pv.error||f._pv.ok===false)){toast(f._pv.error||f._pv.note||'Так перенести нельзя','bad');return}
    const ph=f.photo&&$('#faDate')?{date:$('#faDate').value,code:$('#faCode').value,title:$('#faTitle').value}:undefined;
    const r=await api('/api/app/storages25/from_archive',{sid:f.sid,src:f.key,dest:$('#faDest')?$('#faDest').value:'',new_name:$('#faName').value===name?'':$('#faName').value,photo:ph,confirm:true});
    if(r.error||r.ok===false){toast(r.error||r.note||'Не получилось','bad');return}
    closeModal();toast('Файл перенесён в хранилище: '+(r.to||'')+'. Откатить можно в «Настройки → Хранилища → Переносы»');S.st25=null;s25Load()}}

const S25_DIR={to_archive:'в архив отдела',to_storage:'из архива в хранилище'};
async function s25HistDlg(sid){
  const d=await api('/api/app/storages25/history?sid='+encodeURIComponent(sid));
  const hs=(d.history||[]);
  const body=hs.length?hs.slice(0,60).map(x=>`<div class="s25-res card" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><div style="flex:1;min-width:240px"><div style="word-break:break-all"><b>${esc(x.name)}</b> ${x.dir?`<span class="chip ${x.dir==='to_storage'?'ok':''}">${esc(S25_DIR[x.dir]||x.dir)}</span>`:''}</div><div class="faint" style="font-size:12px;word-break:break-all">${esc((x.ts||'').replace('T',' ').slice(0,16))} · ${esc(x.from||'')} → ${esc(x.to||'')}</div></div>${x.can_undo?`<button class="btn sm" data-a="s25HistUndo" data-sid="${esc(sid)}" data-key="${esc(x.key)}">${ic('undo')}Откатить</button>`:`<span class="faint">${x.op==='move'?'уже откачено':x.op}</span>`}</div>`).join(''):'<div class="empty" style="padding:14px">Переносов пока не было.</div>';
  const m=$('#s25HistBox');
  if(m){m.innerHTML=body;return}
  openModal(`<div class="dlg" style="max-width:860px"><div class="dh"><b>Переносы: ${esc(s25Name(sid))}</b><button class="ib" data-a="closeModal">${ic('x')}</button></div><div class="db" id="s25HistBox" style="max-height:480px;overflow:auto">${body}</div><div class="df"><span class="sp"></span><button class="btn" data-a="closeModal">Закрыть</button></div></div>`)}
