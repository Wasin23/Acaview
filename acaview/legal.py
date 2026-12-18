"""Public SMS opt-in, privacy and terms pages (what carriers/Twilio review for toll-free verification)."""
import html
import os

PROGRAM = "Acaview Grade Alerts"


def _contact():
    email = os.environ.get("CONTACT_EMAIL", "").strip()
    return (f'email <a href="mailto:{html.escape(email)}">{html.escape(email)}</a> or ' if email else "") + \
        "reply HELP to any message"


_STYLE = """
<style>
  :root { --bg:#f6f7f9; --card:#fff; --text:#1c1f24; --muted:#667085; --line:#e4e7ec; --accent:#2563eb; --ok:#16a34a; --bad:#dc2626; }
  @media (prefers-color-scheme: dark) { :root { --bg:#0f1115; --card:#171a21; --text:#e6e8ec; --muted:#98a2b3; --line:#2a2f3a; --accent:#60a5fa; --ok:#4ade80; --bad:#f87171; } }
  * { box-sizing:border-box; } body { margin:0; font:16px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif; background:var(--bg); color:var(--text); }
  main { max-width:640px; margin:0 auto; padding:40px 18px 64px; } h1 { font-size:26px; margin:0 0 6px; line-height:1.25; } h2 { font-size:18px; margin:28px 0 6px; }
  .sub { color:var(--muted); margin:0 0 24px; } .card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:20px; }
  label { display:block; font-weight:600; margin-bottom:6px; } input[type=tel] { width:100%; padding:11px 12px; font:inherit; border:1px solid var(--line); border-radius:8px; background:var(--bg); color:var(--text); }
  .check { display:flex; gap:10px; align-items:flex-start; margin:16px 0; font-weight:400; font-size:14px; } .check input { margin-top:4px; width:18px; height:18px; flex:none; }
  button { font:inherit; font-weight:600; padding:11px 20px; border-radius:8px; border:0; background:var(--accent); color:#fff; cursor:pointer; } button:disabled { opacity:.5; }
  .fine { font-size:13px; color:var(--muted); } #msg { margin-top:12px; font-size:14px; } #msg.ok { color:var(--ok); } #msg.bad { color:var(--bad); }
  ul { padding-left:20px; } a { color:var(--accent); } footer { margin-top:36px; font-size:13px; color:var(--muted); }
</style>"""


def _page(title, body):
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title} · {PROGRAM}</title>{_STYLE}</head>
<body><main>{body}
<footer><a href="/optin">Sign up</a> · <a href="/privacy">Privacy Policy</a> · <a href="/terms">SMS Terms</a></footer>
</main></body></html>"""


def optin_html():
    return _page("Sign up for text alerts", f"""
<h1>{PROGRAM}</h1>
<p class="sub">Text message alerts for a parent or guardian about their own student's grades and attendance.</p>
<div class="card">
  <form id="f">
    <label for="phone">Mobile number</label>
    <input id="phone" name="phone" type="tel" placeholder="(555) 555-1234" autocomplete="tel" required>
    <label class="check"><input id="consent" type="checkbox" required>
      <span>I agree to receive recurring automated text messages from {PROGRAM} at this number about my
      student's grades, missing assignments and attendance. Consent is not a condition of any purchase.
      Message frequency varies (up to about 15 per day, usually a few per week). Msg &amp; data rates may apply.
      Reply STOP to unsubscribe, HELP for help. See the <a href="/terms">SMS Terms</a> and
      <a href="/privacy">Privacy Policy</a>.</span></label>
    <button id="go" type="submit">Sign up for alerts</button>
    <div id="msg"></div>
  </form>
</div>
<h2>What you'll receive</h2>
<ul>
  <li>Alerts when an assignment is marked missing or goes past due without a score</li>
  <li>Alerts for low scores and drops in class grades</li>
  <li>Alerts for new absences or tardies</li>
</ul>
<p class="fine">Example: <i>"Alex: 1 new alert / English 2: MISSING "Unit 3 Essay" (due Fri, 18 Dec)"</i></p>
<p class="fine">Mobile numbers and opt-in information are never sold, rented or shared with third parties or
affiliates for marketing purposes.</p>
<script>
document.getElementById("f").onsubmit = async (e) => {{
  e.preventDefault();
  const msg = document.getElementById("msg"), btn = document.getElementById("go");
  btn.disabled = true; msg.className = ""; msg.textContent = "Submitting...";
  try {{
    const r = await fetch("/api/optin", {{ method: "POST", headers: {{ "Content-Type": "application/json" }},
      body: JSON.stringify({{ phone: document.getElementById("phone").value,
                             consent: document.getElementById("consent").checked }}) }});
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "Something went wrong");
    msg.className = "ok"; msg.textContent = "You're signed up. Reply STOP at any time to unsubscribe.";
  }} catch (err) {{ msg.className = "bad"; msg.textContent = err.message; btn.disabled = false; }}
}};
</script>""")


def verify_html(token: str):
    t = html.escape(token)
    return _page("Confirm text alerts", f"""
<h1>Confirm text alerts</h1>
<p class="sub">Tap Confirm to start receiving {PROGRAM} about your student's grades, missing work and attendance.</p>
<div class="card">
  <p class="fine" style="margin-top:0">By confirming you agree to receive recurring automated texts at the number this
  link was sent to. Message frequency depends on the schedule you chose. Msg &amp; data rates may apply.
  Reply STOP to unsubscribe, HELP for help. See the <a href="/terms">SMS Terms</a> and <a href="/privacy">Privacy Policy</a>.</p>
  <button id="go">Confirm</button>
  <div id="msg"></div>
</div>
<script>
document.getElementById("go").onclick = async () => {{
  const msg = document.getElementById("msg"), btn = document.getElementById("go");
  btn.disabled = true; msg.className = ""; msg.textContent = "Confirming...";
  try {{
    const r = await fetch("/api/verify", {{ method: "POST", headers: {{ "Content-Type": "application/json" }},
                                          body: JSON.stringify({{ token: "{t}" }}) }});
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "Something went wrong");
    msg.className = "ok"; msg.textContent = "Confirmed. You're subscribed: " + d.schedule + ". Reply STOP to any text to unsubscribe.";
    btn.remove();
  }} catch (err) {{ msg.className = "bad"; msg.textContent = err.message; btn.disabled = false; }}
}};
</script>""")


def privacy_html():
    return _page("Privacy Policy", f"""
<h1>Privacy Policy</h1>
<p class="sub">{PROGRAM}</p>
<h2>What we collect</h2>
<p>The mobile number you sign up with, the time you consented, and the student grade and attendance
information needed to send alerts, read from the school portal with the parent's own login.</p>
<h2>How we use it</h2>
<p>Only to send the text alerts you signed up for. Nothing else.</p>
<h2>Sharing</h2>
<p>We do not sell, rent or share your mobile number or opt-in information with third parties or affiliates
for marketing or promotional purposes. Text messaging originator opt-in data and consent will not be shared
with any third parties. Messages are delivered through our SMS provider (Twilio) solely to send the alerts.</p>
<h2>Opting out and deletion</h2>
<p>Reply STOP to any message to stop all texts. To have your information deleted, {_contact()}.</p>
""")


def terms_html():
    return _page("SMS Terms", f"""
<h1>SMS Terms</h1>
<p class="sub">{PROGRAM}</p>
<ul>
  <li><b>Program:</b> automated alerts to a parent or guardian about their own student's grades, missing
      assignments and attendance.</li>
  <li><b>Frequency:</b> varies; at most one message per hour between 7am and 9pm Eastern, usually a few per week.</li>
  <li><b>Cost:</b> free from us. Message and data rates may apply from your carrier.</li>
  <li><b>Opt out:</b> reply <b>STOP</b> at any time. You'll get one confirmation and no further messages.</li>
  <li><b>Help:</b> reply <b>HELP</b>, or {_contact()}.</li>
  <li>Carriers are not liable for delayed or undelivered messages.</li>
  <li>Privacy: see our <a href="/privacy">Privacy Policy</a>.</li>
</ul>
""")
