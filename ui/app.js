"use strict";

const $ = selector => document.querySelector(selector);
const $$ = selector => document.querySelectorAll(selector);
let desktop;
const send = (action, data = {}) => desktop.message(JSON.stringify({action, ...data}));
const input = $("textarea");
const glyphs = {
  expand: "M4 10V4h6m4 0h6v6m0 4v6h-6m-4 0H4v-6",
  sun: "M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5M7 12a5 5 0 1 0 10 0 5 5 0 1 0-10 0",
  moon: "M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10Z",
  settings: "M9.6 3.8 10.3 2h3.4l.7 1.8 2.2 1.3 2-.3 1.8 3-1.3 1.6v4.8l1.3 1.6-1.8 3-2-.3-2.2 1.3-.7 2.2h-3.4l-.7-2.2-2.2-1.3-2 .3-1.8-3 1.3-1.6V9.4L3.6 7.8l1.8-3 2 .3zM8.8 12a3.2 3.2 0 1 0 6.4 0 3.2 3.2 0 1 0-6.4 0",
  check: "m5 12 4 4L19 6",
  link: "M9 15l6-6m-4-3 2-2a5 5 0 0 1 7 7l-4 4a5 5 0 0 1-7 0m4 3-2 2a5 5 0 0 1-7-7l4-4a5 5 0 0 1 7 0",
  paste: "M9 5H6a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-3M9 3h6v4H9z",
  download: "M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4",
  sort: "M3 5h12M3 11h8M3 17h4M17 9v12m-4-4 4 4 4-4",
  copies: "M10 8h9a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-9a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2ZM15 5V4a1 1 0 0 0-1-1H5a2 2 0 0 0-2 2v9a1 1 0 0 0 1 1h1",
  folder: "M3 19V5c0-1 .6-1.6 1.6-1.6H10l2.4 3H20c1 0 1.6.6 1.6 1.6v11c0 1-.6 1.6-1.6 1.6H4.6C3.6 20.6 3 20 3 19ZM3 10h18",
  right: "m9 6 6 6-6 6", chevron: "m6 9 6 6 6-6", x: "M6 6l12 12M6 18 18 6",
  filter: "M3 7h3m5 0h10M3 17h10m5 0h3M6 7a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M13 17a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0",
  search: "M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0m12 5 6 6",
  trash: "M3 6h18M9 6V3h6v3m-10 0 1.5 15h11L19 6M10 10v7m4-7v7",
  external: "M6 18 18 6M7 6h11v11",
  exit: "M10 4H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h5M10 12h11m-5-5 5 5-5 5",
  pause: "M7 5h3v14H7zM14 5h3v14h-3z",
  resume: "M6 4v16l13-8z",
  volume: "M3 9h4l5-4v14l-5-4H3zM16 8a6 6 0 0 1 0 8M19 5a10 10 0 0 1 0 14",
  muted: "M3 9h4l5-4v14l-5-4H3zM16 9l6 6m0-6-6 6",
  stop: "M6 6h12v12H6z", retry: "M4 4v6h6M4 10a8 8 0 1 1 1 7",
  done: "M2 12a10 10 0 1 1 20 0 10 10 0 1 1-20 0m5 0 3 3 6-6",
  error: "M2 12a10 10 0 1 1 20 0 10 10 0 1 1-20 0m10-4v5m0 3v.2",
  file: "M5 2h9l5 5v15H5zM14 2v6h5M9 13h6m-6 4h6",
  videos: "M3 6c0-1 .8-2 2-2h14c1.2 0 2 1 2 2v12c0 1-.8 2-2 2H5c-1.2 0-2-1-2-2zM10 9l5 3-5 3z",
  images: "M3 5q0-2 2-2h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2zM3 17l5-5 4 4 4-5 5 6M14 8a1 1 0 1 0 2 0 1 1 0 1 0-2 0",
  audio: "M9 18V6l11-3v12M9 18a3 3 0 1 1-6 0 3 3 0 1 1 6 0m11-3a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS(svg.namespaceURI, "path");
  for (const [k,v] of Object.entries({viewBox:"0 0 24 24", fill:"none", stroke:"currentColor",
           "stroke-width":1.85, "stroke-linecap":"round", "stroke-linejoin":"round", "aria-hidden":true})) {
    svg.setAttribute(k, v);
  }
  path.setAttribute("d", glyphs[name]);
  svg.append(path);
  return svg;
}
for (const el of $$("[data-icon]")) el.append(icon(el.dataset.icon));
for (const button of $$("button[title]")) button.setAttribute("aria-label",button.title);
const ui = (tag, cls, text="") => {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  return el;
};

let timer, state, sites = {}, filter = "all";
let english = {};
const isEnglish = () => document.documentElement.lang === "en";
function t(text) {
  if (!isEnglish() || !text) return text;
  if (Object.hasOwn(english, text)) return english[text];
  return text.replace(/^Проверьте ссылку № (\d+)\. Нужен адрес сайта или файла\.$/, "Check link $1. Enter a site or file address.")
             .replace(/^Сайт вернул ошибку (\d+)\.$/, "The site returned error $1.");
}

// Capture only the original interface strings, before adding any user content.
const staticText = [];
for (const el of $$("body *")) {
  for (const node of [...el.childNodes, ...el.attributes]) {
    if (node.nodeType !== Node.TEXT_NODE && !["title","placeholder","aria-label"].includes(node.name)) continue;
    const original = node.nodeValue.trim();
    if (/[а-яё]/i.test(original) && !el.dataset.language) staticText.push([node, original]);
  }
}
for (const button of $$("[data-language]")) {
  button.onclick = () => send("language", {language:button.dataset.language});
}
function setLanguage(language) {
  document.documentElement.lang = language;
  for (const [node, original] of staticText) node.nodeValue = t(original);
  for (const button of $$("[data-language]")) {
    button.setAttribute("aria-pressed", String(button.dataset.language === language));
  }
  $("#kind").textContent = selectedKind().textContent;
  $("#toast").hidden = true;
  prepare();
  searchSites();
}

function error(message) {
  clearTimeout(timer);
  $("#toast").textContent = t(message);
  $("#toast").hidden = false;
  timer = setTimeout(() => $("#toast").hidden = true, 4300);
}
function prepare() {
  const count = input.value.trim().split(/\s+/).filter(Boolean).length;
  input.classList.toggle("multi", input.value.includes("\n"));
  $("#reset").hidden = !input.value;
  $("#paste").hidden = Boolean(input.value);
  $("form span").textContent = t("Скачать") + (count > 1 ? " (" + count + ")" : "");
}
function paste(text) {
  if (!text.trim()) return error("В буфере обмена нет текста.");
  input.value = text.trim();
  input.focus();
  prepare();
}
function reset() {
  input.value = "";
  prepare();
}
input.oninput = prepare;
input.onkeydown = e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("form").requestSubmit();
  }
};
$("form").onsubmit = e => {
  e.preventDefault();
  send("add", {text: input.value, kind: selectedKind().dataset.kind});
};
$("#reset").onclick = () => {reset(); input.focus()};
$("#paste").onclick = () => send("paste");
$("#open").onclick = () => send("open");
$("#preferences").onclick = () => window.dock.settings();
$("#theme").onclick = () => send("theme");

const kindButton = $("#kindButton"), menu = $("#kindMenu");
const choices = [...menu.children];
const selectedKind = () => menu.querySelector('[aria-checked="true"]');
function showMenu(open) {
  kindButton.setAttribute("aria-expanded", String(open));
  menu.hidden = !open;
  if (open) {
    menu.classList.toggle("above", kindButton.getBoundingClientRect().bottom + menu.offsetHeight + 10 > innerHeight);
    selectedKind().focus({preventScroll:true});
  }
}
kindButton.onclick = () => showMenu(menu.hidden);
for (const choice of choices) {
  choice.append(icon("check"));
  choice.onclick = () => {
    selectedKind().setAttribute("aria-checked", "false");
    choice.setAttribute("aria-checked", "true");
    $("#kind").textContent = choice.textContent;
    showMenu(false);
    kindButton.focus({preventScroll:true});
  };
}
$(".kindPicker").onkeydown = event => {
  const key = event.key;
  if (key === "Tab") { showMenu(false); return }
  if (!["ArrowDown","ArrowUp","Home","End","Escape"].includes(key)) return;
  event.preventDefault();
  if (key === "Escape") { showMenu(false); kindButton.focus(); return }
  if (menu.hidden) { showMenu(true); return }
  const i = choices.indexOf(document.activeElement);
  const next = key === "Home" ? 0 : key === "End" ? choices.length - 1 : i + (key === "ArrowUp" ? -1 : 1);
  choices[(next + choices.length) % choices.length].focus({preventScroll:true});
};
document.addEventListener("pointerdown", e => {
  if (!menu.hidden && !e.target.closest(".kindPicker")) showMenu(false);
});
window.addEventListener("blur", () => showMenu(false));
$("#folder").onclick = $("#changeFolder").onclick = () => send("folder");
$("#cookies").onclick = () => send("cookies");
$("#forget").onclick = () => send("forget");
$("#catalog").onclick = () => {$("#sites").showModal(); $("#sites input").focus()};
$("#clear").onclick = () => $("#confirm").showModal();
$("#clearAll").onclick = () => {$("#confirm").close(); send("clear")};
$("#leave").onclick = () => {$("#exitConfirm").close(); send("exit")};
for (const button of $$(".close")) button.onclick = () => button.closest("dialog").close();
for (const item of $$("nav button")) item.onclick = () => {filter = item.dataset.filter; render(state)};

document.onkeydown = e => {
  if ($("dialog[open]")) return;
  if ((e.ctrlKey || e.metaKey) && e.code === "KeyV" && document.activeElement !== input) {
    e.preventDefault();
    send("paste");
  }
  if ((e.ctrlKey || e.metaKey) && e.code === "KeyL") {e.preventDefault(); input.focus(); input.select()}
};
document.ondragover = e => {e.preventDefault(); $("#drop").hidden = false};
document.ondragleave = e => {if (!e.relatedTarget) $("#drop").hidden = true};
document.ondrop = e => {
  e.preventDefault();
  $("#drop").hidden = true;
  paste(e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain"));
};

function searchSites() {
  const query = $("#sites input").value.trim().toLowerCase();
  const matches = [];
  for (const [name, hosts] of Object.entries(sites)) {
    if (![name, ...hosts].some(h => h.toLowerCase().includes(query))) continue;
    const row = ui("div","site");
    const display = hosts.find(h => query && h.includes(query)) || hosts[0];
    row.append(ui("b","",name),ui("span","",display));
    matches.push(row);
  }
  $("#matches").replaceChildren(...(matches.length ? matches : [ui("p","",
    Object.keys(sites).length ? t("Совпадений нет. Прямые ссылки на медиафайлы тоже поддерживаются.") : t("Загружаем список…"))]));
}
$("#sites input").oninput = searchSites;
searchSites();

const labels = {running:"Загружается",waiting:"В очереди",done:"Готово",existing:"Уже на диске",error:"Ошибка",partial:"Частично",stopped:"Остановлено"};
const category = {running:"active",paused:"active",deferred:"active",waiting:"active",done:"done",existing:"done",error:"error",partial:"error",stopped:"stopped"};
const phases = {
  search:"Ищу файлы по ссылке", preparing:"Готовлю файлы к скачиванию", request:"Запрашиваю файл",
  checking:"Проверяю файлы",
  waiting:"Жду данные от сайта", receiving:"Скачиваю", retry:"Повторяю запрос",
  merging:"Объединяю видео и звук", finishing:"Завершаю загрузку"
};
const modes = {all:"Все файлы",videos:"Видео",images:"Фото",audio:"Аудио"};
function bytes(n) {
  const i = Math.max(0, Math.min(4, Math.floor(Math.log(n || 1) / Math.log(1024))));
  return (n/1024**i).toLocaleString(isEnglish() ? "en-US" : "ru-RU", {maximumFractionDigits:1}) + " " + (isEnglish() ? ["B","KB","MB","GB","TB"] : ["Б","КБ","МБ","ГБ","ТБ"])[i];
}
function row(job) {
  const url = new URL(job.url);
  const domain = url.hostname.replace(/^www\./,"");
  const slug = url.pathname.split("/").filter(Boolean).pop();
  let title = slug || domain;
  try {title = decodeURIComponent(title)} catch {}
  if (url.pathname.startsWith("/users/")) title = "@" + title;
  title = job.title || job.filename || title;
  let kind = job.kind;
  if (kind === "all") {
    if (/\.(mp4|mov|webm|mkv|avi)$/i.test(title) || (domain === "redgifs.com" && /^\/(ifr|watch)\//.test(url.pathname))) kind = "videos";
    else if (/\.(jpg|jpeg|png|gif|webp|svg|avif)$/i.test(title)) kind = "images";
    else if (/\.(mp3|wav|flac|aac)$/i.test(title)) kind = "audio";
    else kind = "file";
  }
  const el = ui("article",job.status);
  const type = ui("div","type " + kind);
  type.append(icon(kind));
  const info = ui("div","info");
  const name = ui("button","source");
  name.append(ui("span","name",title), icon("external"));
  name.title = t("Открыть в браузере") + "\n" + (job.source || job.url);
  name.setAttribute("aria-label", t("Открыть в браузере") + " " + title);
  name.onclick = () => send("source", {id:job.id});
  const meta = ui("div","meta");
  const detail = text => meta.append(ui("span","",text));
  detail(domain);
  const running = job.status === "running", paused = job.status === "paused" || job.status === "deferred";
  const live = running || paused, active = category[job.status] === "active";
  const preparing = running && job.phase === "preparing" && job.prepared != null;
  const breakdown = job.status !== "existing" && (job.existing || job.failed);
  if (job.count != null && (breakdown || ["done","partial","error"].includes(job.status))) {
    detail(isEnglish() ? job.count + " downloaded" : "Скачано " + job.count);
    if (job.existing) detail(isEnglish() ? job.existing + " already on disk" : "Уже на диске " + job.existing);
  } else if (live && job.total > 1 && !preparing) detail(job.count + t(" из ") + job.total);
  else if (job.count > 1) detail(isEnglish() ? job.count + " files" : "Файлов " + job.count);
  else if (!live && !job.size) detail(t(modes[job.kind]));
  if (job.failed) detail(isEnglish() ? job.failed + " failed" : "Не скачано " + job.failed);
  if (job.skipped) detail(isEnglish() ? job.skipped + " skipped" : "Пропущено " + job.skipped);
  if (job.link_errors) detail(isEnglish() ? job.link_errors + (job.link_errors === 1 ? " link error" : " link errors") : "Недоступных ссылок " + job.link_errors);
  if (preparing && job.total_bytes) detail(bytes(job.total_bytes));
  else if (live && job.total_bytes) detail(bytes(job.size || 0) + t(" из ") + bytes(job.total_bytes));
  else if (job.size) detail(bytes(job.size));
  if (live && job.phase && !job.total_bytes) detail(t("Общий размер уточняется"));
  if (running && job.speed) detail(bytes(job.speed) + t("/с"));
  info.append(name,meta);
  if (live) {
    const text = job.status === "deferred" ? t("Временно на паузе") : paused ? t("На паузе") : t(phases[job.phase] || "Запускаю загрузку");
    const activity = ui("div","activity");
    activity.append(ui("strong","",text));
    if (preparing) activity.append(ui("span","", job.prepared + t(" из ") + job.total));
    else if (breakdown && job.total) activity.append(ui("span","", (job.count + (job.existing || 0) + (job.failed || 0)) + t(" из ") + job.total));
    if (job.current) activity.append(ui("span","current",job.current));
    if (running && job.parallel > 1) activity.append(ui("span","", isEnglish() ? "+" + (job.parallel-1) + " more" : "+ ещё " + (job.parallel-1)));
    if (running && job.idle) activity.append(ui("span","",job.idle + t(" с без данных")));
    const busy = running && !preparing && !job.total_bytes && !job.percent;
    const bar = ui("progress",busy ? "busy" : "");
    bar.max = preparing ? job.total : 100;
    bar.value = preparing ? job.prepared : busy ? 25 : job.percent || 0;
    bar.setAttribute("aria-label", text);
    if (busy) bar.setAttribute("aria-valuetext", text);
    info.append(activity,bar);
  }
  if (job.message) info.append(ui("div","note",t(job.message)));
  const status = ui("div","pill");
  if (["done","error"].includes(category[job.status])) status.append(icon(category[job.status]));
  if (!live) status.append(t(labels[job.status]));
  else if (!preparing && (job.total_bytes || job.total > 1 || job.percent)) status.append((job.percent || 0) + "%");
  const controls = ui("div","controls");
  function control(symbol, action, label) {
    const btn = ui("button","icon");
    btn.dataset.action = action;
    btn.title = label;
    btn.setAttribute("aria-label",label);
    btn.append(icon(symbol));
    if (action === "prioritize" && job.status === "waiting") btn.append(ui("span","",label));
    btn.onclick = () => send(action, {id: job.id});
    controls.append(btn);
  }
  if (job.directory || live) control("folder","open",t("Открыть папку загрузки"));
  if (running) control("pause","pause",t("Пауза"));
  if (job.status === "paused") control("resume","resume",t("Продолжить"));
  if (job.status === "waiting" || job.status === "deferred") control("resume","prioritize",t("Скачать сейчас"));
  if (active) control("stop","stop",t("Остановить"));
  else {
    if (category[job.status] !== "done") control("retry","retry",t("Повторить"));
    control("x","remove",t("Убрать из списка"));
  }
  el.append(type,info,status,controls);
  return el;
}

function render(next) {
  const changedLanguage = next.language !== state?.language;
  if (changedLanguage) setLanguage(next.language);
  if (changedLanguage || next.theme !== state?.theme) {
    const dark = next.theme === "dark";
    document.documentElement.dataset.theme = next.theme;
    const toggle = $("#theme");
    toggle.title = dark ? t("Светлая тема") : t("Тёмная тема");
    toggle.setAttribute("aria-label", toggle.title);
    toggle.replaceChildren(icon(dark ? "sun" : "moon"));
  }
  state = next;
  const jobs = state.jobs;
  const folder = state.folder.replace(/^\/home\/[^/]+\//, "~/");
  $("#folder span").textContent = $("#changeFolder span").textContent = folder;
  $("#folder").title = t("Изменить папку") + "\n" + state.folder;
  $("#cookies span").textContent = state.cookies || t("Выбрать файл cookies.txt");
  $("#forget").hidden = !state.cookies;
  $("#clear").hidden = !jobs.some(j => category[j.status] !== "active");
  const show = (job, f) => f === "all" || category[job.status] === f;
  if (!jobs.length) filter = "all";
  for (const btn of $$("nav button")) {
    const f = btn.dataset.filter;
    btn.setAttribute("aria-pressed", f === filter);
    const count = jobs.filter(j => show(j,f)).length;
    btn.querySelector("span").textContent = count || (f === "all" ? "0" : "");
  }
  const visible = jobs.filter(j => show(j,filter));
  const ordered = [...visible.filter(j => j.status === "running" || j.status === "paused"),
    ...visible.filter(j => j.status === "deferred"), ...visible.filter(j => j.status === "waiting"),
    ...visible.filter(j => !show(j,"active")).reverse()];
  const list = $("#list");
  for (const [index,job] of ordered.entries()) {
    const old = list.children[index];
    const signature = JSON.stringify(job);
    if (!changedLanguage && old?.signature === signature) continue;
    const item = row(job);
    item.signature = signature;
    if (old) old.replaceWith(item);
    else list.append(item);
  }
  while (list.children.length > ordered.length) list.lastChild.remove();
  $("#empty").hidden = Boolean(visible.length);
  $("#empty h2").textContent = {all:t("Очередь пуста"),active:t("Нет активных загрузок"),done:t("Нет готовых загрузок"),error:t("Ошибок нет")}[filter];
  $("#empty p").hidden = filter !== "all";
}
const duplicates = $("#duplicates"), duplicateFolder = $("#duplicateFolder"), duplicateStart = $("#duplicateStart");
const duplicateTrash = $("#duplicateTrash"), duplicateCancel = $("#duplicateCancel");
let gallery;
$("#findDuplicates").onclick = () => {
  duplicateView({folder:state.folder});
  duplicates.showModal();
};
duplicates.onclose = () => {
  gallery?.dispose();
  gallery = null;
  duplicateTrash.onclick = null;
  $("#duplicateResults").onscroll = null;
  $("#duplicateResults").replaceChildren();
  send("duplicate_close");
};
duplicates.oncancel = event => {
  if (duplicates.dataset.trashing === "true") {
    event.preventDefault();
    duplicateCancel.click();
  }
};
duplicateCancel.onclick = () => {
  if (duplicates.dataset.trashing === "true") {
    duplicateCancel.disabled = true;
    send("duplicate_stop");
  } else duplicates.close();
};
duplicateFolder.onclick = () => send("duplicate_folder");
duplicateStart.onclick = () => send("duplicate_scan");

function fileDetails(file) {
  const info = [file.width && file.width + "×" + file.height, bytes(file.size)];
  if (file.duration) {
    if (file.fps) info.push(file.fps + t(" кадр/с"));
    if (file.bitrate >= 1000) info.push(Math.round(file.bitrate / 1000) + t(" кбит/с"));
    info.push(t(file.audio ? "Со звуком" : "Без звука"));
  }
  return info.filter(Boolean).join(" · ");
}

function mediaTime(seconds) {
  const parts = [Math.floor(seconds / 60) % 60, seconds % 60].map(n => String(n).padStart(2,"0"));
  if (seconds >= 3600) parts.unshift(Math.floor(seconds / 3600));
  return parts.join(":");
}

const viewer = $("#duplicateViewer"), surface = $("#videoSurface"), seek = $("#videoSeek");
const play = $("#videoPlay"), mute = $("#videoMute");
let video;
function videoCommand(op, data = {}) {
  if (video) send("duplicate_video", {...video, op, ...data});
}
function placeVideo(op = "place") {
  if (!video || !viewer.open || surface.hidden) return;
  const {left, top, width, height} = surface.getBoundingClientRect();
  videoCommand(op, {rect:[left, top, width, height].map(Math.round)});
}
new ResizeObserver(() => placeVideo()).observe(viewer);
window.addEventListener("resize", () => placeVideo());
viewer.onscroll = () => placeVideo();
function stopVideo() {
  videoCommand("close");
  video = null;
  surface.hidden = $("#videoControls").hidden = $("#videoError").hidden = true;
}
function playerState({token, id, failed, playing, muted, position, duration}) {
  if (!video || token !== video.token || id !== video.id) return;
  if (failed) {
    stopVideo();
    $("#videoError").hidden = false;
    return;
  }
  const label = t(playing ? "Пауза" : "Воспроизвести");
  if (play.title !== label) {
    play.replaceChildren(icon(playing ? "pause" : "resume"));
    play.title = play.ariaLabel = surface.ariaLabel = label;
  }
  const sound = mute.disabled ? t("Без звука") : t(muted ? "Включить звук" : "Выключить звук");
  if (mute.title !== sound) {
    mute.replaceChildren(icon(muted || mute.disabled ? "muted" : "volume"));
    mute.title = mute.ariaLabel = sound;
  }
  if (duration > 0) {
    seek.max = duration;
    $("#videoDuration").textContent = mediaTime(Math.round(duration / 1000));
  }
  if (!seek.matches(":active")) {
    seek.value = position;
    $("#videoTime").textContent = mediaTime(Math.floor(position / 1000));
  }
}
surface.onclick = play.onclick = () => videoCommand("toggle");
mute.onclick = () => videoCommand("mute");
seek.oninput = () => { $("#videoTime").textContent = mediaTime(Math.floor(seek.value / 1000)) };
seek.onchange = () => videoCommand("seek", {ms:Math.round(seek.value)});

function createGallery(token, results, selected) {
  const zoom = $("#duplicateViewer img");
  const visible = new Map(), pending = new Set();
  let files, position;
  // Only request visible copies and discard decoded images when they leave the list.
  function load() {
    if (!token) return;
    if (viewer.open) {
      if (!pending.has("zoom") && !zoom.dataset.loaded) {
        pending.add("zoom");
        send("duplicate_preview", {token, id:files[position].id, large:true});
      }
      return;
    }
    for (const [id, img] of visible) {
      if (pending.size >= 2) break;
      if (!pending.has(id) && !img.dataset.loaded) {
        pending.add(id);
        send("duplicate_preview", {token, id});
      }
    }
  }
  function clear(img) {
    img.removeAttribute("src");
    delete img.dataset.loaded;
    img.previousElementSibling.textContent = t("Загружаю превью…");
  }
  const observer = new IntersectionObserver(entries => {
    for (const {target, isIntersecting} of entries) {
      const id = Number(target.dataset.id);
      if (isIntersecting) visible.set(id, target);
      else {
        visible.delete(id);
        clear(target);
      }
    }
    load();
  }, {root:results, rootMargin:"160px 0px"});

  function show(index) {
    stopVideo();
    position = (index + files.length) % files.length;
    const file = files[position];
    $("#viewerPosition").textContent = t(file.duration ? "Видео" : "Фото") + " · " + (position+1) + t(" из ") + files.length;
    const choice = $("#viewerChoice"), trash = selected.has(file.id);
    choice.classList.toggle("trash", trash);
    choice.replaceChildren(icon(trash ? "trash" : "check"), t(trash ? "В корзину" : "Оставить"));
    $("#viewerName").textContent = file.path;
    $("#viewerInfo").textContent = fileDetails(file);
    clear(zoom);
    if (file.duration) {
      video = {token, id:file.id};
      surface.hidden = $("#videoControls").hidden = false;
      mute.disabled = !file.audio;
      playerState({...video, position:0, duration:file.duration * 1000});
    }
    if (!viewer.open) viewer.showModal();
    placeVideo("open");
    load();
  }
  $("#viewerBack").onclick = () => show(position - 1);
  $("#viewerNext").onclick = () => show(position + 1);
  viewer.onkeydown = event => {
    if (video && event.key === " ") {
      event.preventDefault();
      if (!event.repeat) videoCommand("toggle");
    }
    if (event.target === seek) return;
    if (event.key === "ArrowLeft") show(position - 1);
    if (event.key === "ArrowRight") show(position + 1);
  };
  viewer.onclose = () => { stopVideo(); clear(zoom); load() };
  return {
    add(group, index) {
      const file = group[index], button = ui("button","preview"), img = ui("img");
      img.alt = "";
      img.dataset.id = file.id;
      button.setAttribute("aria-label",t("Увеличить") + " " + file.path);
      button.append(ui("span","",t("Загружаю превью…")), img, icon("expand"));
      if (file.duration) button.append(ui("small","",mediaTime(Math.round(file.duration))));
      button.onclick = () => { files = group; show(index) };
      observer.observe(img);
      return button;
    },
    receive({token:scan, id, large, data}) {
      if (scan !== token) return;
      pending.delete(large ? "zoom" : id);
      if (large && (!viewer.open || files[position].id !== id)) return load();
      const img = large ? zoom : visible.get(id);
      if (img) {
        img.dataset.loaded = "true";
        if (data) img.src = data;
        else img.previousElementSibling.textContent = t("Превью недоступно");
      }
      load();
    },
    dispose() {
      stopVideo();
      observer.disconnect();
      visible.clear();
      viewer.close();
      clear(zoom);
      viewer.onclose = viewer.onkeydown = $("#viewerBack").onclick = $("#viewerNext").onclick = null;
    }
  };
}

function duplicateView({folder, busy, index, total, groups, checked, failed, error, token,
                        trashing, moved, size, skipped, cancelled, reset}) {
  const status = $("#duplicateStatus"), bar = $("#duplicateBar"), results = $("#duplicateResults");
  const note = $("#duplicateNote");
  const activity = t(trashing ? "Перемещаю в корзину…" : "Сравниваю файлы…");
  if (index != null) {
    bar.max = total;
    bar.value = index;
    status.textContent = activity + " " + index + t(" из ") + total;
    return;
  }
  note.hidden = !error && !failed && !skipped;
  if (error) {
    note.textContent = t(error);
    if (!reset) return;
  }
  duplicates.dataset.trashing = String(Boolean(trashing));
  $("#duplicates .icon.close").disabled = Boolean(trashing);
  $("#duplicateIntro").hidden = Boolean(groups?.length || trashing || moved != null);
  $("#duplicateHint").hidden = !groups?.length;
  duplicateTrash.hidden = true;
  duplicateTrash.onclick = null;
  if (folder) $("#duplicateFolder span").textContent = folder;
  duplicateFolder.disabled = Boolean(busy);
  duplicateStart.hidden = Boolean(busy);
  duplicateStart.textContent = t(groups || moved != null ? "Проверить снова" : "Найти дубликаты");
  duplicateCancel.disabled = false;
  duplicateCancel.textContent = t(trashing ? "Остановить" : busy ? "Остановить поиск" : "Закрыть");
  bar.hidden = !busy;
  bar.value = 0;
  gallery?.dispose();
  gallery = null;
  results.onscroll = null;
  results.replaceChildren();
  status.textContent = busy ? activity : "";
  if (moved != null) {
    status.textContent = (cancelled ? t("Остановлено. ") : "") + t("В корзине — ") + moved + " · " + bytes(size);
    note.textContent = [skipped && t("Файл или оставленная копия изменились. Пропущено — ") + skipped,
                        failed && t("Не удалось переместить в корзину — ") + failed].filter(Boolean).join(" · ");
    return;
  }
  if (!groups) return;
  const copies = groups.reduce((count, group) => count + group.files.length - 1, 0);
  const summary = groups.length ? (isEnglish() ? "Groups " + groups.length + " · Extra copies " + copies :
    "Групп " + groups.length + " · Лишних копий " + copies) : t("Дубликатов не найдено");
  status.textContent = summary + (isEnglish() ? " · Checked " : " · Проверено ") + checked;
  const unreadable = (isEnglish() ? "Unreadable items " : "Не удалось прочитать — ") + failed;
  if (failed) note.textContent = unreadable;
  if (!groups.length) return;

  // Select across all groups, including the rows not yet rendered.
  const selected = new Set();
  let amount = 0;
  for (const {files} of groups) {
    for (const file of files.slice(1)) {
      selected.add(file.id);
      amount += file.size;
    }
  }
  gallery = createGallery(token, results, selected);
  function updateTrash() {
    duplicateTrash.disabled = !selected.size;
    $("#duplicateTrash span").textContent = t("В корзину") + " · " + selected.size + " (" + bytes(amount) + ")";
  }
  duplicateTrash.hidden = false;
  duplicateTrash.onclick = () => {
    duplicateTrash.disabled = true;
    send("duplicate_trash", {token, ids:[...selected]});
  };
  updateTrash();
  let i = 0, offset = 0, group;
  function showMore() {
    for (let n = 0; i < groups.length && n < 80; n++) {
      const {video, files} = groups[i];
      if (!offset) {
        group = ui("section","duplicate-group");
        const title = ui("strong");
        title.append(icon(video ? "videos" : "images"), t(video ? "Видео" : "Фото") + " · " + (isEnglish() ? "Group " : "Группа ") + (i+1));
        group.append(title);
        results.append(group);
      }
      const file = files[offset++];
      const line = ui("div","duplicate-row"), row = ui("button","duplicate-file");
      const description = ui("span","",file.path);
      description.append(ui("small","",fileDetails(file)));
      row.append(icon("folder"), description);
      row.setAttribute("aria-label",t("Открыть папку файла") + " " + file.path);
      row.onclick = () => send("duplicate_open", {id:file.id});
      const label = ui("label","keep"), keep = ui("input");
      keep.type = "checkbox";
      keep.checked = !selected.has(file.id);
      keep.setAttribute("aria-label", t("Оставить") + " " + file.path);
      keep.onchange = () => {
        if (keep.checked) {
          selected.delete(file.id);
          amount -= file.size;
        } else {
          if (!files.some(f => f !== file && !selected.has(f.id))) {
            keep.checked = true;
            note.hidden = false;
            note.textContent = t("Сначала отметьте другой файл в этой группе, чтобы оставить хотя бы одну копию.");
            return;
          }
          selected.add(file.id);
          amount += file.size;
        }
        note.hidden = !failed;
        if (failed) note.textContent = unreadable;
        updateTrash();
      };
      label.append(keep, t("Оставить"));
      line.append(gallery.add(files, offset - 1), row, label);
      group.append(line);
      if (offset === files.length) { i++; offset = 0 }
    }
    if (i === groups.length) results.onscroll = null;
  }
  results.onscroll = () => {
    if (results.scrollHeight - results.scrollTop - results.clientHeight < 320) showMore();
  };
  results.scrollTop = 0;
  showMore();
}

const sorter = $("#sorter"), duration = $("#sortDuration"), sortFolder = $("#sortFolder");
const apply = $("#sortApply"), cancel = $("#sortCancel"), sortBar = $("#sortBar");
const splitVideos = () => duration.getAttribute("aria-checked") === "true";
$("#sortFiles").onclick = () => {
  sortView({stage:"idle", folder:""});
  sorter.showModal();
};
sorter.onclose = () => send("sort_reset");
sorter.oncancel = event => { if (sortFolder.disabled) event.preventDefault() };
sortFolder.onclick = () => send("sort_folder", {split:splitVideos()});
duration.onclick = () => {
  duration.setAttribute("aria-checked", String(!splitVideos()));
  if (sorter.dataset.stage !== "idle") {
    apply.disabled = true;
    send("sort_scan", {split:splitVideos()});
  }
};
cancel.onclick = () => {
  if (!sortFolder.disabled) return sorter.close();
  cancel.disabled = true;
  cancel.textContent = t("Останавливаю…");
  send("sort_stop");
};
apply.onclick = () => {
  const stage = sorter.dataset.stage;
  if (stage === "preview") apply.disabled = true;
  send(stage === "preview" ? "sort_move" : stage === "cancelled" ? "sort_scan" : "sort_open", {split:splitVideos()});
};
function sortNotice(message) {
  $("#sortWarning").textContent = t(message);
  $("#sortWarning").hidden = !message;
}
function sortProgress({index, name}) {
  const moving = sorter.dataset.stage === "move";
  if (moving) sortBar.value = index;
  $("#sortCurrent").textContent = (moving ? index + t(" из ") + sortBar.max : t("Просмотрено файлов — ") + index) + " · " + name;
}
function sortView({stage, folder, total, counts={}, unchanged, failed, renamed, error}) {
  sorter.dataset.stage = stage;
  const busy = stage === "scan" || stage === "move";
  const finished = stage === "done" || stage === "stopped";
  const count = Object.values(counts).reduce((a,b) => a+b, 0);
  if (folder !== undefined) {
    sortFolder.title = folder;
    $("#sortFolder span").textContent = folder || t("Выбрать папку");
  }
  sortFolder.disabled = duration.disabled = $("#sorter .close").disabled = busy;
  cancel.disabled = false;
  cancel.textContent = busy ? t("Остановить") : finished ? t("Готово") : t("Отмена");
  apply.hidden = busy;
  apply.disabled = stage === "idle" || (stage === "preview" && !count);
  apply.textContent = finished ? t("Открыть папку") : stage === "cancelled" ? t("Проверить снова") : t("Переместить");
  $("#sortActivity").hidden = !busy;
  if (busy) {
    $("#sortCurrent").textContent = "";
    sortBar.classList.toggle("busy", stage === "scan");
    sortBar.max = total || 100;
    sortBar.value = total ? 0 : 25;
  }
  const status = {
    idle:"", scan:t("Ищу фото и видео…"), move:t("Перемещаю файлы…"),
    preview:count ? t("К перемещению — ") + count : unchanged ? t("Все найденные файлы уже на месте") : t("Нет файлов для перемещения"),
    done:t("Перемещено файлов — ") + count, stopped:t("Остановлено · Перемещено файлов — ") + count,
    cancelled:t("Просмотр прерван")
  };
  $("#sortStatus").textContent = status[stage];
  const groups = $("#sortGroups");
  groups.replaceChildren();
  if (stage === "preview" || finished) {
    for (const [path, number] of Object.entries(counts)) {
      if (!number) continue;
      const type = path === t("Фото") ? "images" : "videos";
      const badge = ui("span", "type " + type);
      badge.append(icon(type));
      const row = ui("div", "group");
      row.append(badge, ui("span","",path.replace("/", " / ")), ui("strong","",number));
      groups.append(row);
    }
  }
  let note = t("Сначала покажем, сколько файлов попадёт в каждую папку.");
  if (stage === "preview") {
    note = count ? t("Если имена совпадут, добавим номер и сохраним оба файла.") : "";
    if (unchanged) note += t(" Уже на месте — ") + unchanged + ".";
  }
  if (busy) note = stage === "move" ? t("После остановки уже перемещённые файлы останутся в новых папках.") : t("Файлы пока остаются на месте.");
  if (finished) note = renamed ? t("Переименовано из-за совпадения имён — ") + renamed + "." : "";
  if (stage === "cancelled") note = t("Файлы остались на месте.");
  $("#sortNote").textContent = note;
  if (failed && stage !== "cancelled") {
    error = finished ? t("Не удалось переместить — ") + failed + t(". Файлы могли измениться или стать недоступными.")
                     : t("Пропущено файлов или папок — ") + failed + t(". Проверьте доступ.");
  }
  sortNotice(error);
}
window.dock = {
  translations(data) { english = data },
  duplicatePreview(data) { gallery?.receive(data) },
  render, error, paste, sortView, sortProgress, sortNotice, duplicateView, playerState,
  confirmExit() {
    if (video) viewer.close();
    if (!$("#exitConfirm").open) $("#exitConfirm").showModal();
  },
  settings() { if (!$("dialog[open]")) $("#settings").showModal() },
  added() { reset(); filter = "all"; render(state); $("#toast").hidden = true; window.scrollTo(0,0) },
  sites(data) { sites = data; searchSites() }
};
new QWebChannel(qt.webChannelTransport, channel => {
  desktop = channel.objects.desktop;
  send("ready");
});
