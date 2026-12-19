import { fileURLToPath } from 'node:url'
import { readFileSync, writeFileSync, existsSync, mkdirSync, appendFileSync } from 'node:fs'
import { positionsToEnrich, openMints, MAX_TRADES, BOT_TRADES_PER_DAY } from './tokenlens/src/features/coach/util/analyze.ts'
import { shapeWalletTrades, shapePnl, shapePools, shapeCandles } from './tokenlens/proxy/src/shape.js'

const ROOT = process.env.DATA_DIR || fileURLToPath(new URL('./data', import.meta.url))
const DUMP = `${ROOT}/dump`
const LOG = `${ROOT}/collect.log`
mkdirSync(DUMP, { recursive: true })
const KEY = process.env.CG_PRO_API_KEY
if (!KEY) throw new Error('Set CG_PRO_API_KEY')
const B = 'https://pro-api.coingecko.com/api/v3'
const DAY = 86400
const SPACING_MS = Number(process.env.SPACING ?? 400)
const TARGET_HUMANS = Number(process.env.TARGET ?? 120)
const MAX_CANDIDATES = Number(process.env.MAX_CAND ?? 260)
const WALLET_WORKERS = Number(process.env.WORKERS ?? 8)

const log = (s) => {
  console.log(s)
  appendFileSync(LOG, s + '\n')
}

let nextSlot = 0
async function slot() {
  const now = Date.now()
  const at = Math.max(now, nextSlot)
  nextSlot = at + SPACING_MS
  if (at > now) await new Promise((r) => setTimeout(r, at - now))
}

const calls = []
async function get(path, kind) {
  for (let i = 0; i < 3; i++) {
    await slot()
    const t = Date.now()
    try {
      const r = await fetch(B + path, { headers: { 'x-cg-pro-api-key': KEY, accept: 'application/json' }, signal: AbortSignal.timeout(150000) })
      const ms = Date.now() - t
      calls.push({ kind, ms, status: r.status })
      if (r.ok) return { body: await r.json(), ms }
      const text = (await r.text()).slice(0, 160)
      if (r.status === 400 || r.status === 404) return { error: `HTTP ${r.status} ${text}`, ms }
      log(`  retry ${kind} HTTP ${r.status} ${text}`)
    } catch (e) {
      calls.push({ kind, ms: Date.now() - t, status: 'err' })
      log(`  retry ${kind} ${String(e).slice(0, 80)}`)
    }
    await new Promise((r) => setTimeout(r, 3000 * (i + 1)))
  }
  return { error: 'failed' }
}

function rng(seed) {
  return () => {
    seed |= 0
    seed = (seed + 0x6d2b79f5) | 0
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

async function sample() {
  const file = `${ROOT}/candidates.json`
  if (existsSync(file)) return JSON.parse(readFileSync(file, 'utf8'))
  const lists = []
  for (const d of ['5m', '1h', '6h', '24h']) for (const p of [1, 2]) lists.push([`trending_${d}`, `/onchain/networks/solana/trending_pools?duration=${d}&page=${p}`])
  for (const p of [1, 2, 3]) lists.push(['top_volume', `/onchain/networks/solana/pools?page=${p}&sort=h24_volume_usd_desc`])
  for (const p of [1, 2]) lists.push(['new', `/onchain/networks/solana/new_pools?page=${p}`])
  const pools = new Map()
  for (const [src, path] of lists) {
    const r = await get(path, 'pool_list')
    for (const d of r.body?.data ?? []) {
      const a = d.attributes?.address
      if (a && !pools.has(a)) pools.set(a, { src, name: d.attributes?.name ?? '' })
    }
  }
  log(`pools ${pools.size}`)
  const buyers = new Map()
  for (const [pool, meta] of pools) {
    const r = await get(`/onchain/networks/solana/pools/${pool}/trades?trade_volume_in_usd_greater_than=10`, 'pool_trades')
    for (const d of r.body?.data ?? []) {
      const a = d.attributes
      if (a?.kind !== 'buy' || !a.tx_from_address) continue
      const b = buyers.get(a.tx_from_address) ?? { pools: new Set(), src: new Set() }
      b.pools.add(pool)
      b.src.add(meta.src)
      buyers.set(a.tx_from_address, b)
    }
  }
  const list = [...buyers.entries()].map(([w, b]) => ({ wallet: w, pools: b.pools.size, src: [...b.src] }))
  const rand = rng(20261219)
  for (let i = list.length - 1; i > 0; i--) {
    const j = Math.floor(rand() * (i + 1))
    ;[list[i], list[j]] = [list[j], list[i]]
  }
  const out = { createdAt: Math.floor(Date.now() / 1000), pools: pools.size, poolSources: Object.fromEntries([...pools].map(([k, v]) => [k, v.src])), buyers: list.length, list }
  writeFileSync(file, JSON.stringify(out))
  log(`buyers ${list.length}`)
  return out
}

async function collect(wallet) {
  const t0 = Date.now()
  const pnl = await get(`/onchain/wallets/${wallet}/pnl?networks=solana&per_page=300&sort=total_buy_usd_desc`, 'pnl')
  const now = Math.floor(Date.now() / 1000 / 600) * 600 - 600
  const trades = []
  const tradeCalls = []
  let truncated = false
  for (let w = 0; w < 3 && trades.length < MAX_TRADES; w++) {
    const to = now - w * 30 * DAY
    const from = to - 30 * DAY
    let cursor = null
    for (let page = 0; page < 4; page++) {
      const q = cursor ? `per_page=300&cursor=${encodeURIComponent(cursor)}` : `per_page=300&from=${from}&to=${to}`
      const r = await get(`/onchain/networks/solana/wallets/${wallet}/trades?${q}`, 'wallet_trades')
      tradeCalls.push({ window: w, page, ms: r.ms ?? null, ok: !r.error })
      if (r.error) {
        log(`  ${wallet.slice(0, 6)} trades error ${r.error}`)
        break
      }
      const s = shapeWalletTrades(r.body)
      trades.push(...s.trades)
      cursor = s.next
      if (!cursor || trades.length >= MAX_TRADES) break
    }
    if (cursor) truncated = true
  }
  const kept = trades.sort((a, b) => b.t - a.t).slice(0, MAX_TRADES)
  const days = new Set(kept.map((t) => Math.floor(t.t / DAY)))
  const perDay = days.size ? kept.length / days.size : 0
  const bot = perDay > BOT_TRADES_PER_DAY
  const pools = {}
  const candles = {}
  const prices = {}
  if (!bot && kept.length) {
    const targets = positionsToEnrich(kept)
    const poolIds = [...new Set(targets.map((p) => p.pool))]
    for (let i = 0; i < poolIds.length; i += 30) {
      const r = await get(`/onchain/networks/solana/pools/multi/${poolIds.slice(i, i + 30).join(',')}`, 'pools_multi')
      if (r.body) for (const p of shapePools(r.body).pools) pools[p.address] = p
    }
    const queue = [...targets]
    await Promise.all(
      Array.from({ length: 3 }, async () => {
        while (queue.length) {
          const p = queue.shift()
          const r = await get(`/onchain/networks/solana/pools/${p.pool}/ohlcv/hour?aggregate=1&before_timestamp=${p.openT}&limit=25&currency=usd&token=${p.mint}`, 'ohlcv')
          if (r.body) candles[p.id] = shapeCandles(r.body).candles
        }
      }),
    )
    const mints = openMints(kept)
    for (let i = 0; i < mints.length; i += 30) {
      const r = await get(`/onchain/simple/networks/solana/token_price/${mints.slice(i, i + 30).join(',')}`, 'prices')
      const attrs = r.body?.data?.attributes?.token_prices ?? {}
      for (const [m, v] of Object.entries(attrs)) if (v !== null && Number.isFinite(Number(v))) prices[m] = Number(v)
    }
  }
  const nowT = Math.floor(Date.now() / 1000)
  writeFileSync(
    `${DUMP}/${wallet}.json`,
    JSON.stringify({ wallet, trades: kept, truncated, pools, candles, prices, now: nowT, pnl: pnl.body ? shapePnl(pnl.body) : null, pnlError: pnl.error ?? null, tradeCalls, bot, perDay }),
  )
  log(`${wallet.slice(0, 6)} trades ${kept.length}${truncated ? '+' : ''} days ${days.size} perDay ${perDay.toFixed(1)}${bot ? ' BOT' : ''} pools ${Object.keys(pools).length} candles ${Object.keys(candles).length} prices ${Object.keys(prices).length} ${((Date.now() - t0) / 1000).toFixed(0)}s`)
  return { bot, empty: kept.length === 0 }
}

const s = await sample()
let humans = 0
let done = 0
for (const c of s.list.slice(0, MAX_CANDIDATES)) {
  if (existsSync(`${DUMP}/${c.wallet}.json`)) {
    const d = JSON.parse(readFileSync(`${DUMP}/${c.wallet}.json`, 'utf8'))
    if (!d.bot && d.trades.length) humans++
  }
}
const queue = s.list.slice(0, MAX_CANDIDATES).filter((c) => !existsSync(`${DUMP}/${c.wallet}.json`))
log(`start: candidates ${queue.length} left, humans so far ${humans}, target ${TARGET_HUMANS}`)
await Promise.all(
  Array.from({ length: WALLET_WORKERS }, async () => {
    while (queue.length && humans < TARGET_HUMANS) {
      const c = queue.shift()
      try {
        const r = await collect(c.wallet)
        if (!r.bot && !r.empty) humans++
      } catch (e) {
        log(`  ${c.wallet.slice(0, 6)} crash ${String(e).slice(0, 120)}`)
      }
      done++
      if (done % 10 === 0) log(`progress: ${done} wallets, humans ${humans}, calls ${calls.length}`)
    }
  }),
)
writeFileSync(`${ROOT}/calls_${Date.now()}.json`, JSON.stringify(calls))
log(`done: ${done} wallets, humans ${humans}, calls ${calls.length}`)
