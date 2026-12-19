import json, os, sys, time, urllib.parse, urllib.request, urllib.error
sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
KEY = os.environ["CG_PRO_API_KEY"]
BASE = "https://pro-api.coingecko.com/api/v3/onchain/networks/solana/wallets"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
KIND = sys.argv[2] if len(sys.argv) > 2 else "sold_unrecorded"
ANOM = len(sys.argv) > 3 and sys.argv[3] == "anom"
EXTRA = "&include_anomalous=true" if ANOM else ""
PAD = 120


def cg(path):
    for i in range(4):
        try:
            req = urllib.request.Request(BASE + path, headers={"x-cg-pro-api-key": KEY, "accept": "application/json"})
            return json.load(urllib.request.urlopen(req, timeout=60)), None
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(5 + 5 * i)
                continue
            return None, f"http {e.code}"
        except Exception as e:
            time.sleep(2)
            err = str(e)
    return None, err


def rows_around(addr, t, max_pages=8):
    out, cursor, pages = [], None, 0
    while pages < max_pages:
        q = f"per_page=300{EXTRA}&cursor={urllib.parse.quote(cursor)}" if cursor else f"per_page=300{EXTRA}&from={t - PAD}&to={t + PAD}"
        body, err = cg(f"/{addr}/trades?{q}")
        pages += 1
        if err:
            return out, err, pages
        out += [d.get("attributes", {}) for d in body.get("data", [])]
        cursor = (body.get("meta") or {}).get("next_cursor")
        if not cursor:
            return out, None, pages
    return out, "page_cap", pages


rows = json.load(open(f"{ROOT}/exits_v4.json", encoding="utf-8"))
sel = [r for r in rows if r["kind"] == KIND][:N]
res = []
for r in sel:
    sig, t, w = r["main"]["sig"], r["main"]["t"], r["g"]["wallet"]
    tx = json.load(open(f"{ROOT}/tx/{sig}.json", encoding="utf-8"))
    payer = tx["transaction"]["message"]["accountKeys"][0]["pubkey"]
    wrows, werr, _ = rows_around(w, t)
    in_w = [a for a in wrows if a.get("tx_hash") == sig]
    prows, perr, ppages = rows_around(payer, t) if payer != w else ([], "payer_is_wallet", 0)
    in_p = [a for a in prows if a.get("tx_hash") == sig]
    item = {"wallet": w, "payer": payer, "sig": sig, "t": t, "mint": r["g"]["mint"], "hop": r["main"]["facts"]["tradesRecordedInTx"] > 0,
            "walletRows": len(wrows), "walletErr": werr, "inWallet": [{k: a.get(k) for k in ("kind", "is_anomalous", "from_token_address", "to_token_address", "from_token_amount", "to_token_amount", "tx_from_address")} for a in in_w],
            "payerRows": len(prows), "payerPages": ppages, "payerErr": perr, "inPayer": [{k: a.get(k) for k in ("kind", "is_anomalous", "from_token_address", "to_token_address", "from_token_amount", "to_token_amount", "tx_from_address")} for a in in_p]}
    res.append(item)
    print(w[:6], payer[:8], sig[:10], "| wallet rows", len(wrows), werr, "match", [(a["kind"], a["is_anomalous"], (a["from_token_address"] or "")[:6], (a["to_token_address"] or "")[:6]) for a in item["inWallet"]], "| payer rows", len(prows), ppages, perr, "match", [(a["kind"], a["is_anomalous"], (a["from_token_address"] or "")[:6], (a["to_token_address"] or "")[:6], a["tx_from_address"][:8] if a["tx_from_address"] else None) for a in item["inPayer"]], flush=True)
json.dump(res, open(f"{ROOT}/attribution_{KIND}{'_anom' if ANOM else ''}.json", "w", encoding="utf-8"), indent=1)
