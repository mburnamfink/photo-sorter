"use strict";

const $ = (sel) => document.querySelector(sel);
const REFILL_BELOW = 30;
const PREFETCH = 3;

const state = {
  piles: [],
  facets: null,
  queue: [],
  total: 0,
  filter: { album: [], person: [], people_all: false, kind: "", include_later: false, date_from: "", date_to: "" },
  tilt: 0,
};

// Moves must reach the server in keypress order or undo would reverse the wrong one.
let chain = Promise.resolve();
const enqueue = (fn) => (chain = chain.then(fn).catch((e) => toast(e.message)));
let refilling = false;
const movedDuringRefill = new Set();

async function api(path, body, method) {
  const res = await fetch(path, {
    method: method || (body ? "POST" : "GET"),
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `${res.status} ${res.statusText}`);
  return data;
}

const preview = (id, size = "full") => `/api/photos/${id}/preview?size=${size}`;
const pileByKey = (key) => state.piles.find((p) => p.hotkey === key);
const keyLabel = (k) => ({ " ": "Space", Backspace: "⌫" }[k] || (k || "").toUpperCase());

function applyState({ piles, facets }) {
  if (piles) state.piles = piles;
  if (facets) state.facets = facets;
  renderPiles();
}

// ---------- queue ----------

function queueParams() {
  const f = state.filter;
  const q = new URLSearchParams();
  const day = (s, plus) => Math.floor(new Date(`${s}T00:00:00`).getTime() / 1000) + (plus ? 86400 : 0);
  if (f.date_from) q.set("date_from", day(f.date_from));
  if (f.date_to) q.set("date_to", day(f.date_to, true));
  f.album.forEach((a) => q.append("album", a));
  f.person.forEach((p) => q.append("person", p));
  if (f.people_all) q.set("people_all", "true");
  if (f.kind) q.set("kind", f.kind);
  if (f.include_later) q.set("include_later", "true");
  return q;
}

function refill() {
  return enqueue(async () => {
    refilling = true;
    movedDuringRefill.clear();
    try {
      const res = await api(`/api/queue?${queueParams()}`);
      state.total = res.total;
      const before = state.queue[0]?.id;
      state.queue = res.photos.filter((p) => !movedDuringRefill.has(p.id));
      state.total -= res.photos.length - state.queue.length;
      if (state.queue[0]?.id !== before || !state.queue.length) renderCurrent();
      else renderCounts();
    } finally {
      refilling = false;
    }
  });
}

function throwTo(pile) {
  const photo = state.queue[0];
  if (!photo || !pile) return;
  flyTo(pile);
  state.queue.shift();
  state.total = Math.max(0, state.total - 1);
  if (refilling) movedDuringRefill.add(photo.id);
  pile.count += 1;
  pile.top = [photo.id, ...pile.top].slice(0, 3);
  renderPiles(pile.id);
  renderCurrent();
  enqueue(async () => applyState(await api("/api/move", { photo_id: photo.id, pile_id: pile.id })));
  if (state.queue.length < REFILL_BELOW && state.total > state.queue.length) refill();
}

function undo() {
  enqueue(async () => {
    const res = await api("/api/undo", {});
    applyState(res);
    if (!res.photo) return toast("Nothing to undo");
    const photo = res.photo;
    movedDuringRefill.delete(photo.id);
    const at = state.queue.findIndex((p) => p.id === photo.id);
    if (at >= 0) {
      state.queue.splice(at, 1);
      state.total -= 1;
    }
    const inQueue = photo.pile_kind === null || (photo.pile_kind === "later" && state.filter.include_later);
    if (inQueue) {
      state.queue.unshift(photo);
      state.total += 1;
    }
    renderCurrent();
  });
}

// ---------- rendering ----------

function renderCounts() {
  const n = state.total;
  $("#remaining").textContent = state.facets && state.facets.total === 0
    ? "Library is empty"
    : `${n.toLocaleString()} left to sort`;
  $("#deck-count").textContent = n.toLocaleString();
  $("#deck").classList.toggle("empty", n === 0);
}

function renderCurrent() {
  renderCounts();
  const print = $("#print");
  const cap = $("#caption");
  const photo = state.queue[0];
  print.className = "print";
  print.replaceChildren();
  cap.replaceChildren();
  if (!photo) {
    print.classList.add("empty");
    const empty = state.facets && state.facets.total === 0;
    print.append(placeholder(empty
      ? "No photos yet. Run  photo-sorter ingest <takeout folder>  and reload."
      : "Nothing left to sort with these filters."));
    return;
  }
  state.tilt = (Math.random() * 3 - 1.5).toFixed(2);
  print.style.setProperty("--tilt", `${state.tilt}deg`);
  print.style.transform = `rotate(${state.tilt}deg)`;
  void print.offsetWidth;
  print.classList.add("arriving");

  if (photo.kind === "video") {
    const v = document.createElement("video");
    Object.assign(v, { src: `/api/photos/${photo.id}/original`, controls: true, autoplay: true, muted: true, loop: true });
    v.poster = preview(photo.id);
    print.append(v);
  } else {
    const img = new Image();
    img.alt = photo.filename;
    img.onerror = () => img.replaceWith(placeholder(`Can't preview ${photo.filename}`));
    img.src = preview(photo.id);
    print.append(img);
  }

  const span = (cls, text) => Object.assign(document.createElement("span"), { className: cls, textContent: text });
  const when = new Date(photo.taken_at * 1000);
  cap.append(span("date", when.toLocaleDateString(undefined, { dateStyle: "long" }) + " · "
    + when.toLocaleTimeString(undefined, { timeStyle: "short" })));
  cap.append(span("file", photo.filename));
  if (photo.passed) cap.append(span("tag", "passed earlier"));
  photo.albums.forEach((a) => cap.append(span("tag", a)));
  photo.people.forEach((p) => cap.append(span("person", p)));

  state.queue.slice(1, 1 + PREFETCH).forEach((p) => {
    if (p.kind !== "video") new Image().src = preview(p.id);
  });
}

function placeholder(text) {
  return Object.assign(document.createElement("div"), { className: "placeholder", textContent: text });
}

function renderPiles(landedId) {
  const row = $("#piles");
  row.replaceChildren();
  let firstSystem = true;
  for (const pile of state.piles) {
    const el = document.createElement("div");
    el.className = `pile ${pile.kind}`;
    if (pile.kind !== "album" && firstSystem) {
      el.classList.add("system");
      firstSystem = false;
      row.append(addPileButton());
    }
    el.dataset.id = pile.id;
    el.title = `Throw on ${pile.name}`;
    const stack = document.createElement("div");
    stack.className = "stack";
    if (!pile.top.length) stack.classList.add("empty");
    [...pile.top].reverse().forEach((id) => {
      const card = document.createElement("div");
      card.className = "card";
      card.style.backgroundImage = `url(${preview(id, "thumb")})`;
      stack.append(card);
    });
    const label = document.createElement("div");
    label.className = "label";
    label.title = `Look through ${pile.name}`;
    label.innerHTML = `<kbd></kbd><span class="name"></span><span class="count"></span>`;
    label.querySelector("kbd").textContent = keyLabel(pile.hotkey);
    label.querySelector(".name").textContent = pile.name;
    label.querySelector(".count").textContent = pile.count;
    label.addEventListener("click", (e) => { e.stopPropagation(); openPile(pile); });
    el.append(stack, label);
    el.addEventListener("click", () => throwTo(pile));
    if (pile.id === landedId) el.classList.add("landed");
    row.append(el);
  }
  if (firstSystem) row.append(addPileButton());
}

function addPileButton() {
  const el = document.createElement("div");
  el.className = "pile add";
  el.title = "New pile";
  el.innerHTML = `<div class="stack empty">+</div><div class="label">New pile <kbd>+</kbd></div>`;
  el.addEventListener("click", openNewPile);
  return el;
}

function flyTo(pile) {
  const print = $("#print");
  const target = document.querySelector(`.pile[data-id="${pile.id}"] .stack`);
  if (!target || print.classList.contains("empty")) return;
  const from = print.getBoundingClientRect();
  const to = target.getBoundingClientRect();
  const ghost = print.cloneNode(true);
  ghost.removeAttribute("id");
  ghost.querySelector("video")?.pause();
  ghost.classList.add("ghost");
  Object.assign(ghost.style, { left: `${from.left}px`, top: `${from.top}px`, width: `${from.width}px`, height: `${from.height}px` });
  document.body.append(ghost);
  const dx = to.left + to.width / 2 - (from.left + from.width / 2);
  const dy = to.top + to.height / 2 - (from.top + from.height / 2);
  const scale = Math.min(to.width / from.width, to.height / from.height);
  const spin = Math.random() * 30 - 15;
  ghost.animate(
    [
      { transform: `rotate(${state.tilt}deg)` },
      { transform: `translate(${dx}px, ${dy}px) rotate(${spin}deg) scale(${scale})`, opacity: 0.85 },
    ],
    { duration: 320, easing: "cubic-bezier(.3,.6,.35,1)" },
  ).finished.then(() => ghost.remove());
}

// ---------- new pile ----------

function openNewPile() {
  const dlg = $("#new-pile");
  const form = $("#new-pile-form");
  form.reset();
  form.place.disabled = !state.queue.length;
  $("#new-pile-error").textContent = "";
  dlg.showModal();
  form.name.focus();
}

$("#new-pile-form").addEventListener("submit", async (e) => {
  const form = e.target;
  e.preventDefault();
  try {
    const res = await api("/api/piles", { name: form.name.value, hotkey: form.hotkey.value || null });
    applyState(res);
    $("#new-pile").close();
    if (form.place.checked && !form.place.disabled) {
      throwTo(state.piles.find((p) => p.id === res.pile.id));
    }
  } catch (err) {
    $("#new-pile-error").textContent = err.message;
  }
});

$("#new-pile-cancel").addEventListener("click", () => $("#new-pile").close());

// ---------- pile viewer ----------

let openPileId = null;

async function openPile(pile) {
  openPileId = pile.id;
  const form = $("#pile-form");
  form.name.value = pile.name;
  form.hotkey.value = pile.kind === "album" ? pile.hotkey || "" : keyLabel(pile.hotkey);
  form.hotkey.disabled = pile.kind !== "album";
  form.name.disabled = false;
  $("#pile-delete").hidden = pile.kind !== "album";
  $("#pile-error").textContent = "";
  const grid = $("#pile-grid");
  grid.replaceChildren(placeholder("Loading…"));
  $("#pile-view").showModal();
  const photos = await api(`/api/piles/${pile.id}/photos`);
  grid.replaceChildren();
  if (!photos.length) grid.append(Object.assign(document.createElement("p"), { className: "empty-note", textContent: "Nothing on this pile yet." }));
  for (const p of photos) {
    const b = document.createElement("button");
    b.type = "button";
    b.title = `${p.filename}: put back in the queue`;
    const img = new Image();
    img.loading = "lazy";
    img.src = preview(p.id, "thumb");
    img.alt = p.filename;
    b.append(img);
    b.addEventListener("click", () => {
      b.remove();
      enqueue(async () => applyState(await api("/api/move", { photo_id: p.id, pile_id: null })));
      refill();
    });
    grid.append(b);
  }
}

$("#pile-form").addEventListener("submit", async (e) => {
  const action = e.submitter?.value;
  if (action === "close") return;
  e.preventDefault();
  const form = e.target;
  const pile = state.piles.find((p) => p.id === openPileId);
  try {
    if (action === "delete") {
      if (!confirm(`Delete “${pile.name}”? Its ${pile.count} photos go back in the queue.`)) return;
      applyState(await api(`/api/piles/${pile.id}`, null, "DELETE"));
      refill();
    } else {
      const body = { name: form.name.value };
      if (pile.kind === "album") body.hotkey = form.hotkey.value;
      applyState(await api(`/api/piles/${pile.id}`, body, "PATCH"));
    }
    $("#pile-view").close();
  } catch (err) {
    $("#pile-error").textContent = err.message;
  }
});

// ---------- filters ----------

function renderChecklist(el, items, selected, label) {
  el.replaceChildren();
  if (!items.length) {
    el.append(Object.assign(document.createElement("span"), { className: "none", textContent: "None in this export" }));
    return;
  }
  for (const it of items) {
    const row = document.createElement("label");
    row.dataset.search = label(it).toLowerCase();
    const box = Object.assign(document.createElement("input"), { type: "checkbox", value: it.name, checked: selected.includes(it.name) });
    const n = Object.assign(document.createElement("span"), { className: "n", textContent: it.count.toLocaleString() });
    row.append(box, document.createTextNode(label(it)), n);
    el.append(row);
  }
}

function openFilter() {
  const f = state.filter;
  const form = $("#filter-form");
  form.date_from.value = f.date_from;
  form.date_to.value = f.date_to;
  form.kind.value = f.kind;
  form.include_later.checked = f.include_later;
  form.people_all.checked = f.people_all;
  const fc = state.facets || { albums: [], people: [] };
  renderChecklist($("#album-list"), fc.albums.filter((a) => a.count), f.album, (a) => a.name || "Not in any album");
  renderChecklist($("#people-list"), fc.people, f.person, (p) => p.name);
  if (fc.date_min && !form.date_from.value) form.date_from.placeholder = new Date(fc.date_min * 1000).toISOString().slice(0, 10);
  $("#drawer").hidden = false;
  form.date_from.focus();
}

const closeFilter = () => ($("#drawer").hidden = true);

document.querySelectorAll(".list-search").forEach((input) =>
  input.addEventListener("input", () => {
    const q = input.value.toLowerCase();
    document.querySelectorAll(`#${input.dataset.list} label`).forEach((row) => {
      row.hidden = !row.dataset.search.includes(q);
    });
  }));

$("#filter-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const form = e.target;
  const checked = (id) => [...document.querySelectorAll(`#${id} input:checked`)].map((i) => i.value);
  state.filter = {
    date_from: form.date_from.value,
    date_to: form.date_to.value,
    kind: form.kind.value,
    include_later: form.include_later.checked,
    people_all: form.people_all.checked,
    album: checked("album-list"),
    person: checked("people-list"),
  };
  closeFilter();
  renderChips();
  state.queue = [];
  refill();
});

$("#filter-clear").addEventListener("click", () => {
  const form = $("#filter-form");
  form.reset();
  form.querySelectorAll(".checklist input").forEach((i) => (i.checked = false));
});

function renderChips() {
  const f = state.filter;
  const chips = [];
  if (f.date_from || f.date_to) chips.push(`${f.date_from || "…"} → ${f.date_to || "…"}`);
  if (f.kind) chips.push(f.kind === "image" ? "photos only" : "videos only");
  f.person.forEach((p) => chips.push(p));
  if (f.person.length > 1) chips.push(f.people_all ? "all of them" : "any of them");
  f.album.forEach((a) => chips.push(a || "not in any album"));
  if (f.include_later) chips.push("+ passed");
  $("#chips").replaceChildren(...chips.map((c) => Object.assign(document.createElement("span"), { className: "chip", textContent: c })));
}

// ---------- keyboard ----------

function anyPanelOpen() {
  return !$("#drawer").hidden || document.querySelector("dialog[open]");
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("#drawer").hidden) return closeFilter();
  if (anyPanelOpen() || e.target.matches("input, textarea")) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
    e.preventDefault();
    return undo();
  }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "/") { e.preventDefault(); return openFilter(); }
  if (e.key === "?") return $("#help").showModal();
  if (e.key === "+" || e.key === "=") { e.preventDefault(); return openNewPile(); }
  const pile = pileByKey(e.key.length === 1 ? e.key.toLowerCase() : e.key);
  if (pile) {
    e.preventDefault();
    if (!e.repeat) throwTo(pile);
  }
});

$("#btn-filter").addEventListener("click", openFilter);
$("#btn-undo").addEventListener("click", undo);
$("#btn-help").addEventListener("click", () => $("#help").showModal());

function toast(msg) {
  console.error(msg);
  $("#remaining").textContent = `⚠ ${msg}`;
  setTimeout(renderCounts, 3000);
}

(async function start() {
  applyState(await api("/api/state"));
  await refill();
  if (!localStorageGet("seen-help")) {
    $("#help").showModal();
    localStorageSet("seen-help", "1");
  }
})();

function localStorageGet(k) { try { return localStorage.getItem(k); } catch { return null; } }
function localStorageSet(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } }
