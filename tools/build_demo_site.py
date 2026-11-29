"""Generates the fictional demo portal in two versions:

  demo-site/        "today's" site (the live site the learner uses)
  demo-site/2022/   the old 2022 layout the tutorial video was recorded on

The differences between them are the drift Saksham has to detect:
  * "Login Here" button  -> "Login"                                   (moved / renamed)
  * "Filing of Income Tax Return" -> "File Income Tax Return"         (moved / renamed)
  * "Let's Get Started" screen                                        (removed: skip ahead)
  * status page button "Proceed" -> "Continue"                        (moved / renamed)
  * "ITR Form Name" dropdown -> first choose "I know which ITR form"  (removed: do this instead)
  * "Preview and Submit Return" -> "Proceed to Validation"            (moved / renamed)

Run:  python tools/build_demo_site.py
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "demo-site"

DISCLAIMER = "Fictional demo portal for testing Saksham. Not a real government website."


def page(title: str, body: str, *, old: bool, logged_in: bool, asset_prefix: str, menu: str = "") -> str:
    brand = "TaxEase Portal" + (" (2022)" if old else "")
    if logged_in:
        nav = f"""<nav>
      <a href="dashboard.html">Dashboard</a>
      {menu}
      <a href="#">Services</a>
      <a href="#">Help</a>
    </nav>
    <div class="actions"><a class="btn ghost" href="index.html">Logout</a></div>"""
    else:
        login_label = "Login Here" if old else "Login"
        nav = f"""<nav><a href="index.html">Home</a><a href="#">Downloads</a><a href="#">Help</a></nav>
    <div class="actions"><a class="btn ghost" href="#">Register</a><a class="btn primary" id="login-btn" href="login.html">{login_label}</a></div>"""
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title} | {brand}</title>
  <link rel="stylesheet" href="{asset_prefix}assets/site.css" />
</head>
<body class="{'old' if old else ''}">
  <header class="top">
    <div class="brand">{brand}<small>{DISCLAIMER}</small></div>
    {nav}
  </header>
  <main>
{body}
  </main>
  <footer>{DISCLAIMER}</footer>
  <script src="{asset_prefix}assets/site.js"></script>
</body>
</html>
"""


def efile_menu(old: bool) -> str:
    label = "Filing of Income Tax Return" if old else "File Income Tax Return"
    return f"""<div class="menu">
        <button type="button" data-toggle-menu id="efile-menu">e-File</button>
        <div class="dropdown" role="menu">
          <button type="button" role="menuitem" data-toggle-sub="itr-sub">Income Tax Returns</button>
          <div class="submenu" id="itr-sub">
            <a role="menuitem" href="file-itr.html">{label}</a>
            <a role="menuitem" href="#">View Filed Returns</a>
          </div>
          <button type="button" role="menuitem">Income Tax Forms</button>
          <button type="button" role="menuitem">Pay Tax</button>
        </div>
      </div>"""


def bar(active: int, old: bool) -> str:
    names = ["Assessment Year", "Status", "ITR Type", "Reason", "Summary", "Verify"]
    if old:
        names.insert(1, "Start")
    return '<div class="steps-bar">' + "".join(
        f'<span class="{"on" if i == active else ""}">{n}</span>' for i, n in enumerate(names)) + "</div>"


def build(old: bool) -> dict[str, str]:
    p = "../" if old else ""
    pages: dict[str, str] = {}
    pages["index.html"] = page("Home", f"""    <section class="hero">
      <h1>File your income tax return online</h1>
      <p>Login with your PAN / User ID to file returns, pay tax and track refunds.</p>
    </section>
    <div class="card"><h2>Quick links</h2><p class="muted">e-Pay Tax &middot; Know your refund status &middot; Verify return</p></div>""",
                               old=old, logged_in=False, asset_prefix=p)
    pages["login.html"] = page("Login", f"""    <div class="card">
      <h1>Login</h1>
      <label class="field" for="userid">{'Enter PAN / User ID' if old else 'PAN / Aadhaar / Other User ID'}</label>
      <input type="text" id="userid" name="userid" placeholder="{'PAN' if old else 'Enter your User ID'}" autocomplete="off" />
      <div class="row-end"><button class="btn blue" data-next="login-password.html" data-require="#userid">Continue</button></div>
    </div>""", old=old, logged_in=False, asset_prefix=p)
    pages["login-password.html"] = page("Login", f"""    <div class="card">
      <h1>Enter your password</h1>
      <label class="check"><input type="checkbox" id="secure-msg" /> Please confirm your secure access message</label>
      <label class="field" for="password">Password</label>
      <input type="password" id="password" name="password" placeholder="Password" autocomplete="off" />
      <div class="row-end"><button class="btn blue" data-next="dashboard.html" data-require="#secure-msg,#password">Continue</button></div>
    </div>""", old=old, logged_in=False, asset_prefix=p)
    pages["dashboard.html"] = page("Dashboard", f"""    <div class="card">
      <h1>Welcome back</h1>
      <p class="muted">Use the <strong>e-File</strong> menu to file your income tax return.</p>
    </div>
    <div class="card"><h2>Your returns</h2><p class="muted">No returns filed for the current year.</p></div>""",
                                   old=old, logged_in=True, asset_prefix=p, menu=efile_menu(old))
    after_ay = "start.html" if old else "itr-status.html"
    pages["file-itr.html"] = page("File Income Tax Return", f"""    <div class="card">
      {bar(0, old)}
      <h1>File Income Tax Return</h1>
      <label class="field" for="ay">Select Assessment Year</label>
      <select id="ay" name="ay"><option value="">Select</option><option>AY 2025-26</option><option>AY 2024-25</option><option>AY 2023-24</option></select>
      <label class="field">Select Mode of Filing</label>
      <div class="radio-row">
        <label><input type="radio" name="mode" value="online" /> Online</label>
        <label><input type="radio" name="mode" value="offline" /> Offline</label>
      </div>
      <div class="row-end"><button class="btn blue" data-next="{after_ay}" data-require="#ay,[name=mode]">Continue</button></div>
    </div>""", old=old, logged_in=True, asset_prefix=p, menu=efile_menu(old))
    if old:
        pages["start.html"] = page("Get Started", f"""    <div class="card">
      {bar(1, old)}
      <h1>Start new filing</h1>
      <p class="muted">Keep your Form 16, bank details and investment proofs ready.</p>
      <div class="row-end"><button class="btn blue" data-next="itr-status.html">Let's Get Started</button></div>
    </div>""", old=old, logged_in=True, asset_prefix=p, menu=efile_menu(old))
    status_btn = "Proceed" if old else "Continue"
    pages["itr-status.html"] = page("Select Status", f"""    <div class="card">
      {bar(2 if old else 1, old)}
      <h1>Select status applicable to you</h1>
      <div class="radio-row">
        <label><input type="radio" name="status" value="individual" /> Individual</label>
        <label><input type="radio" name="status" value="huf" /> HUF</label>
        <label><input type="radio" name="status" value="others" /> Others</label>
      </div>
      <div class="row-end"><button class="btn blue" data-next="itr-type.html" data-require="[name=status]">{status_btn}</button></div>
    </div>""", old=old, logged_in=True, asset_prefix=p, menu=efile_menu(old))
    if old:
        itr_body = f"""    <div class="card">
      {bar(3, old)}
      <h1>Select ITR Form</h1>
      <label class="field" for="itr-form">ITR Form Name</label>
      <select id="itr-form" name="itr-form"><option value="">Select</option><option>ITR-1</option><option>ITR-2</option><option>ITR-3</option><option>ITR-4</option></select>
      <div class="row-end"><button class="btn blue" data-next="reason.html" data-require="#itr-form">Proceed with ITR-1</button></div>
    </div>"""
    else:
        itr_body = f"""    <div class="card">
      {bar(2, old)}
      <h1>Select ITR Type</h1>
      <div class="choice-grid">
        <button type="button" class="choice"><strong>Help me decide which ITR Form to file</strong><span class="muted">Answer a few questions</span></button>
        <button type="button" class="choice" data-reveal="itr-pick"><strong>I know which ITR form I need to file</strong><span class="muted">Pick it from the list</span></button>
      </div>
      <div id="itr-pick" style="display:none">
        <label class="field" for="itr-select">Select ITR</label>
        <select id="itr-select" name="itr-select"><option value="">Select</option><option>ITR-1</option><option>ITR-2</option><option>ITR-3</option><option>ITR-4</option></select>
        <div class="row-end"><button class="btn blue" data-next="reason.html" data-require="#itr-select">Proceed with ITR-1</button></div>
      </div>
    </div>"""
    pages["itr-type.html"] = page("ITR Type", itr_body, old=old, logged_in=True, asset_prefix=p, menu=efile_menu(old))
    pages["reason.html"] = page("Reason for filing", f"""    <div class="card">
      {bar(4 if old else 3, old)}
      <h1>Reason for filing ITR</h1>
      <div class="radio-row" style="flex-direction:column">
        <label><input type="radio" name="reason" value="taxable" /> Taxable income is more than basic exemption limit</label>
        <label><input type="radio" name="reason" value="7th" /> Filing as per seventh proviso to section 139(1)</label>
        <label><input type="radio" name="reason" value="other" /> Others</label>
      </div>
      <div class="row-end"><button class="btn blue" data-next="summary.html" data-require="[name=reason]">Continue</button></div>
    </div>""", old=old, logged_in=True, asset_prefix=p, menu=efile_menu(old))
    sub_btn = "Preview and Submit Return" if old else "Proceed to Validation"
    pages["summary.html"] = page("Return summary", f"""    <div class="card">
      {bar(5 if old else 4, old)}
      <h1>Return summary</h1>
      <p class="muted">Personal information &middot; Gross total income &middot; Deductions &middot; Tax paid (pre-filled, demo values)</p>
      <div class="row-end"><button class="btn blue" data-next="verify.html">{sub_btn}</button></div>
    </div>""", old=old, logged_in=True, asset_prefix=p, menu=efile_menu(old))
    pages["verify.html"] = page("Verify", f"""    <div class="card">
      {bar(6 if old else 5, old)}
      <h1>Complete your verification</h1>
      <div class="radio-row" style="flex-direction:column">
        <label><input type="radio" name="verify" value="now" /> e-Verify now</label>
        <label><input type="radio" name="verify" value="later" /> e-Verify later</label>
      </div>
      <div class="row-end"><button class="btn blue" data-next="done.html" data-require="[name=verify]">Continue</button></div>
    </div>""", old=old, logged_in=True, asset_prefix=p, menu=efile_menu(old))
    pages["done.html"] = page("Done", """    <div class="card">
      <h1>Return submitted (demo)</h1>
      <p class="muted">Nothing was actually filed. This is a fictional demo portal.</p>
    </div>""", old=old, logged_in=True, asset_prefix=p, menu=efile_menu(old))
    return pages


def main() -> None:
    for old, d in ((False, ROOT), (True, ROOT / "2022")):
        d.mkdir(parents=True, exist_ok=True)
        for name, html in build(old).items():
            (d / name).write_text(html, encoding="utf-8")
            print("wrote", (d / name).relative_to(ROOT.parent))


if __name__ == "__main__":
    main()
