/* Single source of truth for Arbvantage Roll tool delta names, signs, and history directions.
 *
 * Verified from live Arbvantage Roll tool screenshots (Acc 17, 18, 20, 21) where
 * Arbiter Step 1 is always Maker (POST) and Step 2 is always Taker (Hedge):
 *  - Entry / Scale-in (both Perp-Perp and Spot-Perp, POST Buy BUY BID + Hedge Sell):
 *      Selling delta BID − BID = short − long, "or higher"
 *  - Roll SHORT (POST Buy BUY BID + Hedge Sell):
 *      Selling delta BID − BID = open − close, "or higher"
 *  - Roll LONG (POST Sell SELL ASK + Hedge Buy):
 *      Buying delta ASK − ASK = open − close, "or lower"
 *  - Perp-Perp Reduce (POST Sell SELL ASK + Hedge Buy):
 *      Buying delta ASK − ASK = short − long, "or lower"
 *  - Spot-Perp Reduce (POST Sell Spot SELL ASK + Hedge Buy Perp):
 *      Selling delta ASK − ASK = long − short, "or higher"
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) {
    module.exports = api;
  } else {
    root.ArbaiDeltaRules = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : window, function () {
  function describeEntryDelta(o) {
    const qty = Number(o.quantity || 0);
    const liveDelta = Number(o.short_price) - Number(o.long_price);
    const targetDelta =
      qty > 0
        ? (Number(o.maker_taker_fee_usd || 0) + Number(o.slippage_usd || 0)) / qty
        : null;
    return {
      kind: "selling",
      bookSide: "BID − BID",
      label: "Aktuálna Selling delta BID − BID",
      rollAtLabel: "Roll at · or higher",
      direction: "higher",
      liveDelta,
      targetDelta,
      histSell: { exchange: o.short_exchange, symbol: o.short_symbol },
      histBuy: { exchange: o.long_exchange, symbol: o.long_symbol },
    };
  }

  function describeScaleInDelta(action) {
    const hasOpening =
      action.opening_spread_per_unit !== null &&
      action.opening_spread_per_unit !== undefined;
    const hasProjected =
      action.projected_opening_spread_per_unit !== null &&
      action.projected_opening_spread_per_unit !== undefined;
    const openingDelta = hasOpening ? -Number(action.opening_spread_per_unit) : null;
    const projectedDelta = hasProjected
      ? -Number(action.projected_opening_spread_per_unit)
      : null;
    const projectedImproves =
      openingDelta !== null && projectedDelta !== null
        ? projectedDelta > openingDelta
          ? true
          : projectedDelta < openingDelta
          ? false
          : null
        : null;
    return {
      kind: "selling",
      bookSide: "BID − BID",
      label: "Aktuálna Selling delta BID − BID",
      avgLabel: "Priemerná Selling delta po dokúpení",
      rollAtLabel: "Roll at (priemer) · or higher",
      direction: "higher",
      liveDelta: -Number(action.current_spread_per_unit),
      openingDelta,
      projectedDelta,
      projectedImproves,
      targetDelta: openingDelta,
      histSell: { exchange: action.short_exchange, symbol: action.short_symbol },
      histBuy: { exchange: action.long_exchange, symbol: action.long_symbol },
    };
  }

  function describeReduceDelta(action) {
    const isSpot = Boolean(action.long_is_spot);
    const deltaQty = Number(action.delta_qty || 0);
    const curSpread = Number(action.current_spread_per_unit);
    const netUsd = Number(action.net_usd || 0);

    if (isSpot) {
      return {
        kind: "selling",
        bookSide: "ASK − ASK",
        label: "Aktuálna Selling delta ASK − ASK",
        rollAtLabel: "Roll at · or higher",
        direction: "higher",
        liveDelta: curSpread,
        targetDelta: deltaQty > 0 ? curSpread - netUsd / deltaQty : null,
        histSell: { exchange: action.long_exchange, symbol: action.long_symbol },
        histBuy: { exchange: action.short_exchange, symbol: action.short_symbol },
      };
    }

    return {
      kind: "buying",
      bookSide: "ASK − ASK",
      label: "Aktuálna Buying delta ASK − ASK",
      rollAtLabel: "Roll at · or lower",
      direction: "lower",
      liveDelta: -curSpread,
      targetDelta: deltaQty > 0 ? -curSpread + netUsd / deltaQty : null,
      histSell: { exchange: action.short_exchange, symbol: action.short_symbol },
      histBuy: { exchange: action.long_exchange, symbol: action.long_symbol },
    };
  }

  function describeRollDelta(o) {
    const isShort = o.leg_to_roll === "short";
    const qty = Number(o.quantity || 0);
    const liveDelta = Number(o.open_price) - Number(o.close_price);
    const netUsd = Number(o.net_profit_maker_taker_usd || 0);

    if (isShort) {
      return {
        kind: "selling",
        bookSide: "BID − BID",
        label: "Aktuálna Selling delta BID − BID",
        rollAtLabel: "Roll at · or higher",
        direction: "higher",
        liveDelta,
        targetDelta: qty > 0 ? liveDelta - netUsd / qty : null,
        histSell: { exchange: o.open_exchange, symbol: o.open_symbol },
        histBuy: { exchange: o.close_exchange, symbol: o.close_symbol },
      };
    }

    return {
      kind: "buying",
      bookSide: "ASK − ASK",
      label: "Aktuálna Buying delta ASK − ASK",
      rollAtLabel: "Roll at · or lower",
      direction: "lower",
      liveDelta,
      targetDelta: qty > 0 ? liveDelta + netUsd / qty : null,
      histSell: { exchange: o.open_exchange, symbol: o.open_symbol },
      histBuy: { exchange: o.close_exchange, symbol: o.close_symbol },
    };
  }

  return {
    describeEntryDelta,
    describeScaleInDelta,
    describeReduceDelta,
    describeRollDelta,
  };
});
