import { fileURLToPath } from 'node:url'
import { readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { analyze } from './tokenlens/src/features/coach/util/analyze.ts'
import { scored, findInsights, group, MIN_GROUP, MAX_P, MIN_EFFECT, roundSizeUp } from './tokenlens/src/features/coach/util/insights.ts'
import { rankTest } from './tokenlens/src/features/coach/util/stats.ts'

const ROOT = process.env.DATA_DIR || fileURLToPath(new URL('./data', import.meta.url))
const TZ = Number(process.env.TZ_MIN ?? 0)
const NAIVE_DELTA = 0.15
const PERMUTATIONS = 200
const VERIFIED = !!process.env.VERIFIED
const MOVE_HOLD = !!process.env.MOVE_HOLD
const BAL = VERIFIED ? JSON.parse(readFileSync(`${ROOT}/balances.json`, 'utf8')) : {}
let droppedUnverified = 0

const med = (xs) => {
  if (!xs.length) return null
  const s = [...xs].sort((a, b) => a - b)
  const m = Math.floor(s.length / 2)
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2
}
const q = (xs, p) => {
  const s = [...xs].sort((a, b) => a - b)
  return s.length ? s[Math.min(s.length - 1, Math.floor(p * s.length))] : null
}
const sum = (xs) => xs.reduce((a, b) => a + b, 0)

function rng(seed) {
  return () => {
    seed |= 0
    seed = (seed + 0x6d2b79f5) | 0
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function lensList(items, withNight) {
  const out = [
    ['run-up', (s) => (s.c.runUpPct === null ? null : s.c.runUpPct >= 100)],
    ['new-pool', (s) => (s.c.poolAgeH === null ? null : s.c.poolAgeH < 24)],
    ['launch-hour', (s) => (s.c.poolAgeH === null ? null : s.c.poolAgeH < 1)],
    ['after-loss', (s) => s.c.afterLoss],
    ['quick-flip', (s) => (s.p.status === 'closed' ? s.o.holdSec < 600 : false)],
  ]
  if (withNight) out.push(['night', (s) => s.c.hour < 6])
  if (items.length >= MIN_GROUP * 4) {
    const cut = roundSizeUp(q(items.map((s) => s.p.buyUsd), 0.75))
    out.push(['big-size', (s) => s.p.buyUsd > cut])
  }
  return out
}

function lensTests(items, withNight) {
  const res = []
  for (const [id, test] of lensList(items, withNight)) {
    const inside = []
    const outside = []
    for (const s of items) {
      const r = test(s)
      if (r === true) inside.push(s)
      else if (r === false) outside.push(s)
    }
    if (inside.length < MIN_GROUP || outside.length < MIN_GROUP) continue
    const g = group(inside)
    const rest = group(outside)
    const t = rankTest(inside.map((s) => s.o.returnPct ?? 0), outside.map((s) => s.o.returnPct ?? 0))
    const bad = t.superiority < 0.5
    const directionOk = bad ? g.medianReturn < rest.medianReturn : g.medianReturn > rest.medianReturn
    const effectOk = Math.abs(t.superiority - 0.5) >= MIN_EFFECT
    res.push({ id, p: t.p, keep: effectOk && directionOk, naive: Math.abs(g.winRate - rest.winRate) >= NAIVE_DELTA })
  }
  return res
}

function verdicts(items, withNight = false) {
  const tests = lensTests(items, withNight)
  const naive = tests.filter((t) => t.naive).map((t) => t.id)
  const shipped = tests.filter((t) => t.keep && t.p < MAX_P).map((t) => t.id)
  const sorted = [...tests].sort((a, b) => a.p - b.p)
  const holm = []
  for (let i = 0; i < sorted.length; i++) {
    if (sorted[i].p > MAX_P / (sorted.length - i)) break
    if (sorted[i].keep) holm.push(sorted[i].id)
  }
  return { tested: tests.length, naive, shipped, holm }
}

function shuffled(items, rand) {
  const os = items.map((s) => s.o)
  for (let i = os.length - 1; i > 0; i--) {
    const j = Math.floor(rand() * (i + 1))
    ;[os[i], os[j]] = [os[j], os[i]]
  }
  return items.map((s, i) => ({
    ...s,
    o: { ...s.o, pnlUsd: os[i].pnlUsd, returnPct: os[i].returnPct, holdSec: (MOVE_HOLD ? os[i] : s.o).holdSec },
  }))
}

const files = readdirSync(`${ROOT}/dump`).filter((f) => f.endsWith('.json'))
const rows = []
let bots = 0
let empty = 0
let mismatches = 0
const rand = rng(7)
for (const f of files) {
  const d = JSON.parse(readFileSync(`${ROOT}/dump/${f}`, 'utf8'))
  if (!d.trades.length) {
    empty++
    continue
  }
  const a = analyze({ trades: d.trades, pools: d.pools, candles: d.candles, prices: d.prices, tags: {}, tzOffsetMin: TZ, now: d.now })
  if (a.botLike) {
    bots++
    continue
  }
  let items = scored(a.positions, a.ctx, a.outcomes)
  if (VERIFIED) {
    const b = BAL[d.wallet]
    const ok = (p) => p.status === 'closed' || (b && (b.mints[p.mint] ?? 0) >= p.heldTokens * 0.95)
    const before = items.length
    items = items.filter((s) => ok(s.p))
    droppedUnverified += before - items.length
  }
  const losers = items.filter((s) => s.o.pnlUsd < 0)
  const lost = sum(losers.map((s) => s.o.pnlUsd))
  const heldL = losers.filter((s) => s.p.status === 'open')
  const soldL = losers.filter((s) => s.p.status === 'closed')
  const heldLost = sum(heldL.map((s) => s.o.pnlUsd))
  const openPos = a.positions.filter((p) => p.status === 'open')
  const unpricedOpen = openPos.filter((p) => a.outcomes[p.id].pnlUsd === null)
  const unpricedCost = sum(unpricedOpen.map((p) => p.costHeldUsd))
  let cgHeld = null
  let cgLost = null
  if (d.pnl) {
    const r = sum(d.pnl.tokens.map((t) => Math.min(0, t.realized ?? 0)))
    const u = sum(d.pnl.tokens.map((t) => Math.min(0, t.unrealized ?? 0)))
    cgHeld = u
    cgLost = r + u
  }
  const real = verdicts(items)
  const engineAny = findInsights(items).some((i) => i.id !== 'held-losers')
  const mirrorAny = verdicts(items, true).shipped.length > 0
  if (engineAny !== mirrorAny) mismatches++
  let nullNaive = 0
  let nullShipped = 0
  let nullHolm = 0
  const enough = items.length >= MIN_GROUP * 2
  if (enough) {
    for (let k = 0; k < PERMUTATIONS; k++) {
      const v = verdicts(shuffled(items, rand))
      if (v.naive.length) nullNaive++
      if (v.shipped.length) nullShipped++
      if (v.holm.length) nullHolm++
    }
  }
  rows.push({
    wallet: d.wallet,
    trades: a.trades,
    truncated: d.truncated,
    activeDays: a.activeDays,
    perDay: a.tradesPerDay,
    positions: a.positions.length,
    settled: items.length,
    winRate: a.winRate,
    pnl: a.pnl,
    lost,
    heldLosers: heldL.length,
    heldLost,
    heldShare: lost < 0 ? heldLost / lost : null,
    heldMedRet: med(heldL.map((s) => s.o.returnPct ?? 0)),
    heldDead: heldL.filter((s) => (s.o.returnPct ?? 0) <= -90).length,
    soldLosers: soldL.length,
    soldMedRet: med(soldL.map((s) => s.o.returnPct ?? 0)),
    openPositions: openPos.length,
    unpricedOpen: unpricedOpen.length,
    unpricedCost,
    cgHeld,
    cgLost,
    cgShare: cgLost < 0 ? cgHeld / cgLost : null,
    cgTokens: d.pnl?.totalTokens ?? null,
    lensesTested: real.tested,
    naive: real.naive,
    shipped: real.shipped,
    holm: real.holm,
    insights: findInsights(items).map((i) => i.id),
    nullNaive: enough ? nullNaive / PERMUTATIONS : null,
    nullShipped: enough ? nullShipped / PERMUTATIONS : null,
    nullHolm: enough ? nullHolm / PERMUTATIONS : null,
    tradeMs: d.tradeCalls.filter((c) => c.ms !== null).map((c) => c.ms),
  })
}
writeFileSync(`${ROOT}/rows.json`, JSON.stringify(rows, null, 1))

const fmt = (x, d = 0) => (x === null || x === undefined || Number.isNaN(x) ? '-' : Number(x).toFixed(d))
console.log(`dumps ${files.length}, empty ${empty}, bots ${bots}, humans ${rows.length}${VERIFIED ? `, VERIFIED mode: dropped ${droppedUnverified} settled open positions not found in the wallet` : ''}`)
const withLoss = rows.filter((r) => r.lost < 0 && r.settled >= 10)
console.log(`\nhumans with >=10 settled positions and some loss: ${withLoss.length}`)
const shares = withLoss.map((r) => r.heldShare)
console.log(`held-loser share of losses: median ${fmt(med(shares) * 100)}%, p25 ${fmt(q(shares, 0.25) * 100)}%, p75 ${fmt(q(shares, 0.75) * 100)}%`)
console.log(`wallets where held losers >= 50% of losses: ${withLoss.filter((r) => r.heldShare >= 0.5).length}/${withLoss.length}`)
console.log(`wallets where held losers >= 20% and >=5 of them (engine shows insight): ${withLoss.filter((r) => r.insights.includes('held-losers')).length}/${withLoss.length}`)
console.log(`pooled: held losses $${fmt(-sum(withLoss.map((r) => r.heldLost)))} of $${fmt(-sum(withLoss.map((r) => r.lost)))} = ${fmt((sum(withLoss.map((r) => r.heldLost)) / sum(withLoss.map((r) => r.lost))) * 100)}%`)
console.log(`held losers median return per wallet: median ${fmt(med(withLoss.filter((r) => r.heldMedRet !== null).map((r) => r.heldMedRet)))}%; sold losers: ${fmt(med(withLoss.filter((r) => r.soldMedRet !== null).map((r) => r.soldMedRet)))}%`)
const allHeld = sum(withLoss.map((r) => r.heldLosers))
console.log(`held losers total ${allHeld}, down >=90%: ${sum(withLoss.map((r) => r.heldDead))}`)
console.log(`unpriced open positions (excluded): ${sum(rows.map((r) => r.unpricedOpen))} of ${sum(rows.map((r) => r.openPositions))} open, cost $${fmt(sum(rows.map((r) => r.unpricedCost)))}`)
const cg = rows.filter((r) => r.cgShare !== null)
console.log(`\nCoinGecko /pnl all-time: unrealized share of losses median ${fmt(med(cg.map((r) => r.cgShare)) * 100)}% over ${cg.length} wallets; >=50% in ${cg.filter((r) => r.cgShare >= 0.5).length}`)
const tested = rows.filter((r) => r.nullNaive !== null && r.lensesTested > 0)
const share = (f) => `${tested.filter(f).length}/${tested.length}`
const meanPct = (k) => fmt((sum(tested.map((r) => r[k])) / tested.length) * 100)
console.log(`\npattern tests on ${tested.length} wallets (>=10 settled, >=1 testable lens; night excluded); engine/mirror mismatches ${mismatches}`)
console.log(`  lenses testable per wallet: median ${med(tested.map((r) => r.lensesTested))}`)
console.log(`  real data, wallets with >=1 habit: naive ${share((r) => r.naive.length)}, shipped test ${share((r) => r.shipped.length)}, holm ${share((r) => r.holm.length)}`)
console.log(`  shuffled outcomes, mean false-alarm rate per wallet: naive ${meanPct('nullNaive')}%, shipped ${meanPct('nullShipped')}%, holm ${meanPct('nullHolm')}%`)
const tally = (k) => {
  const c = {}
  for (const r of tested) for (const id of r[k]) c[id] = (c[id] ?? 0) + 1
  return JSON.stringify(c)
}
console.log(`  by lens: naive ${tally('naive')}`)
console.log(`  by lens: shipped ${tally('shipped')}`)
console.log(`  by lens: holm ${tally('holm')}`)
const ms = rows.flatMap((r) => r.tradeMs)
console.log(`\nwallet trades latency: n ${ms.length}, median ${fmt(med(ms) / 1000, 1)}s, p90 ${fmt(q(ms, 0.9) / 1000, 1)}s, max ${fmt(Math.max(...ms) / 1000, 1)}s, >20s ${ms.filter((x) => x > 20000).length}`)
