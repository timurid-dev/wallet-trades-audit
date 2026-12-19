import { fileURLToPath } from 'node:url'
import { readFileSync, readdirSync, writeFileSync, existsSync } from 'node:fs'
import { analyze } from './tokenlens/src/features/coach/util/analyze.ts'
import { scored } from './tokenlens/src/features/coach/util/insights.ts'

const ROOT = process.env.DATA_DIR || fileURLToPath(new URL('./data', import.meta.url))
const OUT = `${ROOT}/balances.json`
const RPC = 'https://api.mainnet-beta.solana.com'
const PROGRAMS = ['TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA', 'TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb']
const cache = existsSync(OUT) ? JSON.parse(readFileSync(OUT, 'utf8')) : {}

async function rpc(method, params) {
  for (let i = 0; i < 4; i++) {
    await new Promise((r) => setTimeout(r, 400 + i * 3000))
    try {
      const r = await fetch(RPC, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }), signal: AbortSignal.timeout(60000) })
      if (r.status === 429) continue
      const j = await r.json()
      if (j.error) return { error: j.error.message }
      return { result: j.result }
    } catch (e) {}
  }
  return { error: 'failed' }
}

async function balances(wallet) {
  if (cache[wallet]) return cache[wallet]
  const out = {}
  for (const program of PROGRAMS) {
    const r = await rpc('getTokenAccountsByOwner', [wallet, { programId: program }, { encoding: 'jsonParsed' }])
    if (r.error) return { error: r.error }
    for (const a of r.result.value) {
      const info = a.account.data.parsed.info
      out[info.mint] = (out[info.mint] ?? 0) + Number(info.tokenAmount.uiAmountString ?? 0)
    }
  }
  cache[wallet] = { at: Math.floor(Date.now() / 1000), mints: out }
  writeFileSync(OUT, JSON.stringify(cache))
  return cache[wallet]
}

let walletsChecked = 0
let walletsFailed = 0
const gone = []
const openStat = {}
const stat = { held: 0, partial: 0, gone: 0, more: 0, usdHeld: 0, usdGone: 0 }
for (const f of readdirSync(`${ROOT}/dump`)) {
  const d = JSON.parse(readFileSync(`${ROOT}/dump/${f}`, 'utf8'))
  if (!d.trades.length || d.bot) continue
  const a = analyze({ trades: d.trades, pools: d.pools, candles: d.candles, prices: d.prices, tags: {}, tzOffsetMin: 0, now: d.now })
  if (a.botLike) continue
  const held = scored(a.positions, a.ctx, a.outcomes).filter((s) => s.p.status === 'open' && s.o.pnlUsd < 0)
  const openAll = a.positions.filter((p) => p.status === 'open')
  if (process.env.ALL ? !openAll.length : !held.length) continue
  const b = await balances(d.wallet)
  if (b.error) {
    walletsFailed++
    console.log(d.wallet.slice(0, 6), 'rpc error', b.error)
    continue
  }
  walletsChecked++
  for (const p of openAll) {
    const r = (b.mints[p.mint] ?? 0) / p.heldTokens
    const k = r >= 0.95 && r <= 1.05 ? 'held' : r > 1.05 ? 'more' : r >= 0.05 ? 'partial' : 'gone'
    openStat[k] = (openStat[k] ?? 0) + 1
  }
  for (const s of held) {
    const have = b.mints[s.p.mint] ?? 0
    const ratio = have / s.p.heldTokens
    const k = ratio >= 0.95 && ratio <= 1.05 ? 'held' : ratio > 1.05 ? 'more' : ratio >= 0.05 ? 'partial' : 'gone'
    stat[k]++
    if (k === 'gone') {
      stat.usdGone += s.o.pnlUsd
      gone.push({ wallet: d.wallet, mint: s.p.mint, pool: s.p.pool, openT: s.p.openT, heldTokens: s.p.heldTokens, pnlUsd: s.o.pnlUsd, costHeldUsd: s.p.costHeldUsd })
    }
    else stat.usdHeld += s.o.pnlUsd
  }
}
if (!process.env.ALL) writeFileSync(`${ROOT}/gone.json`, JSON.stringify(gone))
console.log(`wallets checked ${walletsChecked}, failed ${walletsFailed}`)
console.log(`held losers by on-chain balance now: ${JSON.stringify(stat)}`)
console.log(`all open positions in checked wallets: ${JSON.stringify(openStat)}`)
