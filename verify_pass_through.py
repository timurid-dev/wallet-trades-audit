import json, os, sys, time, urllib.request
from collections import Counter
sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
RPC = "https://api.mainnet-beta.solana.com"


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
    path = f"{ROOT}/tx/{sig}.json"
    if os.path.exists(path):
        return json.load(open(path, encoding="utf-8"))
    res = rpc("getTransaction", [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}])
    if res:
        json.dump(res, open(path, "w", encoding="utf-8"))
    return res


def wallet_delta(tx, w, mint):
    s = 0.0
    for side, sgn in (("preTokenBalances", -1), ("postTokenBalances", 1)):
        for b in tx["meta"][side]:
            if b.get("owner") == w and b["mint"] == mint:
                s += sgn * float(b["uiTokenAmount"]["uiAmountString"] or 0)
    return s


rows = json.load(open(f"{ROOT}/exits_v4.json", encoding="utf-8"))
out = []
for r in rows:
    if r["kind"] != "pass_through":
        continue
    w, m = r["g"]["wallet"], r["g"]["mint"]
    d = json.load(open(f"{ROOT}/dump/{w}.json", encoding="utf-8"))
    rec = {}
    seen = set()
    for t in d["trades"]:
        if t["t"] < r["g"]["openT"]:
            continue
        k = (t["tx"], t["pool"], t["inMint"], t["outMint"], t["inAmount"])
        if k in seen:
            continue
        seen.add(k)
        if t["outMint"] == m and t["outAmount"]:
            rec[t["tx"]] = rec.get(t["tx"], 0.0) + t["outAmount"]
        if t["inMint"] == m and t["inAmount"]:
            rec[t["tx"]] = rec.get(t["tx"], 0.0) - t["inAmount"]
    buys = {s: v for s, v in rec.items() if v > 0}
    got, missing = 0.0, 0
    per = []
    for s, v in buys.items():
        tx = get_tx(s)
        if not tx:
            missing += 1
            continue
        dlt = wallet_delta(tx, w, m)
        got += max(dlt, 0.0)
        per.append(dlt / v)
    total = sum(buys.values())
    out.append({"wallet": w, "mint": m, "held": r["g"]["heldTokens"], "buyTxs": len(buys), "rpcMissing": missing, "recordedBought": total, "received": got, "receivedShare": got / total if total else None, "txReceivedNone": sum(1 for x in per if x <= 0.01), "txReceivedFull": sum(1 for x in per if x >= 0.95)})
json.dump(out, open(f"{ROOT}/pass_through_full.json", "w", encoding="utf-8"), indent=1)
sh = [o["receivedShare"] for o in out if o["receivedShare"] is not None]
print("positions", len(out), "buy txs", sum(o["buyTxs"] for o in out), "rpc missing", sum(o["rpcMissing"] for o in out))
print("received share of recorded buys: 0-1%", sum(x <= 0.01 for x in sh), "| 1-50%", sum(0.01 < x <= 0.5 for x in sh), "| 50-95%", sum(0.5 < x < 0.95 for x in sh), "| >=95%", sum(x >= 0.95 for x in sh))
print("buy txs: received nothing", sum(o["txReceivedNone"] for o in out), "| received >=95%", sum(o["txReceivedFull"] for o in out))
