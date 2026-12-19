import json, os, random, sys, time, urllib.request
from collections import Counter, defaultdict
sys.stdout.reconfigure(encoding="utf-8")

ROOT = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
TXDIR = f"{ROOT}/tx"
SIGDIR = f"{ROOT}/sigs"
os.makedirs(TXDIR, exist_ok=True)
os.makedirs(SIGDIR, exist_ok=True)
RPC = "https://api.mainnet-beta.solana.com"
WSOL = "So11111111111111111111111111111111111111112"
STABLES = {"EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"}
N = int(sys.argv[1]) if len(sys.argv) > 1 else 150


def load(path):
    return json.load(open(path, encoding="utf-8"))


def rpc(method, params):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    for i in range(6):
        time.sleep(0.45 + 3 * i)
        try:
            r = json.load(urllib.request.urlopen(urllib.request.Request(RPC, data=body, headers={"content-type": "application/json"}), timeout=60))
        except Exception:
            continue
        if "result" in r:
            return r["result"], None
        if r.get("error", {}).get("code") == 429:
            continue
        return None, r.get("error")
    return None, "failed"


def get_tx(sig):
    path = f"{TXDIR}/{sig}.json"
    if os.path.exists(path):
        return load(path)
    res, err = rpc("getTransaction", [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 1}])
    if res:
        json.dump(res, open(path, "w", encoding="utf-8"))
    return res


def get_sigs(addr):
    path = f"{SIGDIR}/{addr}.json"
    if os.path.exists(path):
        return load(path)
    out = []
    before = None
    for _ in range(5):
        opts = {"limit": 1000}
        if before:
            opts["before"] = before
        res, err = rpc("getSignaturesForAddress", [addr, opts])
        if res is None:
            return None
        out += res
        if len(res) < 1000:
            break
        before = res[-1]["signature"]
    json.dump(out, open(path, "w", encoding="utf-8"))
    return out


def tok(tx, side, owner, mint):
    return sum(float(b["uiTokenAmount"]["uiAmountString"] or 0) for b in tx["meta"][side] if b.get("owner") == owner and b["mint"] == mint)


def all_instructions(tx):
    out = list(tx["transaction"]["message"]["instructions"])
    for inner in tx["meta"].get("innerInstructions") or []:
        out += inner["instructions"]
    return out


def tx_facts(tx, w, mint):
    keys = [k["pubkey"] for k in tx["transaction"]["message"]["accountKeys"]]
    signers = [k["pubkey"] for k in tx["transaction"]["message"]["accountKeys"] if k["signer"]]
    pre, post = tx["meta"]["preBalances"], tx["meta"]["postBalances"]
    payer = keys[0]
    sol = 0
    if w in keys:
        i = keys.index(w)
        sol = post[i] - pre[i] + (tx["meta"]["fee"] if payer == w else 0)
    rent_back = 0
    burned = 0.0
    for ix in all_instructions(tx):
        p = ix.get("parsed")
        if not isinstance(p, dict):
            continue
        info = p.get("info", {})
        if p.get("type") == "closeAccount" and info.get("destination") == w and info.get("account") in keys:
            rent_back += pre[keys.index(info["account"])]
        if p.get("type") in ("burn", "burnChecked") and info.get("mint") == mint:
            ta = info.get("tokenAmount", {}).get("uiAmountString") or info.get("amount")
            try:
                burned += float(ta) if "tokenAmount" in info else 1.0
            except (TypeError, ValueError):
                burned += 1.0
    owners = {b.get("owner") for b in tx["meta"]["preTokenBalances"] + tx["meta"]["postTokenBalances"] if b["mint"] == mint}
    gainers = {o: tok(tx, "postTokenBalances", o, mint) - tok(tx, "preTokenBalances", o, mint) for o in sorted(o for o in owners if o and o != w)}
    return {
        "payerIsWallet": payer == w,
        "walletSigned": w in signers,
        "signers": len(signers),
        "solNetLamports": sol - rent_back,
        "wsolDelta": tok(tx, "postTokenBalances", w, WSOL) - tok(tx, "preTokenBalances", w, WSOL),
        "stableDelta": sum(tok(tx, "postTokenBalances", w, s) - tok(tx, "preTokenBalances", w, s) for s in STABLES),
        "gainers": {o: v for o, v in gainers.items() if v > 0},
        "burned": burned > 0,
        "failed": tx["meta"].get("err") is not None,
    }


def recorded_net(trades, mint):
    net = defaultdict(float)
    seen = set()
    for t in trades:
        k = (t["tx"], t["pool"], t["inMint"], t["outMint"], t["inAmount"])
        if k in seen:
            continue
        seen.add(k)
        if t["outMint"] == mint and t["outAmount"]:
            net[t["tx"]] += t["outAmount"]
        if t["inMint"] == mint and t["inAmount"]:
            net[t["tx"]] -= t["inAmount"]
    return net


def classify_tx(onchain, rec, f, tol):
    if rec > tol and abs(onchain) <= tol:
        return "pass_through"
    quote_in = f["solNetLamports"] > 0 or f["wsolDelta"] > 0 or f["stableDelta"] > 0
    if f["gainers"] and quote_in:
        return "sold_unrecorded" if abs(rec) <= tol else "sold_partly_recorded"
    if f["gainers"]:
        return "transferred"
    if f["burned"]:
        return "burned"
    return "other"


gone = load(f"{ROOT}/gone.json")
random.seed(20261219)
sample = random.sample(gone, min(N, len(gone)))
dumps = {}
rows = []
for i, g in enumerate(sample):
    w, m = g["wallet"], g["mint"]
    d = dumps.get(w) or load(f"{ROOT}/dump/{w}.json")
    dumps[w] = d
    rnet = recorded_net(d["trades"], m)
    tol = max(g["heldTokens"] * 0.01, 1e-12)
    buy_txs = sorted((t for t in d["trades"] if t["outMint"] == m and t["t"] == g["openT"]), key=lambda t: t["t"])
    row = {"g": g}
    if not buy_txs:
        row["kind"] = "no_buy_tx"
        rows.append(row)
        continue
    btx = get_tx(buy_txs[0]["tx"])
    if not btx:
        row["kind"] = "rpc_error"
        rows.append(row)
        continue
    keys = [k["pubkey"] for k in btx["transaction"]["message"]["accountKeys"]]
    accts = sorted({keys[b["accountIndex"]] for b in btx["meta"]["preTokenBalances"] + btx["meta"]["postTokenBalances"] if b.get("owner") == w and b["mint"] == m})
    if not accts:
        f = tx_facts(btx, w, m)
        f["tradesRecordedInTx"] = sum(1 for t in d["trades"] if t["tx"] == buy_txs[0]["tx"])
        main = {"sig": buy_txs[0]["tx"], "t": buy_txs[0]["t"], "onchain": 0.0, "recorded": rnet.get(buy_txs[0]["tx"], 0.0), "kind": "pass_through", "facts": f, "tempAccount": True}
        row.update({"kind": "pass_through", "main": main, "unexplainedOut": main["recorded"], "events": [main]})
        rows.append(row)
        continue
    sigs = []
    for a in accts:
        s = get_sigs(a)
        if s is None:
            sigs = None
            break
        sigs += s
    if sigs is None:
        row["kind"] = "rpc_error"
        rows.append(row)
        continue
    sigs = sorted({s["signature"]: s for s in sigs if s.get("blockTime") and g["openT"] - 5 <= s["blockTime"] <= d["now"] and not s.get("err")}.values(), key=lambda s: s["blockTime"])
    events = []
    onchain_total = 0.0
    for s in sigs:
        tx = get_tx(s["signature"])
        if not tx:
            events.append({"sig": s["signature"], "kind": "rpc_error"})
            continue
        onchain = tok(tx, "postTokenBalances", w, m) - tok(tx, "preTokenBalances", w, m)
        onchain_total += onchain
        rec = rnet.get(s["signature"], 0.0)
        if abs(onchain - rec) <= tol:
            continue
        f = tx_facts(tx, w, m)
        f["tradesRecordedInTx"] = sum(1 for t in d["trades"] if t["tx"] == s["signature"])
        events.append({"sig": s["signature"], "t": s["blockTime"], "onchain": onchain, "recorded": rec, "kind": classify_tx(onchain, rec, f, tol), "facts": f})
    outs = [e for e in events if e.get("onchain") is not None and (e["onchain"] - e["recorded"]) < -tol]
    row.update({"accounts": len(accts), "sigs": len(sigs), "events": events, "onchainTotal": onchain_total})
    if outs:
        main = min(outs, key=lambda e: e["onchain"] - e["recorded"])
        row["kind"] = main["kind"]
        row["main"] = main
        row["unexplainedOut"] = -sum(e["onchain"] - e["recorded"] for e in outs)
    else:
        row["kind"] = "no_unexplained_out_onchain"
    rows.append(row)
    if i % 25 == 0:
        print("progress", i, flush=True)

json.dump(rows, open(f"{ROOT}/exits_v4.json", "w", encoding="utf-8"), indent=1)
print("\nsample", len(rows), "of gone", len(gone), "wallets", len({r["g"]["wallet"] for r in rows}))
print("kinds", dict(Counter(r["kind"] for r in rows)))
for kind in sorted({r["kind"] for r in rows if "main" in r}):
    rs = [r for r in rows if r.get("main") and r["kind"] == kind]
    f = [r["main"]["facts"] for r in rs]
    print(f"{kind}: {len(rs)} | payer != wallet {sum(not x['payerIsWallet'] for x in f)} | wallet signed {sum(x['walletSigned'] for x in f)} | other trades of wallet recorded in tx {sum(x['tradesRecordedInTx'] > 0 for x in f)}")
payers = Counter()
for r in rows:
    if r.get("main") and r["kind"] in ("sold_unrecorded", "pass_through"):
        tx = get_tx(r["main"]["sig"])
        payers[(r["kind"], tx["transaction"]["message"]["accountKeys"][0]["pubkey"][:8])] += 1
for kind in ("sold_unrecorded", "pass_through"):
    ps = [(k[1], v) for k, v in payers.items() if k[0] == kind]
    ps.sort(key=lambda x: -x[1])
    print(f"{kind}: distinct fee payers {len(ps)}, top {ps[:5]}")
covered = [r for r in rows if "unexplainedOut" in r]
print("unexplained out >= 90% of held:", sum(1 for r in covered if r["unexplainedOut"] >= 0.9 * r["g"]["heldTokens"]), "of", len(covered))
usd = Counter()
for r in rows:
    usd[r["kind"]] += r["g"]["pnlUsd"]
print("engine-reported loss by kind $", {k: round(v) for k, v in usd.items()})
for kind in sorted({r["kind"] for r in rows}):
    for r in [r for r in rows if r["kind"] == kind][:2]:
        print(f"  [{kind}] {r['g']['wallet'][:6]} {r['g']['mint'][:6]} main tx {r.get('main', {}).get('sig')}")
