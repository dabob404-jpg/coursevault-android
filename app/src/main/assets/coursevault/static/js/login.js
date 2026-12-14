(() => {
"use strict";
const $ = s => document.querySelector(s), f = $("#af"), msg = $("#msg"), params = new URLSearchParams(location.search);
const MODES = {login: {btn: "Log in", pw: 1, em: 1}, signup: {btn: "Create account", pw: 1, em: 1, nm: 1}, forgot: {btn: "Send reset link", em: 1}, reset: {btn: "Set new password", pw: 1}};
let mode = "login", noGoogle = false;
const say = (t, bad = true) => { msg.textContent = t; msg.className = "msg " + (bad ? "bad" : "ok"); };
function setMode(m) {
  mode = m; const c = MODES[m], tabs = m === "login" || m === "signup";
  document.querySelectorAll(".seg button").forEach(b => b.classList.toggle("on", b.dataset.m === m));
  $("#seg").hidden = !tabs; $("#gbtn").hidden = $("#or").hidden = !tabs || noGoogle;
  $("#nameRow").hidden = !c.nm; $("#emailRow").hidden = !c.em; $("#passRow").hidden = !c.pw;
  f.email.required = !!c.em; f.password.required = !!c.pw;
  $("#forgot").hidden = m !== "login"; $("#back").hidden = tabs;
  $("#go").textContent = c.btn;
  f.password.autocomplete = m === "login" ? "current-password" : "new-password";
  say("");
}
document.querySelectorAll(".seg button").forEach(b => b.onclick = () => setMode(b.dataset.m));
$("#forgot").onclick = () => setMode("forgot");
$("#back").onclick = () => setMode("login");
f.onsubmit = async ev => {
  ev.preventDefault(); $("#go").disabled = true; say("");
  try {
    const body = {name: f.name.value, email: f.email.value, password: f.password.value, token: params.get("token")};
    const r = await fetch("/api/auth/" + mode, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || "Something went wrong.");
    if (mode === "signup" && j.verify) { setMode("login"); say(j.message, false); }
    else if (mode === "forgot") { say(j.message, false); if (j.link) setTimeout(() => location.href = j.link, 1500); }
    else if (mode === "reset") { history.replaceState(null, "", "/login"); setMode("login"); say("Password updated. Log in with your new password.", false); }
    else location.href = "/";
  } catch (x) { say(x.message === "Failed to fetch" ? "Can't reach the CourseVault server." : x.message); }
  finally { $("#go").disabled = false; }
};
fetch("/api/auth/config").then(r => r.json()).then(c => { if (c.apk) { noGoogle = true; $("#gbtn").hidden = $("#or").hidden = true; } }).catch(() => {});
setMode(location.pathname === "/reset" && params.get("token") ? "reset" : "login");
if (params.get("error")) say(params.get("error"));
if (params.get("ok")) say(params.get("ok"), false);
})();
