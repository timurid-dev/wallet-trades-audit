import { fileURLToPath } from 'node:url'
import { readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { analyze } from './tokenlens/src/features/coach/util/analyze.ts'
import { scored, MIN_GROUP } from './tokenlens/src/features/coach/util/insights.ts'
import { rankTest } from './tokenlens/src/features/coach/util/stats.ts'
const ROOT = process.env.DATA_DIR || fileURLToPath(new URL('./data', import.meta.url))
const lenses = [
  ['run-up', (s) => (s.c.runUpPct === null ? null : s.c.runUpPct >= 100)],
  ['new-pool', (s) => (s.c.poolAgeH === null ? null : s.c.poolAgeH < 24)],
  ['after-loss', (s) => s.c.afterLoss],
  ['quick-flip', (s) => (s.p.status === 'closed' ? s.o.holdSec < 600 : false)],
]
const out = []
for (const f of readdirSync(`${ROOT}/dump`)) {
  const d = JSON.parse(readFileSync(`${ROOT}/dump/${f}`, 'utf8'))
  if (!d.trades.length || d.bot) continue
  const a = analyze({ trades: d.trades, pools: d.pools, candles: d.candles, prices: d.prices, tags: {}, tzOffsetMin: 0, now: d.now })
  const items = scored(a.positions, a.ctx, a.outcomes)
  for (const [id, test] of lenses) {
    const x = [], y = []
    for (const s of items) {
      const r = test(s)
      if (r === true) x.push(s.o.returnPct ?? 0)
      else if (r === false) y.push(s.o.returnPct ?? 0)
    }
    if (x.length < MIN_GROUP || y.length < MIN_GROUP) continue
    const t = rankTest(x, y)
    out.push({ wallet: d.wallet.slice(0, 6), id, x, y, p: t.p, sup: t.superiority })
  }
}
writeFileSync(`${ROOT}/lens_groups.json`, JSON.stringify(out))
console.log('groups', out.length)
