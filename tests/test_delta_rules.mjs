import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const {
  describeEntryDelta,
  describeScaleInDelta,
  describeReduceDelta,
  describeRollDelta,
} = require("../src/arbai/static/delta_rules.js");

test("Acc 21 Perp-Perp Opening uses Selling delta BID - BID (or higher)", () => {
  const d = describeEntryDelta({
    long_exchange: "Bybit",
    long_symbol: "BTC/USDT:USDT",
    long_price: 45239.5,
    long_is_spot: false,
    short_exchange: "KuCoin",
    short_symbol: "BTC/USDT:USDT",
    short_price: 45283.1,
    quantity: 4.0,
    maker_taker_fee_usd: 54.34,
    slippage_usd: 18.11,
  });
  assert.equal(d.kind, "selling");
  assert.equal(d.label, "Aktuálna Selling delta BID − BID");
  assert.equal(d.rollAtLabel, "Roll at · or higher");
  assert.equal(d.direction, "higher");
  assert.ok(Math.abs(d.liveDelta - 43.6) < 1e-6);
  assert.ok(Math.abs(d.targetDelta - 18.1125) < 1e-6);
  assert.equal(d.histSell.exchange, "KuCoin");
  assert.equal(d.histBuy.exchange, "Bybit");
});

test("Acc 20 Spot-Perp Opening uses Selling delta BID - BID (or higher)", () => {
  const d = describeEntryDelta({
    long_exchange: "Bybit",
    long_symbol: "BTC/USDT",
    long_price: 45196.0,
    long_is_spot: true,
    short_exchange: "KuCoin",
    short_symbol: "BTC/USDT:USDT",
    short_price: 45212.8,
    quantity: 4.25,
    maker_taker_fee_usd: 57.6,
    slippage_usd: 19.2,
  });
  assert.equal(d.kind, "selling");
  assert.equal(d.label, "Aktuálna Selling delta BID − BID");
  assert.equal(d.rollAtLabel, "Roll at · or higher");
  assert.equal(d.direction, "higher");
  assert.ok(Math.abs(d.liveDelta - 16.8) < 1e-6);
  assert.ok(Math.abs(d.targetDelta - 18.070588) < 1e-4);
  assert.equal(d.histSell.exchange, "KuCoin");
  assert.equal(d.histBuy.exchange, "Bybit");
});

test("Scale-in (both Perp-Perp and Spot-Perp) uses Selling delta BID - BID (or higher)", () => {
  for (const isSpot of [false, true]) {
    const d = describeScaleInDelta({
      long_exchange: "Bybit",
      long_symbol: isSpot ? "BTC/USDT" : "BTC/USDC:USDC",
      short_exchange: "KuCoin",
      short_symbol: "BTC/USDT:USDT",
      long_is_spot: isSpot,
      current_spread_per_unit: -88.0,
      opening_spread_per_unit: -64.18,
      projected_opening_spread_per_unit: -66.83,
    });
    assert.equal(d.kind, "selling");
    assert.equal(d.label, "Aktuálna Selling delta BID − BID");
    assert.equal(d.avgLabel, "Priemerná Selling delta po dokúpení");
    assert.equal(d.rollAtLabel, "Roll at (priemer) · or higher");
    assert.equal(d.direction, "higher");
    assert.ok(Math.abs(d.liveDelta - 88.0) < 1e-6);
    assert.ok(Math.abs(d.openingDelta - 64.18) < 1e-6);
    assert.ok(Math.abs(d.projectedDelta - 66.83) < 1e-6);
    assert.equal(d.projectedImproves, true);
    assert.equal(d.histSell.exchange, "KuCoin");
    assert.equal(d.histBuy.exchange, "Bybit");
  }
});

test("Acc 18 Perp-Perp Reduce uses Buying delta ASK - ASK (or lower)", () => {
  const d = describeReduceDelta({
    long_exchange: "Bybit",
    long_symbol: "BTC/USDC:USDC",
    short_exchange: "KuCoin",
    short_symbol: "BTC/USDT:USDT",
    long_is_spot: false,
    delta_qty: 4.0,
    current_spread_per_unit: -104.1, // long - short
    net_usd: -296.64,
  });
  assert.equal(d.kind, "buying");
  assert.equal(d.label, "Aktuálna Buying delta ASK − ASK");
  assert.equal(d.rollAtLabel, "Roll at · or lower");
  assert.equal(d.direction, "lower");
  assert.ok(Math.abs(d.liveDelta - 104.1) < 1e-6);
  assert.ok(Math.abs(d.targetDelta - 29.94) < 1e-6);
  assert.equal(d.histSell.exchange, "KuCoin");
  assert.equal(d.histBuy.exchange, "Bybit");
});

test("Acc 17 Spot-Perp Reduce uses Selling delta ASK - ASK (or higher)", () => {
  const d = describeReduceDelta({
    long_exchange: "Kraken",
    long_symbol: "BTC/USD",
    short_exchange: "KuCoin",
    short_symbol: "BTC/USDT:USDT",
    long_is_spot: true,
    delta_qty: 4.0,
    current_spread_per_unit: -79.5, // spot - perp
    net_usd: -358.01,
  });
  assert.equal(d.kind, "selling");
  assert.equal(d.label, "Aktuálna Selling delta ASK − ASK");
  assert.equal(d.rollAtLabel, "Roll at · or higher");
  assert.equal(d.direction, "higher");
  assert.ok(Math.abs(d.liveDelta - -79.5) < 1e-6);
  assert.ok(Math.abs(d.targetDelta - 10.0025) < 1e-6);
  assert.equal(d.histSell.exchange, "Kraken");
  assert.equal(d.histBuy.exchange, "KuCoin");
});

test("Roll SHORT uses Selling delta BID - BID (or higher)", () => {
  const d = describeRollDelta({
    leg_to_roll: "short",
    close_exchange: "KuCoin",
    close_symbol: "BTC/USDT:USDT",
    close_price: 46678.2,
    open_exchange: "Gate.io",
    open_symbol: "BTC/USDT:USDT",
    open_price: 46622.9,
    quantity: 4.0,
    net_profit_maker_taker_usd: -295.8,
  });
  assert.equal(d.kind, "selling");
  assert.equal(d.label, "Aktuálna Selling delta BID − BID");
  assert.equal(d.rollAtLabel, "Roll at · or higher");
  assert.equal(d.direction, "higher");
  assert.ok(Math.abs(d.liveDelta - -55.3) < 1e-6);
  assert.ok(Math.abs(d.targetDelta - 18.65) < 1e-6);
  assert.equal(d.histSell.exchange, "Gate.io");
  assert.equal(d.histBuy.exchange, "KuCoin");
});

test("Roll LONG uses Buying delta ASK - ASK (or lower)", () => {
  const d = describeRollDelta({
    leg_to_roll: "long",
    close_exchange: "Bybit",
    close_symbol: "BTC/USDC:USDC",
    close_price: 46712.5,
    open_exchange: "Bybit",
    open_symbol: "BTC/USDT:USDT",
    open_price: 46751.7,
    quantity: 4.0,
    net_profit_maker_taker_usd: -231.6,
  });
  assert.equal(d.kind, "buying");
  assert.equal(d.label, "Aktuálna Buying delta ASK − ASK");
  assert.equal(d.rollAtLabel, "Roll at · or lower");
  assert.equal(d.direction, "lower");
  assert.ok(Math.abs(d.liveDelta - 39.2) < 1e-6);
  assert.ok(Math.abs(d.targetDelta - -18.7) < 1e-6);
  assert.equal(d.histSell.exchange, "Bybit");
  assert.equal(d.histBuy.exchange, "Bybit");
});
