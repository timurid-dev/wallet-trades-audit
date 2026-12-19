import json, os, sys, time, urllib.request
sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
RPC = "https://api.mainnet-beta.solana.com"


def rpc(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for i in range(5):
        time.sleep(0.5 + 3 * i)
        try:
            r = json.load(urllib.request.urlopen(urllib.request.Request(RPC, data=body, headers={"content-type": "application/json"}), timeout=60))
        except Exception:
            continue
        if "result" in r:
            return r["result"]
    return None


rows = json.load(open(os.path.join(ROOT, "exits_v4.json"), encoding="utf-8"))
out = []
for r in [r for r in rows if r["kind"] == "other"]:
    m = r["g"]["mint"]
    v = (rpc("getAccountInfo", [m, {"encoding": "jsonParsed"}]) or {}).get("value") or {}
    data = v.get("data") if isinstance(v.get("data"), dict) else {}
    info = data.get("parsed", {}).get("info", {})
    bps = None
    for e in info.get("extensions", []) or []:
        if e.get("extension") == "transferFeeConfig":
            bps = e["state"]["newerTransferFee"]["transferFeeBasisPoints"]
    ratio = r["main"]["onchain"] / r["main"]["recorded"] if r["main"]["recorded"] else None
    shortfall = r["main"]["recorded"] - r["main"]["onchain"]
    out.append({"wallet": r["g"]["wallet"], "mint": m, "program": v.get("owner"), "transferFeeBps": bps, "receivedOverRecorded": ratio, "shortfall": shortfall, "engineHeld": r["g"]["heldTokens"], "sig": r["main"]["sig"]})
    print(r["g"]["wallet"][:6], m[:8], "fee bps", bps, "received/recorded", round(ratio, 5) if ratio else None, "shortfall", round(shortfall, 2), "engine held", round(r["g"]["heldTokens"], 2))
json.dump(out, open(os.path.join(ROOT, "mint_fees.json"), "w", encoding="utf-8"), indent=1)
match = sum(1 for o in out if o["transferFeeBps"] and o["receivedOverRecorded"] and abs(o["receivedOverRecorded"] - (1 - o["transferFeeBps"] / 10000)) < 1e-4)
print(f"'other' positions whose shortfall equals the mint's Token-2022 transfer fee: {match} of {len(out)}")
