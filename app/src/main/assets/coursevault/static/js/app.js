(() => {
"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmtSize = n => n < 1024 ? n + " B" : n < 1048576 ? (n / 1024).toFixed(1) + " KB" : n < 1073741824 ? (n / 1048576).toFixed(1) + " MB" : (n / 1073741824).toFixed(2) + " GB";
const fmtDate = iso => new Date(iso).toLocaleString([], {day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit"});
const grad = m => "g" + ([...(m.code + m.name)].reduce((a, c) => a + c.charCodeAt(0), 0) % 6);
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;

async function api(url, opts = {}) {
  let r;
  try { r = await fetch(url, opts); } catch { throw new Error("Can't reach the CourseVault server. Check that it's running."); }
  const j = await r.json().catch(() => ({}));
  if (r.status === 401) { location.href = "/login"; throw new Error("Please sign in."); }
  if (!r.ok) throw new Error(j.error || "Something went wrong.");
  return j;
}
const send = (method, url, body) => api(url, {method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
let toastTimer;
function toast(msg, bad) {
  $(".toast")?.remove();
  const t = Object.assign(document.createElement("div"), {className: "toast" + (bad ? " bad" : ""), textContent: msg});
  t.setAttribute("role", "status");
  document.body.append(t);
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.remove(), 3500);
}
const guard = fn => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message, true); } };

function sheet(html, mount, onclose) {
  const b = document.createElement("div");
  b.className = "backdrop";
  b.innerHTML = `<div class="sheet" role="dialog" aria-modal="true"><i class="grab"></i>${html}</div>`;
  document.body.append(b); document.body.classList.add("lock");
  const close = () => { if (!b.isConnected) return; b.remove(); document.body.classList.remove("lock"); onclose && onclose(); };
  b.onclick = e => { if (e.target === b) close(); };
  b.querySelectorAll("[data-close]").forEach(x => x.onclick = close);
  addEventListener("keydown", function k(e) { if (e.key === "Escape") { close(); removeEventListener("keydown", k); } });
  requestAnimationFrame(() => b.classList.add("in"));
  mount && mount(b, close);
}
const ask = ({title, label, value = "", ok = "Save"}) => new Promise(res => {
  let val = null;
  sheet(`<h2>${esc(title)}</h2><form><label>${esc(label)}<input name="v" value="${esc(value)}" maxlength="150" required></label><div class="row"><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">${esc(ok)}</button></div></form>`,
    (b, close) => { const f = $("form", b); f.v.focus(); f.v.select(); f.onsubmit = e => { e.preventDefault(); val = f.v.value.trim(); close(); }; }, () => res(val));
});
const confirmBox = (title, msg, ok = "Delete") => new Promise(res => {
  let v = false;
  sheet(`<h2>${esc(title)}</h2><p class="muted">${esc(msg)}</p><div class="row"><button class="btn" data-close>Cancel</button><button class="btn danger solid" id="yes">${esc(ok)}</button></div>`,
    (b, close) => { $("#yes", b).onclick = () => { v = true; close(); }; }, () => res(v));
});

const LABEL = {pdf: "PDF", img: "IMG", xls: "XLS", doc: "DOC", zip: "ZIP", file: "FILE"};
function kind(f) {
  const e = f.name.split(".").pop().toLowerCase();
  if (e === "pdf") return "pdf";
  if (["png", "jpg", "jpeg", "webp", "gif", "bmp", "svg", "heic"].includes(e)) return "img";
  if (["xls", "xlsx", "csv", "ods", "tsv"].includes(e)) return "xls";
  if (["doc", "docx", "odt", "rtf", "txt", "md", "ppt", "pptx"].includes(e)) return "doc";
  if (["zip", "rar", "7z", "tar", "gz"].includes(e)) return "zip";
  return "file";
}
const icon = f => { const k = kind(f); return `<div class="ficon k-${k}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 2h8l5 5v15H6z"/><path d="M14 2v5h5"/></svg>${LABEL[k]}</div>`; };
const viewable = f => /^(image\/(png|jpe?g|webp|gif)|application\/pdf)$/.test(f.mime);

/* ---------------- Home ---------------- */
async function home() {
  const grid = $("#grid"), q = $("#q");
  let mods = [];
  const card = m => `<a class="card" href="/module/${m.id}"><div class="cover ${m.cover_url ? "" : grad(m)}">${m.cover_url ? `<img src="${m.cover_url}" alt="" loading="lazy">` : ""}<span class="shade"></span><span class="chip">${esc(m.code || "Module")}</span><span class="count">${plural(m.files.length, "file")}</span><h2>${esc(m.name)}</h2></div><p class="pills">${m.folders.slice(0, 4).map(f => `<span>${esc(f.name)}</span>`).join("")}${m.folders.length > 4 ? `<span>+${m.folders.length - 4}</span>` : ""}</p></a>`;
  function render() {
    const t = q.value.trim().toLowerCase(), has = s => s.toLowerCase().includes(t);
    const list = mods.filter(m => !t || has(m.name + " " + m.code) || m.folders.some(f => has(f.name)) || m.files.some(f => has(f.name)));
    $("#count").textContent = plural(mods.length, "module");
    grid.innerHTML = list.map(card).join("") || (mods.length
      ? `<p class="empty">No modules match “${esc(q.value)}”.</p>`
      : `<div class="empty"><p>No modules yet. Add one to start filing notes, timetables and past papers.</p><button class="btn primary" id="emptyAdd">Add your first module</button></div>`);
    const hits = t ? mods.flatMap(m => m.files.filter(f => has(f.name)).map(f => ({m, f}))).slice(0, 40) : [];
    $("#hits").innerHTML = hits.length ? `<h3>Matching files</h3><ul class="files">${hits.map(({m, f}) => `<li><a class="file" href="/module/${m.id}?folder=${f.folder}&file=${f.id}">${icon(f)}<div class="fmeta"><span class="fname">${esc(f.name)}</span><span class="muted">${esc(m.code || m.name)} • ${esc(m.folders.find(x => x.slug === f.folder)?.name || "")}</span></div></a></li>`).join("")}</ul>` : "";
  }
  const add = () => sheet(`<h2>Add module</h2><form><label>Module name<input name="name" placeholder="Structural Mechanics" maxlength="80" required></label><label>Module code<input name="code" placeholder="ENGM2201" maxlength="20" autocapitalize="characters"></label><label class="pick">Cover image (optional)<input type="file" name="cover" accept="image/*"><img id="prev" hidden alt="Cover preview"></label><div class="row"><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Add module</button></div></form>`,
    (b, close) => {
      const f = $("form", b), prev = $("#prev", b);
      f.cover.onchange = () => { const x = f.cover.files[0]; prev.hidden = !x; if (x) prev.src = URL.createObjectURL(x); };
      f.onsubmit = guard(async e => {
        e.preventDefault();
        const btn = $(".primary", f); btn.disabled = true;
        const fd = new FormData(f); if (!f.cover.files[0]) fd.delete("cover");
        try { mods.unshift(await api("/api/modules", {method: "POST", body: fd})); close(); render(); toast("Module added"); }
        catch (x) { btn.disabled = false; throw x; }
      });
    });
  $("#addModule").onclick = add;
  grid.onclick = e => { if (e.target.id === "emptyAdd") add(); };
  q.oninput = render;
  account();
  mods = await api("/api/modules").catch(e => { toast(e.message, true); return []; });
  render();
  watch(async () => { mods = await api("/api/modules"); render(); });
}

const QUOTES = {
  morning: ["A small step this morning still counts as progress.", "Start with the hardest topic while your mind is fresh.", "Today's effort is tomorrow's distinction.", "You don't have to finish everything. Just begin.", "Focus on one module at a time and the semester takes care of itself."],
  afternoon: ["Halfway through the day. Keep the momentum going.", "Consistency beats cramming every time.", "One more page, one more problem. That's how mastery is built.", "Take a short break, then get back to it. You've got this.", "Discipline is doing it even when the motivation dips."],
  evening: ["Review what you learned today. It's the best way to keep it.", "Be proud of what you did today, and plan tomorrow's first step.", "Rest is part of studying. Finish strong, then recharge.", "Every evening of effort adds up to a result you'll be glad of.", "Tidy your notes tonight so tomorrow starts easy."],
  late: ["Late nights are fine. Sleep is what locks the learning in.", "Wrap up, save your work, and get some rest. You've earned it.", "Almost there. Finish one thing, then call it a night.", "Your future self will thank you for sleeping, too."],
  welcome: ["Your vault is ready. Add your first module to get started.", "Welcome aboard. Every great degree starts with one organised folder.", "Let's get organised. Notes, past papers and assignments, all in one place."],
  back: ["Welcome back. Pick up where you left off, one step at a time.", "Good to see you again. Let's make today count.", "Time away doesn't undo your progress. Let's get going again."]
};
function greet(me) {
  const now = new Date(), h = now.getHours();
  const period = h >= 5 && h < 12 ? "morning" : h >= 12 && h < 18 ? "afternoon" : "evening";
  const away = me.prev && Date.now() / 1000 - me.prev > 7 * 86400;
  const pool = me.logins <= 1 ? QUOTES.welcome : away ? QUOTES.back : (h >= 22 || h < 5) ? QUOTES.late : QUOTES[period];
  const day = Math.floor((now - new Date(now.getFullYear(), 0, 0)) / 864e5);
  const first = (me.name || me.email.split("@")[0]).trim().split(/\s+/)[0] || "there";
  $("#greet").innerHTML = `<h2>Good ${period}, ${esc(first[0].toUpperCase() + first.slice(1))}</h2><p>${esc(pool[(me.logins * 7 + day) % pool.length])}</p>`;
}
// Live sync: other devices on the same account see changes within a few seconds.
function watch(reload) {
  let last = null;
  setInterval(async () => {
    if (document.hidden) return;
    try { const {rev} = await api("/api/rev"); if (last !== null && rev !== last) await reload(); last = rev; } catch {}
  }, 5000);
}

async function account() {
  const msg = new URLSearchParams(location.search).get("error"); if (msg) toast(msg, true);
  const me = await api("/api/me").catch(() => null); if (!me) return;
  const btn = $("#acct"); btn.textContent = (me.name || me.email)[0].toUpperCase(); btn.hidden = false; greet(me);
  btn.onclick = () => sheet(`<h2>${esc(me.name)}</h2><p class="muted">${esc(me.email)}</p><div class="stack">${me.drive ? `<button class="btn primary" id="bk">Back up to Google Drive</button><button class="btn" id="rs">Restore from Google Drive</button><button class="btn" id="au">Auto-backup: ${me.auto ? "On" : "Off"}</button><p class="muted">${me.backup_at ? "Last backup: " + fmtDate(new Date(me.backup_at * 1000).toISOString()) : "No backup yet."}</p>` : me.google ? `<a class="btn primary" href="/auth/google?link=1">Connect Google Drive</a>` : `<p class="muted">Google sign-in and Drive backup aren't available on this device yet.</p>`}<button class="btn danger" id="out">Sign out</button><button class="btn" data-close>Close</button></div>`, (b, close) => {
    const bk = $("#bk", b), rs = $("#rs", b);
    if (bk) bk.onclick = guard(async () => {
      bk.disabled = true; bk.textContent = "Backing up…";
      try { await send("POST", "/api/drive/backup"); close(); toast("Backed up to Google Drive"); }
      finally { bk.disabled = false; bk.textContent = "Back up to Google Drive"; }
    });
    if (rs) rs.onclick = guard(async () => {
      close();
      if (!await confirmBox("Restore from Google Drive?", "This replaces all modules and files on this phone with your latest Drive backup.", "Restore")) return;
      await send("POST", "/api/drive/restore"); toast("Restored from Google Drive"); setTimeout(() => location.reload(), 700);
    });
    const au = $("#au", b);
    if (au) au.onclick = guard(async () => { me.auto = (await send("POST", "/api/drive/auto", {on: !me.auto})).auto; au.textContent = "Auto-backup: " + (me.auto ? "On" : "Off"); });
    $("#out", b).onclick = guard(async () => { await send("POST", "/api/auth/logout"); await window.caches?.delete("coursevault-v4"); location.href = "/login"; });
  });
}

/* ---------------- Module ---------------- */
async function modulePage() {
  const id = document.body.dataset.id, base = `/api/modules/${id}`, params = new URLSearchParams(location.search);
  let m, cur = params.get("folder"), jump = params.get("file");
  const load = async () => { m = await api(base); if (!m.folders.some(f => f.slug === cur)) cur = m.folders[0]?.slug; paint(); };

  function paint() {
    document.title = `${m.code || m.name} · CourseVault`;
    const hero = $("#hero");
    hero.className = "hero " + (m.cover_url ? "" : grad(m));
    $("img", hero)?.remove();
    if (m.cover_url) hero.prepend(Object.assign(document.createElement("img"), {src: m.cover_url, alt: ""}));
    $("#code").textContent = m.code || "Module"; $("#name").textContent = m.name;
    $("#tabs").innerHTML = m.folders.map(f => `<button class="tab${f.slug === cur ? " on" : ""}" data-s="${f.slug}">${esc(f.name)}<small>${m.files.filter(x => x.folder === f.slug).length}</small></button>`).join("") + `<button class="tab add" id="addFolder">+ Add Folder</button>`;
    $(".tab.on")?.scrollIntoView({inline: "center", block: "nearest"});
    const folder = m.folders.find(f => f.slug === cur);
    $("#dropTitle").textContent = `Upload Files to ${folder.name}`;
    const files = m.files.filter(f => f.folder === cur).sort((a, b) => b.uploaded.localeCompare(a.uploaded));
    $("#files").innerHTML = files.map(f => `<li class="file" id="f-${f.id}">${icon(f)}<div class="fmeta"><span class="fname">${esc(f.name)}</span><span class="muted">${fmtSize(f.size)} • ${fmtDate(f.uploaded)}</span></div><div class="acts">${viewable(f) ? `<a class="btn primary" href="${f.url}" target="_blank" rel="noopener">Open</a>` : `<a class="btn primary" href="${f.url}" download>Download</a>`}<button class="btn" data-a="ren" data-f="${f.id}">Rename</button><button class="btn danger" data-a="del" data-f="${f.id}">Delete</button></div></li>`).join("")
      || `<li class="empty">No files in ${esc(folder.name)} yet. Upload your first file above.</li>`;
    if (jump) { const el = $("#f-" + jump); jump = null; el?.scrollIntoView({block: "center"}); el?.classList.add("flash"); }
  }

  $("#tabs").onclick = guard(async e => {
    const t = e.target.closest(".tab"); if (!t) return;
    if (t.id === "addFolder") {
      const name = await ask({title: "Add folder", label: "Folder name", ok: "Add folder"});
      if (!name) return;
      cur = (await send("POST", base + "/folders", {name})).slug; await load(); toast("Folder added");
    } else { cur = t.dataset.s; history.replaceState(null, "", "?folder=" + cur); paint(); }
  });
  $("#files").onclick = guard(async e => {
    const b = e.target.closest("[data-a]"); if (!b) return;
    const f = m.files.find(x => x.id === b.dataset.f);
    if (b.dataset.a === "ren") {
      const name = await ask({title: "Rename file", label: "File name", value: f.name});
      if (name && name !== f.name) { await send("PATCH", `${base}/files/${f.id}`, {name}); await load(); toast("File renamed"); }
    } else if (await confirmBox("Delete this file?", `“${f.name}” will be permanently removed.`)) {
      await api(`${base}/files/${f.id}`, {method: "DELETE"}); await load(); toast("File deleted");
    }
  });

  $("#coverInput").onchange = guard(async e => {
    const fd = new FormData(); fd.append("cover", e.target.files[0]); e.target.value = "";
    m = await api(base + "/cover", {method: "POST", body: fd}); paint(); toast("Cover updated");
  });
  $("#menu").onclick = () => sheet(`<h2>${esc(m.name)}</h2><div class="stack"><button class="btn" id="edit">Edit name and code</button><button class="btn danger" id="rm">Delete module</button><button class="btn" data-close>Close</button></div>`, (b, close) => {
    $("#edit", b).onclick = () => { close(); sheet(`<h2>Edit module</h2><form><label>Module name<input name="name" value="${esc(m.name)}" maxlength="80" required></label><label>Module code<input name="code" value="${esc(m.code)}" maxlength="20" autocapitalize="characters"></label><div class="row"><button type="button" class="btn" data-close>Cancel</button><button class="btn primary">Save changes</button></div></form>`,
      (b2, c2) => { const f = $("form", b2); f.onsubmit = guard(async e => { e.preventDefault(); m = await send("PATCH", base, {name: f.name.value, code: f.code.value}); c2(); paint(); toast("Module updated"); }); }); };
    $("#rm", b).onclick = guard(async () => {
      close();
      if (await confirmBox("Delete this module?", `${m.code || m.name} and its ${plural(m.files.length, "file")} will be permanently removed.`, "Delete module")) { await api(base, {method: "DELETE"}); location.href = "/"; }
    });
  });

  // uploads (XHR for progress)
  const picker = $("#picker"), drop = $("#drop"), bar = $("#progress");
  function upload(list) {
    const n = list.length, slug = cur; if (!n) return;
    const fd = new FormData(); [...list].forEach(f => fd.append("files", f));
    bar.hidden = false; $("i", bar).style.width = "0";
    const x = new XMLHttpRequest();
    x.open("POST", `${base}/folders/${slug}/files`);
    x.upload.onprogress = e => { if (e.lengthComputable) $("i", bar).style.width = (e.loaded / e.total * 100) + "%"; };
    x.onload = guard(async () => {
      bar.hidden = true;
      if (x.status >= 300) throw new Error(JSON.parse(x.responseText || "{}").error || "Upload failed.");
      await load(); toast(`${plural(n, "file")} uploaded`);
    });
    x.onerror = () => { bar.hidden = true; toast("Upload failed. Check the server connection.", true); };
    x.send(fd); picker.value = "";
  }
  picker.onchange = () => upload(picker.files);
  ["dragenter", "dragover"].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", e => upload(e.dataTransfer.files));

  await load().catch(e => toast(e.message, true));
  watch(load);
}

(document.body.dataset.page === "home" ? home : modulePage)();
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
})();
