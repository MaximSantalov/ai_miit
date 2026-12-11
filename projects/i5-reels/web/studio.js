"use strict";
const $ = id => document.getElementById(id);
let data, active, selectedScene = 0, poll, noticeTimer;
const esc = value => String(value).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function notice(text) {
  $("notice").textContent = text;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => $("notice").textContent = "", 9000);
}
async function request(path, body) {
  const options = body ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {};
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw Error(result.error || "Запрос не выполнен.");
  return result;
}
function list() {
  const query = $("search").value.toLocaleLowerCase().trim();
  const matches = data.scripts.filter(s => s.title.toLocaleLowerCase().includes(query));
  $("count").textContent = data.scripts.length;
  $("items").innerHTML = matches.map(s => `<button class="entry" data-id="${s.id}" aria-current="${s.id===active}">
    ${esc(s.title)}<small>№ ${s.id} · ${s.duration} с · ${esc(s.status)}</small></button>`).join("") || "<p class='inside'>Ничего не найдено</p>";
}
function selectScene(index) {
  selectedScene = index;
  const s = data.scripts.find(item => item.id === active);
  const scene = s.scenes[index];
  $("screen").textContent = scene.screen;
  $("frame").textContent = `КАДР 0${index+1} / 04`;
  $("frameTime").textContent = `${scene.start}–${scene.end} с · ${scene.role}`;
  document.querySelectorAll(".timeline button").forEach((el,i) => el.setAttribute("aria-pressed",i===index));
}
function draw() {
  list();
  const s = data.scripts.find(item => item.id === active);
  $("workspace").innerHTML = `<div class="line"><p class="tag">СЦЕНАРИЙ / ${String(s.id).padStart(3,"0")}</p><span class="badge">${esc(s.status)}</span></div>
    <h2 class="script-title">${esc(s.title)}</h2><p class="meta">${esc(s.product.name)} · ${s.duration} с · 4 сцены</p>
    <div class="timeline" aria-label="Выбор кадра для предпросмотра">${s.scenes.map((scene,i)=>`<button data-index="${i}" aria-label="Показать кадр ${i+1}">${scene.start}–${scene.end} с</button>`).join("")}</div>
    ${s.scenes.map((scene,i)=>`<article class="scene"><p class="time">0${i+1} &nbsp; / &nbsp; ${scene.start}–${scene.end} С</p>
    <h3>${esc(scene.role)}</h3><p><b>На экране</b> &nbsp;${esc(scene.screen)}</p><p><b>Голос</b> &nbsp;${esc(scene.voice)}</p>
    <p><b>Видеоряд</b> &nbsp;${esc(scene.visual)}</p></article>`).join("")}
    <details class="details"><summary>Исходник и бриф</summary><p>${esc(s.source.text)}</p><p>${esc(s.product.description)}</p><p>Аудитория — ${esc(s.product.audience)}</p></details>
    <details><summary>Полная озвучка</summary><p>${esc(s.voiceover)}</p></details>
    ${s.parent ? `<details><summary>История правки</summary><p>${esc(s.command)}</p><button id="parent">Открыть версию № ${s.parent}</button></details>` : ""}`;
  $("inspector").innerHTML = `<div class="card inside"><div class="line"><h2>Вид кадра</h2><span class="tag">9:16</span></div>
    <div class="poster ${s.product.name===data.product.name?"":"custom"}"><small id="frame"></small><strong id="screen"></strong></div><p class="caption" id="frameTime"></p></div>
    <section class="card inside review"><h2>Проверка</h2><p>${s.duration} секунд · ${s.check.wpm} слов/мин</p>
    ${s.check.flags.length?s.check.flags.map(f=>`<p class="risk">${esc(f)}</p>`).join(""):"<p>Тайминг и текст прошли проверку.</p>"}
    <label>Решение редактора<select id="review">${["На проверке","Одобрен","На доработке"].map(x=>`<option ${s.status===x?"selected":""}>${x}</option>`).join("")}</select></label>
    <div class="exports"><a href="/export/${s.id}.md" download>↓ Markdown</a><a href="/export/${s.id}.json" download>↓ JSON</a></div></section>`;
  selectScene(selectedScene);
  $("mode").textContent = data.model ? "Подключена модель курса. Правка сохранится как новая версия." :
    "Учебный режим · Команды: «короче», «акцент на цене», «из поста 7 на 30 секунд».";
  $("review").onchange = async event => {
    const control = event.target;
    control.disabled = true;
    try { await request("/api/review", {id:s.id,status:control.value}); await refresh(); }
    catch(error) { control.value = s.status; notice(error.message); }
    finally { control.disabled = false; }
  };
  if ($("parent")) $("parent").onclick = () => openScript(s.parent);
}
function openScript(id) {
  active = id; selectedScene = 0; $("command").value = ""; draw();
}
async function refresh(prefer) {
  data = await request("/api/state");
  const linked = Number(new URLSearchParams(location.search).get("script"));
  active = prefer || active || data.scripts.find(s=>s.id===linked)?.id || data.scripts[data.scripts.length-1].id;
  if (prefer) selectedScene = 0;
  draw();
  const running = data.job?.state==="В работе";
  $("batch").disabled = running;
  $("job").textContent = data.job ? `Пакет · ${data.job.done}/10 · ${data.job.state}` : "";
  clearTimeout(poll);
  if (running) poll=setTimeout(()=>refresh().catch(e=>notice(e.message)),1500);
}
$("items").onclick = e => { const b=e.target.closest("[data-id]"); if(b) openScript(Number(b.dataset.id)); };
$("workspace").onclick = e => { const b=e.target.closest("[data-index]"); if(b) selectScene(Number(b.dataset.index)); };
$("search").oninput = list;
function sourceFields() {
  const custom = $("post").value==="0";
  $("customLabel").hidden = !custom;
  $("custom").required = custom;
  $("sourcePreview").textContent = custom ? "Для собственной темы требуется модель курса." : data.posts.find(p=>p.id===Number($("post").value)).text;
}
$("new").onclick = () => {
  if (!data) return;
  const product = data.scripts.find(s=>s.id===active).product;
  $("productName").value = product.name; $("description").value = product.description; $("audience").value = product.audience;
  $("post").innerHTML = data.posts.map(p=>`<option value="${p.id}">${p.id}. ${esc(p.title)}</option>`).join("")+'<option value="0">Своя тема или пост</option>';
  $("briefError").textContent = ""; sourceFields(); $("dialog").showModal();
};
$("post").onchange = sourceFields;
document.querySelector(".close").onclick = () => $("dialog").close();
async function submit(form, payload, dialog) {
  const button = form.querySelector("button.primary");
  const original = button.textContent;
  button.disabled = true; button.textContent = "Пишу…";
  try {
    const result = await request("/api/create",payload);
    await refresh(result.id);
    $("command").value = "";
    if (dialog) $("dialog").close();
  } catch(error) { if (dialog) $("briefError").textContent = error.message; else notice(error.message); }
  finally {button.textContent = original; button.disabled = false;}
}
$("brief").onsubmit = e => {
  e.preventDefault();
  submit(e.target,{product:{name:$("productName").value,description:$("description").value,audience:$("audience").value},
    post:Number($("post").value),source:$("post").value==="0"?$("custom").value:"",duration:Number($("duration").value)},true);
};
$("revision").onsubmit = e => {
  e.preventDefault();
  if (active) submit(e.target,{parent:active,command:$("command").value},false);
};
$("batch").onclick = async () => {
  $("batch").disabled = true;
  try { await request("/api/batch",{duration:30}); await refresh(); }
  catch(e) {notice(e.message); $("batch").disabled=false;}
};
refresh().catch(e=>notice(e.message));

