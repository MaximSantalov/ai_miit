"use strict";
const byId = id => document.getElementById(id);
const numbers = new Intl.NumberFormat("ru");
const clock = new Intl.DateTimeFormat("ru", {dateStyle:"short", timeStyle:"medium"});
const statuses = {running:"В работе", saved:"Сохранён", failed:"Ошибка", interrupted:"Прерван"};
const events = {"model_draft":"Вызов модели", "model/usage":"Расход токенов", "request/error":"Ошибка запроса",
  "demo_draft":"Учебный сценарий", "validate/save":"Проверка и сохранение", review:"Решение редактора", export:"Экспорт"};
let selected = null;
let sequence = 0;
const number = value => value == null ? "—" : numbers.format(value);
const seconds = ms => ms == null ? "—" : numbers.format(ms / 1000) + " с";
const date = stamp => stamp == null ? "Архив" : clock.format(stamp * 1000);
function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}
function drawCalls(rows) {
  const body = byId("requests");
  body.replaceChildren();
  for (const call of rows) {
    const row = body.insertRow();
    const title = row.insertCell();
    if (call.script_id) {
      const link = element("a", "№ " + call.script_id + " · " + call.source);
      link.href = "/?script=" + call.script_id;
      title.append(link);
    } else title.textContent = call.source;
    const identity = row.insertCell();
    identity.append(element("span", call.model || "Модель не записана"), element("small", date(call.started)));
    const badge = element("span", statuses[call.status] || call.status);
    badge.className = "callstatus " + call.status;
    row.insertCell().append(badge);
    for (const value of [seconds(call.elapsed_ms), number(call.prompt_tokens), number(call.completion_tokens), number(call.total_tokens)]) {
      row.insertCell().textContent = value;
    }
    const cell = row.insertCell();
    if (call.request_id.startsWith("archive-")) cell.textContent = "—";
    else {
      const button = element("button", "Журнал");
      button.setAttribute("aria-label", "Журнал запроса " + call.request_id);
      button.onclick = async () => {
        selected = call.request_id;
        if (await refresh()) byId("journal").scrollIntoView();
      };
      cell.append(button);
    }
  }
  if (!rows.length) {
    const empty = body.insertRow().insertCell();
    empty.colSpan = 8;
    empty.textContent = "После первой генерации через модель здесь появится запрос.";
  }
}
function drawLog(rows) {
  byId("scope").textContent = selected ? "Запрос " + selected : "Последние 150 событий";
  byId("reset").hidden = !selected;
  const list = byId("events");
  list.replaceChildren();
  for (const entry of rows) {
    const item = document.createElement("li");
    const id = /^([a-f0-9]{32}) /.exec(entry.result);
    const detail = entry.result.slice(id ? id[0].length : 0);
    const label = element("div", events[entry.tool] || entry.tool);
    if (id) label.append(element("small", id[1].slice(0,8)));
    item.append(element("time", date(entry.time)), label, element("code", detail));
    if (entry.tool === "request/error") item.className = "errorline";
    list.append(item);
  }
  if (!rows.length) list.append(element("li", "Событий пока нет."));
}
async function refresh() {
  const ticket = ++sequence;
  byId("fresh").textContent = "Обновление…";
  try {
    const res = await fetch("/api/dashboard" + (selected ? "?request=" + selected : ""), {cache:"no-store"});
    if (!res.ok) throw Error();
    const {summary, calls, logs} = await res.json();
    if (ticket !== sequence) return false;
    byId("calls").textContent = number(summary.calls);
    byId("errors").textContent = "Ошибок и прерываний: " + number(summary.errors);
    byId("tokens").textContent = number(summary.tokens);
    byId("coverage").textContent = "Со счётчиками: " + summary.metered + " из " + summary.calls;
    byId("latency").textContent = seconds(summary.avg_ms);
    byId("elapsed").textContent = seconds(summary.elapsed_ms);
    drawCalls(calls);
    drawLog(logs);
    byId("fresh").textContent = "Обновлено в " + new Date().toLocaleTimeString("ru");
    return true;
  } catch {
    if (ticket === sequence) byId("fresh").textContent = "Ошибка загрузки. Нажмите «Обновить».";
    return false;
  }
}
byId("reload").onclick = refresh;
byId("reset").onclick = () => { selected = null; refresh(); };
refresh();
