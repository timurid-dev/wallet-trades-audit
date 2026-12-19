import json, os, random, sys
sys.stdout.reconfigure(encoding="utf-8")
ROOT = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
groups = json.load(open(os.path.join(ROOT, "lens_groups.json"), encoding="utf-8"))
random.seed(1)
R = 5000

def ranks(vals):
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    r = [0.0] * len(vals)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r

def u_pairs(x, y):
    return sum(1.0 if a > b else 0.5 if a == b else 0.0 for a in x for b in y)

rows = []
for g in groups:
    x, y = g["x"], g["y"]
    n1, n2 = len(x), len(y)
    rk = ranks(x + y)
    c = n1 * (n1 + 1) / 2
    u0 = sum(rk[:n1]) - c
    if len(rows) < 40:
        assert abs(u0 - u_pairs(x, y)) < 1e-6
    mean = n1 * n2 / 2
    d0 = abs(u0 - mean) - 1e-9
    hits = 0
    for _ in range(R):
        random.shuffle(rk)
        if abs(sum(rk[:n1]) - c - mean) >= d0:
            hits += 1
    p_mc = hits / R
    sup = u0 / (n1 * n2)
    rows.append((abs(g["p"] - p_mc), g["wallet"], g["id"], n1, n2, round(g["p"], 4), round(p_mc, 4), abs(g["sup"] - sup) < 1e-9, (g["p"] < 0.05) == (p_mc < 0.05)))
rows.sort(reverse=True)
print("groups", len(rows), "| superiority identical to engine:", all(r[7] for r in rows), "| same verdict at p<0.05:", sum(r[8] for r in rows))
print("verdict disagreements:", [r[1:7] for r in rows if not r[8]])
print("largest |p_engine - p_mc|:")
for r in rows[:6]:
    print(" ", r[1:7])
near = [r for r in rows if min(r[5], r[6]) < 0.1]
print("groups with p<0.1 in either:", len(near), "| median |diff| among them:", sorted(r[0] for r in near)[len(near) // 2] if near else None)
