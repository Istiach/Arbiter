# Arbvantage Academy — GitBook Snapshot

- **Source**: https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw
- **Last Checked**: 2026-12-20
- **Next Scheduled Check**: 2026-12-27
- **Check Cadence**: Weekly (when working in this project) or on demand
- **Page Count**: 8
- **GitBook Meta**: `generator: GitBook (86b170f)`, `robots: noindex, nofollow`

## Page Index

1. [Arbvantage Academy](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw)
2. [01 · How Arbvantage works](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/how-arbvantage-works)
3. [02 · Price arbitrage](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/price-arbitrage)
4. [03 · Funding rate arbitrage](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/funding-rate-arbitrage)
5. [04 · Basis trading](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/basis-trading)
6. [05 · Spot-perp rolling](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/spot-perp-rolling)
7. [06 · Perp-perp rolling](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/perp-perp-rolling)
8. [Spread trading quick reference](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/quick-reference)

## Change Log

- 2026-12-15: Initial full verbatim snapshot of all 8 pages.
- 2026-12-20: No content changes detected (all 8 pages verified identical against live GitBook).

---

## Page 0: Arbvantage Academy | Arbvantage

- **URL**: `https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw`
- **HTTP Status**: `200 OK`
- **On This Page**: `Follow your first spread` (`#follow-your-first-spread`), `Choose a lesson` (`#choose-a-lesson`), `How to read the examples` (`#how-to-read-the-examples`)

# Arbvantage Academy

What’s the price of Bitcoin? It depends on the exchange. At the same instant, two markets can quote different prices for exposure to the same bitcoin. The difference is the **spread**.

Open the free Arbvantage demo (https://arbvantage.com/) and select **Start free** to practice with **$10,000 in virtual funds**, live prices and no payment card. You can follow every example here without opening a position.

[Image caption]: The launch demo shows a Gate.io buy and a Deribit sell together in one account.
*One account, two markets. The launch example pairs a long on Gate.io with a short on Deribit.*

### Follow your first spread
Imagine buying 1 BTC of exposure for $46,600 and selling the same amount on another exchange for $46,750. You now have a long that gains when its price rises and a short that gains when its price falls. Each position is a **leg**.

If both prices rise by $100, the two changes offset. If the prices meet instead, the pair captures the original $150 gap before costs. The difference between those outcomes is why traders track both prices. Compare maker–taker and maker–maker in Lesson 02 (`/K3AhDDaJIYEODqyi1Sfw/price-arbitrage`).

### Choose a lesson
| Lesson | Question you’ll answer |
| --- | --- |
| 01 · How Arbvantage works | What can I do in the demo, and how would the proposed Funded model work? |
| 02 · Price arbitrage | How much of a $150 gap remains after maker–taker fees? |
| 03 · Funding rate arbitrage | Can a long and a short both receive funding? |
| 04 · Basis trading | What changes when a contract has an expiry date? |
| 05 · Spot-perp rolling | How do I move the short while keeping the same bitcoin? |
| 06 · Perp-perp rolling | What happens when both positions move between exchanges? |
| Quick reference | Which formulas and risk checks should I keep beside the scanner? |

If you’re new to spreads, start with the first two lessons. If you already trade perpetual contracts, start with the funding calculation in Lesson 03.

[Image caption]: The free Arbvantage demo shows a simulated $10,000 balance and live prices.

### How to read the examples
Screenshots show the Academy’s worked examples. Prices, rates and annual curves illustrate how the calculations work. They are neither live quotes nor performance forecasts. Where examples compare USD, USDT and USDC, they assume equal value unless stated otherwise.

> Warning: The demo uses virtual funds and makes no real payouts. A hedge can still lose money through a widening spread, a funding reversal, fees or an order that fails to fill. Check the current contract and account terms before relying on any example.

Start here → 01 · How Arbvantage works (`/K3AhDDaJIYEODqyi1Sfw/how-arbvantage-works`)
Next: 01 · How Arbvantage works

---

## Page 1: 01 · How Arbvantage works | Arbvantage

- **URL**: `https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/how-arbvantage-works`
- **HTTP Status**: `200 OK`
- **On This Page**: `What you can do in the demo`, `How Funded would work`, `Follow a $50 profit`, `Account rules and the loss limit`, `Access fee and refund`

# 01 · How Arbvantage works

If a trade makes $50, who pays the trader? The answer depends on the account. The free demo has no real payouts. The proposed Funded model describes how the trading desk could use its own capital to copy selected trades.

### What you can do in the demo

Arbvantage was built by a private trading firm looking for traders whose strategies it could scale. The team reports more than **$5 billion in trading volume in 2025**. Volume measures how much the desk traded. It says nothing about the desk’s profit.

Arbvantage brings prices from eight exchanges into one virtual account. You don’t need to open a separate account at each venue. Arbvantage operates the simulator and is not your broker.

[Image: `01-exchanges.jpg`, `alt=""`]
*Caption:* Binance, Bybit, OKX, Bitget, Gate, KuCoin, Deribit and Kraken feed one Arbvantage account.

- Select **Start free** on [Arbvantage](https://arbvantage.com/). You get $10,000 in virtual funds, live prices and the full knowledge base.
- Open **Scanner**. Choose **Price** to find price differences or **Funding** to compare payments on perpetual contracts.
- Select **Trade** to load both markets. Check the contract, size, price and funding on each side.
- Use **ATM (Automated Trade Management)** to manage the paired positions. Confirm the quantity filled on each leg.

| Setting in the lessons | What it means |
| --- | --- |
| Maker fee · 0% | An order rests on the book and adds liquidity before filling. |
| Taker fee · 0.03% | An order removes available liquidity. Each $10,000 filled costs $3 at this rate. |
| Hedged position · up to 20× | Matched exposure offsets common price changes. A widening gap can still cause losses. |
| Directional position · up to 10× | An unpaired position gains or loses as that market moves. |

A limit order that crosses the current market can incur a taker fee. Check the actual fill before entering a fee in your calculation.

### How Funded would work

> **Information:** These are the proposed terms described in the Academy. You can register interest. Check [Arbvantage](https://arbvantage.com/) for availability and final terms before paying anything.

The trader would still place orders in a virtual account. The desk could copy selected trades on real exchanges using firm capital. Profits from those copies would fund payouts. If the copy lost money, the desk would take that loss too.

#### Follow a $50 profit

| Recipient | Share | Amount |
| --- | --- | --- |
| Trader | 80% | $40 |
| Inviter, or Arbvantage if there was no inviter | 20% | $10 |

[Image: `01-split.jpg`, `alt=""`]
*Caption:* A $50 profit splits into $40 for the trader and $10 for the inviter or firm.

Only profits would be withdrawable. The proposed model allows same-day payment in USDT or USDC with no profit target or waiting period. The virtual starting balance and access fee are separate from withdrawable profit.

#### Account rules and the loss limit

There would be no qualifying challenge, time limit or consistency rule. Arbitrage, hedging and automated trading would be allowed. Market manipulation and exploiting platform errors would be prohibited.

The **5% loss limit is fixed**. On a $10,000 account, the account closes if equity reaches $9,500. An increase to $10,800 leaves that floor at $9,500. Open losses count toward equity, even if neither leg has been closed.

[Image: `01-stop.jpg`, `alt=""`]
*Caption:* The equity curve rises and falls while the account floor remains fixed at $9,500.

#### Access fee and refund

The proposed one-time fee for a $10,000 account is **$500 plus VAT**. It buys access and cannot be withdrawn as a deposit. Under the example terms, reaching **$7 million in taker volume** without hitting the loss limit would qualify for a **$500 refund**. VAT is excluded. Maker volume does not count toward that threshold.

The firm would earn a share of taker fees. On copied maker orders, an exchange may also pay a rebate, part of which the firm could retain while the trader pays zero maker fees.

**Check your understanding.** If the balance shows $10,100 and open losses are $600, equity is $9,500. The example account has reached its stop even though the balance alone looks healthy.

Next → [02 · Work through a Bitcoin price spread](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/price-arbitrage)
Previous: [Arbvantage Academy](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw) | Next: [02 · Price arbitrage](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/price-arbitrage)

---

## Page 2: 02 · Price arbitrage | Arbvantage

- **URL**: `https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/price-arbitrage`
- **HTTP Status**: `200 OK`
- **On This Page**: `Find the gap in Scanner`, `Read the sign before choosing sides`, `Match 1 BTC with maker–taker orders`, `Four fills, two taker fees`, `What if the gap widens?`

# 02 · Price arbitrage

A $150 gap between two Bitcoin contracts leaves about **$122 after trading fees** in this example. We use **maker–taker** on both entry and exit. Each time, one order adds liquidity and the other takes it.

### Find the gap in Scanner

Open **Scanner → Price**. The widest gaps appear first. Select **Trade** on the BTC row to load both contracts and their spread chart.

[Image: `02-scanner.jpg`, `alt=""`]
*Caption:* The Price scanner ranks BTC first at 0.32% and highlights the Trade button.

A **perpetual swap**, or **perp**, tracks an underlying asset without a fixed expiry. These five perps all track Bitcoin, yet each has a different order book.

| Venue | Contract | Example price |
| --- | --- | --- |
| Binance | BTC/USDT | 46,750.00 |
| Bitget | BTC/USDT | 46,712.40 |
| Gate | BTC/USDT | 46,690.10 |
| Bybit | BTC/USDT | 46,655.30 |
| Kraken | BTC/USD | 46,600.00 |

The desk’s examples range from almost zero to around $200. Three things can move prices apart.

- **Order flow.** More aggressive buyers on one exchange can lift its price.
- **Depth.** The same order consumes more price levels in a thin order book, changing the average fill.
- **Quote currency.** USD, USDT and USDC can diverge. This calculation assumes 1 USDT equals $1.

### Read the sign before choosing sides

On **Trade → Price**, the chart shows **Δ = price A − price B**. Here A is Kraken and B is Binance. The scanner shows a gap magnitude of about 0.32%, while the chart shows a signed value of **−$150**.

[Image: `02-ticket.jpg`, `alt=""`]
*Caption:* The trade ticket pairs a 1 BTC buy on Kraken at $46,600 and a 1 BTC sell on Binance at $46,750.

| Delta | Interpretation |
| --- | --- |
| Above zero | A costs more than B. |
| Below zero | A costs less than B. |
| At zero | Both prices match. |

The distance from zero tells you how wide the gap is. A move toward zero narrows it. Compare the price you can actually buy at on one side with the price you can sell at on the other.

[Image: `02-delta.jpg`, `alt=""`]
*Caption:* The delta chart crosses zero. A costs more above the center line and less below it.

### Match 1 BTC with maker–taker orders

Assume a limit order to buy 1 BTC on Kraken rests on the book and fills at $46,600 as a **maker**. To hedge that fill, sell 1 BTC on Binance at $46,750 as a **taker**. Match the quantity that actually fills. If only 0.4 BTC fills on Kraken, hedge 0.4 BTC on Binance. The position is exposed until the quantities match.

If both prices rise by $100, the long gains $100 and the short loses $100. The gap stays at $150. Buying the cheaper contract and selling the more expensive one can help bring prices closer, but convergence is uncertain.

Now suppose the two contracts meet at $46,675. To close the pair, reverse the orders. In this example, the sell order on Kraken fills as a maker, and the buy on Binance fills as a taker. Both fill at $46,675.

| Leg | Entry | Exit | Gross result |
| --- | --- | --- | --- |
| Long Kraken | Buy at $46,600 | Sell at $46,675 | +$75 |
| Short Binance | Sell at $46,750 | Buy at $46,675 | +$75 |
| Pair | $150 gap | $0 gap | +$150 |

### Four fills, two taker fees

At the demo’s example rates, the two Kraken maker fills cost **$0**. The two Binance taker fills cost 0.03% each. That comes to ($46,750 + $46,675) × 0.0003 ≈ **$28.03**. Subtract that from $150 and you get **$121.97 before funding and slippage**.

[Image: `02-maker-taker.jpg`, `alt=""`]
*Caption:* Maker–taker on entry and exit leaves $121.97 of the $150 spread after $28.03 in fees, before funding and slippage.

Maker–maker is the alternative. If both legs fill as makers on entry and exit at the same prices, the 0% maker rate leaves **$150 before funding and slippage**. A resting order may fill only partly or never fill. If one leg fills first, the unmatched quantity is exposed to price moves.

### What if the gap widens?

If the spread widens from $150 to $200, the pair is **down $50 before costs**. Funding can also change the result while you wait. A smaller gap may disappear entirely after fees.

**Try it in the demo.** Check the signed delta and identify the cheaper contract. Choose maker–taker or maker–maker for entry and exit. If the gap narrows from $150 to $60, the gross gain is $90 per BTC. Check the maker or taker status of each fill, subtract the actual fees and account for funding.

Next → [03 · Find out who pays funding](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/funding-rate-arbitrage)
Previous: [01 · How Arbvantage works](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/how-arbvantage-works) | Next: [03 · Funding rate arbitrage](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/funding-rate-arbitrage)

---

## Page 3: 03 · Funding rate arbitrage | Arbvantage

- **URL**: `https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/funding-rate-arbitrage`
- **HTTP Status**: `200 OK`
- **On This Page**: `What funding does`, `Compare the same period`, `Find a pair in Arbvantage`, `Work through the SOL example`, `Decide whether the gap is worth trading`

# 03 · Funding rate arbitrage

Can both sides of a hedge receive funding? Yes, if the rates on two exchanges have opposite signs and you hold the receiving side on each. In this example, a Bybit long and a Bitget short receive $2.85 combined over eight hours.

### What funding does

A perpetual contract has no expiry date. Funding is a payment between traders that encourages its price to stay near the spot market. In the model here, the payment passes between longs and shorts. Trading fees are separate.

When the perp trades above spot, positive funding often encourages selling. When it trades below spot, negative funding can encourage buying. **Check the actual rate** because a single price quote does not determine the next payment.

| Rate | Long | Short |
| --- | --- | --- |
| Positive | Pays | Receives |
| Zero | No payment | No payment |
| Negative | Receives | Pays |

On a linear contract, multiply the position’s value by the absolute funding rate to get the payment size. Then use the table to determine its direction. A $10,000 position at 0.01% produces **$1 per payment**. Use the position value, even if the margin posted is much smaller.

### Compare the same period

Each exchange has its own traders, prices and funding limits. Different coins can have different rates even on the same venue. Some contracts settle every eight hours, some hourly and others accrue continuously.

For a quick eight-hour comparison, **multiply an hourly rate by eight or a four-hour rate by two if the rate stays constant**. When reviewing history, add the actual payments instead. Check the contract type too. The lesson’s linear example settles in USDT, while the inverse example settles in BTC. An inverse contract can require a different calculation.

### Find a pair in Arbvantage

1. Open **Scanner → Funding** and sort by the widest gap.
2. Select **Trade** beside the pair. Both markets open.
3. On each chart, read the funding sign, rate, settlement period and countdown. Confirm you would hold the position when the payment applies.
4. For this strategy, match the underlying exposure. Go long where funding is lower and short where it is higher.

[Image: `03-funding-scanner.jpg`, `alt=""`]
*Caption:* The Funding scanner highlights a 0.0285% eight-hour gap on SOL and the Trade button.

The spread in this row is a difference between two funding rates. It is separate from the difference between the two contract prices.

### Work through the SOL example

The Bybit and Bitget SOL contracts show different rates with four hours and forty minutes to the next payment.

[Image: `03-rates.jpg`, `alt=""`]
*Caption:* The screen shows SOL at 68.26 on Bybit and 68.14 on Bitget. Both countdowns read 4h 40m. Here **the long is on the more expensive market**. The trade targets funding, so the price spread deserves a separate check.

| Position | Rate over 8h | Payment on $10,000 |
| --- | --- | --- |
| Long Bybit | −0.0185% | Receive $1.85 |
| Short Bitget | +0.0100% | Receive $1.00 |
| Combined | 0.0100% − (−0.0185%) = 0.0285% | Receive $2.85 |

[Image: `03-funding-pair.jpg`, `alt=""`]
*Caption:* The calculation multiplies $10,000 by 0.0285% to get $2.85 before costs.

The two $10,000 amounts simplify the funding calculation. For the hedge itself, check the contract multipliers and coin quantities. Equal dollar values at different prices do not give exactly equal coin exposure.

### Decide whether the gap is worth trading

At 0.03%, **a single $10,000 taker fill costs $3**. That is more than the entire $2.85 funding payment in this interval. Include opening and closing fees, slippage and changes in the price spread before estimating a result.

If the rates cross, the preferred long and short may reverse. Compare the expected benefit with the cost of switching. A positive funding gap can also exist when both rates have the same sign. In that case one leg pays and the other receives.

**Try it in the demo.** Find two rates and write down who pays before you look at the amounts. Then calculate the net payment for the same eight-hour window.

Next → [04 · Compare spot, perpetuals and dated futures](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/basis-trading)
Previous: [02 · Price arbitrage](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/price-arbitrage) | Next: [04 · Basis trading](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/basis-trading)

---

## Page 4: 04 · Basis trading | Arbvantage

- **URL**: `https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/basis-trading`
- **HTTP Status**: `200 OK`
- **On This Page**: `Spot plus a perpetual`, `Follow five funding payments`, `How long would fees take to recover?`, `Spot plus a dated future`, `Compare a 104-day trade with an annual rate`, `Close early or hold to settlement`

# 04 · Basis trading

**Basis = contract price − spot price.** A positive basis means the contract trades at a premium. A negative basis means it trades at a discount. You can own the same amount of bitcoin in two different hedges and have very different cash flows.

[Image: `04-basis.jpg`, `alt=""`]
*Caption:* Bitcoin spot at $60,000, the perpetual at $60,030 and the March future at $60,600.

| Market | Price | Basis |
| --- | --- | --- |
| BTC/USDT spot | $60,000 | Reference |
| BTC/USDT perpetual | $60,030 | +$30 |
| BTC future expiring 26 March 2027 | $60,600 | +$600 |

### Spot plus a perpetual

Buy 1 BTC on spot for $60,000. Short 1 BTC of perpetual exposure at $60,030. If both prices move by the same dollar amount, the $30 gap stays constant.

| Move on both markets | Spot | Perp short | Combined before costs |
| --- | --- | --- | --- |
| Up $600 | +$600 | −$600 | $0 |
| Down $600 | −$600 | +$600 | $0 |

The $600 move is 1% of the starting spot price. The protection comes from matching the dollar moves on equal quantities. If the premium widens from $30 to $80, the pair has a $50 open loss even with the hedge in place.

#### Follow five funding payments

The spot holding has no perpetual funding payment. The short receives positive funding and pays negative funding. In this example, the perp dips below spot around the third payment and the rate turns negative.

[Image: `04-payments.jpg`, `alt=""`]
*Caption:* The five payments include a $4.43 debit in the middle and total $40.54 before costs.

| Settlement | Cash flow on the short | Running funding total |
| --- | --- | --- |
| Day 1, 08:00 | +$16.91 | $16.91 |
| Day 1, 16:00 | +$9.90 | $26.81 |
| Day 2, 00:00 | −$4.43 | $22.38 |
| Day 2, 08:00 | +$5.10 | $27.48 |
| Day 2, 16:00 | +$13.06 | $40.54 |

Eight hours is common. The Kraken contract discussed in the lesson settles hourly. Confirm the current interval for the exact contract.

#### How long would fees take to recover?

Take a separate example with $60,000 of exposure and a constant 0.01% rate every eight hours. That is $6 per settlement and three settlements per day, or **$18 per day**.

- Both spot orders rest and fill as makers at 0%. Spot fees total $0.
- The perpetual opens and closes with market orders near $60,000. At 0.03% each way, those fills cost about $36.
- At $18 per day, it takes two days of unchanged funding to cover those fees alone.

Hedge the quantity that actually filled on spot. If only one side fills, you have directional exposure. Negative funding can persist, the basis can widen and open losses count toward the example account’s 5% stop. Check funding history and available equity before relying on a break-even estimate.

### Spot plus a dated future

The March future has a settlement date and no periodic funding. It settles against a spot index. If the held spot tracks that index at expiry, the basis closes to zero. A difference between the spot venue and settlement index can leave a residual gap.

[Image: `04-expiry.jpg`, `alt=""`]
*Caption:* The dated future converges toward spot as the expiry marker approaches.

1. Buy 1 BTC at $60,000 with a resting spot limit order.
2. Once it fills, sell 1 BTC of the 26 March 2027 future at $60,600 with a market order.
3. Record the **$600 opening basis**. These fills set the opening gap. The closing gap and costs determine the result.

#### Compare a 104-day trade with an annual rate

The opening premium is **$600 ÷ $60,000 = 1% of spot value**. With 104 days remaining, simple annualization gives **1% × 365 ÷ 104 ≈ 3.51% per year**. The 104-day example captures 1% at full convergence before fees and financing. The annualized figure is a comparison rate.

#### Close early or hold to settlement

For 1 BTC, gross spread captured equals the opening basis minus the closing basis. If the basis is still $200 when you close, the captured amount is **$600 − $200 = $400**. If the closing basis is zero, it is $600. If it widens to $750, the result is a $150 loss before costs.

[Image: `04-early.jpg`, `alt=""`]
*Caption:* An early exit captures $400 of the original $600 premium while $200 remains.

Which contract fits the example? The perpetual has no expiry and a variable stream of payments. The dated future starts with a known entry gap and a settlement date. Both require matched fills, margin and an exit plan.

Next → [05 · Hold spot and move the short](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/spot-perp-rolling)
Previous: [03 · Funding rate arbitrage](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/funding-rate-arbitrage) | Next: [05 · Spot-perp rolling](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/spot-perp-rolling)

---

## Page 5: 05 · Spot-perp rolling | Arbvantage

- **URL**: `https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/spot-perp-rolling`
- **HTTP Status**: `200 OK`
- **On This Page**: `Set up the hedge`, `Choose among ten perpetuals`, `Trace two rolls through the day`, `What survives the first roll?`, `Read the annual example`, `Before the next roll`

# 05 · Spot-perp rolling

**Rolling a short** means buying back the contract you currently hold and selling a different one. The spot bitcoin stays in the account. In this example you hold it all year and change the short as prices and funding rates move.

### Set up the hedge

Buy 1 BTC on spot with a resting limit order that fills as a maker. Once it fills, sell 1 BTC of perpetual exposure with a market order as a taker. Equal price moves offset while both legs are matched. The basis can still widen, and the spot holding is exposed between fills.

Keep two running totals. One records **funding received minus funding paid**. The other records **price gaps captured by rolls minus roll fees**. A new short at a higher price improves the entry level, but that gap is not a separate cash payment at the instant you roll.

### Choose among ten perpetuals

Use $60,000 as the spot reference. For this snapshot, compare rates over the same eight hours and assume the three quote currencies are at parity.

| Exchange | BTC contract | Perp price | Funding over 8h |
| --- | --- | --- | --- |
| Bybit | USDT | 60,042.50 | +0.0150% |
| Bitget | USDT | 60,036.20 | +0.0092% |
| OKX | USDT | 60,031.00 | +0.0118% |
| Binance | USDT | 60,028.40 | +0.0100% |
| KuCoin | USDT | 60,024.90 | +0.0064% |
| Gate.io | USDT | 60,019.70 | +0.0087% |
| Binance | USDC | 60,012.30 | +0.0052% |
| Bybit | USDC | 60,008.80 | +0.0041% |
| Deribit | USDC | 60,004.10 | +0.0035% |
| Kraken | USD | 59,998.60 | −0.0012% |

Bybit BTC/USDT leads on both measures. It trades $42.50 above spot and pays shorts 0.015% per eight hours in the example. Compare Bitget and OKX to see why sorting only by price can mislead. Bitget has the higher price, while OKX has the higher funding rate.

### Trace two rolls through the day

[Image: `05-roll-day.jpg`, `alt=""`]
*Caption:* The thick price line moves from Bybit to OKX at a $40 gap and then to Bitget at a $33 gap.

The thick line marks the active short. Each vertical connector pairs a buyback with a new sale. The spot quantity stays at 1 BTC.

- **Bybit → OKX.** Bybit falls relative to OKX. Buy back the old short and open the higher-priced one. The gap is $40.
- **OKX → Bitget.** Bitget later trades $33 above OKX. Close the OKX short and open the Bitget short. This is a second opportunity, with its own fees and funding decision.

### What survives the first roll?

| Action | Fill | Fee |
| --- | --- | --- |
| Buy back Bybit with a resting limit order | $60,008 | Maker at 0% = $0 |
| Sell OKX with a market order | $60,048 | Taker at 0.03% ≈ $18.01 |

The gross gap is $60,048 − $60,008 = $40. After the taker fee, the improvement is **$21.99**, or about $22 before any further costs. With taker fills on both sides, fees would total about $36.02, leaving only $3.98.

[Image: `05-maker.jpg`, `alt=""`]
*Caption:* On a $40 gap, one maker and one taker leave about $22 while two takers leave about $4.

Wait for the resting order to fill and match the new short to the quantity actually closed. A partial fill can leave you underhedged or overhedged. Compare the next funding payment with the old one and allow for slippage. A higher displayed price alone is insufficient.

### Read the annual example

[Image: `05-year.jpg`, `alt=""`]
*Caption:* The blue funding line dips during summer, the violet line tracks 319 rolls after fees and the green line combines them.

The example has 319 rolls over a year. Some days have several and some have none. During several summer weeks the funding rate turns negative, so the short pays and cumulative funding falls.

| Component | Illustrative amount |
| --- | --- |
| Net funding | $4,766 |
| 319 rolls after roll fees | $3,991 |
| Combined | $8,757 |

Dividing $8,757 by the $60,000 starting bitcoin value gives **14.6%**. That is the ratio of these two example components to spot value. A complete account result also depends on the opening and closing basis, all fills and other costs. This illustration does not forecast a return.

### Before the next roll

- **Rate** — Would the new short receive funding or pay it?
- **Gap** — Does the executable gap exceed fees and estimated slippage?
- **Timing** — Has the interval changed from eight hours to four or one? Compare the same period.
- **Equity** — Could an open loss reach the 5% account stop and close both positions?

**Try it in the demo.** Apply an estimated $18 taker fee to the second $33 gap. About $15 remains before slippage. With two $18 taker fees, the same switch would cost about $3 more than it captures.

Next → [06 · Roll both the long and the short](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/perp-perp-rolling)
Previous: [04 · Basis trading](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/basis-trading) | Next: [06 · Perp-perp rolling](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/perp-perp-rolling)

---

## Page 6: 06 · Perp-perp rolling | Arbvantage

- **URL**: `https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/perp-perp-rolling`
- **HTTP Status**: `200 OK`
- **On This Page**: `Pick the two sides`, `Why both positions receive funding`, `Follow all four rolls`, `Calculate one roll on each side`, `Separate annual funding from roll income`, `Understand the $6,000 margin figure`, `Check four risks`

# 06 · Perp-perp rolling

Replace the spot holding from [Lesson 05](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/spot-perp-rolling) with a second perpetual. You now hold a long and a short that can each move between exchanges. Both positions have a funding rate, and both require margin.

### Pick the two sides

Start with the [ten-contract comparison](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/spot-perp-rolling). Match 1 BTC of exposure on each leg. The example uses a resting limit order to buy the lowest-priced contract with the lowest funding, and a market order to sell the highest-priced contract with the highest funding.

[Image: `06-contracts.jpg`, `alt=""`]
*Caption:* The ten-contract table highlights Bybit BTC/USDT for the short and Kraken BTC/USD for the long.

| Position | Price | Funding equivalent over 8h |
| --- | --- | --- |
| Long Kraken BTC/USD | $59,998.60 | −0.0012% |
| Short Bybit BTC/USDT | $60,042.50 | +0.0150% |

The price gap is **$60,042.50 − $59,998.60 = $43.90 per BTC**. The funding gap is **0.0150% − (−0.0012%) = 0.0162% over eight hours**. These measure different things. The price gap changes as the markets move. The funding gap estimates the transfer over a given period.

### Why both positions receive funding

Use $60,000 per side to simplify the calculation. The eight-hour figures put both venues on a common basis. Actual settlement times may differ.

- On **Kraken**, the rate is negative. Shorts pay longs. The long receives **$60,000 × 0.0012% = $0.72**.
- On **Bybit**, the rate is positive. Longs pay shorts. The short receives **$60,000 × 0.0150% = $9.00**.

Together the pair receives **$9.72** over the example period before fees and spread changes. Either rate could reverse.

[Image: `06-funding.jpg`, `alt=""`]
*Caption:* Arrows show funding flowing toward the Kraken long and the Bybit short for $9.72 combined.

### Follow all four rolls

[Image: `06-rolls.jpg`, `alt=""`]
*Caption:* Four vertical markers link buys and sells as the active long and short move through a day.

Follow the two thick lines. The upper one is the active short in this example. The lower one is the active long. Each dashed connector marks two orders that make up one roll.

| Roll | Position moved | Close the old contract | Open the replacement |
| --- | --- | --- | --- |
| 1 | Short | Buy back Bybit | Sell OKX higher |
| 2 | Long | Sell Kraken | Buy Binance lower |
| 3 | Short | Buy back OKX | Sell Bybit higher |
| 4 | Long | Sell Binance | Buy Kraken lower |

The two short rolls and two long rolls require **eight orders**, separate from the original entry and final exit. Move only the selected side. Confirm the other position stays matched.

### Calculate one roll on each side

| Fill | Short roll | Long roll |
| --- | --- | --- |
| Close with a maker limit fill at 0% | Buy Bybit at $60,008 | Sell Kraken at $60,002 |
| Reopen with a taker market fill at 0.03% | Sell OKX at $60,048 | Buy Binance at $59,966 |
| Gross improvement | $40 | $36 |
| Taker fee | $18.01 | $17.99 |
| Improvement after that fee | $21.99 | $18.01 |

The short improves by selling higher. The long improves by buying lower. If both orders on the $36 long roll take liquidity, total fees approach $36 and consume almost the entire gap.

> **Warning:** Coordinate both orders and verify each fill. A resting maker order may fill partially or much later than a market order. Until quantities match, the hedge is exposed. Only consider a roll when the funding improves and the gap covers fees and likely slippage.

### Separate annual funding from roll income

[Image: `06-annual.jpg`, `alt=""`]
*Caption:* A one-year example combines net funding of $4,877 with $8,249 from 646 rolls after fees.

The blue line tracks net funding. In summer it falls for several weeks because the funding paid exceeds the funding received. The violet line tracks 646 rolls across both sides after roll fees. The green line adds the two components.

$4,877 + $8,249 = $13,126 in this hypothetical year. The total is an illustration of these cash flows and price improvements. A real outcome also depends on changes in the open spread, execution and any remaining costs.

### Understand the $6,000 margin figure

With BTC around $60,000, each position represents about $60,000. Add their absolute values to get **$120,000 of gross exposure**. At the example’s 20× leverage, **$120,000 ÷ 20 = $6,000 of initial margin**.

[Image: `06-margin.jpg`, `alt=""`]
*Caption:* Two $60,000 positions at 20× leverage require about $6,000 in initial margin in the simplified example.

Initial margin is collateral. It is not a loss ceiling or a suggested account size. Leave room for losses, fees and changing requirements. Dividing the hypothetical annual total by minimum margin would ignore the equity needed to keep the hedge open.

### Check four risks

- **Leverage.** A fast spread move can take equity to the 5% account stop even if both legs are open.
- **Funding.** One side can start paying, or both can pay. Recalculate the net transfer.
- **Costs.** Skip a roll when the executable gap cannot cover fees and slippage.
- **Intervals.** Eight hours can become four or one. Recheck both rates over the same period.

**Practice in the demo.** Read both prices and both rates. Identify the leg you would move, the two order directions, and the cost if both orders became takers. Then compare that result with keeping the current position.

[Open the quick reference](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/quick-reference) · [Return to Arbvantage Academy](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw)
Previous: [05 · Spot-perp rolling](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/spot-perp-rolling) | Next: [Spread trading quick reference](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/quick-reference)

---

## Page 7: Spread trading quick reference | Arbvantage

- **URL**: `https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/quick-reference`
- **HTTP Status**: `200 OK`
- **On This Page**: `Which gap are you measuring?`, `Calculate the cash flows`, `Before you place orders`, `Terms used throughout the Academy`

# Spread trading quick reference

Keep this page beside [Arbvantage](https://arbvantage.com/) when comparing two markets. All rates and figures below belong to the Academy examples.

### Which gap are you measuring?

| Question | Calculation | Lesson |
| --- | --- | --- |
| Which market costs more? | **Signed delta** = price A − price B | [Price](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/price-arbitrage) |
| What did the pair capture? | For a long on the cheaper leg and a short on the dearer leg, multiply the reduction in the ordered spread by matched coin quantity. | [Convergence](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/price-arbitrage) |
| Who receives funding? | Positive rate → shorts receive. Negative rate → longs receive. | [Funding](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/funding-rate-arbitrage) |
| How far is a contract from spot? | **Basis** = contract price − spot price | [Basis](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/basis-trading) |
| Is the new short better priced? | New sale price − old buyback price | [Short roll](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/spot-perp-rolling) |
| Is the new long better priced? | Old sale price − new purchase price | [Long roll](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/perp-perp-rolling) |

For a price spread, keep the same order of subtraction from entry to exit. If you enter short B and long A, compare **B − A** at both times, even if the markets cross. The Trade chart displays **A − B**, so its sign is reversed for that calculation.

### Calculate the cash flows

- **Fill fee** = absolute filled value × fee rate. At 0.03%, multiply by 0.0003. Count every fill, including exits and rolls.
- **Net funding on equal linear positions** = value per side × (short rate − long rate). Compare equal periods. If values differ, calculate each leg separately and add the signed payments.
- **Roll improvement** = favorable replacement price difference × quantity − both fees. If using quoted prices, allow for slippage. If using actual fills, the execution difference is already in those prices.
- **Simple annualized basis** = opening basis ÷ spot price × 365 ÷ days to expiry. Express the result as a percentage.
- **Illustrative initial margin** = total absolute position value ÷ leverage. Requirements can vary by contract and account.

> **Information:** For a complete trade record, add realized and open price results to net funding, then deduct fees and other costs. Do not add a roll gap again if it is already reflected in the position entry and exit prices.

### Before you place orders

- Confirm the same underlying asset, quote currency conversion, contract type and multiplier.
- Check both executable prices, available depth and expected fees. Compare the total cost with the gap.
- Check both funding rates, their signs, payment intervals and next settlement times.
- Calculate coin exposure on each leg. Decide how to handle a partial fill.
- Check account equity, required margin and distance to the [fixed loss limit](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/how-arbvantage-works).
- After execution, verify both filled quantities, actual prices and fees. Record how and when you intend to exit.

### Terms used throughout the Academy

| Term | Meaning |
| --- | --- |
| Spot | Buying or selling the asset itself. |
| Perp | A perpetual derivative with no fixed expiry. |
| Dated future | A contract with a specified settlement date. |
| Hedge | An offsetting position that reduces selected risks. |
| Maker | A fill against an order that was resting on the book. |
| Taker | A fill that removes liquidity already available on the book. |
| Slippage | The difference between the expected and executed price. |
| Roll | Closing one contract and replacing it with another on the same side. |
| Equity | Account balance adjusted for open gains and losses. |
| ATM | Automated Trade Management, the tool for managing paired positions. |

[Back to the course](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw)
Previous: [06 · Perp-perp rolling](https://arbvantage.gitbook.io/arbvantage/K3AhDDaJIYEODqyi1Sfw/perp-perp-rolling)
