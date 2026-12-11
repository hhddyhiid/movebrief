# MoveBrief

**What moved on Solana, and who moved it.**

MoveBrief reads the trades behind a Solana token's move, splits them into buys and sells, counts the wallets on each
side, names the pool and the address with the largest share of that volume — then fetches the largest trade from the
Solana RPC and compares that one trade's token amount and fee payer with what the index reports. One screen per token. One digest for the day, as text.

- Live app → **https://check.amerb.com/movebrief**
- The digest as text → **https://check.amerb.com/movebrief/digest.txt**
- Demo video (2 min) → **https://check.amerb.com/movebrief/demo.mp4**
- JSON for one token → `https://check.amerb.com/movebrief/api/brief/<mint>`
- Brief any token from the page → paste its mint into **https://check.amerb.com/movebrief/lookup?mint=<mint>** (`/brief/<mint>` directly also works)

![Today's brief](docs/screenshots/home.png)

| One token, full attribution | The chain check |
|---|---|
| ![Brief](docs/screenshots/brief-top.png) | ![Full brief](docs/screenshots/brief-full.png) |

---

## The problem

“BONK is up 12%” is a price line, not an answer. The questions a reader actually has are: was it bought or sold, by how
many wallets or by one, through which pool, against how much liquidity, and did that trade really settle on chain? A
chart cannot say any of it, and a headline says it without evidence.

MoveBrief answers those questions from the trades themselves, and it prints the rows it used.

## What the page says

For each token in the brief:

- **A verdict with its reasons** — `broad buying`, `one wallet's bid`, `two-way churn`, `one wallet's exit`,
  `broad selling` — every label printed with the numbers that produced it, so a reader can apply a different threshold
  and disagree.
- **The flow** — buy USD and sell USD, trade counts, net, distinct wallets, the largest single trade and its share, the
  busiest wallet's share.
- **Where it traded** — every pool with 24h volume, its share of the volume, liquidity and price change, linked to
  GeckoTerminal.
- **The wallets behind it** — the top five public addresses by volume, with buy and sell totals.
- **What the chain says** — the largest trade (up to two) is fetched by signature with `getTransaction`
  (`maxSupportedTransactionVersion: 1`) and compared with the indexed row: the largest single movement of that token in
  the transaction, the slot it settled in, the fee, and whether the signer is the wallet CoinGecko attributes the trade
  to.
- **What was being said** — CoinGecko headlines tied to the coin, or an explicit “no headline CoinGecko ties to this
  coin”, never a guessed match.
- **The digest** — the same briefs as plain text, published at `/digest.txt` for a channel or a post.

Every verdict, flow figure and percentage is MoveBrief's own calculation and is labelled that way. Nothing here is
financial advice; a verdict describes the trades, not the future.

## How the CoinGecko API is used

CoinGecko is the whole data layer: there is no trade, pool or price on the page that does not come from it.

| Endpoint | What MoveBrief does with it |
|---|---|
| `/onchain/networks/solana/trending_pools?duration=24h` | Chooses which tokens get briefed — the tokens whose pools are actually being traded, in order, skipping stables and wrapped SOL |
| `/onchain/networks/solana/tokens/{mint}/pools` | Every pool: reserve, 24h volume, 24h/1h/5m price change, transaction counts — liquidity, turnover, weighted price change and the pool table |
| `/onchain/networks/solana/tokens/{mint}/info` | Name, symbol, logo, GT score, holder distribution |
| `/onchain/simple/networks/solana/token_price/{mint}` | The token price on the page |
| `/onchain/networks/solana/pools/{pool}/trades?trade_volume_in_usd_greater_than=100` | The trades themselves, read per pool for the token's three busiest pools, merged and de-duplicated — every flow figure and every verdict |
| `/news` | Headlines and their `related_coin_ids`, matched to the coin |

Attribution appears on every page footer ("Market, pool, trade and news data provided by CoinGecko", "On-chain data
provided by GeckoTerminal") and the method page lists each endpoint. The key stays in the server environment; the repo
ships an `.env.example` with an empty value.

## How Solana is used

The chain is used as the check on the index, not as decoration:

- **`getTransaction`** on each of the largest trades, at `maxSupportedTransactionVersion: 1` so a
  version-1 transaction parses instead of failing the request. The transaction's own `preTokenBalances` and
  `postTokenBalances` are diffed per account, and the largest single movement of this mint is compared with the size
  CoinGecko reports. On BONK that lands at **0.00% difference** on both checked trades.
- **The signer** is read from the transaction's first account key and compared with the wallet CoinGecko attributes the
  trade to; the page says whether they match instead of assuming it.
- **`getSlot`** stamps every brief with the slot it was assembled at.

There is no wallet connection and nothing is signed: MoveBrief reads settlements, it never makes one.

## What the numbers are, and what they are not

- **The window is not a day.** It is the latest trades above a $100 floor in the token's three busiest pools (up to 400
  rows). For a heavily traded token that is the last hour; for a quiet one it is most of a day. The brief prints the
  window's own first and last trade rather than claiming “24h”, and every card on the front page carries that window
  next to the 24-hour price change, because the two are different spans. Nothing on the page says a sampled flow
  caused the 24-hour price move; the verdict classifies the sample, and the digest says so in its footer.
- **The chain check is a sample of the sample.** One or two of the largest trades are compared with the chain: that
  trade's token amount and its fee payer. The dollar valuation of the rows, the totals and the verdict are not
  re-checked by it, and a fee-payer match is not an independent proof of the economic trader. The page states both.
- **The verdict is a rule, not a model.** Direction (net flow against volume), concentration (one wallet ≥35% or one
  trade ≥30%), breadth (≥25 wallets), venue (≥70% of volume in one pool) and depth (turnover ≥1× or liquidity <$50k).
  Each threshold is printed next to the number it was applied to.
- **Wash trading is invisible.** Two wallets trading with each other look like volume. Concentration can be called out;
  intent cannot.
- **A wallet is an address.** MoveBrief never labels one as a team, a fund or a bot.
- **The trades endpoint is per pool.** The token-level trades endpoint ignores its volume parameter and returns only the
  token's busiest venue; reading three pools is what makes the flow cross-venue. That is why the page reads pools.

## Run it

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # COINGECKO_API_KEY=your key
python3 app.py                # http://127.0.0.1:8812
```

Tests (23, no network — they replay captured CoinGecko and Solana responses in `tests/fixtures/`):

```bash
python3 -m pytest -q
```

The digest is generated on demand and kept warm by a background refresher, so a visitor does not pay the cold cost.

Deploy: `python3 build/longtail/deploy.py movebrief 8812` (systemd + gunicorn behind nginx), or
`docker build -t movebrief . && docker run -p 8812:8812 --env-file .env movebrief`.

## Attribution

Market, pool, trade and news data provided by [CoinGecko](https://www.coingecko.com/en/api) ·
On-chain data provided by [GeckoTerminal](https://www.geckoterminal.com/) ·
The largest sampled trades compared with the Solana RPC (token amount and fee payer only).

Verdicts, flow figures, shares and labels are MoveBrief's own calculations, not CoinGecko fields.

Built for the CoinGecko × Superteam **Long Tail** hackathon, Analytics, Data & Media track, 1–15 December 2026. New
work, started 11 December 2026.
