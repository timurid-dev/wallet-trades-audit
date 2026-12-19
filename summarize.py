import json, os, random, sys
from collections import Counter, defaultdict
sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def load(name):
    path = os.path.join(ROOT, name)
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None


def payer(sig):
    return load(os.path.join("tx", f"{sig}.json"))["transaction"]["message"]["accountKeys"][0]["pubkey"]


rows = load("exits_v4.json")


def label(r):
    if r["kind"] == "sold_unrecorded":
        return "sold_unrecorded/hop" if r["main"]["facts"]["tradesRecordedInTx"] else "sold_unrecorded/none"
    return r["kind"]


print(f"positions {len(rows)}, wallets {len({r['g']['wallet'] for r in rows})}")
by_w = defaultdict(list)
for r in rows:
    by_w[r["g"]["wallet"]].append(r)
ws = sorted(by_w)
groups = {
    "pass_through": lambda r: r["kind"] == "pass_through",
    "sold_unrecorded": lambda r: r["kind"] == "sold_unrecorded",
    "  /none": lambda r: label(r) == "sold_unrecorded/none",
    "  /hop": lambda r: label(r) == "sold_unrecorded/hop",
    "transferred": lambda r: r["kind"] == "transferred",
    "other": lambda r: r["kind"] == "other",
    "burned": lambda r: r["kind"] == "burned",
}
random.seed(20261219)
boot = defaultdict(list)
for _ in range(5000):
    pick = [random.choice(ws) for _ in ws]
    rs = [r for w in pick for r in by_w[w]]
    for k, f in groups.items():
        boot[k].append(sum(1 for r in rs if f(r)) / len(rs))
print("\nclass                 n   share  95% CI (bootstrap over wallets)  wallets  engine pnl $")
for k, f in groups.items():
    rs = [r for r in rows if f(r)]
    b = sorted(boot[k])
    print(f"{k:18s} {len(rs):4d}  {len(rs) / len(rows) * 100:5.1f}%  {b[125] * 100:5.1f}-{b[4874] * 100:5.1f}%  {len({r['g']['wallet'] for r in rs}):6d}  {round(sum(r['g']['pnlUsd'] for r in rs)):>8d}")
cov = [r for r in rows if "unexplainedOut" in r]
print(f"\nreconciled outflow >= 90% of engine held: {sum(1 for r in cov if r['unexplainedOut'] >= 0.9 * r['g']['heldTokens'])} of {len(rows)}")
print(f"pass_through with no wallet-owned account for the mint in the opening buy: {sum(1 for r in rows if r['kind'] == 'pass_through' and r['main'].get('tempAccount'))}")

print("\nfee payers")
for k in ("pass_through", "  /none", "  /hop", "transferred"):
    rs = [r for r in rows if groups[k](r)]
    ps = Counter(payer(r["main"]["sig"]) for r in rs)
    notw = sum(1 for r in rs if payer(r["main"]["sig"]) != r["g"]["wallet"])
    top = [(p[:8], n, len({r["g"]["wallet"] for r in rs if payer(r["main"]["sig"]) == p})) for p, n in ps.most_common(3)]
    print(f"  {k.strip():18s} n {len(rs):3d}  payer != wallet {notw:3d}  top (payer, positions, wallets) {top}")

pt = load("pass_through_full.json")
if pt:
    sh = [o["receivedShare"] for o in pt if o["receivedShare"] is not None]
    print(f"\npass_through, every recorded buy checked: positions {len(pt)}, buy txs {sum(o['buyTxs'] for o in pt)}, rpc missing {sum(o['rpcMissing'] for o in pt)}")
    print(f"  buy txs that delivered nothing to the wallet: {sum(o['txReceivedNone'] for o in pt)}")
    print(f"  positions where the wallet received <=1% of what was recorded as bought: {sum(1 for x in sh if x <= 0.01)}; 1-50%: {sum(1 for x in sh if 0.01 < x <= 0.5)}; 50-95%: {sum(1 for x in sh if 0.5 < x < 0.95)}; >=95%: {sum(1 for x in sh if x >= 0.95)}")

for name, title in (("attribution_sold_unrecorded.json", "missing sales, default request"), ("attribution_sold_unrecorded_anom.json", "missing sales, include_anomalous=true")):
    a = load(name)
    if not a:
        continue
    sold = lambda r, xs: [x for x in xs if x["from_token_address"] == r["mint"]]
    c = Counter()
    for r in a:
        w_leg = sold(r, r["inWallet"])
        p_leg = sold(r, r["inPayer"])
        if p_leg:
            c["selling leg under fee payer"] += 1
        elif w_leg and all(x["is_anomalous"] for x in w_leg):
            c["selling leg under wallet, flagged anomalous"] += 1
        elif w_leg:
            c["selling leg under wallet"] += 1
        else:
            c["selling leg not found"] += 1
    print(f"\n{title}: {len(a)} txs")
    print(f"  tx hash in wallet's list at all: {sum(1 for r in a if r['inWallet'])}; in fee payer's list: {sum(1 for r in a if r['inPayer'])}")
    for k, v in sorted(c.items()):
        print(f"  {k}: {v}")
    print(f"  payer-list rows with tx_from_address == payer: {sum(1 for r in a for x in r['inPayer'] if x['tx_from_address'] == r['payer'])} of {sum(len(r['inPayer']) for r in a)}")
a = load("attribution_pass_through.json")
if a:
    print(f"\nphantom buys: in wallet's own list {sum(1 for r in a if r['inWallet'])} of {len(a)}; rows with tx_from_address == wallet {sum(1 for r in a for x in r['inWallet'] if x['tx_from_address'] == r['wallet'])} of {sum(len(r['inWallet']) for r in a)}; sponsored ones also in payer's list {sum(1 for r in a if r['payer'] != r['wallet'] and r['inPayer'])} of {sum(1 for r in a if r['payer'] != r['wallet'])}")
fees = load("mint_fees.json")
if fees:
    print(f"\n'other': Token-2022 transfer fee configured on {sum(1 for o in fees if o['transferFeeBps'])} of {len(fees)} mints; received/recorded matches 1 - fee in {sum(1 for o in fees if o['transferFeeBps'] and o['receivedOverRecorded'] and abs(o['receivedOverRecorded'] - (1 - o['transferFeeBps'] / 10000)) < 1e-4)}")

PLUMBING = {"ComputeBudget111111111111111111111111111111", "11111111111111111111111111111111", "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb", "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL", "MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr"}


def programs(sig):
    m = load(os.path.join("tx", f"{sig}.json"))["transaction"]["message"]
    return sorted({i["programId"] for i in m["instructions"] if i.get("programId") not in PLUMBING})


sp = load("sponsored_random.json")
if sp:
    where = lambda r: "user" if r["userLeg"] else ("sponsor" if r["sponsorLeg"] else "neither")
    print(f"\nrandom swaps paid by one sponsor: {len(sp)} txs, {len({r['user'] for r in sp})} users, lookup errors {sum(1 for r in sp if r['userErr'] or r['sponsorErr'])}")
    for side in ("sell", "buy"):
        rs = [r for r in sp if r["side"] == side]
        c = Counter(where(r) for r in rs)
        print(f"  {side}: {len(rs)} | leg under user {c['user']} (anomalous only {sum(1 for r in rs if r['userLeg'] and all(x['anomalous'] for x in r['userLeg']))}) | under sponsor {c['sponsor']} | neither {c['neither']}")
    print(f"  tx in both lists: {sum(1 for r in sp if r['userAnyRow'] and r['sponsorAnyRow'])}")
    print(f"  user-list legs with tx_from_address == user: {sum(1 for r in sp for x in r['userLeg'] if x['txFrom'] == r['user'])} of {sum(len(r['userLeg']) for r in sp)}")
    print(f"  sponsor-list legs with tx_from_address != user: {sum(1 for r in sp for x in r['sponsorLeg'] if x['txFrom'] != r['user'])} of {sum(len(r['sponsorLeg']) for r in sp)}")
    for w in ("user", "sponsor", "neither"):
        rs = [r for r in sp if where(r) == w]
        print(f"  top-level programs, {w} ({len(rs)}): {Counter(p for r in rs for p in programs(r['sig'])).most_common()}")
    a = load("attribution_sold_unrecorded.json")
    if a:
        sponsor, n = Counter(r["payer"] for r in a).most_common(1)[0]
        print(f"  missing sales paid by {sponsor[:8]} ({n}), top-level programs: {Counter(p for r in a if r['payer'] == sponsor for p in programs(r['sig'])).most_common()}")
