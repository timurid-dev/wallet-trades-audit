import json, os, random, sys, time, urllib.parse, urllib.request, urllib.error
sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
KEY = os.environ["CG_PRO_API_KEY"]
RPC = "https://api.mainnet-beta.solana.com"
CG = "https://pro-api.coingecko.com/api/v3/onchain/networks/solana/wallets"
SPONSOR = sys.argv[1] if len(sys.argv) > 1 else "AgmLJBMDCqWynYnQiPCuj9ewsNNsBJXyzoUhD9LJzN51"
PER_ANCHOR = int(sys.argv[2]) if len(sys.argv) > 2 else 12
QUOTE = {"So11111111111111111111111111111111111111112", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"}
PAD = 120


def rpc(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for i in range(6):
        time.sleep(0.45 + 3 * i)
        try:
            r = json.load(urllib.request.urlopen(urllib.request.Request(RPC, data=body, headers={"content-type": "application/json"}), timeout=60))
        except Exception:
            continue
        if "result" in r:
            return r["result"]
        if r.get("error", {}).get("code") == 429:
            continue
        return None
    return None


def get_tx(sig):
    path = os.path.join(ROOT, "tx", f"{sig}.json")
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    res = rpc("getTransaction", [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}])
    if res:
        json.dump(res, open(path, "w", encoding="utf-8"))
    return res


def cg_rows(addr, t, max_pages=8):
    out, cursor = [], None
    for _ in range(max_pages):
        q = f"per_page=300&include_anomalous=true&cursor={urllib.parse.quote(cursor)}" if cursor else f"per_page=300&include_anomalous=true&from={t - PAD}&to={t + PAD}"
        for i in range(4):
            try:
                req = urllib.request.Request(f"{CG}/{addr}/trades?{q}", headers={"x-cg-pro-api-key": KEY, "accept": "application/json"})
                body = json.load(urllib.request.urlopen(req, timeout=60))
                break
            except urllib.error.HTTPError as e:
                if e.code != 429:
                    return out, f"http {e.code}"
                time.sleep(5 + 5 * i)
            except Exception:
                time.sleep(2)
        else:
            return out, "failed"
        out += [d.get("attributes", {}) for d in body.get("data", [])]
        cursor = (body.get("meta") or {}).get("next_cursor")
        if not cursor:
            return out, None
    return out, "page_cap"


def deltas(tx, owner):
    d = {}
    for side, sgn in (("preTokenBalances", -1), ("postTokenBalances", 1)):
        for b in tx["meta"][side]:
            if b.get("owner") == owner:
                d[b["mint"]] = d.get(b["mint"], 0.0) + sgn * float(b["uiTokenAmount"]["uiAmountString"] or 0)
    return d


sales = json.load(open(os.path.join(ROOT, "attribution_sold_unrecorded.json"), encoding="utf-8"))
anchors = sorted((s for s in sales if s["payer"] == SPONSOR), key=lambda s: s["t"])
anchors = [anchors[int(i * (len(anchors) - 1) / 4)] for i in range(5)]
random.seed(20261219)
results = []
for a in anchors:
    sigs = rpc("getSignaturesForAddress", [SPONSOR, {"limit": 1000, "before": a["sig"]}]) or []
    pool = [s["signature"] for s in sigs if not s.get("err")]
    random.shuffle(pool)
    taken = 0
    for sig in pool:
        if taken >= PER_ANCHOR:
            break
        tx = get_tx(sig)
        if not tx or tx["meta"].get("err"):
            continue
        keys = tx["transaction"]["message"]["accountKeys"]
        if keys[0]["pubkey"] != SPONSOR:
            continue
        users = [k["pubkey"] for k in keys if k["signer"] and k["pubkey"] != SPONSOR]
        if len(users) != 1:
            continue
        u = users[0]
        d = {m: v for m, v in deltas(tx, u).items() if m not in QUOTE and abs(v) > 0}
        if not d:
            continue
        mint, v = max(d.items(), key=lambda kv: abs(kv[1]))
        side = "sell" if v < 0 else "buy"
        t = tx["blockTime"]
        ur, ue = cg_rows(u, t)
        pr, pe = cg_rows(SPONSOR, t)
        leg = (lambda x: x.get("from_token_address") == mint) if side == "sell" else (lambda x: x.get("to_token_address") == mint)
        u_leg = [x for x in ur if x.get("tx_hash") == sig and leg(x)]
        p_leg = [x for x in pr if x.get("tx_hash") == sig and leg(x)]
        r = {"anchor": a["sig"][:10], "sig": sig, "t": t, "user": u, "side": side, "mint": mint, "amount": v,
             "userLeg": [{"anomalous": x.get("is_anomalous"), "txFrom": x.get("tx_from_address")} for x in u_leg],
             "sponsorLeg": [{"anomalous": x.get("is_anomalous"), "txFrom": x.get("tx_from_address")} for x in p_leg],
             "userAnyRow": any(x.get("tx_hash") == sig for x in ur), "sponsorAnyRow": any(x.get("tx_hash") == sig for x in pr),
             "userErr": ue, "sponsorErr": pe}
        results.append(r)
        taken += 1
        where = "user" if u_leg else ("sponsor" if p_leg else "neither")
        print(a["sig"][:8], side, mint[:6], "->", where, "| user anomalous", [x["anomalous"] for x in r["userLeg"]], "| errs", ue, pe, flush=True)
json.dump(results, open(os.path.join(ROOT, "sponsored_random.json"), "w", encoding="utf-8"), indent=1)
for side in ("sell", "buy"):
    rs = [r for r in results if r["side"] == side]
    u = sum(1 for r in rs if r["userLeg"] and not all(x["anomalous"] for x in r["userLeg"]))
    ua = sum(1 for r in rs if r["userLeg"] and all(x["anomalous"] for x in r["userLeg"]))
    s = sum(1 for r in rs if not r["userLeg"] and r["sponsorLeg"])
    n = sum(1 for r in rs if not r["userLeg"] and not r["sponsorLeg"])
    print(f"{side}: {len(rs)} | leg under user {u} | under user, anomalous only {ua} | under sponsor only {s} | neither {n}")
