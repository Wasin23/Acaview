"""The settings page (served at /). All data goes through /api/* with the CRON_SECRET as a bearer token."""

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Acaview · Triggers</title>
<style>
  :root { --bg:#f6f7f9; --card:#fff; --text:#1c1f24; --muted:#667085; --line:#e4e7ec; --accent:#2563eb; --ok:#16a34a; --bad:#dc2626; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#0f1115; --card:#171a21; --text:#e6e8ec; --muted:#98a2b3; --line:#2a2f3a; --accent:#60a5fa; --ok:#4ade80; --bad:#f87171; }
  }
  * { box-sizing: border-box; }
  body { margin:0; font:15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; background:var(--bg); color:var(--text); }
  main { max-width: 720px; margin: 0 auto; padding: 32px 16px 64px; }
  h1 { font-size: 22px; margin: 0 0 4px; }
  .sub { color: var(--muted); margin: 0 0 24px; }
  .card { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 16px 18px; margin-bottom: 12px; }
  .row { display:flex; gap: 14px; align-items: flex-start; }
  .row .text { flex: 1; }
  .label { font-weight: 600; }
  .desc { color: var(--muted); font-size: 14px; margin-top: 2px; }
  .param { display:flex; align-items:center; gap: 10px; margin-top: 10px; font-size: 14px; }
  .param input { width: 84px; padding: 6px 8px; border:1px solid var(--line); border-radius: 8px; background: var(--bg); color: var(--text); font: inherit; }
  .off .param { opacity: .45; }
  .switch { position: relative; width: 42px; height: 24px; flex: none; margin-top: 2px; }
  .switch input { opacity:0; width:0; height:0; }
  .slider { position:absolute; inset:0; background: var(--line); border-radius: 24px; cursor:pointer; transition: .15s; }
  .slider:before { content:""; position:absolute; width:18px; height:18px; left:3px; top:3px; background:#fff; border-radius:50%; transition:.15s; }
  .switch input:checked + .slider { background: var(--accent); }
  .switch input:checked + .slider:before { transform: translateX(18px); }
  .bar { display:flex; gap: 10px; flex-wrap: wrap; align-items:center; margin: 20px 0; }
  button { font: inherit; padding: 9px 16px; border-radius: 8px; border: 1px solid var(--line); background: var(--card); color: var(--text); cursor: pointer; }
  button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
  button:disabled { opacity: .5; cursor: default; }
  #status { font-size: 14px; color: var(--muted); }
  #status.ok { color: var(--ok); } #status.bad { color: var(--bad); }
  #login input { width: 100%; padding: 10px; border:1px solid var(--line); border-radius: 8px; background: var(--bg); color: var(--text); font: inherit; margin: 8px 0 12px; }
  #out { white-space: pre-wrap; font: 13px/1.5 ui-monospace, Consolas, monospace; }
  .hidden { display: none; }
</style>
</head>
<body>
<main>
  <h1>Alert triggers</h1>
  <p class="sub">What causes a text. Checks run hourly, 7am–9pm Eastern; each check sends at most one message with everything new.</p>

  <div id="login" class="card hidden">
    <div class="label">Access key</div>
    <div class="desc">Enter the CRON_SECRET from Vercel's environment variables. It's remembered on this device.</div>
    <input id="key" type="password" autocomplete="current-password">
    <button class="primary" onclick="saveKey()">Unlock</button>
  </div>

  <div id="app" class="hidden">
    <div id="list"></div>
    <div class="bar">
      <button class="primary" id="save" onclick="save()">Save</button>
      <button onclick="dryRun()">Check now (no texts)</button>
      <button onclick="testNotify()">Send test text</button>
      <span id="status"></span>
    </div>
    <div id="outcard" class="card hidden"><div class="label">Result</div><div id="out"></div></div>
    <p class="sub" style="margin-top:24px">Signed in on this device. <a href="#" onclick="logout();return false">Forget key</a></p>
  </div>
</main>
<script>
let triggers = {}, config = {};
const $ = id => document.getElementById(id);
const key = () => localStorage.getItem("acaview_key") || "";

async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: { "Authorization": "Bearer " + key(), "Content-Type": "application/json" } });
  const body = await r.json().catch(() => ({}));
  if (r.status === 401) { logout(); throw new Error("Wrong key"); }
  if (!r.ok) throw new Error(body.detail || body.error || ("HTTP " + r.status));
  return body;
}
function status(msg, cls = "") { const s = $("status"); s.textContent = msg; s.className = cls; }
function saveKey() { localStorage.setItem("acaview_key", $("key").value.trim()); load(); }
function logout() { localStorage.removeItem("acaview_key"); $("app").classList.add("hidden"); $("login").classList.remove("hidden"); }

async function load() {
  if (!key()) return logout();
  try {
    const d = await api("/api/settings");
    triggers = d.triggers; config = d.config;
    $("login").classList.add("hidden"); $("app").classList.remove("hidden");
    render();
  } catch (e) { $("login").classList.remove("hidden"); status(e.message, "bad"); }
}

function render() {
  const list = $("list"); list.innerHTML = "";
  for (const [k, t] of Object.entries(triggers)) {
    const c = config[k];
    const card = document.createElement("div");
    card.className = "card" + (c.enabled ? "" : " off");
    let params = "";
    for (const [p, spec] of Object.entries(t.params)) {
      params += `<label class="param"><input type="number" min="${spec.min}" max="${spec.max}" step="any"
        value="${c[p]}" data-k="${k}" data-p="${p}"> ${spec.label}</label>`;
    }
    card.innerHTML = `<div class="row">
      <label class="switch"><input type="checkbox" ${c.enabled ? "checked" : ""} data-k="${k}"><span class="slider"></span></label>
      <div class="text"><div class="label"></div><div class="desc"></div>${params}</div></div>`;
    card.querySelector(".label").textContent = t.label;
    card.querySelector(".desc").textContent = t.desc;
    card.querySelector("input[type=checkbox]").onchange = e => {
      config[k].enabled = e.target.checked; card.classList.toggle("off", !e.target.checked); status("Unsaved changes");
    };
    card.querySelectorAll("input[type=number]").forEach(inp => inp.oninput = () => {
      config[k][inp.dataset.p] = inp.value; status("Unsaved changes");
    });
    list.appendChild(card);
  }
}

async function save() {
  $("save").disabled = true;
  try { config = (await api("/api/settings", { method: "POST", body: JSON.stringify(config) })).config; render(); status("Saved", "ok"); }
  catch (e) { status(e.message, "bad"); }
  $("save").disabled = false;
}
function show(text) { $("outcard").classList.remove("hidden"); $("out").textContent = text; }
async function dryRun() {
  status("Checking Focus…");
  try {
    const r = await api("/api/check?dry_run=1&details=1");
    status("Done", "ok");
    if (r.status === "baseline") show("No saved state yet. The next real check records a baseline.");
    else show(r.events.length ? r.events.join("\n") : "Nothing new since the last check (with saved settings).");
  } catch (e) { status(e.message, "bad"); }
}
async function testNotify() {
  status("Sending…");
  try { await api("/api/test-notify", { method: "POST" }); status("Test sent", "ok"); }
  catch (e) { status(e.message, "bad"); }
}
load();
</script>
</body>
</html>
"""
