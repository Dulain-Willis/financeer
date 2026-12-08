"""Throwaway test: link a bank via Plaid and print accounts + transactions.
Stdlib only. The access token is saved to access_token.txt (mode 600) so the connection can be reused.
Run:  python3 spike.py   then open http://127.0.0.1:5000
Needs PLAID_CLIENT_ID and PLAID_SECRET in ../.env (or the environment).
"""
import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

env_file = Path(__file__).resolve().parent.parent / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip("'\""))

CID, SECRET = os.environ["PLAID_CLIENT_ID"], os.environ["PLAID_SECRET"]
BASE = f"https://{os.environ.get('PLAID_ENV', 'production')}.plaid.com"


def plaid(path, **body):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps({"client_id": CID, "secret": SECRET, **body}).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return {"plaid_error": json.load(e)}


PAGE = """<!doctype html><meta charset=utf-8><title>Plaid spike</title>
<button id=b style="font-size:1.2rem;padding:.5rem 1rem">Connect bank</button>
<pre id=out></pre>
<script src="https://cdn.plaid.com/link/v2/stable/link-initialize.js"></script>
<script>
const out = document.getElementById("out");
const post = (u, b) => fetch(u, {method: "POST", body: JSON.stringify(b || {})}).then(r => r.json());
b.onclick = async () => {
  const t = await post("/link_token");
  if (!t.link_token) { out.textContent = JSON.stringify(t, null, 2); return; }
  Plaid.create({
    token: t.link_token,
    onSuccess: async pub => { out.textContent = "Fetching..."; out.textContent = JSON.stringify(await post("/exchange", {public_token: pub}), null, 2); },
    onExit: e => { if (e) out.textContent = JSON.stringify(e, null, 2); },
  }).open();
};
</script>"""


class H(BaseHTTPRequestHandler):
    def reply(self, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(PAGE, "text/html")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if self.path == "/link_token":
            self.reply(plaid(
                "/link/token/create", client_name="Spike", language="en",
                country_codes=["US"], user={"client_user_id": "me"}, products=["transactions"],
            ))
        elif self.path == "/exchange":
            ex = plaid("/item/public_token/exchange", public_token=body["public_token"])
            if "access_token" not in ex:
                return self.reply(ex)
            tok = ex["access_token"]
            # Save first so a failure below never orphans the connection.
            tf = Path(__file__).with_name("access_token.txt")
            tf.touch(mode=0o600)
            tf.write_text(tok)
            accts = plaid("/accounts/get", access_token=tok)
            sync = plaid("/transactions/sync", access_token=tok, count=25)
            self.reply({"accounts": accts, "transactions_sync": sync})


HTTPServer(("127.0.0.1", 5000), H).serve_forever()
