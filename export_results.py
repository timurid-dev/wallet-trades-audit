import json, os, sys
sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("DATA_DIR") or os.path.join(HERE, "data")
OUT = os.path.join(HERE, "results")
os.makedirs(OUT, exist_ok=True)


def load(name):
    return json.load(open(os.path.join(ROOT, name), encoding="utf-8"))


def payer(sig):
    return load(os.path.join("tx", f"{sig}.json"))["transaction"]["message"]["accountKeys"][0]["pubkey"]


rows = load("exits_v4.json")
pos = []
for r in rows:
    m = r.get("main", {})
    pos.append({
        "wallet": r["g"]["wallet"],
        "mint": r["g"]["mint"],
        "openedAt": r["g"]["openT"],
        "engineHeldTokens": r["g"]["heldTokens"],
        "enginePnlUsd": round(r["g"]["pnlUsd"], 2),
        "class": r["kind"],
        "sellRecordedAsHopOnly": r["kind"] == "sold_unrecorded" and m["facts"]["tradesRecordedInTx"] > 0,
        "tx": m.get("sig"),
        "feePayer": payer(m["sig"]) if m.get("sig") else None,
        "walletDeltaOnchain": m.get("onchain"),
        "walletDeltaRecorded": m.get("recorded"),
        "noWalletTokenAccountInBuy": bool(m.get("tempAccount")),
    })
json.dump(pos, open(os.path.join(OUT, "positions_150.json"), "w", encoding="utf-8"), indent=1)


def legs(xs):
    return [{"kind": x["kind"], "isAnomalous": x["is_anomalous"], "fromToken": x["from_token_address"], "toToken": x["to_token_address"], "txFromAddress": x["tx_from_address"]} for x in xs]


d, a = load("attribution_sold_unrecorded.json"), {r["sig"]: r for r in load("attribution_sold_unrecorded_anom.json")}
sales = []
for r in d:
    sales.append({"tx": r["sig"], "blockTime": r["t"], "wallet": r["wallet"], "feePayer": r["payer"], "soldMint": r["mint"],
                  "walletList": legs(r["inWallet"]), "walletListWithAnomalous": legs(a[r["sig"]]["inWallet"]), "feePayerList": legs(r["inPayer"])})
json.dump(sales, open(os.path.join(OUT, "missing_sales_51.json"), "w", encoding="utf-8"), indent=1)

pt = {(o["wallet"], o["mint"]): o for o in load("pass_through_full.json")}
att = {r["sig"]: r for r in load("attribution_pass_through.json")}
phantom = []
for r in rows:
    if r["kind"] != "pass_through":
        continue
    o = pt[(r["g"]["wallet"], r["g"]["mint"])]
    t = att.get(r["main"]["sig"], {})
    phantom.append({"wallet": r["g"]["wallet"], "mint": r["g"]["mint"], "tx": r["main"]["sig"], "feePayer": payer(r["main"]["sig"]),
                    "recordedBuyTxs": o["buyTxs"], "recordedBought": o["recordedBought"], "receivedOnchain": o["received"],
                    "walletList": legs(t.get("inWallet", [])), "feePayerList": legs(t.get("inPayer", []))})
json.dump(phantom, open(os.path.join(OUT, "phantom_buys_71.json"), "w", encoding="utf-8"), indent=1)
json.dump(load("mint_fees.json"), open(os.path.join(OUT, "transfer_fee_9.json"), "w", encoding="utf-8"), indent=1)

PLUMBING = {"ComputeBudget111111111111111111111111111111", "11111111111111111111111111111111", "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb", "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL", "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"}
swaps = []
for r in load("sponsored_random.json"):
    tx = load(os.path.join("tx", f"{r['sig']}.json"))
    swaps.append({"tx": r["sig"], "blockTime": r["t"], "user": r["user"], "feePayer": payer(r["sig"]), "side": r["side"], "mint": r["mint"], "userTokenDelta": r["amount"],
                  "listedUnder": "user" if r["userLeg"] else ("feePayer" if r["sponsorLeg"] else "neither"),
                  "userList": r["userLeg"], "feePayerList": r["sponsorLeg"],
                  "topLevelPrograms": sorted({i["programId"] for i in tx["transaction"]["message"]["instructions"] if i.get("programId") not in PLUMBING})})
json.dump(swaps, open(os.path.join(OUT, "sponsored_swaps_60.json"), "w", encoding="utf-8"), indent=1)
print({f: os.path.getsize(os.path.join(OUT, f)) for f in sorted(os.listdir(OUT))})
