import json, os, sys
sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def get_tx(sig):
    return json.load(open(os.path.join(ROOT, "tx", f"{sig}.json"), encoding="utf-8"))


w, sig = sys.argv[1], sys.argv[2]
tx = get_tx(sig)
msg = tx["transaction"]["message"]
keys = [k["pubkey"] for k in msg["accountKeys"]]
print("tx", sig[:20], "version", tx.get("version"), "err", tx["meta"].get("err"))
print("fee payer", keys[0][:8], "| signers", [k["pubkey"][:8] for k in msg["accountKeys"] if k["signer"]], "| wallet", w[:8])
if w in keys:
    i = keys.index(w)
    print("wallet SOL change", (tx["meta"]["postBalances"][i] - tx["meta"]["preBalances"][i]) / 1e9)
ch = {}
for side, sgn in (("preTokenBalances", -1), ("postTokenBalances", 1)):
    for b in tx["meta"][side]:
        k = (b.get("owner", "?")[:8], b["mint"][:8])
        ch[k] = ch.get(k, 0) + sgn * float(b["uiTokenAmount"]["uiAmountString"] or 0)
print("token balance changes (owner, mint): amount")
for k, v in sorted(ch.items(), key=lambda kv: kv[0]):
    if abs(v) > 0:
        print("  ", k, round(v, 6), "<-- wallet" if k[0] == w[:8] else "")
print("programs", sorted({ix.get("programId", "")[:10] for ix in msg["instructions"]}))
print("logs:", [l for l in tx["meta"]["logMessages"] if "Instruction:" in l][:12])
