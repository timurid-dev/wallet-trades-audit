# wallet-trades-audit

Scripts and results behind the article [My crypto app was wrong about 9 bags out of 10](https://dev.to/tibraid/my-crypto-app-was-wrong-about-9-bags-out-of-10-3ie7), which checks the CoinGecko wallet endpoints and the Tokenlens coach against Solana on-chain data (trade snapshots taken on 18 December 2026, 20:55 to 21:33 UTC; balances read 21:11 to 21:42 UTC).

Two questions:

1. How often do simple "trading habit" rules fire on outcomes that were shuffled at random?
2. When a wallet's trade history says a token is still held, is it in the wallet?

The `results/` folder holds the outputs used in the article:

- `positions_150.json`: the 150 classified positions and the transaction that explains each.
- `missing_sales_51.json`: the 51 missing sales and the rows found for each in the wallet's and the fee payer's trade lists.
- `phantom_buys_71.json`: the 71 buys whose tokens never reached the wallet, with recorded and received amounts.
- `transfer_fee_9.json`: the 9 remaining mints, their Token-2022 transfer fee and the shortfall it explains.
- `sponsored_swaps_60.json`: 60 random swaps paid by one fee payer, the list each was found in, and the top-level programs each transaction calls.
- `demo_card_26.json`: the 26 open positions older than a day that the engine builds for one of the app's demo wallets on 5 December 2026, 23:53 UTC, with the on-chain balance at that minute. The 23 losing tokens on the app card shown in the article are among them.
- `summary.txt`: output of `summarize.py`.
- `habits_raw.txt`, `habits_verified.txt`: output of `analyze_sample.mjs` without and with `VERIFIED=1`.
- `habits_move_hold.txt`: output with `MOVE_HOLD=1`. It repeats a mistake from my first shuffle, which moved the holding time along with the profit. The "sold within 10 minutes" check uses that time, so false alarms of the rank test go up from 14% to 28%.

The `images/` folder holds the article's pictures.

Raw CoinGecko responses are not included; `collect.mjs` fetches a fresh sample with your own key. Every transaction hash in `results/` can be checked in any Solana explorer.

## Requirements

- Node 24, for its built-in TypeScript type stripping, which the scripts use to import the Tokenlens engine. Tested with 24.14.1.
- Python 3, standard library only. Tested with 3.13.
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
| 3. Habit rules on real and shuffled outcomes | `node analyze_sample.mjs`, `VERIFIED=1 node analyze_sample.mjs`, `MOVE_HOLD=1 node analyze_sample.mjs` | stdout |
| 4. Engine's rank test vs Monte Carlo permutation | `node export_groups.mjs && python -I check_ranktest.py` | stdout |
| 5. CoinGecko /pnl on positions that left the wallet | `node diag_gone.mjs` | stdout |
| 6. Classify 150 random positions that left the wallet | `python -I classify_exits.py 150` | `data/exits_v4.json` |
| 7. Check every recorded buy of the phantom positions | `python -I verify_pass_through.py` | `data/pass_through_full.json` |
| 8. Look up missing sales in the wallet's and the fee payer's trade lists | `python -I check_attribution.py 1000 sold_unrecorded`, `python -I check_attribution.py 1000 sold_unrecorded anom`, `python -I check_attribution.py 1000 pass_through` | `data/attribution_*.json` |
| 9. Token-2022 transfer fee of the remaining mints | `python -I check_mint_fee.py` | `data/mint_fees.json` |
| 10. 60 random swaps paid by the busiest fee payer, looked up in both trade lists: 12 from its 1,000 transactions before each of 5 evenly spaced missing sales | `python -I check_sponsored.py` | `data/sponsored_random.json` |
| 11. Numbers and exported results | `python -I summarize.py`, `python -I export_results.py` | `results/` |
| 12. Balances behind the app card in the article (separate from the sample) | `node check_demo_card.mjs` | `results/demo_card_26.json` |

`python -I digest_tx.py <wallet> <signature>` prints the fee payer, signers and per-owner token balance changes of a cached transaction.

## Definitions

- Bot: more than 50 trades per active day (the engine's own rule). Bots are skipped.
- Gone: the wallet's on-chain balance of the mint is below 5% of the amount the engine thinks is held.
- Classes in `classify_exits.py`, decided per transaction by comparing the wallet's on-chain token delta with the delta recorded in its trade list:
  - `pass_through`: a buy is recorded, but the wallet's balance of the token doesn't grow in that transaction. The token is a route hop, or the wallet buys for someone else and forwards the tokens at once, sometimes through a temporary account it closes in the same transaction.
  - `sold_unrecorded`: the wallet's tokens leave, SOL or a stablecoin comes back to the wallet, and the leg that sells the token is not in the wallet's trade list. A later hop of the same transaction may be there.
  - `transferred`: the tokens go to another owner and nothing comes back to the wallet in that transaction.
  - `other`: the wallet received less than the recorded amount and nobody else gained the token in that transaction. All 9 cases in this sample are Token-2022 transfer fees (`check_mint_fee.py`).
  - `burned`: the tokens were burned.

## Limits

- Wallets come from buyers in trending, top-volume and new Solana pools on one day, so the sample leans toward memecoin traders.
- The bot rule lets through some executor and bundle wallets.
- Balances were read 0.01 to 0.74 hours (median 0.2) after each wallet's trade snapshot.
- The scripts describe what the trade lists contain. They do not show how CoinGecko assigns trades to wallets.
- The check of sponsored swaps covers one fee payer and five windows of a few minutes.
- Re-running `collect.mjs` gives a different sample.

## License

Apache-2.0, same as Tokenlens.
