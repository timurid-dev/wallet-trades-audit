import { mkdirSync, writeFileSync } from 'node:fs'
import { analyze } from './tokenlens/src/features/coach/util/analyze.ts'
import { shapeWalletTrades } from './tokenlens/proxy/src/shape.js'

const WALLET = 'Ae9Jupqbu8WFWd6VZVS5EXJ7RZubZddd4QfERSbwzF6M'
const AT = Date.parse('2026-12-05T23:53:12Z') / 1000
const DAY = 86400
const CG = 'https://pro-api.coingecko.com/api/v3'
const RPC = 'https://api.mainnet-beta.solana.com'
const key = process.env.CG_PRO_API_KEY
if (!key) throw new Error('Set CG_PRO_API_KEY')

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
let next = 0

async function rpc(method, params) {
  let last = 'none'
  for (let i = 0; i < 12; i++) {
    const at = Math.max(next, Date.now())
    next = at + 300
    await sleep(Math.max(0, at - Date.now()))
    try {
      const r = await fetch(RPC, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }), signal: AbortSignal.timeout(20000) })
      if (r.ok) {
        const j = await r.json()
        if (j.result !== undefined && j.result !== null) return j.result
        last = JSON.stringify(j.error ?? 'null result')
      } else last = `HTTP ${r.status}`
    } catch (e) {
      last = String(e)
    }
    await sleep(4000)
  }
  throw new Error(`${method} failed: ${last}`)
}

const getTx = (sig) => rpc('getTransaction', [sig, { encoding: 'jsonParsed', maxSupportedTransactionVersion: 1 }])
const keysOf = (tx) => tx.transaction.message.accountKeys.map((k) => k.pubkey)

async function tradesInWindow(w) {
  const to = AT - w * 30 * DAY
  const out = []
  let cursor = null
  do {
    const q = cursor ? `per_page=300&cursor=${encodeURIComponent(cursor)}` : `per_page=300&from=${to - 30 * DAY}&to=${to}`
    const r = await fetch(`${CG}/onchain/networks/solana/wallets/${WALLET}/trades?${q}`, { headers: { 'x-cg-pro-api-key': key }, signal: AbortSignal.timeout(60000) })
    if (!r.ok) throw new Error(`wallet trades HTTP ${r.status}`)
    const page = shapeWalletTrades(await r.json())
    out.push(...page.trades)
    cursor = page.next
  } while (cursor)
  return out
}

async function walletAccounts(mint, openTx) {
  const tx = await getTx(openTx)
  const keys = keysOf(tx)
  const rows = [...tx.meta.preTokenBalances, ...tx.meta.postTokenBalances].filter((b) => b.owner === WALLET && b.mint === mint)
  const current = await rpc('getTokenAccountsByOwner', [WALLET, { mint }, { encoding: 'jsonParsed' }])
  return [...new Set([...rows.map((b) => keys[b.accountIndex]), ...current.value.map((a) => a.pubkey)])]
}

async function balanceAt(account, signatures, t) {
  for (const s of signatures) {
    if (s.err || !s.blockTime || s.blockTime > t) continue
    const tx = await getTx(s.signature)
    const index = keysOf(tx).indexOf(account)
    if (index < 0) continue
    const row = tx.meta.postTokenBalances.find((b) => b.accountIndex === index)
    return { amount: Number(row?.uiTokenAmount.uiAmountString ?? 0), tx: s.signature }
  }
  return { amount: 0, tx: null }
}

async function check(p) {
  const accounts = await walletAccounts(p.mint, p.openTx)
  const row = { mint: p.mint, openTx: p.openTx, heldByEngine: p.heldTokens, walletAccounts: accounts, afterFirstBuy: 0, atScreenshot: 0, lastTx: [] }
  for (const account of accounts) {
    const signatures = await rpc('getSignaturesForAddress', [account, { limit: 1000 }])
    row.afterFirstBuy += (await balanceAt(account, signatures, p.openT)).amount
    const end = await balanceAt(account, signatures, AT)
    row.atScreenshot += end.amount
    if (end.tx) row.lastTx.push(end.tx)
  }
  return row
}

const trades = (await Promise.all([0, 1, 2].map(tradesInWindow))).flat().sort((a, b) => b.t - a.t)
const { positions } = analyze({ trades, pools: {}, candles: {}, prices: {}, tags: {}, tzOffsetMin: 0, now: AT })
const open = positions.filter((p) => p.status === 'open' && p.openT <= AT - DAY)
const queue = [...open]
const rows = []
await Promise.all(
  Array.from({ length: 4 }, async () => {
    while (queue.length) rows.push(await check(queue.shift()))
  }),
)
rows.sort((a, b) => a.mint.localeCompare(b.mint))
mkdirSync('results', { recursive: true })
writeFileSync('results/demo_card_26.json', JSON.stringify({ wallet: WALLET, at: new Date(AT * 1000).toISOString(), positions: rows }, null, 1) + '\n')
console.log(`trades ${trades.length}, open positions older than a day ${rows.length}, distinct mints ${new Set(rows.map((r) => r.mint)).size}`)
console.log(`tokens in the wallet right after the first buy: ${rows.filter((r) => r.afterFirstBuy > 0).length}`)
console.log(`below 5% of the engine's amount at the screenshot: ${rows.filter((r) => r.atScreenshot < 0.05 * r.heldByEngine).length}`)
console.log(`exactly zero at the screenshot: ${rows.filter((r) => r.atScreenshot === 0).length}`)
