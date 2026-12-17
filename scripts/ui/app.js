"use strict";
// The window for putback. It shows what app.py reports and sends back what the person chooses.
const token = location.hash.slice(1) || sessionStorage.getItem("putback") || "";
try { sessionStorage.setItem("putback", token); } catch { /* a reload will then ask to reopen */ }
history.replaceState(null, "", "/");

const $ = (id) => document.getElementById(id), main = $("main");
const still = matchMedia("(prefers-reduced-motion: reduce)");
const SHOWN = 120; // files listed per folder before "show all"
let S = {}, shown = "", since = 0, run = -1, off = new Set(), lost = 0;

// Text always goes in as text, so a file name can never act as code.
function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "on") for (const [e, f] of Object.entries(v)) n.addEventListener(e, f);
    else if (k in n && k !== "list") n[k] = v; else n.setAttribute(k, v);
  }
  n.append(...kids.filter((x) => x !== null && x !== undefined && x !== false));
  return n;
}
const many = (n, one, more = one + "s") => `${n.toLocaleString("en-US")} ${n === 1 ? one : more}`;
const place = (p) => p.split("/").slice(0, -1).join("/") || "Top level";
const base = (p) => p.split("/").pop();
const ext = (p) => (base(p).match(/\.([^.]{1,5})$/) || ["", "file"])[1];
const size = (b) => b < 1e3 ? `${b} B` : b < 1e6 ? `${Math.round(b / 1e3)} KB` : b < 1e9 ? `${(b / 1e6).toFixed(1)} MB` : `${(b / 1e9).toFixed(1)} GB`;
const folder = (inside = "") => el("span", { className: "folder", ariaHidden: "true" }, el("i", { className: "num" }, inside));
const picture = (p) => `/api/picture?p=${encodeURIComponent(p)}&t=${encodeURIComponent(token)}`;
const say = (t) => { $("news").textContent = t; };
const fact = (n, t) => el("div", {}, el("span", { className: "num" }, n.toLocaleString("en-US")), el("span", { className: "soft" }, t));
const icon = (k) => `/api/desk/icon?k=${encodeURIComponent(k)}&t=${encodeURIComponent(token)}`;

async function ask(path, body) {
  const r = await fetch(path, { method: body ? "POST" : "GET", headers: { "X-Putback": token }, body: body && JSON.stringify(body) });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || "Something went wrong.");
  return d;
}
async function act(path, body) {
  try { await ask(path, body); shown = ""; await tick(); } catch (e) { fail(e.message); }
}
function fail(text) {
  main.querySelector(".error")?.remove();
  main.querySelector(".page")?.prepend(el("p", { className: "error", role: "alert" }, text));
}
function page(cls, ...kids) {
  main.replaceChildren(el("div", { className: "page " + cls }, S.error && el("p", { className: "error", role: "alert" }, S.error), ...kids));
}

// ---------------------------------------------------------------- screens
async function home() {
  const { folders, desktop } = await ask("/api/home");
  if (S.phase !== "home") return;
  const input = el("input", { type: "text", placeholder: "Or paste the path of any folder", ariaLabel: "Folder path", spellcheck: false });
  const look = (f) => f && act("/api/look", { folder: f });
  page("mid", el("h1", {}, "Which folder needs tidying?"),
    el("div", { className: "picks" }, ...folders.map((f) => el("div", {},
      el("button", { type: "button", className: "pick", on: { click: () => look(f.path) } }, folder(), el("b", {}, f.name), el("span", { className: "soft" }, f.loose ? many(f.loose, "loose file") : "No loose files")),
      f.undo && el("button", { type: "button", className: "link", on: { click: () => { chosen = []; act("/api/undo", { folder: f.path }); } } }, "Put the last tidy-up back")))),
    el("form", { className: "path", on: { submit: (e) => { e.preventDefault(); look(input.value.trim().replace(/^"|"$/g, "")); } } }, input,
      el("button", { type: "button", className: "plain", on: { click: async () => {
        try { const { folder: f } = await ask("/api/choose", {}); if (f === null) fail("The folder chooser is not available here. Paste the path instead."); else look(f); } catch (e) { fail(e.message); }
      } } }, "Browse"), el("button", { className: "go" }, "Look inside")),
    el("p", { className: "soft" }, "Looking changes nothing. You see the whole plan before anything moves."),
    desktop.can && el("div", { className: "row" },
      el("button", { type: "button", className: "plain", on: { click: () => act("/api/desk/look", {}) } }, "Put the desktop icons in order"),
      desktop.undo && el("button", { type: "button", className: "link", on: { click: () => act("/api/desk/undo", {}) } }, "Put the desktop icons back"),
      desktop.add && el("button", { type: "button", className: "link", on: { click: (e) => addShortcut(e.currentTarget) } }, "Add putback to the desktop")));
}
async function addShortcut(button) {
  try {
    const { text } = await ask("/api/shortcut", {});
    button.replaceWith(el("span", { className: "soft" }, text));
    say(text);
  } catch (e) { fail(e.message); }
}
const wait = (title, note) => page("mid", el("h1", {}, title), el("div", { className: "track wait" }, el("i")), el("p", { className: "soft" }, note));
const looking = () => wait(`Looking through ${S.name || "your folder"}`, "Reading names and comparing files that have the same size. Nothing is being changed.");

async function plan() {
  const { moves, left, by } = await ask("/api/plan"), groups = new Map();
  if (S.phase !== "plan") return;
  moves.forEach((m) => { const k = place(m.to); groups.set(k, [...(groups.get(k) || []), m]); });
  off = new Set([...off].filter((f) => moves.some((m) => m.from === f)));
  const go = el("button", { type: "button", className: "go", on: { click: () => { chosen = moves.filter((m) => !off.has(m.from)); act("/api/move", { moves: chosen.map(({ from, to }) => ({ from, to })) }); } } });
  const counts = [];
  const refresh = () => { const n = moves.length - off.size; go.disabled = !n; go.textContent = n ? `Move ${many(n, "item")}` : "Nothing chosen"; counts.forEach((f) => f()); };
  const thumb = (m) => { const t = el("span", { className: "thumb" }, ext(m.from)); if (m.picture) { t.dataset.p = m.from; inView.observe(t); } return t; };
  const item = (m) => {
    const c = el("input", { type: "checkbox", checked: !off.has(m.from), on: { change: () => { c.checked ? off.delete(m.from) : off.add(m.from); refresh(); } } });
    const note = base(m.from) !== base(m.to) ? `will be named ${base(m.to)}` : m.why || size(m.bytes);
    return el("li", {}, el("label", {}, c, thumb(m), el("span", { className: "name" }, el("span", { dir: "auto", title: m.from }, m.from), el("small", { dir: "auto", title: note }, note))));
  };
  // long lists open on demand, so a folder with thousands of files stays quick
  const list = (d, rows, make) => { const ul = el("ul", { className: "files" }, ...rows.slice(0, SHOWN).map(make)); d.append(ul);
    if (rows.length > SHOWN) { const b = el("button", { type: "button", className: "link", on: { click: () => { ul.append(...rows.slice(SHOWN).map(make)); b.parentNode.remove(); } } }, `Show all ${rows.length.toLocaleString("en-US")}`); d.append(el("p", { className: "more" }, b)); } };
  const box = (name, rows, cls, make) => {
    const n = el("span", { className: "soft" }), d = el("details", { className: cls }, el("summary", {}, cls ? null : folder(), el("b", { dir: "auto" }, name), n));
    const count = () => { const on = cls ? rows.length : rows.filter((m) => !off.has(m.from)).length; n.textContent = on === rows.length ? many(on, "item") : `${on} of ${rows.length}`; };
    counts.push(count); d.addEventListener("toggle", () => { if (d.open && !d.querySelector("ul")) list(d, rows, make); }); return d;
  };
  const stay = (r) => el("li", {}, el("label", {}, el("span", { className: "name" }, el("span", { dir: "auto", title: r.path }, r.path), el("small", {}, r.why))));
  const boxes = [...groups].sort((a, b) => b[1].length - a[1].length).map(([k, r]) => box(k, r, "", item));
  if (!moves.length) {
    page("mid", el("h1", {}, "Nothing to tidy here"), el("p", { className: "soft" }, `${S.name} has no loose files that clearly belong somewhere else.`),
      left.length && box("Staying where they are", left, "stay", stay), el("div", { className: "row" }, el("button", { type: "button", className: "go", on: { click: () => act("/api/home", {}) } }, "Choose another folder")));
    return counts.forEach((f) => f());
  }
  page("", el("div", {}, el("h1", {}, "Here is the plan"), el("p", { className: "soft" }, by === "assistant" ? "Prepared by your assistant. Open a folder to check it, and untick anything that should stay." : "Sorted by kind of file. Open a folder to check it, and untick anything that should stay.")),
    el("div", { className: "plan" }, ...boxes, left.length ? box("Staying where they are", left, "stay", stay) : null),
    el("div", { className: "bar" }, el("p", { className: "zero" }, el("span", { className: "num" }, "0"), "deletions"), el("button", { type: "button", className: "plain", on: { click: () => act("/api/home", {}) } }, "Cancel"), go));
  if (boxes.length <= 4 && moves.length <= 40) boxes.forEach((d) => { d.open = true; });
  refresh(); keepPictures(moves);
}

// ---------------------------------------------------------------- the desktop's icons: only their places change
async function deskPlan() {
  const { groups, auto } = await ask("/api/desk/plan");
  if (S.phase !== "desk") return;
  const names = groups.map((g) => g.name), all = groups.flatMap((g) => g.icons).sort((a, b) => a.order - b.order), into = new Map();
  groups.forEach((g, n) => g.icons.forEach((i) => into.set(i.key, n)));
  const opened = new Set(names), holder = el("div", { className: "plan" });
  const go = el("button", { type: "button", className: "go", disabled: !all.length, on: { click: () => {
    act("/api/desk/arrange", { groups: names.map((_, n) => all.filter((i) => into.get(i.key) === n).map((i) => i.key)) });
  } } }, all.length ? `Arrange ${many(all.length, "icon")}` : "No icons to arrange");
  const row = (i) => {
    const pick = el("select", { ariaLabel: `Move ${i.name} to another group`, on: { change: () => { into.set(i.key, +pick.value); draw(i.key); } } },
      el("option", { value: "", disabled: true, selected: true, hidden: true }, "Move to…"),
      ...names.map((n, k) => (into.get(i.key) === k ? null : el("option", { value: k }, n))));
    pick.dataset.k = i.key;
    const img = el("img", { className: "thumb ico", alt: "", src: icon(i.key), loading: "lazy" });
    img.onerror = () => img.replaceWith(el("span", { className: "thumb" }, ext(i.key)));
    return el("li", {}, el("div", { className: "line" }, img, el("span", { className: "name" }, el("span", { dir: "auto", title: i.name }, i.name), el("small", {}, i.why)), pick));
  };
  // a group's list is drawn again when an icon moves in or out; the open ones stay open, focus stays on the moved icon
  function draw(moved) {
    holder.replaceChildren(...names.map((name, n) => {
      const rows = all.filter((i) => into.get(i.key) === n);
      if (!rows.length) return null;
      const d = el("details", { className: "stay", open: opened.has(name) }, el("summary", {}, el("b", {}, name), el("span", { className: "soft" }, many(rows.length, "icon"))), el("ul", { className: "files" }, ...rows.map(row)));
      d.addEventListener("toggle", () => { d.open ? opened.add(name) : opened.delete(name); });
      return d;
    }).filter(Boolean));
    if (moved) { const p = [...holder.querySelectorAll("select")].find((x) => x.dataset.k === moved); p?.closest("details")?.setAttribute("open", ""); p?.focus(); }
  }
  draw();
  page("", el("div", {}, el("h1", {}, "Here is the plan for your desktop"),
    el("p", { className: "soft" }, "Only the icons change place. No file moves. If an icon is in the wrong group, choose another one for it."),
    auto && el("p", { className: "soft" }, "Auto arrange is on, so it will be turned off: with it on, Windows would put the icons back in its own order. Putting the icons back turns it on again.")),
    holder,
    el("div", { className: "bar" }, el("p", { className: "zero" }, el("span", { className: "num" }, "0"), "files moved"), el("button", { type: "button", className: "plain", on: { click: () => act("/api/home", {}) } }, "Cancel"), go));
}
function deskDone() {
  const back = S.phase === "desk-returned", n = S.done;
  page("mid", el("h1", {}, back ? (n ? "The icons are back" : "Nothing to put back") : "Your desktop is in order"),
    el("div", { className: "facts" }, fact(n, back ? "put back" : "icons placed"), fact(0, "files moved")),
    el("p", { className: "soft" }, back ? "Each icon is where it was before." : "Files first, then launchers, games and apps. Changed your mind? One click puts every icon back."),
    el("div", { className: "row" }, el("button", { type: "button", className: "go", on: { click: () => act("/api/home", {}) } }, "Done"),
      back ? null : el("button", { type: "button", className: "plain", on: { click: () => act("/api/desk/undo", {}) } }, "Put the icons back")));
  say(S.result);
}

let spots = new Map(), queue = [], flying = 0, landed = 0, tally = new Map(), chosen = [];
const HEAP = [[0, 8, -4], [-58, 26, -13], [56, 22, 11], [-26, -8, 8], [30, -12, -9], [-96, 10, 7], [98, 14, -8]];

// Pictures are shrunk once, one at a time, to about the size they are shown at, and the original is let go.
// A camera roll of 12-megapixel photos then costs the computer little memory.
const prints = new Map(), asked = new Map(); // ready small pictures; the ones asked for
let line = Promise.resolve();
function shrink(p) {
  if (!asked.has(p)) {
    const job = line.then(async () => {
      const r = await fetch(picture(p));
      if (!r.ok) throw new Error(r.statusText);
      const big = await r.blob();
      try {
        const b = await createImageBitmap(big, { resizeWidth: 200, resizeQuality: "medium" });
        const c = new OffscreenCanvas(b.width, b.height);
        c.getContext("2d").drawImage(b, 0, 0); b.close();
        return URL.createObjectURL(await c.convertToBlob({ type: "image/webp", quality: 0.8 }));
      } catch { return URL.createObjectURL(big); } // a browser that cannot shrink shows the original
    }).then((url) => { prints.set(p, url); return url; });
    line = job.catch(() => {});
    asked.set(p, job);
  }
  return asked.get(p);
}
// A list picture is made when its row comes into view.
const inView = new IntersectionObserver((rows) => rows.forEach(({ isIntersecting, target: t }) => {
  if (!isIntersecting) return;
  inView.unobserve(t);
  shrink(t.dataset.p).then((src) => t.replaceWith(el("img", { className: "thumb", alt: "", src }))).catch(() => {});
}));
// A few of the person's own pictures, ready before they move, for the animation.
function keepPictures(moves) {
  moves.filter((x) => x.picture && x.bytes < 25e6).slice(0, 12).forEach((m) => shrink(m.from).catch(() => {}));
}
const tile = (p) => { const t = el("span", { className: "tile" }, ext(p)); if (prints.has(p)) { const i = el("img", { alt: "", src: prints.get(p) }); i.onerror = () => i.replaceWith(ext(p)); t.replaceChildren(i); } return t; };
function working() {
  const back = S.phase === "returning";
  spots = new Map(); queue = []; tally = new Map(); flying = landed = 0;
  page("", el("h1", {}, back ? "Putting everything back" : `Tidying ${S.name}`),
    el("div", { className: "stage" }, el("div", { className: "pile", id: "pile" }), el("div", { className: "targets", id: "targets" })),
    el("div", {}, el("div", { className: "track" }, el("i", { id: "fill" })),
      el("div", { className: "count" }, el("p", {}, el("span", { className: "num", id: "n" }, "0"), el("span", { id: "of" })), el("p", { id: "now", dir: "auto" }))),
    el("p", { className: "soft" }, "Each move is written down before it happens. Nothing is deleted."));
  const some = (list) => list.filter((m, i) => i % Math.max(1, Math.floor(list.length / HEAP.length)) === 0);
  const pics = some(chosen.filter((m) => prints.has(m.from))).slice(0, 4), rest = some(chosen.filter((m) => !prints.has(m.from))), sample = HEAP.map((_, i) => (i % 2 ? rest.shift() || pics.shift() : pics.shift() || rest.shift()));
  HEAP.forEach(([x, y, r], i) => { const t = sample[i] ? tile(sample[i].from) : null; if (!t) return; t.classList.add("rest"); t.style.transform = `translate(${x}px, ${y}px) rotate(${r}deg)`; $("pile").append(t); });
  [...new Set(chosen.map((m) => place(m.to)))].slice(0, 12).forEach(target);
  draw();
}
function draw() { // the count follows what has landed on screen, at most a moment behind the real work
  const total = S.total || chosen.length, left = [...$("pile").querySelectorAll(".rest")], part = total ? landed / total : 0;
  $("fill").style.transform = `scaleX(${part})`; $("n").textContent = landed.toLocaleString("en-US"); $("of").textContent = total ? ` of ${total.toLocaleString("en-US")}` : "";
  const keep = Math.ceil(left.length * (S.phase === "returning" || S.phase === "returned" ? part : 1 - part)); left.forEach((t, i) => { t.style.opacity = i < keep ? 1 : 0; });
}
function target(name) {
  if (!spots.has(name)) {
    if (spots.size >= 12) name = "Other folders";
    if (!spots.has(name)) { const f = folder("0"), d = el("div", {}, f, el("span", { className: "t", dir: "auto", title: name }, name)); $("targets").append(d); spots.set(name, d); }
  }
  return spots.get(name);
}
function fly([src, dst], back) {
  const name = place(back ? src : dst), box = target(name), num = box.querySelector("i"), key = box.querySelector(".t").textContent;
  tally.set(key, (tally.get(key) || 0) + 1); num.textContent = tally.get(key).toLocaleString("en-US"); landed++;
  if (still.matches || flying > 14) return;
  flying++; box.classList.add("open");
  const pile = $("pile"), p = pile.getBoundingClientRect(), b = box.querySelector(".folder").getBoundingClientRect();
  const t = tile(back ? dst : src), x = b.left + b.width / 2 - p.left, y = b.top + b.height * 0.35 - p.top, w = Math.random() * 2 - 1;
  const at = (a, c, r, s, o) => ({ transform: `translate(${a}px, ${c}px) rotate(${r}deg) scale(${s})`, opacity: o });
  const way = [at(w * 90, 10, w * 14, 0.5, 0), at(w * 100, 20, w * 10, 1, 1), at((w * 100 + x) / 2, Math.min(y * 0.3, 60), w * -16, 0.95, 1), at(x, y, 0, 0.45, 1)];
  pile.append(t);
  t.animate(back ? way.reverse() : way, { duration: 620, easing: "cubic-bezier(.45, 0, .3, 1)", fill: "both" }).finished.catch(() => {}).then(() => {
    t.remove(); flying--; if (![...pile.children].some((c) => c.dataset.to === key)) setTimeout(() => box.classList.remove("open"), 120);
  });
  t.dataset.to = key;
}
function progress() {
  const back = S.phase === "returning" || S.phase === "returned";
  // Two asks can cross (a click asks at once, the timer asks too): take moves only from the reply that starts
  // where the last one ended, so none is counted twice.
  if (S.from === since) { queue.push(...S.events); since += S.events.length; }
  if (!$("fill")) return;
  draw(); pump();
  return back;
}
// Empty the queue at a pace the eye can follow, about two seconds behind the real work at most.
// The timer runs only while there is something to show.
let pumping = false;
function pump() {
  if (pumping || !queue.length) return;
  pumping = true;
  (function step() {
    if (!queue.length || !$("pile")) { pumping = false; return; }
    const back = S.phase === "returning" || S.phase === "returned";
    queue.splice(0, Math.max(1, Math.ceil(queue.length / 8))).forEach((e) => { fly(e, back); $("now").textContent = base(e[0]); }); draw();
    setTimeout(step, 70);
  })();
}

function finished() {
  const ok = S.phase === "moved", undone = S.phase === "returned", total = S.done;
  const undo = el("button", { type: "button", className: ok ? "plain" : "go", on: { click: () => act("/api/undo", { folder: S.root }) } }, "Put everything back");
  const show = el("button", { type: "button", className: "plain", on: { click: () => ask("/api/show", {}).catch((e) => fail(e.message)) } }, "Open the folder");
  const again = el("button", { type: "button", className: ok || undone ? "go" : "plain", on: { click: () => act("/api/home", {}) } }, ok ? "Done" : "Choose another folder");
  page("mid", el("h1", {}, ok ? `${S.name} is tidy` : undone ? (total ? "Everything is back" : "Nothing to put back") : "Stopped early"),
    el("div", { className: "facts" }, fact(total, undone ? "put back" : "moved"), fact(0, "deleted")),
    el("p", { className: "soft" }, ok ? "Every file was counted before and after. Changed your mind? One click puts it all back, today or any other day." : undone ? "Each item is where it was before the tidy-up." : "The moves that were made are written down, so they can be put back."),
    el("div", { className: "row" }, again, show, undone ? null : undo));
  say(S.result);
}

// ---------------------------------------------------------------- keeping up with app.py
const SCREENS = { home, looking, plan, moving: working, returning: working, moved: finished, returned: finished, stopped: finished,
  "desk-looking": () => wait("Looking at your desktop", "Reading the icons and where each shortcut leads. Nothing is being changed."), desk: deskPlan,
  arranging: () => wait("Arranging the icons", "Writing down where each icon is now, then placing them."), arranged: deskDone,
  "desk-returning": () => wait("Putting the icons back", "Each icon goes back where it was."), "desk-returned": deskDone };
async function tick() {
  const d = await ask(`/api/state?since=${since}&run=${run}`);
  if (d.run !== run) { run = d.run; since = 0; }
  S = d; lost = 0;
  const busy = { moved: "moving", returned: "returning", stopped: shown.startsWith("returning") ? "returning" : "moving" }[S.phase];
  // quick jobs end before the first look: show the work, let the last files land, then the result
  if (busy && shown !== `${S.phase}${run}`) {
    if (shown !== busy + run && S.done) { const real = S.phase; S.phase = busy; working(); S.phase = real; shown = busy + run; }
    if (shown === busy + run) { progress(); if (queue.length || flying || since < S.done) return; await new Promise((r) => setTimeout(r, 450)); }
  }
  if (shown !== S.phase + run) {
    const fresh = shown !== ""; shown = S.phase + run;
    $("where").textContent = S.phase === "home" ? "" : S.root;
    await SCREENS[S.phase](); if (fresh) main.focus({ preventScroll: true });
  }
  if (S.phase === "moving" || S.phase === "returning") progress();
}
async function loop() {
  try { await tick(); } catch (e) {
    if (++lost === 3) { main.replaceChildren(el("div", { className: "page mid" }, el("h1", {}, "putback has closed"), el("p", { className: "soft" }, "Your files are safe where they are. Start putback again to go on."))); $("where").textContent = ""; return; }
  }
  // quick while files move, calm while the screen just waits for the person
  const busy = S.phase === "moving" || S.phase === "returning" || queue.length || flying;
  setTimeout(loop, busy ? 110 : 900);
}
$("brand").addEventListener("click", () => { if (!/ing$/.test(S.phase)) act("/api/home", {}); });
addEventListener("pagehide", () => fetch("/api/close", { method: "POST", headers: { "X-Putback": token }, body: "{}", keepalive: true }));
loop();
