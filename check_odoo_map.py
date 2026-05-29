"""
Diagnostic script — queries production Odoo and prints everything needed
to verify / rebuild ODOO_ENTITY_MAP.

Run with:  python check_odoo_map.py
Reads credentials from .streamlit/secrets.toml (or .env as fallback).

For Odoo Cloud, username/password auth often fails because the db name is
internal. In that case, paste your browser session_id when prompted.

To find your session_id:
  Browser -> DevTools (F12) -> Application -> Cookies -> your Odoo domain
  Copy the value of the 'session_id' cookie.
"""

import json
import os
import urllib.request
import http.cookiejar

try:
    import tomllib
except ImportError:
    import tomli as tomllib

# ---------- load credentials ----------

_secrets_path = os.path.join(os.path.dirname(__file__), ".streamlit", "secrets.toml")
if os.path.exists(_secrets_path):
    with open(_secrets_path, "rb") as _f:
        _secrets = tomllib.load(_f)
    _odoo = _secrets.get("odoo", {})
    ODOO_URL      = _odoo.get("url", "").rstrip("/")
    ODOO_USERNAME = _odoo.get("username", "")
    ODOO_API_KEY  = _odoo.get("api_key", "")
    SESSION_ID    = os.getenv("ODOO_SESSION_ID", "") or _odoo.get("session_id", "")
else:
    from dotenv import load_dotenv
    load_dotenv()
    ODOO_URL      = os.getenv("ODOO_URL", "").rstrip("/")
    ODOO_USERNAME = os.getenv("ODOO_USERNAME", "")
    ODOO_API_KEY  = os.getenv("ODOO_API_KEY", "")
    SESSION_ID    = os.getenv("ODOO_SESSION_ID", "")

if not ODOO_URL:
    raise SystemExit("Missing ODOO_URL — check your secrets.toml or .env")

# ---------- HTTP helpers ----------

cookie_jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))

def _post(path, params):
    payload = json.dumps({"jsonrpc": "2.0", "method": "call", "id": 1, "params": params}).encode()
    headers = {"Content-Type": "application/json"}
    if SESSION_ID:
        headers["Cookie"] = f"session_id={SESSION_ID}"
    req = urllib.request.Request(f"{ODOO_URL}{path}", data=payload, headers=headers)
    with opener.open(req, timeout=30) as r:
        result = json.loads(r.read())
    if result.get("error"):
        raise RuntimeError(result["error"].get("data", {}).get("message", result["error"]))
    return result["result"]

def kw(model, method, domain, fields=None, limit=200):
    kwargs = {"limit": limit}
    if fields:
        kwargs["fields"] = fields
    return _post("/web/dataset/call_kw", {
        "model": model, "method": method,
        "args": [domain], "kwargs": kwargs,
    })

# ---------- authenticate ----------

uid = None

if SESSION_ID:
    # Verify the session is valid by fetching session info
    try:
        info = _post("/web/session/get_session_info", {})
        uid = info.get("uid")
        db  = info.get("db", "")
        print(f"Using browser session — uid={uid}  db='{db}'\n")
    except Exception as e:
        print(f"Session invalid: {e}")

if not uid and ODOO_USERNAME and ODOO_API_KEY:
    # Try username/password auth (works when db is known; Cloud may require session_id)
    for try_db in ["", ODOO_URL.split("//")[-1].split(".")[0]]:
        try:
            result = _post("/web/session/authenticate", {
                "db": try_db, "login": ODOO_USERNAME, "password": ODOO_API_KEY,
            })
            if result and result.get("uid"):
                uid = result["uid"]
                print(f"Authenticated via login — uid={uid}  db='{result.get('db', try_db)}'\n")
                break
        except Exception as e:
            pass

if not uid:
    print(
        "\nCould not authenticate automatically.\n"
        "For Odoo Cloud, provide your browser session_id:\n"
        "  1. Open Odoo in browser, log in\n"
        "  2. DevTools (F12) -> Application -> Cookies -> your Odoo domain\n"
        "  3. Copy the value of 'session_id'\n"
        "  4. Add it to .streamlit/secrets.toml under [odoo]:\n"
        "       session_id = \"paste-here\"\n"
        "  5. Re-run this script\n"
    )
    raise SystemExit(1)

# ---------- 1. Companies ----------

companies = kw("res.company", "search_read", [], fields=["id", "name"], limit=50)
print("=" * 60)
print("COMPANIES")
print("=" * 60)
for c in sorted(companies, key=lambda x: x["id"]):
    print(f"  id={c['id']:>4}  {c['name']}")


# ---------- 2. Sales journals ----------

print("\n" + "=" * 60)
print("JOURNALS  (type=sale)")
print("=" * 60)
journals = kw("account.journal", "search_read",
              [["type", "=", "sale"]],
              fields=["id", "name", "company_id"], limit=500)
for j in sorted(journals, key=lambda x: (x["company_id"][0], x["id"])):
    co_id, co_name = j["company_id"]
    print(f"  company={co_id:>3} ({co_name[:30]:<30})  journal_id={j['id']:>4}  {j['name']}")


# ---------- 3. Revenue accounts ----------

print("\n" + "=" * 60)
print("ACCOUNTS  (account_type = income / income_other)")
print("=" * 60)
accounts = kw("account.account", "search_read",
              [["account_type", "in", ["income", "income_other"]]],
              fields=["id", "code", "name", "company_id"], limit=1000)
for a in sorted(accounts, key=lambda x: (x["company_id"][0], x["code"])):
    co_id, co_name = a["company_id"]
    print(f"  company={co_id:>3} ({co_name[:30]:<30})  account_id={a['id']:>5}  [{a['code']}] {a['name']}")


# ---------- 4. Products E0001 / E0006 ----------

print("\n" + "=" * 60)
print("PRODUCTS  (default_code E0001 / E0006)")
print("=" * 60)
products = kw("product.product", "search_read",
              [["default_code", "in", ["E0001", "E0006"]]],
              fields=["id", "name", "default_code", "company_id"], limit=50)
for p in sorted(products, key=lambda x: x.get("default_code") or ""):
    co = p.get("company_id")
    co_str = f"company={co[0]} ({co[1]})" if co else "shared"
    print(f"  product_id={p['id']:>5}  [{p.get('default_code')}] {p['name']}  -  {co_str}")


# ---------- 5. Analytic accounts ----------

print("\n" + "=" * 60)
print("ANALYTIC ACCOUNTS  (code LR  or  name ilike TPE GLOBAL)")
print("=" * 60)
analytics = kw("account.analytic.account", "search_read",
               [["|", ["code", "=", "LR"], ["name", "ilike", "TPE GLOBAL"]]],
               fields=["id", "code", "name", "company_id"], limit=50)
for a in sorted(analytics, key=lambda x: (x.get("company_id") or [0])[0]):
    co = a.get("company_id")
    co_str = f"company={co[0]} ({co[1]})" if co else "shared"
    print(f"  analytic_id={a['id']:>5}  code={a.get('code',''):<6}  {a['name']}  -  {co_str}")


print("\n\nDone.")
