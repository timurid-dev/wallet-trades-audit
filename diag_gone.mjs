import { fileURLToPath } from 'node:url'
import { readFileSync, readdirSync } from 'node:fs'
import { analyze } from './tokenlens/src/features/coach/util/analyze.ts'
import { scored } from './tokenlens/src/features/coach/util/insights.ts'
const ROOT = process.env.DATA_DIR || fileURLToPath(new URL('./data', import.meta.url))
const bal = JSON.parse(readFileSync(`${ROOT}/balances.json`, 'utf8'))
const out = []
let cgCompare = { gone: 0, cgSeesSells: 0, cgSameSells: 0, cgMissing: 0, cgUnrealNeg: 0 }
for (const f of readdirSync(`${ROOT}/dump`)) {
  const d = JSON.parse(readFileSync(`${ROOT}/dump/${f}`, 'utf8'))
  if (!d.trades.length || d.bot || !bal[d.wallet]) continue
  const a = analyze({ trades: d.trades, pools: d.pools, candles: d.candles, prices: d.prices, tags: {}, tzOffsetMin: 0, now: d.now })
  const held = scored(a.positions, a.ctx, a.outcomes).filter((s) => s.p.status === 'open' && s.o.pnlUsd < 0)
  const cg = new Map((d.pnl?.tokens ?? []).map((t) => [t.mint, t]))
  for (const s of held) {
    const have = bal[d.wallet].mints[s.p.mint] ?? 0
    if (have / s.p.heldTokens >= 0.05) continue
    cgCompare.gone++
    const t = cg.get(s.p.mint)
    if (!t) { cgCompare.cgMissing++; continue }
    const ourSells = d.trades.filter((x) => x.kind === 'sell' && x.inMint === s.p.mint).length
    if (t.sells > ourSells) cgCompare.cgSeesSells++
    else cgCompare.cgSameSells++
    if ((t.unrealized ?? 0) < 0) cgCompare.cgUnrealNeg++
    if (out.length < 6) out.push({ w: d.wallet, mint: s.p.mint, dex: d.trades.find((x) => x.outMint === s.p.mint)?.dex, buys: s.p.buys, sells: s.p.sells, held: s.p.heldTokens, cg: { buys: t.buys, sells: t.sells, unreal: t.unrealized, real: t.realized } })
  }
}
console.log(JSON.stringify(cgCompare))
for (const o of out) console.log(JSON.stringify(o))
