# wallet-trades-audit

Scripts and results behind the article on checking the CoinGecko wallet endpoints and the Tokenlens coach against Solana on-chain data (trade snapshots taken on 18 December 2026, 20:55 to 21:33 UTC; balances read 21:11 to 21:42 UTC).

Two questions:

1. How often do simple "trading habit" rules fire on outcomes that were shuffled at random?
2. When a wallet's trade history says a token is still held, is it in the wallet?

The `results/` folder holds the outputs used in the article. Raw CoinGecko responses are not included; `collect.mjs` fetches a fresh sample with your own key. Every transaction hash in `results/` can be checked in any Solana explorer.

## Requirements

- Node 24 (built-in TypeScript type stripping is used to import the Tokenlens engine).
- Python 3.11+ (standard library only).
- A CoinGecko API key with access to the wallet endpoints (Analyst plan or above), in `CG_PRO_API_KEY`.
- The public Solana RPC (`api.mainnet-beta.solana.com`). Scripts sleep and retry on HTTP 429, so the RPC steps are slow.
- Tokenlens engine at commit `16de3d4`:

```
git clone https://github.com/timurid-dev/tokenlens.git tokenlens
git -C tokenlens checkout 16de3d4
```

## Pipeline

| Step | Command | Output |
|---|---|---|
| 1. Sample wallets and fetch their data (about 9,000 API calls) | `TARGET=200 MAX_CAND=480 SPACING=240 WORKERS=10 node collect.mjs` | `data/dump/`, `data/candidates.json` |
| 2. On-chain balances of open positions | `ALL=1 node rpc_check.mjs`, then `node rpc_check.mjs` | `data/balances.json`, `data/gone.json` |
| 3. Habit rules on real and shuffled outcomes | `node analyze_sample.mjs`, `VERIFIED=1 node analyze_sample.mjs` | stdout |
| 4. Engine's rank test vs Monte Carlo permutation | `node export_groups.mjs && python -I check_ranktest.py` | stdout |
| 5. CoinGecko /pnl on positions that left the wallet | `node diag_gone.mjs` | stdout |
| 6. Classify 150 random positions that left the wallet | `python -I classify_exits.py 150` | `data/exits_v4.json` |
| 7. Check every recorded buy of the phantom positions | `python -I verify_pass_through.py` | `data/pass_through_full.json` |
| 8. Look up missing sales in the wallet's and the fee payer's trade lists | `python -I check_attribution.py 1000 sold_unrecorded`, `python -I check_attribution.py 1000 sold_unrecorded anom`, `python -I check_attribution.py 1000 pass_through` | `data/attribution_*.json` |
| 9. Token-2022 transfer fee of the remaining mints | `python -I check_mint_fee.py` | `data/mint_fees.json` |
| 10. 60 random swaps paid by the busiest fee payer (12 from each of its 1,000-transaction windows before 5 evenly spaced missing sales), looked up in both trade lists | `python -I check_sponsored.py` | `data/sponsored_random.json` |
| 11. Numbers and exported results | `python -I summarize.py`, `python -I export_results.py` | `results/` |

`python -I digest_tx.py <wallet> <signature>` prints the fee payer, signers and per-owner token balance changes of a cached transaction.

## Definitions

- Bot: more than 50 trades per active day (the engine's own rule). Bots are skipped.
- Gone: the wallet's on-chain balance of the mint is below 5% of the amount the engine thinks is held.
- Classes in `classify_exits.py`, decided per transaction by comparing the wallet's on-chain token delta with the delta recorded in its trade list:
  - `pass_through`: a buy is recorded, but the tokens never reach a token account owned by the wallet.
  - `sold_unrecorded`: the wallet's tokens leave, SOL or a stablecoin comes back to the wallet, and the sale is not in the wallet's trade list.
  - `transferred`: the tokens go to another owner and nothing comes back to the wallet in that transaction.
  - `other`: the wallet received less than the recorded amount and nobody else gained the token in that transaction. All 9 cases in this sample are Token-2022 transfer fees (`check_mint_fee.py`).
  - `burned`: the tokens were burned.

## Limits

- Wallets come from buyers in trending, top-volume and new Solana pools on one day, so the sample leans toward memecoin traders.
- The bot rule lets through some executor and bundle wallets.
- Balances were read 0.01 to 0.74 hours after each wallet's trade snapshot.
- The scripts describe what the trade lists contain. They do not show how CoinGecko assigns trades to wallets.
- Re-running `collect.mjs` gives a different sample.

## License

Apache-2.0, same as Tokenlens.
