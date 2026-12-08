import json, os, urllib.request
from pathlib import Path

for l in (Path(__file__).resolve().parent.parent / ".env").read_text().splitlines():
    if "=" in l and not l.lstrip().startswith("#"):
        k, v = l.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip("'\""))

req = urllib.request.Request(
    "https://production.plaid.com/accounts/balance/get",
    json.dumps({"client_id": os.environ["PLAID_CLIENT_ID"], "secret": os.environ["PLAID_SECRET"],
                "access_token": os.environ["PLAID_ACCESS_TOKEN"]}).encode(),
    {"Content-Type": "application/json"},
)
try:
    for a in json.load(urllib.request.urlopen(req))["accounts"]:
        b = a["balances"]
        print(a["name"], a["mask"], "current", b["current"], "available", b["available"])
except urllib.error.HTTPError as e:
    print(json.load(e).get("error_message"))
