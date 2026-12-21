(() => {
  const ACTION_FILTERS_STORAGE_KEY = "arbai_action_filters_v1";
  const DEFAULT_ACTION_FILTERS = { roll: true, scale_in: true, reduce: true, open: false };
  const LEGACY_SCANNER_FAMILIES_KEY = "arbai_scanner_families_v1";
  const SCANNER_FAMILIES_STORAGE_KEY = "arbai_scanner_families_v2";
  const DEFAULT_SCANNER_FAMILIES = { spot: true, linear: true, inverse: true };
  const ACCOUNT_ORDER_STORAGE_KEY = "arbai_account_order_v1";
  const LEGACY_HISTORY_WINDOW_KEY = "arbai_history_window_v1";
  const HISTORY_WINDOW_STORAGE_KEY = "arbai_history_window_v2";
  const LEGACY_MARKET_FILTERS_KEY = "arbai_market_filters_v2";
  const MARKET_FILTERS_STORAGE_KEY = "arbai_market_filters_by_account_v3";
  const TABLE_SORT_STORAGE_KEY = "arbai_table_sort_v1";
  const DEFAULT_TABLE_SORT = { key: "bid", asc: false };
  const VALID_SORT_KEYS = new Set([
    "exchange",
    "symbol",
    "bid",
    "ask",
    "funding_rate_8h",
    "funding_7d_avg_8h",
    "funding_interval_hours",
    "countdown_sec",
  ]);
  const HISTORY_WINDOWS = {
    "24h": { label: "24h", timeframe: "15m", limit: 96 },
    "48h": { label: "48h", timeframe: "15m", limit: 192 },
    "7d": { label: "7d", timeframe: "1h", limit: 168 },
  };

  function loadStorageObject(key) {
    try {
      const raw = localStorage.getItem(key);
      if (!raw) return {};
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === "object" && !Array.isArray(parsed)
        ? parsed
        : {};
    } catch (_) {
      return {};
    }
  }

  function saveStorageObject(key, obj) {
    try {
      localStorage.setItem(key, JSON.stringify(obj));
    } catch (_) {
      // Ignore storage quota / private mode errors
    }
  }

  function loadLegacyScannerFamilies() {
    try {
      const raw = localStorage.getItem(LEGACY_SCANNER_FAMILIES_KEY);
      if (!raw) return { ...DEFAULT_SCANNER_FAMILIES };
      const parsed = JSON.parse(raw);
      return {
        spot: parsed?.spot !== false,
        linear: parsed?.linear !== false,
        inverse: parsed?.inverse !== false,
      };
    } catch (_) {
      return { ...DEFAULT_SCANNER_FAMILIES };
    }
  }

  function loadLegacyHistoryWindow() {
    try {
      const val = localStorage.getItem(LEGACY_HISTORY_WINDOW_KEY);
      return Object.prototype.hasOwnProperty.call(HISTORY_WINDOWS, val) ? val : "7d";
    } catch (_) {
      return "7d";
    }
  }

  function loadLegacyDisabledMarkets() {
    try {
      const raw = localStorage.getItem(LEGACY_MARKET_FILTERS_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return new Set(Array.isArray(parsed) ? parsed : []);
    } catch (_) {
      return new Set();
    }
  }

  function loadAccountOrder() {
    try {
      const raw = localStorage.getItem(ACCOUNT_ORDER_STORAGE_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed.map((id) => String(id)) : [];
    } catch (_) {
      return [];
    }
  }

  function saveAccountOrder(ids) {
    try {
      localStorage.setItem(
        ACCOUNT_ORDER_STORAGE_KEY,
        JSON.stringify(ids.map((id) => String(id)))
      );
    } catch (_) {
      // Ignore storage errors
    }
  }

  function syncTopbarHeight() {
    const topbar = document.querySelector(".topbar");
    if (!topbar) return;
    document.documentElement.style.setProperty(
      "--topbar-height",
      `${topbar.offsetHeight}px`
    );
  }

  function loadActionFiltersMap() {
    try {
      const raw = localStorage.getItem(ACTION_FILTERS_STORAGE_KEY);
      if (!raw) return {};
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === "object" ? parsed : {};
    } catch (_) {
      return {};
    }
  }

  function saveActionFiltersMap(map) {
    try {
      localStorage.setItem(ACTION_FILTERS_STORAGE_KEY, JSON.stringify(map));
    } catch (_) {
      // Ignore storage quota / private mode errors
    }
  }

  const state = {
    legacyDisabledMarkets: loadLegacyDisabledMarkets(),
    disabledMarketsByAccount: loadStorageObject(MARKET_FILTERS_STORAGE_KEY),
    staleMarkets: new Set(),
    status: null,
    selectedAccountId: null,
    report: null,
    tableSortByAccount: loadStorageObject(TABLE_SORT_STORAGE_KEY),
    lastAlertedKeys: null,
    loadingTimer: null,
    actionFiltersByAccount: loadActionFiltersMap(),
    legacyScannerFamilies: loadLegacyScannerFamilies(),
    scannerFamiliesByAccount: loadStorageObject(SCANNER_FAMILIES_STORAGE_KEY),
    accountOrder: loadAccountOrder(),
    draggedAccountId: null,
    spreadHistoryCache: new Map(),
    spreadHistoryDescriptorMap: new Map(),
    spreadHistoryInFlight: new Set(),
    spreadHistoryPendingKeys: new Set(),
    spreadHistoryDebounceTimer: null,
    spreadHistoryObservers: [],
    spreadHistoryRenderGen: 0,
    fundingHistoryCache: new Map(),
    fundingHistoryInFlight: new Set(),
    funding7dRenderers: new Map(),
    carouselScrollLeft: new Map(),
    legacyHistoryWindow: loadLegacyHistoryWindow(),
    historyWindowByAccount: loadStorageObject(HISTORY_WINDOW_STORAGE_KEY),
  };

  const SPREAD_HISTORY_TTL_MS = 60 * 1000;
  const SPREAD_HISTORY_BATCH_SIZE = 20;
  const FUNDING_HIST_TTL_MS = 15 * 60 * 1000;
  let carouselResizeBound = false;

  function buildSpreadHistDescriptor(sellEx, sellSym, buyEx, buySym, target, direction) {
    const tRounded =
      target !== null && target !== undefined && Number.isFinite(Number(target))
        ? Number(Number(target).toFixed(2))
        : null;
    const dir = direction === "higher" ? "higher" : "lower";
    const win = getHistoryWindow();
    const key = `${win}|${sellEx}|${sellSym}|${buyEx}|${buySym}|${dir}|${tRounded}`;
    return {
      key,
      sell_exchange: sellEx,
      sell_symbol: sellSym,
      buy_exchange: buyEx,
      buy_symbol: buySym,
      target: tRounded,
      direction: dir,
    };
  }

  function buildEntryHistDescriptor(o) {
    const isSpot = Boolean(o.long_is_spot);
    const beEntry =
      o.quantity > 0
        ? (isSpot ? 1 : -1) *
          ((o.maker_taker_fee_usd + o.slippage_usd) / o.quantity)
        : null;
    return buildSpreadHistDescriptor(
      isSpot ? o.short_exchange : o.long_exchange,
      isSpot ? o.short_symbol : o.long_symbol,
      isSpot ? o.long_exchange : o.short_exchange,
      isSpot ? o.long_symbol : o.short_symbol,
      beEntry,
      isSpot ? "higher" : "lower"
    );
  }

  function renderSpreadHistoryRowHtml(hist, winKey) {
    if (!hist || !hist.count) return "";
    const win =
      HISTORY_WINDOWS[winKey] ||
      HISTORY_WINDOWS[getHistoryWindow()] ||
      HISTORY_WINDOWS["7d"];
    const cls =
      hist.status === "good"
        ? "text-pos"
        : hist.status === "rare"
        ? "text-warn"
        : "text-neg";
    return `<div class="opp-kv opp-kv-wide opp-hist-kv" title="${win.label} história z Arbvantage (${hist.count} × ${win.timeframe} sviečok): Min / Medián / Max"><span>${win.label} min/med/max</span><span>${fmtUsd(
      hist.min,
      true
    )} / ${fmtUsd(hist.median, true)} / ${fmtUsd(
      hist.max,
      true
    )} · <b class="${cls}">Cieľ ${hist.hits}/${hist.count} (${hist.hit_pct}%)</b></span></div>`;
  }

  function getCachedSpreadHistHtml(key) {
    const entry = state.spreadHistoryCache.get(key);
    if (!entry) return "";
    const winKey = String(key).split("|")[0];
    return renderSpreadHistoryRowHtml(entry.data, winKey);
  }

  function applySpreadHistoryToDom(resultsMap) {
    if (!resultsMap) return;
    document.querySelectorAll(".opp-history-slot[data-hist-key]").forEach((slot) => {
      const k = slot.getAttribute("data-hist-key");
      if (!k || !Object.prototype.hasOwnProperty.call(resultsMap, k)) return;
      const winKey = String(k).split("|")[0];
      slot.innerHTML = renderSpreadHistoryRowHtml(resultsMap[k], winKey);
    });
  }

  function disconnectSpreadHistoryObservers() {
    if (state.spreadHistoryDebounceTimer) {
      clearTimeout(state.spreadHistoryDebounceTimer);
      state.spreadHistoryDebounceTimer = null;
    }
    if (Array.isArray(state.spreadHistoryObservers)) {
      for (const obs of state.spreadHistoryObservers) {
        try {
          obs.disconnect();
        } catch (_) {
          // Ignore disconnect errors
        }
      }
      state.spreadHistoryObservers = [];
    }
  }

  function getFunding7dAvg8h(exchange, symbol) {
    const entry = state.fundingHistoryCache.get(marketKey(exchange, symbol));
    if (!entry || !entry.data) return null;
    const val = Number(entry.data.avg_8h);
    return Number.isFinite(val) ? val : null;
  }

  function registerFunding7dRenderer(id, fn) {
    state.funding7dRenderers.set(id, fn);
    const html = fn();
    return `<div class="opp-funding-7d-slot" data-f7d-id="${escapeHtml(id)}">${html}</div>`;
  }

  function computeRollFunding7d(o, report) {
    const account = (report || state.report)?.account;
    const rollingShort = o.leg_to_roll === "short";
    const keptLeg = rollingShort ? account?.long_leg : account?.short_leg;
    const keptIsSpot = Boolean(
      keptLeg &&
        (keptLeg.contract_family === "spot" ||
          inferContractFamily(keptLeg.symbol, keptLeg.contract_family) === "spot")
    );
    const closeAvg = getFunding7dAvg8h(o.close_exchange, o.close_symbol);
    const openAvg = getFunding7dAvg8h(o.open_exchange, o.open_symbol);
    if (closeAvg === null || openAvg === null) return null;
    let keptAvg = 0;
    let keptNotional = 0;
    if (keptLeg) {
      if (!keptIsSpot) {
        const ka = getFunding7dAvg8h(keptLeg.exchange, keptLeg.symbol);
        if (ka === null) return null;
        keptAvg = ka;
      }
      const keptFam = inferContractFamily(keptLeg.symbol, keptLeg.contract_family);
      keptNotional =
        keptFam === "inverse" && keptLeg.usd_notional
          ? Number(keptLeg.usd_notional)
          : o.quantity * Number(keptLeg.current_price || o.close_price);
    }
    const closeNotional = o.quantity * o.close_price;
    const openNotional = o.quantity * o.open_price;
    const old8h = rollingShort
      ? -keptNotional * keptAvg + closeNotional * closeAvg
      : keptNotional * keptAvg - closeNotional * closeAvg;
    const new8h = rollingShort
      ? -keptNotional * keptAvg + openNotional * openAvg
      : keptNotional * keptAvg - openNotional * openAvg;
    return { old8h, new8h, delta: new8h - old8h };
  }

  function renderFunding7dLineForRoll(o) {
    const res = computeRollFunding7d(o, state.report);
    if (!res) return "";
    const deltaCls = res.delta >= 0 ? "text-pos" : "text-neg";
    return `<span class="opp-muted-label">7d priemer:</span> <b>${fmtUsd(
      res.old8h,
      true
    )}</b> <span class="opp-muted-label">→</span> <b>${fmtUsd(
      res.new8h,
      true
    )}</b> (<span class="${deltaCls}">${fmtUsd(res.delta, true)}/8h</span>)`;
  }

  function computeEntryFunding7d(o) {
    const shortAvg = getFunding7dAvg8h(o.short_exchange, o.short_symbol);
    if (shortAvg === null) return null;
    let longAvg = 0;
    if (!o.long_is_spot) {
      const la = getFunding7dAvg8h(o.long_exchange, o.long_symbol);
      if (la === null) return null;
      longAvg = la;
    }
    const isInverse = o.contract_family === "inverse";
    const longNotional = isInverse ? o.notional_usd : o.quantity * o.long_price;
    const shortNotional = isInverse ? o.notional_usd : o.quantity * o.short_price;
    const comb8h = -longNotional * longAvg + shortNotional * shortAvg;
    return { comb8h, comb24h: comb8h * 3 };
  }

  function renderFunding7dLineForEntry(o) {
    const res = computeEntryFunding7d(o);
    if (!res) return "";
    const cls = res.comb24h >= 0 ? "text-pos" : "text-neg";
    return `<span class="opp-muted-label">7d priemer:</span> <b class="${cls}">${fmtUsd(
      res.comb8h,
      true
    )}/8h</b> <span class="opp-muted-label">·</span> ${fmtUsd(
      res.comb24h,
      true
    )}/24h`;
  }

  function computeActionFunding7d(action) {
    const shortAvg = getFunding7dAvg8h(action.short_exchange, action.short_symbol);
    if (shortAvg === null) return null;
    let longAvg = 0;
    if (!action.long_is_spot) {
      const la = getFunding7dAvg8h(action.long_exchange, action.long_symbol);
      if (la === null) return null;
      longAvg = la;
    }
    const curLongNotional = action.current_qty * action.long_price;
    const curShortNotional = action.current_qty * action.short_price;
    const resLongNotional = action.resulting_qty * action.long_price;
    const resShortNotional = action.resulting_qty * action.short_price;
    const cur8h = -curLongNotional * longAvg + curShortNotional * shortAvg;
    const res8h = -resLongNotional * longAvg + resShortNotional * shortAvg;
    return { cur8h, res8h, delta: res8h - cur8h };
  }

  function renderFunding7dLineForAction(action) {
    const res = computeActionFunding7d(action);
    if (!res) return "";
    const deltaCls = res.delta >= 0 ? "text-pos" : "text-neg";
    return `<span class="opp-muted-label">7d priemer:</span> <b>${fmtUsd(
      res.cur8h,
      true
    )}</b> <span class="opp-muted-label">→</span> <b>${fmtUsd(
      res.res8h,
      true
    )}</b> (<span class="${deltaCls}">${fmtUsd(res.delta, true)}/8h</span>)`;
  }

  function applyFundingHistoryToDom() {
    document.querySelectorAll(".opp-funding-7d-slot[data-f7d-id]").forEach((slot) => {
      const id = slot.getAttribute("data-f7d-id");
      const fn = id ? state.funding7dRenderers.get(id) : null;
      if (!fn) return;
      slot.innerHTML = fn();
    });
    document.querySelectorAll("td[data-f7d-cell]").forEach((cell) => {
      const k = cell.getAttribute("data-f7d-cell");
      const entry = k ? state.fundingHistoryCache.get(k) : null;
      if (!entry || !entry.data || !Number.isFinite(Number(entry.data.avg_8h))) {
        cell.textContent = "--";
        cell.classList.remove("text-pos", "text-neg");
        return;
      }
      const val = Number(entry.data.avg_8h);
      cell.textContent = fmtPct(val);
      cell.classList.toggle("text-pos", val >= 0);
      cell.classList.toggle("text-neg", val < 0);
    });
  }

  async function hydrateFundingHistory(report) {
    if (!state.status?.mcp_auth?.connected || !report) return;
    const gen = state.spreadHistoryRenderGen;
    const now = Date.now();
    const seen = new Set();
    const toFetch = [];

    const addItem = (exchange, symbol, isSpot) => {
      if (!exchange || !symbol || isSpot) return;
      const fam = inferContractFamily(symbol);
      if (fam === "spot") return;
      const k = marketKey(exchange, symbol);
      if (seen.has(k) || state.fundingHistoryInFlight.has(k)) return;
      seen.add(k);
      const cached = state.fundingHistoryCache.get(k);
      if (cached && now - cached.ts < FUNDING_HIST_TTL_MS) return;
      toFetch.push({ exchange, symbol, key: k });
    };

    for (const r of report.market_rows || []) {
      addItem(r.exchange, r.symbol, false);
    }
    if (report.account?.long_leg) {
      addItem(
        report.account.long_leg.exchange,
        report.account.long_leg.symbol,
        report.account.long_leg.contract_family === "spot"
      );
    }
    if (report.account?.short_leg) {
      addItem(
        report.account.short_leg.exchange,
        report.account.short_leg.symbol,
        false
      );
    }
    for (const o of report.all_roll_opportunities || report.top_opportunities || []) {
      addItem(o.close_exchange, o.close_symbol, false);
      addItem(o.open_exchange, o.open_symbol, false);
    }
    for (const o of report.all_entry_opportunities || report.entry_opportunities || []) {
      addItem(o.long_exchange, o.long_symbol, Boolean(o.long_is_spot));
      addItem(o.short_exchange, o.short_symbol, false);
    }

    if (!toFetch.length) return;
    const capped = toFetch.slice(0, 60);
    for (const item of capped) state.fundingHistoryInFlight.add(item.key);
    try {
      const res = await api("/api/funding-history", {
        method: "POST",
        body: JSON.stringify({
          lookback_days: 7,
          items: capped.map(({ exchange, symbol }) => ({ exchange, symbol })),
        }),
      });
      const results = res?.results || {};
      const stamped = Date.now();
      for (const [k, data] of Object.entries(results)) {
        state.fundingHistoryCache.set(k, { ts: stamped, data });
      }
      if (gen === state.spreadHistoryRenderGen) {
        applyFundingHistoryToDom();
        if (
          state.report &&
          state.report.config?.rank_by === "funding_7d" &&
          Object.keys(results).length > 0
        ) {
          renderReport(state.report, { suppressAudio: true });
        }
      }
    } catch (_) {
      // Non-critical background context — ignore silently
    } finally {
      for (const item of capped) state.fundingHistoryInFlight.delete(item.key);
    }
  }

  function scheduleSpreadHistoryFlush() {
    if (state.spreadHistoryDebounceTimer) return;
    state.spreadHistoryDebounceTimer = setTimeout(() => {
      state.spreadHistoryDebounceTimer = null;
      flushSpreadHistoryQueue();
    }, 100);
  }

  async function flushSpreadHistoryQueue() {
    if (!state.status?.mcp_auth?.connected || !state.spreadHistoryPendingKeys.size) {
      return;
    }
    const gen = state.spreadHistoryRenderGen;
    const win = HISTORY_WINDOWS[getHistoryWindow()] || HISTORY_WINDOWS["7d"];
    const now = Date.now();
    const toFetch = [];

    for (const k of state.spreadHistoryPendingKeys) {
      const d = state.spreadHistoryDescriptorMap.get(k);
      if (!d) continue;
      if (state.spreadHistoryInFlight.has(k)) continue;
      const cached = state.spreadHistoryCache.get(k);
      if (cached && now - cached.ts < SPREAD_HISTORY_TTL_MS) continue;
      toFetch.push(d);
    }
    state.spreadHistoryPendingKeys.clear();
    if (!toFetch.length) return;

    const batches = [];
    for (let i = 0; i < toFetch.length; i += SPREAD_HISTORY_BATCH_SIZE) {
      batches.push(toFetch.slice(i, i + SPREAD_HISTORY_BATCH_SIZE));
    }

    for (const batch of batches) {
      const batchKeys = batch.map((d) => d.key);
      for (const k of batchKeys) state.spreadHistoryInFlight.add(k);
      api("/api/spread-history", {
        method: "POST",
        body: JSON.stringify({
          timeframe: win.timeframe,
          limit: win.limit,
          items: batch,
        }),
      })
        .then((res) => {
          const results = res?.results || {};
          const stamped = Date.now();
          for (const [k, data] of Object.entries(results)) {
            state.spreadHistoryCache.set(k, { ts: stamped, data });
          }
          if (gen === state.spreadHistoryRenderGen) {
            applySpreadHistoryToDom(results);
          }
        })
        .catch(() => {
          // Non-critical background context — ignore silently
        })
        .finally(() => {
          for (const k of batchKeys) state.spreadHistoryInFlight.delete(k);
        });
    }
  }

  function queueSpreadHistoryKey(key) {
    if (!key || !state.spreadHistoryDescriptorMap.has(key)) return;
    if (state.spreadHistoryInFlight.has(key)) return;
    const cached = state.spreadHistoryCache.get(key);
    if (cached && Date.now() - cached.ts < SPREAD_HISTORY_TTL_MS) {
      applySpreadHistoryToDom({ [key]: cached.data });
      return;
    }
    state.spreadHistoryPendingKeys.add(key);
    scheduleSpreadHistoryFlush();
  }

  function setupSpreadHistoryHydration(descriptors) {
    disconnectSpreadHistoryObservers();
    state.spreadHistoryRenderGen += 1;
    state.spreadHistoryDescriptorMap = new Map();
    state.spreadHistoryPendingKeys.clear();

    if (!state.status?.mcp_auth?.connected || !Array.isArray(descriptors) || !descriptors.length) {
      return;
    }

    const now = Date.now();
    const freshResults = {};
    for (const d of descriptors) {
      if (!d || !d.key || state.spreadHistoryDescriptorMap.has(d.key)) continue;
      state.spreadHistoryDescriptorMap.set(d.key, d);
      const cached = state.spreadHistoryCache.get(d.key);
      if (cached && now - cached.ts < SPREAD_HISTORY_TTL_MS) {
        freshResults[d.key] = cached.data;
      }
    }
    if (Object.keys(freshResults).length) {
      applySpreadHistoryToDom(freshResults);
    }

    const tracks = Array.from(document.querySelectorAll(".carousel-track"));
    if (typeof IntersectionObserver !== "function" || !tracks.length) {
      for (const k of Array.from(state.spreadHistoryDescriptorMap.keys()).slice(0, 24)) {
        queueSpreadHistoryKey(k);
      }
      return;
    }

    for (const track of tracks) {
      const slots = track.querySelectorAll(".opp-history-slot[data-hist-key]");
      if (!slots.length) continue;
      const observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            const hk = entry.target.getAttribute("data-hist-key");
            if (hk) queueSpreadHistoryKey(hk);
          }
        },
        {
          root: track,
          rootMargin: "0px 450px 0px 450px",
          threshold: 0.01,
        }
      );
      slots.forEach((slot) => observer.observe(slot));
      state.spreadHistoryObservers.push(observer);
    }
  }

  function orderAccounts(accounts) {
    const list = Array.isArray(accounts) ? accounts : [];
    if (!state.accountOrder.length) return list.slice();
    const indexById = new Map(
      state.accountOrder.map((id, idx) => [String(id), idx])
    );
    return list
      .map((acc, origIdx) => ({
        acc,
        rank: indexById.has(String(acc.account_id))
          ? indexById.get(String(acc.account_id))
          : Number.MAX_SAFE_INTEGER,
        origIdx,
      }))
      .sort((a, b) => a.rank - b.rank || a.origIdx - b.origIdx)
      .map((item) => item.acc);
  }

  function getActionFilters(accountId) {
    const saved = accountId ? state.actionFiltersByAccount[accountId] : null;
    if (!saved || typeof saved !== "object") {
      return { ...DEFAULT_ACTION_FILTERS };
    }
    return {
      roll: saved.roll !== false,
      scale_in: saved.scale_in !== false,
      reduce: saved.reduce !== false,
      open: saved.open === true,
    };
  }

  function marketKey(exchange, symbol) {
    return `${String(exchange || "").trim().toLowerCase()}|${String(
      symbol || ""
    )
      .trim()
      .toLowerCase()}`;
  }

  function activeAccountId(report) {
    return String(report?.account?.account_id || state.selectedAccountId || "");
  }

  function getDisabledMarketsSet(accountId) {
    const id = String(accountId || activeAccountId());
    if (
      id &&
      Object.prototype.hasOwnProperty.call(state.disabledMarketsByAccount, id) &&
      Array.isArray(state.disabledMarketsByAccount[id])
    ) {
      return new Set(state.disabledMarketsByAccount[id]);
    }
    return new Set(state.legacyDisabledMarkets);
  }

  function isMarketEnabled(exchange, symbol, accountId) {
    return !getDisabledMarketsSet(accountId).has(marketKey(exchange, symbol));
  }

  function getScannerFamilies(accountId) {
    const id = String(accountId || activeAccountId());
    const saved =
      id && Object.prototype.hasOwnProperty.call(state.scannerFamiliesByAccount, id)
        ? state.scannerFamiliesByAccount[id]
        : null;
    const src =
      saved && typeof saved === "object" && !Array.isArray(saved)
        ? saved
        : state.legacyScannerFamilies || DEFAULT_SCANNER_FAMILIES;
    return {
      spot: src.spot !== false,
      linear: src.linear !== false,
      inverse: src.inverse !== false,
    };
  }

  function getHistoryWindow(accountId) {
    const id = String(accountId || activeAccountId());
    const val =
      id && Object.prototype.hasOwnProperty.call(state.historyWindowByAccount, id)
        ? state.historyWindowByAccount[id]
        : state.legacyHistoryWindow;
    return Object.prototype.hasOwnProperty.call(HISTORY_WINDOWS, val) ? val : "7d";
  }

  function getTableSort(accountId) {
    const id = String(accountId || activeAccountId());
    const saved = id ? state.tableSortByAccount[id] : null;
    if (saved && typeof saved === "object" && VALID_SORT_KEYS.has(saved.key)) {
      return { key: saved.key, asc: Boolean(saved.asc) };
    }
    return { ...DEFAULT_TABLE_SORT };
  }

  function setTableSort(accountId, key, asc) {
    const id = String(accountId || activeAccountId());
    if (!id || !VALID_SORT_KEYS.has(key)) return;
    state.tableSortByAccount[id] = { key, asc: Boolean(asc) };
    saveStorageObject(TABLE_SORT_STORAGE_KEY, state.tableSortByAccount);
  }

  function isMarketStale(exchange, symbol) {
    return state.staleMarkets.has(marketKey(exchange, symbol));
  }

  function renderStaleBadge(ex1, sym1, ex2, sym2) {
    if (!isMarketStale(ex1, sym1) && !isMarketStale(ex2, sym2)) return "";
    return '<span class="fx-badge">STALE</span>';
  }

  function isCardActiveRoll(ex1, sym1, side1, ex2, sym2, side2) {
    const ar = state.report?.account?.active_roll;
    if (!ar) return false;
    const activeSet = new Set([
      `${marketKey(ar.maker_exchange, ar.maker_symbol)}|${String(
        ar.maker_side || ""
      )
        .trim()
        .toLowerCase()}`,
      `${marketKey(ar.hedge_exchange, ar.hedge_symbol)}|${String(
        ar.hedge_side || ""
      )
        .trim()
        .toLowerCase()}`,
    ]);
    const leg1 = `${marketKey(ex1, sym1)}|${String(side1 || "")
      .trim()
      .toLowerCase()}`;
    const leg2 = `${marketKey(ex2, sym2)}|${String(side2 || "")
      .trim()
      .toLowerCase()}`;
    return activeSet.has(leg1) && activeSet.has(leg2) && leg1 !== leg2;
  }

  function renderRollingBadge(isRolling) {
    if (!isRolling) return "";
    return '<span class="rolling-badge">ROLLING</span>';
  }

  function toggleMarket(exchange, symbol, enabled, accountId) {
    const id = String(accountId || activeAccountId());
    const key = marketKey(exchange, symbol);
    if (!id || !key || key === "|") return;
    const set = getDisabledMarketsSet(id);
    if (enabled) set.delete(key);
    else set.add(key);
    state.disabledMarketsByAccount[id] = Array.from(set);
    saveStorageObject(MARKET_FILTERS_STORAGE_KEY, state.disabledMarketsByAccount);
  }

  function toggleActionFilter(accountId, key) {
    if (!accountId) return;
    const current = getActionFilters(accountId);
    const next = { ...current, [key]: !current[key] };
    state.actionFiltersByAccount[accountId] = next;
    saveActionFiltersMap(state.actionFiltersByAccount);
  }

  const els = {
    accountsList: document.getElementById("accountsList"),
    accountsCount: document.getElementById("accountsCount"),
    sourceSelect: document.getElementById("sourceSelect"),
    btnMcpAuth: document.getElementById("btnMcpAuth"),
    strategySelect: document.getElementById("strategySelect"),
    countdown: document.getElementById("countdown"),
    lastUpdated: document.getElementById("lastUpdated"),
    btnRefresh: document.getElementById("btnRefresh"),
    loadingBar: document.getElementById("loadingBar"),
    mainContainer: document.getElementById("mainContainer"),
    audioToggle: document.getElementById("audioToggle"),
    warningBanner: document.getElementById("warningBanner"),
    pairSelectorBar: document.getElementById("pairSelectorBar"),
    pairSelectorLabel: document.getElementById("pairSelectorLabel"),
    pairPills: document.getElementById("pairPills"),
    equityValue: document.getElementById("equityValue"),
    openPnlValue: document.getElementById("openPnlValue"),
    longLegLabel: document.getElementById("longLegLabel"),
    longExchange: document.getElementById("longExchange"),
    longDetails: document.getElementById("longDetails"),
    shortLegLabel: document.getElementById("shortLegLabel"),
    shortExchange: document.getElementById("shortExchange"),
    shortDetails: document.getElementById("shortDetails"),
    fundingCard: document.getElementById("fundingCard"),
    combinedFunding8h: document.getElementById("combinedFunding8h"),
    combinedFunding24h: document.getElementById("combinedFunding24h"),
    btnToggleSettings: document.getElementById("btnToggleSettings"),
    settingsPanel: document.getElementById("settingsPanel"),
    settingsForm: document.getElementById("settingsForm"),
    cfgMakerFee: document.getElementById("cfgMakerFee"),
    cfgTakerFee: document.getElementById("cfgTakerFee"),
    cfgSlippageBps: document.getElementById("cfgSlippageBps"),
    cfgMinProfit: document.getElementById("cfgMinProfit"),
    cfgMaxSideLimit: document.getElementById("cfgMaxSideLimit"),
    cfgIntervalMin: document.getElementById("cfgIntervalMin"),
    entryControlsBar: document.getElementById("entryControlsBar"),
    coinPills: document.getElementById("coinPills"),
    btnEntryUnitUsd: document.getElementById("btnEntryUnitUsd"),
    btnEntryUnitCoin: document.getElementById("btnEntryUnitCoin"),
    entryNotionalInput: document.getElementById("entryNotionalInput"),
    btnApplyNotional: document.getElementById("btnApplyNotional"),
    entryCapacityInfo: document.getElementById("entryCapacityInfo"),
    entryStrategyHint: document.getElementById("entryStrategyHint"),
    positionActionBar: document.getElementById("positionActionBar"),
    btnFilterRoll: document.getElementById("btnFilterRoll"),
    btnFilterScaleIn: document.getElementById("btnFilterScaleIn"),
    btnFilterReduce: document.getElementById("btnFilterReduce"),
    btnFilterOpen: document.getElementById("btnFilterOpen"),
    rollCapacityInfo: document.getElementById("rollCapacityInfo"),
    scaleSizeControls: document.getElementById("scaleSizeControls"),
    btnScaleUnitCoin: document.getElementById("btnScaleUnitCoin"),
    btnScaleUnitUsd: document.getElementById("btnScaleUnitUsd"),
    scaleInSizeGroup: document.getElementById("scaleInSizeGroup"),
    scaleInSizeInput: document.getElementById("scaleInSizeInput"),
    btnApplyScaleInSize: document.getElementById("btnApplyScaleInSize"),
    reduceSizeGroup: document.getElementById("reduceSizeGroup"),
    reduceSizeInput: document.getElementById("reduceSizeInput"),
    btnApplyReduceSize: document.getElementById("btnApplyReduceSize"),
    btnReduceHalf: document.getElementById("btnReduceHalf"),
    btnReduceAll: document.getElementById("btnReduceAll"),
    heroTitle: document.getElementById("heroTitle"),
    heroSubtitle: document.getElementById("heroSubtitle"),
    historyWindowToggle: document.getElementById("historyWindowToggle"),
    btnHist24h: document.getElementById("btnHist24h"),
    btnHist48h: document.getElementById("btnHist48h"),
    btnHist7d: document.getElementById("btnHist7d"),
    rankToggle: document.getElementById("rankToggle"),
    btnRankProfit: document.getElementById("btnRankProfit"),
    btnRankFunding: document.getElementById("btnRankFunding"),
    btnRankFunding7d: document.getElementById("btnRankFunding7d"),
    scannerTitle: document.getElementById("scannerTitle"),
    btnScanSpot: document.getElementById("btnScanSpot"),
    btnScanLinear: document.getElementById("btnScanLinear"),
    btnScanInverse: document.getElementById("btnScanInverse"),
    topOpportunitiesGrid: document.getElementById("topOpportunitiesGrid"),
    marketTable: document.getElementById("marketTable"),
    marketTableBody: document.getElementById("marketTableBody"),
  };

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function strategyShortLabel(strategyId) {
    return strategyId === "spot-perp-rolling" ? "Spot-Perp" : "Perp-Perp";
  }

  const EXCHANGE_ICONS = {
    kraken:
      '<svg class="exchange-icon" viewBox="0 0 24 24" aria-hidden="true"><path fill="#947BFF" d="M12 3C7.03 3 3 6.92 3 11.75v6.45c0 1.2.95 2.05 2.05 2.05s1.95-.85 1.95-2.05v-2.7a.85.85 0 0 1 1.7 0v2.7c0 1.2.85 2.05 1.85 2.05s1.85-.85 1.85-2.05v-2.7a.85.85 0 0 1 1.7 0v2.7c0 1.2.85 2.05 1.85 2.05s1.95-.85 1.95-2.05v-2.7a.85.85 0 0 1 1.7 0v2.7c0 1.2.9 2.05 1.95 2.05S21 19.4 21 18.2v-6.45C21 6.92 16.97 3 12 3z"/></svg>',
    "gate.io":
      '<svg class="exchange-icon" viewBox="0 0 24 24" aria-hidden="true"><path fill="#2E6DF6" d="M12 2a10 10 0 1 0 10 10h-4.5a5.5 5.5 0 1 1-5.5-5.5V2z"/><rect x="12" y="7.5" width="4.5" height="4.5" rx="0.6" fill="#17E6A1"/></svg>',
    deribit:
      '<svg class="exchange-icon" viewBox="0 0 24 24" aria-hidden="true"><path fill="#10D9A0" d="M9.5 4H13c4.7 0 8 3.25 8 8s-3.3 8-8 8H9.5v-3.5H13c2.7 0 4.5-1.85 4.5-4.5S15.7 7.5 13 7.5H9.5V4z"/><rect x="3.5" y="7" width="4.5" height="2.6" rx="1" fill="#10D9A0"/><rect x="3.5" y="10.7" width="7" height="2.6" rx="1" fill="#10D9A0"/><rect x="3.5" y="14.4" width="4.5" height="2.6" rx="1" fill="#10D9A0"/></svg>',
    binance:
      '<svg class="exchange-icon" viewBox="0 0 24 24" aria-hidden="true"><path fill="#F3BA2F" d="M12 3l3.1 3.1-1.95 1.95L12 6.9l-1.15 1.15L8.9 6.1 12 3zm-5.9 5.9L8.05 10.85 6.1 12.8 4.15 10.85 6.1 8.9zm11.8 0l1.95 1.95-1.95 1.95-1.95-1.95L17.9 8.9zM12 9.85L14.15 12 12 14.15 9.85 12 12 9.85zM12 17.1l1.15-1.15 1.95 1.95L12 21l-3.1-3.1 1.95-1.95L12 17.1z"/></svg>',
    bybit:
      '<svg class="exchange-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="3.6" height="16" rx="1" fill="#FFFFFF"/><rect x="8.8" y="4" width="3.6" height="16" rx="1" fill="#FFFFFF"/><rect x="14.6" y="4" width="3.8" height="9.2" rx="1" fill="#F7A600"/><rect x="14.6" y="15.2" width="3.8" height="4.8" rx="1" fill="#FFFFFF"/></svg>',
    okx:
      '<svg class="exchange-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="3.5" y="3.5" width="5.2" height="5.2" rx="1" fill="#FFFFFF"/><rect x="15.3" y="3.5" width="5.2" height="5.2" rx="1" fill="#FFFFFF"/><rect x="9.4" y="9.4" width="5.2" height="5.2" rx="1" fill="#FFFFFF"/><rect x="3.5" y="15.3" width="5.2" height="5.2" rx="1" fill="#FFFFFF"/><rect x="15.3" y="15.3" width="5.2" height="5.2" rx="1" fill="#FFFFFF"/></svg>',
    bitget:
      '<svg class="exchange-icon" viewBox="0 0 24 24" aria-hidden="true"><path fill="#00E5FF" d="M10.8 4L4.2 10.6l3.9 3.9h4.6L8.8 10.6 15.4 4h-4.6zm2.4 16l6.6-6.6-3.9-3.9h-4.6l3.9 3.9L8.6 20h4.6z"/></svg>',
    kucoin:
      '<svg class="exchange-icon" viewBox="0 0 24 24" aria-hidden="true"><path fill="#23AF91" d="M5 4.5v15h3v-5.3l4.7 4.7a1.5 1.5 0 0 0 2.1 0l3.7-3.7-2.1-2.1-2.65 2.65-4.3-4.3 4.3-4.3L16.4 9.8l2.1-2.1-3.7-3.7a1.5 1.5 0 0 0-2.1 0L8 8.7V4.5H5z"/><circle cx="17.8" cy="12" r="1.7" fill="#23AF91"/></svg>',
  };

  function getExchangeIconSvg(exchange) {
    const key = String(exchange || "").trim().toLowerCase();
    if (EXCHANGE_ICONS[key]) return EXCHANGE_ICONS[key];
    if (key === "gate" || key === "gateio") return EXCHANGE_ICONS["gate.io"];
    if (key.startsWith("kraken")) return EXCHANGE_ICONS.kraken;
    if (key.startsWith("kucoin")) return EXCHANGE_ICONS.kucoin;
    return '<svg class="exchange-icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="7" fill="#64748b"/></svg>';
  }

  function renderExchangeBadge(exchange, compact = false) {
    const cls = compact ? "exchange-badge exchange-badge-sm" : "exchange-badge";
    return `<span class="${cls}">${getExchangeIconSvg(exchange)}<span>${escapeHtml(
      exchange
    )}</span></span>`;
  }

  function inferContractFamily(symbol, explicitFamily = null) {
    if (explicitFamily === "spot" || explicitFamily === "inverse" || explicitFamily === "linear") {
      return explicitFamily;
    }
    const upper = String(symbol || "").trim().toUpperCase();
    if (!upper.includes(":")) return "spot";
    const [pair, settle] = upper.split(":");
    const base = pair.split("/")[0];
    if (base && settle && base === settle) return "inverse";
    return "linear";
  }

  function renderFamilyBadge(family) {
    const map = {
      spot: { letter: "S", label: "Spot" },
      linear: { letter: "L", label: "Linear Perp" },
      inverse: { letter: "I", label: "Inverse Perp" },
    };
    const info = map[family] || map.linear;
    return `<span class="family-badge family-${escapeHtml(
      family
    )}" title="${escapeHtml(info.label)}">${info.letter}</span>`;
  }

  function fmtUsd(val, signed = false) {
    if (val === null || val === undefined || Number.isNaN(val)) return "--";
    const abs = Math.abs(val).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    if (val < 0) return `-$${abs}`;
    if (signed && val > 0) return `+$${abs}`;
    return `$${abs}`;
  }

  function fmtPct(rate) {
    return `${(rate * 100 >= 0 ? "+" : "")}${(rate * 100).toFixed(4)}%`;
  }

  function fmtSec(sec) {
    if (!sec || sec < 0) return "00:00";
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = Math.floor(sec % 60);
    if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function playAlertTone() {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const now = ctx.currentTime;

      // "Cha-Ching!" cash-register sound for GO
      // 1) "Cha-": mechanical drawer release (short bandpass noise + click)
      const noiseLen = Math.floor(ctx.sampleRate * 0.085);
      const noiseBuf = ctx.createBuffer(1, noiseLen, ctx.sampleRate);
      const data = noiseBuf.getChannelData(0);
      for (let i = 0; i < noiseLen; i++) {
        data[i] = (Math.random() * 2 - 1) * Math.exp(-i / (noiseLen * 0.38));
      }
      const noise = ctx.createBufferSource();
      noise.buffer = noiseBuf;
      const filter = ctx.createBiquadFilter();
      filter.type = "bandpass";
      filter.frequency.setValueAtTime(3000, now);
      filter.Q.setValueAtTime(1.8, now);
      const noiseGain = ctx.createGain();
      noiseGain.gain.setValueAtTime(0.18, now);
      noiseGain.gain.exponentialRampToValueAtTime(0.001, now + 0.085);
      noise.connect(filter);
      filter.connect(noiseGain);
      noiseGain.connect(ctx.destination);
      noise.start(now);

      const clickOsc = ctx.createOscillator();
      const clickGain = ctx.createGain();
      clickOsc.type = "triangle";
      clickOsc.frequency.setValueAtTime(580, now);
      clickOsc.frequency.exponentialRampToValueAtTime(260, now + 0.05);
      clickGain.gain.setValueAtTime(0.09, now);
      clickGain.gain.exponentialRampToValueAtTime(0.001, now + 0.06);
      clickOsc.connect(clickGain);
      clickGain.connect(ctx.destination);
      clickOsc.start(now);
      clickOsc.stop(now + 0.065);

      // 2) "-Ching!": bright metallic bell partials + secondary sparkle
      const bellStart = now + 0.09;
      [
        { freq: 2093, amp: 0.11, dur: 0.75, delay: 0 },
        { freq: 2637, amp: 0.09, dur: 0.72, delay: 0 },
        { freq: 4186, amp: 0.055, dur: 0.55, delay: 0 },
        { freq: 5274, amp: 0.035, dur: 0.45, delay: 0 },
        { freq: 3136, amp: 0.065, dur: 0.68, delay: 0.05 },
      ].forEach(({ freq, amp, dur, delay }) => {
        const t = bellStart + delay;
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(freq, t);
        gain.gain.setValueAtTime(0.0001, t);
        gain.gain.linearRampToValueAtTime(amp, t + 0.006);
        gain.gain.exponentialRampToValueAtTime(0.0008, t + dur);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(t);
        osc.stop(t + dur + 0.02);
      });
    } catch (_) {
      // Ignore browser autoplay restrictions until user interaction
    }
  }

  function setRefreshing(active) {
    els.btnRefresh.disabled = active;
    els.btnRefresh.innerHTML = active
      ? '<span class="btn-spinner"></span><span>Načítavam...</span>'
      : "Refresh teraz";
    els.loadingBar.classList.toggle("hidden", !active);
    els.mainContainer.classList.toggle("is-refreshing", active);
  }

  async function api(url, options = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    if (!res.ok) {
      const text = await res.text();
      throw new Error(`HTTP ${res.status}: ${text}`);
    }
    return res.json();
  }

  async function loadAll(preserveAccount = true) {
    if (state.loadingTimer) {
      clearTimeout(state.loadingTimer);
      state.loadingTimer = null;
    }

    const status = await api("/api/status");
    state.status = status;
    renderHeader(status);
    setRefreshing(Boolean(status.is_loading));

    const loadingMsg = "Načítavam živé dáta z Arbvantage (môže to trvať ~10 sekúnd)...";
    if (status.is_loading) {
      state.loadingTimer = setTimeout(() => loadAll(true), 2000);
    }

    if (!status.accounts.length) {
      state.report = null;
      renderSidebar(status);
      const warnings = status.is_loading
        ? [loadingMsg, ...(status.warnings || [])]
        : status.warnings;
      renderNoAccounts(warnings, status.is_loading);
      return;
    }

    const orderedAccounts = orderAccounts(status.accounts);
    const exists = orderedAccounts.some(
      (a) => a.account_id === state.selectedAccountId
    );
    if (!preserveAccount || !exists) {
      state.selectedAccountId = orderedAccounts[0].account_id;
    }
    renderSidebar(status);

    const report = await api(
      `/api/accounts/${encodeURIComponent(state.selectedAccountId)}/report`
    );
    if (status.is_loading) {
      report.warnings = [loadingMsg, ...(report.warnings || [])];
    }
    state.report = report;
    renderReport(report);
  }

  function renderSourceControls(status) {
    if (els.sourceSelect) {
      els.sourceSelect.value = status.data_source || "playwright";
    }
    if (els.btnMcpAuth) {
      const connected = Boolean(status.mcp_auth?.connected);
      els.btnMcpAuth.textContent = connected ? "MCP ✓" : "Pripojiť MCP";
      els.btnMcpAuth.classList.toggle("connected", connected);
      els.btnMcpAuth.title = connected
        ? "Arbvantage MCP je pripojené (klikni pre znovupripojenie)"
        : "Pripojiť Arbvantage MCP cez OAuth (Read only)";
    }
  }

  function renderHeader(status) {
    els.audioToggle.checked = Boolean(status.audio_alerts_enabled);
    renderSourceControls(status);

    if (status.last_updated) {
      const d = new Date(status.last_updated);
      els.lastUpdated.textContent = `Aktualizované: ${d.toLocaleTimeString("sk-SK")}`;
    }

    if (Array.isArray(status.available_strategies) && status.available_strategies.length) {
      const prevVal = els.strategySelect.value;
      els.strategySelect.innerHTML = status.available_strategies
        .map(
          (s) =>
            `<option value="${escapeHtml(s.id)}">${escapeHtml(s.label)}</option>`
        )
        .join("");
      if (
        prevVal &&
        status.available_strategies.some((s) => s.id === prevVal)
      ) {
        els.strategySelect.value = prevVal;
      }
    }
  }

  function renderSidebar(status) {
    const accounts = orderAccounts(status.accounts || []);
    els.accountsCount.textContent = String(accounts.length);

    if (!accounts.length) {
      els.accountsList.innerHTML = status.is_loading
        ? '<div class="sidebar-empty">Načítavam účty...</div>'
        : '<div class="sidebar-empty">Žiadne aktívne účty.</div>';
      return;
    }

    els.accountsList.innerHTML = accounts
      .map((acc) => {
        const sig = acc.top_signal || "WAIT";
        const isSelected = acc.account_id === state.selectedAccountId;
        const selectedCls = isSelected ? " is-selected" : "";
        const strategyTag =
          acc.report_mode === "entry" && acc.entry_coin
            ? `${strategyShortLabel(acc.strategy)} · ${acc.entry_coin}`
            : strategyShortLabel(acc.strategy);
        return `
          <button
            type="button"
            draggable="true"
            class="account-item signal-${escapeHtml(sig)}${selectedCls}"
            data-account-id="${escapeHtml(acc.account_id)}"
          >
            <div class="account-item-top">
              <span class="account-drag-grip" aria-hidden="true" title="Presuň pre zmenu poradia">⋮⋮</span>
              <span class="account-item-name" title="${escapeHtml(acc.name)}">${escapeHtml(
          acc.name
        )}</span>
              <span class="signal-badge ${escapeHtml(sig)}">${escapeHtml(sig)}</span>
            </div>
            <div class="account-item-meta">
              <span class="account-strategy-tag">${escapeHtml(strategyTag)}</span>
              <span>${fmtUsd(acc.equity)}</span>
            </div>
          </button>
        `;
      })
      .join("");

    const clearDragClasses = () => {
      els.accountsList.querySelectorAll(".account-item").forEach((el) => {
        el.classList.remove("is-dragging", "drag-over-before", "drag-over-after");
      });
    };

    els.accountsList.querySelectorAll(".account-item").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const accountId = btn.dataset.accountId;
        if (!accountId || accountId === state.selectedAccountId) return;
        state.selectedAccountId = accountId;
        state.lastAlertedKeys = null;
        state.carouselScrollLeft.clear();
        renderSidebar(state.status);
        await loadAll(true);
      });

      btn.addEventListener("dragstart", (e) => {
        const accountId = btn.dataset.accountId;
        if (!accountId) return;
        state.draggedAccountId = accountId;
        if (e.dataTransfer) {
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setData("text/plain", accountId);
        }
        requestAnimationFrame(() => btn.classList.add("is-dragging"));
      });

      btn.addEventListener("dragover", (e) => {
        if (!state.draggedAccountId || state.draggedAccountId === btn.dataset.accountId) {
          return;
        }
        e.preventDefault();
        if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
        const rect = btn.getBoundingClientRect();
        const before = e.clientY < rect.top + rect.height / 2;
        btn.classList.toggle("drag-over-before", before);
        btn.classList.toggle("drag-over-after", !before);
      });

      btn.addEventListener("dragleave", () => {
        btn.classList.remove("drag-over-before", "drag-over-after");
      });

      btn.addEventListener("drop", (e) => {
        e.preventDefault();
        const targetId = btn.dataset.accountId;
        const draggedId =
          state.draggedAccountId ||
          (e.dataTransfer ? e.dataTransfer.getData("text/plain") : null);
        const rect = btn.getBoundingClientRect();
        const insertBefore = e.clientY < rect.top + rect.height / 2;
        clearDragClasses();
        state.draggedAccountId = null;

        if (!draggedId || !targetId || draggedId === targetId) return;
        const ids = orderAccounts(state.status?.accounts || []).map((a) =>
          String(a.account_id)
        );
        const fromIdx = ids.indexOf(String(draggedId));
        if (fromIdx === -1) return;
        ids.splice(fromIdx, 1);
        let toIdx = ids.indexOf(String(targetId));
        if (toIdx === -1) {
          ids.push(String(draggedId));
        } else {
          if (!insertBefore) toIdx += 1;
          ids.splice(toIdx, 0, String(draggedId));
        }
        state.accountOrder = ids;
        saveAccountOrder(ids);
        renderSidebar(state.status);
      });

      btn.addEventListener("dragend", () => {
        state.draggedAccountId = null;
        clearDragClasses();
      });
    });
  }

  function formatQty(qty) {
    return Number(qty || 0).toLocaleString("en-US", {
      minimumFractionDigits: 0,
      maximumFractionDigits: 4,
    });
  }

  function formatOrderSize(qty, asset, usdVal, contracts) {
    const base = `${formatQty(qty)} ${escapeHtml(asset)}`;
    const kontr =
      contracts !== null && contracts !== undefined
        ? ` · ${formatQty(contracts)} kontr.`
        : "";
    return `${base}${kontr} (${fmtUsd(usdVal)})`;
  }

  function renderCapacityBadge(el, cap, extraText = "") {
    if (!cap) {
      el.textContent = "";
      el.classList.add("hidden");
      return;
    }
    el.classList.remove("hidden", "is-warning");
    const coinRem =
      cap.remaining_coin_qty !== null && cap.base_asset
        ? ` (≈ ${formatQty(cap.remaining_coin_qty)} ${cap.base_asset})`
        : "";
    el.textContent = `Kapacita: ${fmtUsd(cap.used_side_notional_usd)} / ${fmtUsd(
      cap.max_side_notional_usd
    )} (${cap.used_pct.toFixed(1)}%) · voľné ${fmtUsd(
      cap.remaining_side_notional_usd
    )}${coinRem}${extraText}`;
    if (cap.used_pct >= 85) {
      el.classList.add("is-warning");
    }
  }

  function renderNoAccounts(warnings, isLoading = false) {
    renderWarnings(warnings);
    els.entryControlsBar.classList.add("hidden");
    els.positionActionBar.classList.add("hidden");
    els.topOpportunitiesGrid.classList.remove("single-action");
    els.equityValue.innerHTML = '<span class="metric-prefix">Balance:</span>$--';
    els.openPnlValue.className = "metric-sub";
    els.openPnlValue.textContent = isLoading ? "Načítavam..." : "Equity: --";
    els.longExchange.textContent = "--";
    els.longDetails.textContent = "--";
    els.shortExchange.textContent = "--";
    els.shortDetails.textContent = "--";
    els.combinedFunding8h.textContent = "$-- / 8h";
    els.combinedFunding24h.textContent = "$-- / 24h";
    els.topOpportunitiesGrid.innerHTML = isLoading
      ? '<div class="empty-state">Načítavam živé dáta z Arbvantage (môže to trvať ~10 sekúnd)...</div>'
      : '<div class="empty-state">Nie sú načítané žiadne účty zo zdroja.</div>';
    els.marketTableBody.innerHTML = "";
  }

  function renderWarnings(warnings) {
    if (!warnings || !warnings.length) {
      els.warningBanner.classList.add("hidden");
      els.warningBanner.textContent = "";
      return;
    }
    els.warningBanner.classList.remove("hidden");
    els.warningBanner.textContent = warnings.join(" • ");
  }

  async function updateAccountConfigPatch(patch) {
    if (!state.selectedAccountId || !state.report) return null;
    const payload = {
      ...state.report.config,
      ...patch,
    };
    const updatedReport = await api(
      `/api/config/${encodeURIComponent(state.selectedAccountId)}`,
      { method: "PUT", body: JSON.stringify(payload) }
    );
    state.report = updatedReport;
    renderReport(updatedReport);
    const status = await api("/api/status");
    state.status = status;
    renderSidebar(status);
    return updatedReport;
  }

  function renderCoinPills(availableCoins, selectedCoin) {
    const coins =
      Array.isArray(availableCoins) && availableCoins.length
        ? availableCoins
        : [selectedCoin || "BTC"];
    els.coinPills.innerHTML = coins
      .map((coin) => {
        const activeCls = coin === selectedCoin ? " is-active" : "";
        return `<button type="button" class="coin-pill${activeCls}" data-coin="${escapeHtml(
          coin
        )}">${escapeHtml(coin)}</button>`;
      })
      .join("");

    els.coinPills.querySelectorAll(".coin-pill").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const coin = btn.dataset.coin;
        const currentEntryCoin =
          state.report?.config?.entry_coin || state.report?.selected_coin;
        if (!coin || coin === currentEntryCoin) return;
        els.coinPills.querySelectorAll(".coin-pill").forEach((b) => {
          b.disabled = true;
        });
        try {
          state.lastAlertedKeys = null;
          await updateAccountConfigPatch({ entry_coin: coin });
        } catch (err) {
          renderWarnings([`Nepodarilo sa zmeniť coin: ${err.message}`]);
        } finally {
          els.coinPills.querySelectorAll(".coin-pill").forEach((b) => {
            b.disabled = false;
          });
        }
      });
    });
  }

  function renderCombinedFunding24h(report) {
    if (!report) return;
    const isMultiPair = Array.isArray(report.available_pairs) && report.available_pairs.length > 1;
    const displayFunding8h = isMultiPair
      ? Number(report.account_total_funding_8h_usd || 0)
      : Number(report.current_combined_funding_8h_usd || 0);
    const base24 = isMultiPair
      ? Number(report.account_total_funding_24h_usd || 0)
      : Number(report.current_combined_funding_24h_usd || 0);
    const pairSuffix = isMultiPair
      ? ` · Pár: ${fmtUsd(report.current_combined_funding_8h_usd, true)}/8h`
      : "";
    const baseText = `${fmtUsd(base24, true)} / 24h${pairSuffix}`;
    const { account, config } = report;

    let suffix = "";
    if (account) {
      const updatedMs = report.updated_at ? new Date(report.updated_at).getTime() : NaN;
      const elapsedSec = Number.isFinite(updatedMs)
        ? Math.max(0, Math.floor((Date.now() - updatedMs) / 1000))
        : 0;

      const isSpotPerp = config?.strategy === "spot-perp-rolling";
      const longSec =
        !isSpotPerp &&
        account.long_leg &&
        account.long_leg.contract_family !== "spot" &&
        account.long_leg.next_funding_countdown_sec > 0
          ? Math.max(0, account.long_leg.next_funding_countdown_sec - elapsedSec)
          : null;
      const shortSec =
        account.short_leg && account.short_leg.next_funding_countdown_sec > 0
          ? Math.max(0, account.short_leg.next_funding_countdown_sec - elapsedSec)
          : null;

      if (longSec !== null && shortSec !== null) {
        suffix =
          Math.abs(longSec - shortSec) <= 60
            ? ` za ${fmtSec(Math.min(longSec, shortSec))}`
            : ` L za ${fmtSec(longSec)} · S za ${fmtSec(shortSec)}`;
      } else if (longSec !== null) {
        suffix = ` za ${fmtSec(longSec)}`;
      } else if (shortSec !== null) {
        suffix = ` za ${fmtSec(shortSec)}`;
      }
    }

    const countdownHtml = suffix
      ? ` <span class="funding-countdown">${escapeHtml(suffix.trim())}</span>`
      : "";
    els.combinedFunding8h.innerHTML = `${fmtUsd(displayFunding8h, true)} / 8h${countdownHtml}`;
    els.combinedFunding8h.className = `metric-value ${
      displayFunding8h >= 0 ? "text-pos" : "text-neg"
    }`;
    els.combinedFunding24h.textContent = baseText;
  }

  function renderPairSelector(report) {
    if (!els.pairSelectorBar || !els.pairPills) return;
    const pairs = Array.isArray(report.available_pairs) ? report.available_pairs : [];
    if (pairs.length <= 1) {
      els.pairSelectorBar.classList.add("hidden");
      els.pairPills.innerHTML = "";
      return;
    }
    els.pairSelectorBar.classList.remove("hidden");
    if (els.pairSelectorLabel) {
      els.pairSelectorLabel.textContent = `Aktívny pár (${pairs.length}):`;
    }
    els.pairPills.innerHTML = pairs
      .map((p) => {
        const sizeText =
          p.family_group === "inverse" && p.matched_usd_notional !== null && p.matched_usd_notional !== undefined
            ? `$${Number(p.matched_usd_notional).toLocaleString("en-US", { maximumFractionDigits: 0 })} (~${formatQty(p.matched_qty)} ${escapeHtml(p.base_asset)})`
            : `${formatQty(p.matched_qty)} ${escapeHtml(p.base_asset)}`;
        const goDot =
          p.top_signal === "GO"
            ? '<span class="pair-go-dot" title="Tento pár má GO príležitosť"></span>'
            : "";
        return `<button type="button" class="pair-pill${p.is_selected ? " active" : ""}" data-pair-id="${escapeHtml(p.pair_id)}">${renderFamilyBadge(p.long_family)}<span>${escapeHtml(p.long_exchange)}</span><span>+</span>${renderFamilyBadge(p.short_family)}<span>${escapeHtml(p.short_exchange)}</span><span class="pair-pill-size">${sizeText}</span>${goDot}</button>`;
      })
      .join("");

    els.pairPills.querySelectorAll(".pair-pill").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const pid = btn.getAttribute("data-pair-id");
        if (!pid || pid === report.selected_pair_id) return;
        btn.disabled = true;
        try {
          await updateAccountConfigPatch({ selected_pair_id: pid });
        } catch (err) {
          renderWarnings([`Nepodarilo sa prepnúť pár: ${err.message}`]);
        } finally {
          btn.disabled = false;
        }
      });
    });
  }

  function computeRealtimeEquity(account, config) {
    const walletBalance =
      Number(account.equity || 0) - Number(account.open_pnl || 0);
    const legs =
      Array.isArray(account.positions) && account.positions.length
        ? account.positions
        : [account.long_leg, account.short_leg].filter(Boolean);
    if (!legs.length) {
      return {
        walletBalance,
        realtimeEquity: walletBalance,
        closeDelta: 0,
        hasPosition: false,
      };
    }

    let rawClosePnl = 0;
    let exitFee = 0;
    let exitSlip = 0;
    const makerRate = Number(config?.maker_fee_rate || 0);
    const takerRate = Number(config?.taker_fee_rate || 0);
    const slipRate = Number(config?.slippage_bps || 0) / 10000;

    for (const leg of legs) {
      const exitPx =
        leg.ask !== null && leg.ask !== undefined ? leg.ask : leg.current_price;
      const isInv =
        leg.contract_family === "inverse" &&
        leg.usd_notional !== null &&
        leg.usd_notional !== undefined;
      if (leg.side === "long") {
        if (isInv && leg.entry_price > 0 && exitPx > 0) {
          const n = Number(leg.usd_notional);
          rawClosePnl += n * (1 / leg.entry_price - 1 / exitPx) * exitPx;
          exitFee += n * makerRate;
        } else {
          rawClosePnl += (exitPx - leg.entry_price) * leg.quantity;
          exitFee += exitPx * leg.quantity * makerRate;
        }
      } else {
        if (isInv && leg.entry_price > 0 && exitPx > 0) {
          const n = Number(leg.usd_notional);
          rawClosePnl += n * (1 / exitPx - 1 / leg.entry_price) * exitPx;
          exitFee += n * takerRate;
          exitSlip += n * slipRate;
        } else {
          rawClosePnl += (leg.entry_price - exitPx) * leg.quantity;
          exitFee += exitPx * leg.quantity * takerRate;
          exitSlip += exitPx * leg.quantity * slipRate;
        }
      }
    }

    const closeDelta = rawClosePnl - exitFee - exitSlip;
    return {
      walletBalance,
      realtimeEquity: walletBalance + closeDelta,
      closeDelta,
      hasPosition: true,
    };
  }

  function renderReport(report, options = {}) {
    state.staleMarkets = new Set(
      Array.isArray(report.stale_markets) ? report.stale_markets : []
    );
    renderWarnings(report.warnings);
    renderPairSelector(report);
    const suppressAudio = Boolean(options && options.suppressAudio);
    const { account, config } = report;
    const isSpotPerp = config.strategy === "spot-perp-rolling";
    const isEntryMode = report.report_mode === "entry";
    const isRollMode = report.report_mode === "roll";

    els.strategySelect.value = config.strategy;

    els.longLegLabel.textContent = isSpotPerp ? "SPOT noha (pevná)" : "LONG noha";
    els.shortLegLabel.textContent = isSpotPerp ? "SHORT noha (perp)" : "SHORT noha";

    const rankBy =
      config.rank_by === "funding_7d"
        ? "funding_7d"
        : config.rank_by === "funding"
        ? "funding"
        : "profit";
    els.btnRankProfit.classList.toggle("active", rankBy === "profit");
    els.btnRankFunding.classList.toggle("active", rankBy === "funding");
    if (els.btnRankFunding7d) {
      els.btnRankFunding7d.classList.toggle("active", rankBy === "funding_7d");
    }
    const rankSubtitle =
      rankBy === "funding_7d"
        ? "Zoradené podľa priority (GO → WAIT) a 7d priemerného fundingu"
        : rankBy === "funding"
        ? "Zoradené podľa priority (GO → WAIT) a 8h fundingu"
        : "Zoradené podľa priority (GO → WAIT) a čistého zisku po poplatkoch";

    const filters = isRollMode ? getActionFilters(account.account_id) : null;
    els.entryControlsBar.classList.toggle(
      "hidden",
      !(isEntryMode || (isRollMode && filters?.open))
    );
    els.positionActionBar.classList.toggle("hidden", !isRollMode);

    function renderEntryControlsFor(rep) {
      const entryCoin = rep.config.entry_coin || rep.selected_coin || "BTC";
      const entryUnit = rep.config.entry_size_unit === "coin" ? "coin" : "usd";
      renderCoinPills(rep.available_coins, entryCoin);
      els.btnEntryUnitUsd.classList.toggle("active", entryUnit === "usd");
      els.btnEntryUnitCoin.classList.toggle("active", entryUnit === "coin");
      els.btnEntryUnitCoin.textContent = entryCoin;
      els.entryNotionalInput.step = entryUnit === "coin" ? "0.1" : "1000";
      els.entryNotionalInput.min = entryUnit === "coin" ? "0.001" : "100";
      els.entryNotionalInput.value =
        entryUnit === "coin"
          ? rep.config.entry_size_coin ?? 1.0
          : rep.config.entry_notional_usd ?? 10000;
      if (els.entryCapacityInfo) {
        els.entryCapacityInfo.classList.toggle("hidden", isRollMode);
        if (!isRollMode) {
          const topEntry = getVisibleEntryOpportunities(rep)[0];
          let extraCap = "";
          if (topEntry && rep.capacity) {
            const afterRem = Math.max(
              0,
              rep.capacity.remaining_side_notional_usd - topEntry.notional_usd
            );
            extraCap = ` · po otvorení zostane ${fmtUsd(afterRem)}`;
          }
          renderCapacityBadge(els.entryCapacityInfo, rep.capacity, extraCap);
        }
      }
      if (els.entryStrategyHint) {
        els.entryStrategyHint.classList.add("hidden");
        els.entryStrategyHint.textContent = "";
      }
      return entryCoin;
    }

    if (isEntryMode) {
      const coin = renderEntryControlsFor(report);
      els.rankToggle.classList.remove("hidden");
      els.topOpportunitiesGrid.classList.remove("single-action");
      els.heroTitle.textContent = `Možnosti otvorenia (${coin})`;
      els.heroSubtitle.textContent = rankSubtitle;
      els.scannerTitle.textContent = `Prehľad búrz (${coin} Perp Scanner)`;
    } else if (isRollMode) {
      const coin = report.selected_coin || "BTC";
      const scaleUnit = config.scale_size_unit === "usd" ? "usd" : "coin";

      const visibleRolls = getVisibleRollCards(report);
      const visibleEntries = getVisibleEntryOpportunities(report);
      const rollHasGo = [...visibleRolls.longTop, ...visibleRolls.shortTop].some(
        (o) => o.signal === "GO"
      );
      const scaleInHasGo = report.scale_in?.signal === "GO";
      const reduceHasGo = report.reduce?.signal === "GO";
      const openHasGo = visibleEntries.some((o) => o.signal === "GO");

      els.btnFilterRoll.classList.toggle("active", filters.roll);
      els.btnFilterRoll.classList.toggle("has-go", rollHasGo);
      els.btnFilterRoll.setAttribute("aria-pressed", String(filters.roll));

      els.btnFilterScaleIn.classList.toggle("active", filters.scale_in);
      els.btnFilterScaleIn.classList.toggle("has-go", scaleInHasGo);
      els.btnFilterScaleIn.setAttribute(
        "aria-pressed",
        String(filters.scale_in)
      );

      els.btnFilterReduce.classList.toggle("active", filters.reduce);
      els.btnFilterReduce.classList.toggle("has-go", reduceHasGo);
      els.btnFilterReduce.setAttribute("aria-pressed", String(filters.reduce));

      if (els.btnFilterOpen) {
        els.btnFilterOpen.classList.toggle("active", filters.open);
        els.btnFilterOpen.classList.toggle("has-go", openHasGo);
        els.btnFilterOpen.setAttribute("aria-pressed", String(filters.open));
      }

      if (filters.open) {
        renderEntryControlsFor(report);
      }

      renderCapacityBadge(els.rollCapacityInfo, report.capacity);

      const showSizing = filters.scale_in || filters.reduce;
      const anyFilterOn =
        filters.roll || filters.scale_in || filters.reduce || filters.open;
      els.scaleSizeControls.classList.toggle("hidden", !showSizing);
      els.scaleInSizeGroup.classList.toggle("hidden", !filters.scale_in);
      els.reduceSizeGroup.classList.toggle("hidden", !filters.reduce);
      els.rankToggle.classList.toggle("hidden", !anyFilterOn);

      if (showSizing) {
        const stepVal = scaleUnit === "usd" ? "1000" : "0.1";
        const minVal = scaleUnit === "usd" ? "100" : "0.001";
        els.btnScaleUnitCoin.textContent = coin;
        els.btnScaleUnitCoin.classList.toggle("active", scaleUnit === "coin");
        els.btnScaleUnitUsd.classList.toggle("active", scaleUnit === "usd");
        els.scaleInSizeInput.step = stepVal;
        els.scaleInSizeInput.min = minVal;
        els.scaleInSizeInput.value = config.scale_in_size ?? 0.5;
        els.reduceSizeInput.step = stepVal;
        els.reduceSizeInput.min = minVal;
        els.reduceSizeInput.value = config.reduce_size ?? 0.5;
      }

      const activeLabels = [];
      if (filters.roll) activeLabels.push("Roll");
      if (filters.scale_in) activeLabels.push("Navýšenie");
      if (filters.reduce) activeLabels.push("Redukcia");
      if (filters.open) activeLabels.push("Otvorenie");

      if (!anyFilterOn) {
        els.heroTitle.textContent = `Akcie otvorenej pozície (${coin})`;
        els.heroSubtitle.textContent =
          "Všetky filtre sú vypnuté — zapni Roll, Navýšenie, Redukcia alebo Otvorenie";
      } else if (activeLabels.length === 4) {
        els.heroTitle.textContent = `Všetky akcie otvorenej pozície (${coin})`;
        els.heroSubtitle.textContent = rankSubtitle;
      } else {
        els.heroTitle.textContent = `Aktívne akcie (${activeLabels.join(
          " + "
        )}) · ${coin}`;
        els.heroSubtitle.textContent = rankSubtitle;
      }
      els.scannerTitle.textContent = "Prehľad všetkých búrz (Perp Scanner)";
    } else {
      els.rankToggle.classList.remove("hidden");
      els.topOpportunitiesGrid.classList.remove("single-action");
      els.heroTitle.textContent = "Možnosti rollu";
      els.heroSubtitle.textContent = rankSubtitle;
      els.scannerTitle.textContent = "Prehľad všetkých búrz (Perp Scanner)";
    }

    if (els.historyWindowToggle) {
      const mcpConnected = Boolean(state.status?.mcp_auth?.connected);
      const showHist = mcpConnected && !els.rankToggle.classList.contains("hidden");
      const histWin = getHistoryWindow(account.account_id);
      els.historyWindowToggle.classList.toggle("hidden", !showHist);
      els.btnHist24h.classList.toggle("active", histWin === "24h");
      els.btnHist48h.classList.toggle("active", histWin === "48h");
      els.btnHist7d.classList.toggle("active", histWin === "7d");
    }

    const eqStats = computeRealtimeEquity(account, config);
    els.equityValue.innerHTML = `<span class="metric-prefix">Balance:</span>${fmtUsd(
      eqStats.walletBalance
    )}`;
    els.openPnlValue.className = "metric-sub";
    if (eqStats.hasPosition) {
      const deltaCls = eqStats.closeDelta >= 0 ? "text-pos" : "text-neg";
      els.openPnlValue.innerHTML = `Equity: <span class="metric-equity-val">${fmtUsd(
        eqStats.realtimeEquity
      )}</span> <span class="${deltaCls}">(${fmtUsd(
        eqStats.closeDelta,
        true
      )})</span>`;
    } else {
      els.openPnlValue.innerHTML = `Equity: <span class="metric-equity-val">${fmtUsd(
        eqStats.walletBalance
      )}</span>`;
    }

    const isMultiPair =
      Array.isArray(report.available_pairs) && report.available_pairs.length > 1;
    const activePair = isMultiPair
      ? report.available_pairs.find((p) => p.is_selected) || report.available_pairs[0]
      : null;

    if (account.long_leg) {
      const l = account.long_leg;
      const lFamily = inferContractFamily(l.symbol, l.contract_family);
      const lIsInv =
        lFamily === "inverse" && l.usd_notional !== null && l.usd_notional !== undefined;
      const lQtyStr = lIsInv
        ? `$${Number(l.usd_notional).toLocaleString("en-US", { maximumFractionDigits: 0 })} (~${formatQty(l.quantity)})`
        : `${l.quantity}`;
      const lPairNote =
        activePair && !lIsInv && l.quantity > activePair.matched_qty + 1e-8
          ? ` (pár: ${formatQty(activePair.matched_qty)})`
          : "";
      els.longExchange.innerHTML = `<span class="leg-heading">${renderExchangeBadge(
        l.exchange
      )}${renderFamilyBadge(lFamily)}<span class="leg-symbol">${escapeHtml(
        l.symbol
      )}</span></span>`;
      els.longDetails.textContent =
        lFamily === "spot"
          ? `${lQtyStr}${lPairNote} @ ${fmtUsd(l.current_price)} | Spot (bez fundingu)`
          : `${lQtyStr}${lPairNote} @ ${fmtUsd(l.current_price)} | Funding: ${fmtUsd(
              report.current_long_funding_8h_usd,
              true
            )}/8h`;
    } else {
      els.longExchange.textContent = isEntryMode ? "Čaká na otvorenie" : "Neotvorené";
      els.longDetails.textContent = isEntryMode
        ? isSpotPerp
          ? "Spot noha (0% funding)"
          : "Perp Long noha"
        : "--";
    }

    if (account.short_leg) {
      const s = account.short_leg;
      const sFamily = inferContractFamily(s.symbol, s.contract_family);
      const sIsInv =
        sFamily === "inverse" && s.usd_notional !== null && s.usd_notional !== undefined;
      const sQtyStr = sIsInv
        ? `$${Number(s.usd_notional).toLocaleString("en-US", { maximumFractionDigits: 0 })} (~${formatQty(s.quantity)})`
        : `${s.quantity}`;
      const sPairNote =
        activePair && !sIsInv && s.quantity > activePair.matched_qty + 1e-8
          ? ` (pár: ${formatQty(activePair.matched_qty)})`
          : "";
      els.shortExchange.innerHTML = `<span class="leg-heading">${renderExchangeBadge(
        s.exchange
      )}${renderFamilyBadge(sFamily)}<span class="leg-symbol">${escapeHtml(
        s.symbol
      )}</span></span>`;
      els.shortDetails.textContent = `${sQtyStr}${sPairNote} @ ${fmtUsd(
        s.current_price
      )} | Funding: ${fmtUsd(report.current_short_funding_8h_usd, true)}/8h`;
    } else {
      els.shortExchange.textContent = isEntryMode ? "Čaká na otvorenie" : "Neotvorené";
      els.shortDetails.textContent = isEntryMode ? "Perp Short noha" : "--";
    }

    renderCombinedFunding24h(report);

    els.cfgMakerFee.value = (config.maker_fee_rate * 100).toFixed(3);
    els.cfgTakerFee.value = (config.taker_fee_rate * 100).toFixed(3);
    els.cfgSlippageBps.value = config.slippage_bps;
    els.cfgMinProfit.value = config.min_net_roll_profit_usd;
    els.cfgMaxSideLimit.value = config.max_side_notional_usd ?? 200000;
    els.cfgIntervalMin.value = Math.round(
      (state.status?.refresh_interval_sec || 300) / 60
    );

    state.funding7dRenderers = new Map();
    let activeGoKeys = [];
    const histDescriptors = [];
    if (isEntryMode) {
      const visibleEntries = getVisibleEntryOpportunities(report);
      for (const o of visibleEntries) {
        histDescriptors.push(buildEntryHistDescriptor(o));
      }
      renderEntryOpportunities(visibleEntries);
      activeGoKeys = visibleEntries
        .filter((o) => o.signal === "GO")
        .map((o) => `entry:${o.id}`);
    } else if (isRollMode) {
      const filters = getActionFilters(account.account_id);
      if (filters.roll) {
        const vr = getVisibleRollCards(report);
        for (const o of [...vr.longTop, ...vr.shortTop]) {
          const rd = o.open_price - o.close_price;
          const be =
            o.quantity > 0
              ? o.leg_to_roll === "short"
                ? rd - o.net_profit_maker_taker_usd / o.quantity
                : rd + o.net_profit_maker_taker_usd / o.quantity
              : null;
          histDescriptors.push(
            buildSpreadHistDescriptor(
              o.open_exchange,
              o.open_symbol,
              o.close_exchange,
              o.close_symbol,
              be,
              o.leg_to_roll === "short" ? "higher" : "lower"
            )
          );
          if (o.signal === "GO") activeGoKeys.push(`roll:${o.id}`);
        }
      }
      if (filters.scale_in && report.scale_in) {
        const a = report.scale_in;
        const isSpotScale = Boolean(a.long_is_spot);
        const hasOpening =
          a.opening_spread_per_unit !== null &&
          a.opening_spread_per_unit !== undefined;
        const targetScale = hasOpening
          ? isSpotScale
            ? -a.opening_spread_per_unit
            : a.opening_spread_per_unit
          : null;
        histDescriptors.push(
          buildSpreadHistDescriptor(
            isSpotScale ? a.short_exchange : a.long_exchange,
            isSpotScale ? a.short_symbol : a.long_symbol,
            isSpotScale ? a.long_exchange : a.short_exchange,
            isSpotScale ? a.long_symbol : a.short_symbol,
            targetScale,
            isSpotScale ? "higher" : "lower"
          )
        );
        if (a.signal === "GO") {
          activeGoKeys.push(`scale_in:${a.delta_qty}:${a.resulting_qty}`);
        }
      }
      if (filters.reduce && report.reduce) {
        const a = report.reduce;
        const isSpotRed = Boolean(a.long_is_spot);
        const beRed =
          a.delta_qty > 0
            ? isSpotRed
              ? a.current_spread_per_unit - a.net_usd / a.delta_qty
              : -a.current_spread_per_unit + a.net_usd / a.delta_qty
            : null;
        histDescriptors.push(
          buildSpreadHistDescriptor(
            isSpotRed ? a.long_exchange : a.short_exchange,
            isSpotRed ? a.long_symbol : a.short_symbol,
            isSpotRed ? a.short_exchange : a.long_exchange,
            isSpotRed ? a.short_symbol : a.long_symbol,
            beRed,
            isSpotRed ? "higher" : "lower"
          )
        );
        if (a.signal === "GO") {
          activeGoKeys.push(`reduce:${a.delta_qty}:${a.resulting_qty}`);
        }
      }
      if (filters.open) {
        for (const o of getVisibleEntryOpportunities(report)) {
          histDescriptors.push(buildEntryHistDescriptor(o));
          if (o.signal === "GO") activeGoKeys.push(`entry:${o.id}`);
        }
      }
      renderFilteredPositionActions(report, filters, rankBy);
    } else {
      renderTopOpportunities(report.top_opportunities);
      activeGoKeys = (report.top_opportunities || [])
        .filter(
          (o) =>
            o.signal === "GO" &&
            isMarketEnabled(o.open_exchange, o.open_symbol, account.account_id)
        )
        .map((o) => `roll:${o.id}`);
    }
    renderMarketTable(report.market_rows);
    initCarousels();
    setupSpreadHistoryHydration(histDescriptors);
    hydrateFundingHistory(report);

    if (
      !suppressAudio &&
      activeGoKeys.length > 0 &&
      els.audioToggle.checked &&
      state.lastAlertedKeys !== null &&
      activeGoKeys.some((k) => !state.lastAlertedKeys.has(k))
    ) {
      playAlertTone();
    }
    state.lastAlertedKeys = new Set(activeGoKeys);
  }

  function buildEntryCardHtml(o, idx) {
    const netClass =
      o.net_entry_maker_taker_usd >= 0 ? "text-pos" : "text-neg";
    const fundingClass =
      o.combined_funding_24h_usd >= 0 ? "text-pos" : "text-neg";

    const settlementLine = o.long_is_spot
      ? `Interval ${o.short_interval_hours}h · Settlement za ${fmtSec(
          o.short_countdown_sec
        )}`
      : `Settlement: Long za ${fmtSec(
          o.long_countdown_sec
        )} · Short za ${fmtSec(o.short_countdown_sec)}`;

    const longFamily = o.long_is_spot
      ? "spot"
      : inferContractFamily(o.long_symbol);
    const shortFamily = inferContractFamily(o.short_symbol);
    const isInverse = o.contract_family === "inverse";
    const isSpotEntry = Boolean(o.long_is_spot);
    const entryDeltaPerUnit = isSpotEntry
      ? o.short_price - o.long_price
      : o.long_price - o.short_price;
    const entryDeltaLabel = isSpotEntry
      ? "Aktuálna Selling delta BID − BID"
      : "Aktuálna Buying delta BID − BID";
    const beEntry =
      o.quantity > 0
        ? (isSpotEntry ? 1 : -1) *
          ((o.maker_taker_fee_usd + o.slippage_usd) / o.quantity)
        : null;
    const feeText =
      o.maker_taker_fee_usd > 0
        ? `-${fmtUsd(o.maker_taker_fee_usd)}`
        : "$0.00";
    const slipText =
      o.slippage_usd > 0 ? `-${fmtUsd(o.slippage_usd)}` : "$0.00";
    const isBlockedGo =
      Boolean(o.exceeds_capacity) &&
      o.combined_funding_8h_usd > 0 &&
      o.net_entry_maker_taker_usd > 0;
    const badgeSignal = isBlockedGo ? "BLOCKED" : o.signal;
    const sizeText = isInverse
      ? `$${Number(o.notional_usd).toLocaleString("en-US", {
          maximumFractionDigits: 0,
        })} (~${formatQty(o.quantity)} ${escapeHtml(o.base_asset)})`
      : `${formatQty(o.quantity)} ${escapeHtml(o.base_asset)}`;
    const capWarnLine = o.exceeds_capacity
      ? `<div class="text-neg">Presahuje voľnú kapacitu na stranu</div>`
      : "";
    const isRolling = isCardActiveRoll(
      o.long_exchange,
      o.long_symbol,
      "buy",
      o.short_exchange,
      o.short_symbol,
      "sell"
    );

    return `
      <article class="opp-card signal-${escapeHtml(badgeSignal)}${
      isRolling ? " is-rolling" : ""
    }">
        <div class="opp-head">
          <span class="opp-rank">#${idx + 1} OTVORENIE · ${escapeHtml(
      o.base_asset
    )}${isInverse ? " · INVERSE" : ""}</span>
          <div class="opp-head-badges">${renderRollingBadge(
            isRolling
          )}${renderStaleBadge(
      o.long_exchange,
      o.long_symbol,
      o.short_exchange,
      o.short_symbol
    )}<span class="signal-badge ${escapeHtml(badgeSignal)}">${escapeHtml(
      badgeSignal
    )}</span></div>
        </div>
        <div class="opp-title">${renderExchangeBadge(
          o.long_exchange,
          true
        )}${renderFamilyBadge(
      longFamily
    )}<span class="opp-arrow">+</span>${renderExchangeBadge(
      o.short_exchange,
      true
    )}${renderFamilyBadge(shortFamily)}</div>
        <div class="opp-steps">
          1. Kúp Long ${renderExchangeBadge(
            o.long_exchange,
            true
          )} ${renderFamilyBadge(longFamily)} ${escapeHtml(
      o.long_symbol
    )} <b>Maker</b> @ ${fmtUsd(o.long_price)} · <b>${
      isInverse
        ? sizeText
        : formatOrderSize(
            o.quantity,
            o.base_asset,
            o.quantity * o.long_price,
            o.long_contracts
          )
    }</b><br/>
          2. Predaj Short ${renderExchangeBadge(
            o.short_exchange,
            true
          )} ${renderFamilyBadge(shortFamily)} ${escapeHtml(
      o.short_symbol
    )} <b>Taker</b> @ ${fmtUsd(o.short_price)} · <b>${
      isInverse
        ? sizeText
        : formatOrderSize(
            o.quantity,
            o.base_asset,
            o.quantity * o.short_price,
            o.short_contracts
          )
    }</b>
        </div>
        <div class="opp-net-row">
          <span class="opp-net-label">Čistý výsledok vstupu (Maker–Taker)</span>
          <span class="opp-net-value ${netClass}">${fmtUsd(
      o.net_entry_maker_taker_usd,
      true
    )}</span>
        </div>
        <div class="opp-spread-summary">
          <div class="opp-kv opp-kv-wide"><span>${entryDeltaLabel}</span><span>${fmtUsd(
      entryDeltaPerUnit,
      true
    )}</span></div>
          ${beDeltaRowHtml(
            isSpotEntry ? "Roll at · or higher" : "Roll at · or lower",
            beEntry
          )}
          ${(() => {
            const d = buildEntryHistDescriptor(o);
            return `<div class="opp-history-slot" data-hist-key="${escapeHtml(
              d.key
            )}">${getCachedSpreadHistHtml(d.key)}</div>`;
          })()}
        </div>
        <div class="opp-breakdown">
          <div class="opp-kv"><span>Vstupný gap (zisk)</span><span>${fmtUsd(
      o.gross_gap_usd,
      true
    )}</span></div>
          <div class="opp-kv"><span>Poplatok M–T</span><span>${feeText}</span></div>
          <div class="opp-kv"><span>Slippage</span><span>${slipText}</span></div>
          <div class="opp-kv"><span>Veľkosť</span><span>${sizeText}</span></div>
        </div>
        <div class="opp-funding-box">
          <div><span class="opp-muted-label">Funding 8h:</span> <b class="${fundingClass}">${fmtUsd(
      o.combined_funding_8h_usd,
      true
    )}/8h</b> <span class="opp-muted-label">·</span> ${fmtUsd(
      o.combined_funding_24h_usd,
      true
    )}/24h</div>
          ${registerFunding7dRenderer(`entry:${o.id}`, () =>
            renderFunding7dLineForEntry(o)
          )}
          <div class="opp-muted-label">${settlementLine}</div>
          ${capWarnLine}
        </div>
      </article>
    `;
  }

  function renderEntryOpportunities(entries) {
    saveCarouselScrollPositions();
    const grid = els.topOpportunitiesGrid;
    grid.classList.remove("single-action");
    grid.classList.add("rows-layout");
    if (!entries || !entries.length) {
      grid.innerHTML =
        '<div class="empty-state">Žiadne vstupné príležitosti pre zvolený coin nie sú k dispozícii.</div>';
      return;
    }
    const coin = entries[0].base_asset || "BTC";
    grid.innerHTML = buildActionRowHtml(
      "entry-main",
      `Otvorenie · ${escapeHtml(coin)}`,
      entries.map((o, idx) => buildEntryCardHtml(o, idx)),
      "Žiadne vstupné príležitosti pre zvolený coin nie sú k dispozícii."
    );
  }

  function beDeltaRowHtml(label, beValue) {
    if (beValue === null || beValue === undefined || !Number.isFinite(beValue)) {
      return "";
    }
    return `<div class="opp-kv opp-kv-wide"><span>${label}</span><span><b>${fmtUsd(
      beValue,
      true
    )}</b></span></div>`;
  }

  function buildPositionActionCardHtml(action, capacity) {
    if (!action) return "";
    const isScaleIn = action.action_type === "scale_in";
    const isMakerMaker = action.execution_mode === "maker-maker";
    const netClass = action.net_usd >= 0 ? "text-pos" : "text-neg";
    const longFamily = action.long_is_spot
      ? "spot"
      : inferContractFamily(action.long_symbol);
    const shortFamily = inferContractFamily(action.short_symbol);

    const step1Verb = isScaleIn ? "Kúp Long" : "Predaj Long";
    const step2Verb = isScaleIn ? "Predaj Short" : "Kúp späť Short";
    const longOrder = formatOrderSize(
      action.delta_qty,
      action.base_asset,
      action.delta_qty * action.long_price,
      action.long_contracts
    );
    const shortOrder = formatOrderSize(
      action.delta_qty,
      action.base_asset,
      action.delta_qty * action.short_price,
      action.short_contracts
    );

    // Verified from Arbvantage Roll tool screenshots & MCP get_spread_status:
    // - Spot-Perp Scale-in (Buy Spot + Sell Perp): Selling delta BID − BID = short − long (or higher)
    // - Perp-Perp Scale-in (Buy Long + Sell Short): Buying delta BID − BID = long − short (or lower)
    // - Spot-Perp Reduce (Sell Spot + Buy Perp): Selling delta ASK − ASK = spot − perp (or higher)
    // - Perp-Perp Reduce (Sell Long + Buy Short): Buying delta ASK − ASK = short − long (or lower)
    const isSpot = Boolean(action.long_is_spot);
    const useLongMinusShort = isScaleIn !== isSpot;
    const deltaLabel = isScaleIn
      ? isSpot
        ? "Aktuálna Selling delta BID − BID"
        : "Aktuálna Buying delta BID − BID"
      : isSpot
      ? "Aktuálna Selling delta ASK − ASK"
      : "Aktuálna Buying delta ASK − ASK";
    const hasOpeningSpread =
      action.opening_spread_per_unit !== null &&
      action.opening_spread_per_unit !== undefined;
    const liveDeltaValue = useLongMinusShort
      ? action.current_spread_per_unit
      : -action.current_spread_per_unit;
    const spreadRow = `<div class="opp-kv opp-kv-wide"><span>${deltaLabel}</span><span>${fmtUsd(
      liveDeltaValue,
      true
    )}</span></div>`;

    let projectedSpreadRow = "";
    if (
      isScaleIn &&
      hasOpeningSpread &&
      action.projected_opening_spread_per_unit !== null &&
      action.projected_opening_spread_per_unit !== undefined
    ) {
      const openVal = isSpot
        ? -action.opening_spread_per_unit
        : action.opening_spread_per_unit;
      const projVal = isSpot
        ? -action.projected_opening_spread_per_unit
        : action.projected_opening_spread_per_unit;
      const avgClass = isSpot
        ? projVal > openVal
          ? "text-pos"
          : projVal < openVal
          ? "text-neg"
          : ""
        : projVal < openVal
        ? "text-pos"
        : projVal > openVal
        ? "text-neg"
        : "";
      const avgLabel = isSpot
        ? "Priemerná Selling delta po dokúpení"
        : "Priemerná Buying delta po dokúpení";
      projectedSpreadRow = `<div class="opp-kv opp-kv-wide"><span>${avgLabel}</span><span>${fmtUsd(
        openVal,
        true
      )} → <b class="${avgClass}">${fmtUsd(projVal, true)}</b></span></div>`;
    }

    const beValue = isScaleIn
      ? hasOpeningSpread
        ? isSpot
          ? -action.opening_spread_per_unit
          : action.opening_spread_per_unit
        : null
      : action.delta_qty > 0
      ? isSpot
        ? action.current_spread_per_unit - action.net_usd / action.delta_qty
        : -action.current_spread_per_unit + action.net_usd / action.delta_qty
      : null;
    const beRow = beDeltaRowHtml(
      isScaleIn
        ? isSpot
          ? "Roll at (priemer) · or higher"
          : "Roll at (priemer) · or lower"
        : isSpot
        ? "Roll at · or higher"
        : "Roll at · or lower",
      beValue
    );

    const missingRow =
      action.signal === "WAIT" && action.missing_usd_to_go > 0
        ? `<div class="opp-kv"><span>Chýba do ${
            isScaleIn ? "GO" : "BE"
          }</span><span>${fmtUsd(action.missing_usd_to_go)}</span></div>`
        : "";

    const capLine = capacity
      ? `<div><span class="opp-muted-label">Kapacita po akcii:</span> <b>${fmtUsd(
          action.resulting_side_notional_usd
        )}</b> <span class="opp-muted-label">/ ${fmtUsd(
          capacity.max_side_notional_usd
        )} na stranu</span></div>`
      : "";

    const isBlockedGo =
      isScaleIn &&
      Boolean(action.exceeds_capacity) &&
      action.delta_funding_8h_usd > 0 &&
      action.net_usd > 0;
    const badgeSignal = isBlockedGo ? "BLOCKED" : action.signal;
    const isRolling = isCardActiveRoll(
      action.long_exchange,
      action.long_symbol,
      isScaleIn ? "buy" : "sell",
      action.short_exchange,
      action.short_symbol,
      isScaleIn ? "sell" : "buy"
    );

    return `
      <article class="opp-card signal-${escapeHtml(badgeSignal)}${
      isRolling ? " is-rolling" : ""
    }">
        <div class="opp-head">
          <span class="opp-rank">${
            isScaleIn ? "NAVÝŠENIE PÁRU" : "REDUKCIA PÁRU"
          } · ${escapeHtml(action.base_asset)}</span>
          <div class="opp-head-badges">${renderRollingBadge(
            isRolling
          )}${renderStaleBadge(
      action.long_exchange,
      action.long_symbol,
      action.short_exchange,
      action.short_symbol
    )}<span class="signal-badge ${escapeHtml(badgeSignal)}">${escapeHtml(
      badgeSignal
    )}</span></div>
        </div>
        <div class="opp-title">${renderExchangeBadge(
          action.long_exchange,
          true
        )}${renderFamilyBadge(
      longFamily
    )}<span class="opp-arrow">+</span>${renderExchangeBadge(
      action.short_exchange,
      true
    )}${renderFamilyBadge(shortFamily)}</div>
        <div class="opp-steps">
          1. ${step1Verb} ${renderExchangeBadge(
      action.long_exchange,
      true
    )} ${renderFamilyBadge(longFamily)} ${escapeHtml(
      action.long_symbol
    )} <b>Maker</b> @ ${fmtUsd(action.long_price)} · <b>${longOrder}</b><br/>
          2. ${step2Verb} ${renderExchangeBadge(
      action.short_exchange,
      true
    )} ${renderFamilyBadge(shortFamily)} ${escapeHtml(
      action.short_symbol
    )} <b>${isMakerMaker ? "Maker" : "Taker"}</b> @ ${fmtUsd(
      action.short_price
    )} · <b>${shortOrder}</b>
        </div>
        <div class="opp-net-row">
          <span class="opp-net-label">${
            isScaleIn
              ? "Čistý výsledok vstupu (Maker–Taker)"
              : isMakerMaker
              ? "Čistý výsledok redukcie (Maker–Maker)"
              : "Čistý výsledok redukcie (Maker–Taker)"
          }</span>
          <span class="opp-net-value ${netClass}">${fmtUsd(
      action.net_usd,
      true
    )}</span>
        </div>
        <div class="opp-spread-summary">
          ${spreadRow}
          ${projectedSpreadRow}
          ${beRow}
          ${(() => {
            const d = buildSpreadHistDescriptor(
              useLongMinusShort ? action.long_exchange : action.short_exchange,
              useLongMinusShort ? action.long_symbol : action.short_symbol,
              useLongMinusShort ? action.short_exchange : action.long_exchange,
              useLongMinusShort ? action.short_symbol : action.long_symbol,
              beValue,
              isSpot ? "higher" : "lower"
            );
            return `<div class="opp-history-slot" data-hist-key="${escapeHtml(
              d.key
            )}">${getCachedSpreadHistHtml(d.key)}</div>`;
          })()}
        </div>
        <div class="opp-breakdown">
          <div class="opp-kv"><span>${
            isScaleIn ? "Vstupný gap (zisk)" : "Zachytený spread (zisk)"
          }</span><span>${fmtUsd(action.gross_usd, true)}</span></div>
          <div class="opp-kv"><span>${
            isMakerMaker
              ? "Poplatok M–M"
              : isScaleIn
              ? "Poplatok M–T"
              : "Poplatky M–T (vstup+výstup)"
          }</span><span>${
      action.maker_taker_fee_usd > 0
        ? `-${fmtUsd(action.maker_taker_fee_usd)}`
        : "$0.00"
    }</span></div>
          ${
            isMakerMaker
              ? ""
              : `<div class="opp-kv"><span>Slippage</span><span>-${fmtUsd(
                  action.slippage_usd
                )}</span></div>`
          }
          <div class="opp-kv"><span>Pozícia po akcii</span><span>${formatQty(
            action.current_qty
          )} → <b>${formatQty(action.resulting_qty)} ${escapeHtml(
      action.base_asset
    )}</b></span></div>
          ${missingRow}
        </div>
        <div class="opp-funding-box">
          <div><span class="opp-muted-label">Funding 8h:</span> <b>${fmtUsd(
            action.current_funding_8h_usd,
            true
          )}</b> <span class="opp-muted-label">→</span> <b>${fmtUsd(
      action.resulting_funding_8h_usd,
      true
    )}</b> (<span class="${
      action.delta_funding_8h_usd >= 0 ? "text-pos" : "text-neg"
    }">${fmtUsd(action.delta_funding_8h_usd, true)}/8h</span>)</div>
          ${registerFunding7dRenderer(
            `action:${action.action_type}:${action.long_symbol}:${action.short_symbol}`,
            () => renderFunding7dLineForAction(action)
          )}
          ${capLine}
        </div>
      </article>
    `;
  }

  function buildRollCardHtml(o, idx) {
    const netClass =
      o.net_profit_maker_taker_usd >= 0 ? "text-pos" : "text-neg";
    const legLabel = o.leg_to_roll === "short" ? "ROLL SHORT" : "ROLL LONG";
    const closeVerb = o.leg_to_roll === "short" ? "Kúp späť" : "Predaj";
    const openVerb = o.leg_to_roll === "short" ? "Predaj" : "Kúp";

    let extraLine = "";
    if (o.signal === "WAIT" && o.missing_usd_to_go > 0) {
      extraLine = `<div class="opp-kv"><span>Chýba do GO</span><span>${fmtUsd(
        o.missing_usd_to_go
      )}</span></div>`;
    }

    const closeFamily = inferContractFamily(o.close_symbol);
    const openFamily = inferContractFamily(o.open_symbol);
    const baseAsset =
      state.report?.selected_coin ||
      String(o.close_symbol || "").split("/")[0] ||
      "BTC";
    const isInverse = closeFamily === "inverse" || openFamily === "inverse";
    const closeOrder = isInverse
      ? `$${Math.round(o.quantity * o.close_price).toLocaleString("en-US", {
          maximumFractionDigits: 0,
        })} (~${formatQty(o.quantity)} ${escapeHtml(baseAsset)})`
      : formatOrderSize(
          o.quantity,
          baseAsset,
          o.quantity * o.close_price,
          o.close_contracts
        );
    const openOrder = isInverse
      ? `$${Math.round(o.quantity * o.open_price).toLocaleString("en-US", {
          maximumFractionDigits: 0,
        })} (~${formatQty(o.quantity)} ${escapeHtml(baseAsset)})`
      : formatOrderSize(
          o.quantity,
          baseAsset,
          o.quantity * o.open_price,
          o.open_contracts
        );
    const rollDeltaPerUnit = o.open_price - o.close_price;
    const rollDeltaLabel =
      o.leg_to_roll === "short"
        ? "Aktuálna Selling delta BID − BID"
        : "Aktuálna Buying delta ASK − ASK";
    const isRolling = isCardActiveRoll(
      o.close_exchange,
      o.close_symbol,
      o.leg_to_roll === "short" ? "buy" : "sell",
      o.open_exchange,
      o.open_symbol,
      o.leg_to_roll === "short" ? "sell" : "buy"
    );

    return `
      <article class="opp-card signal-${o.signal}${
      isRolling ? " is-rolling" : ""
    }">
        <div class="opp-head">
          <span class="opp-rank">ROLL #${idx + 1}</span>
          <div class="opp-head-badges">${renderRollingBadge(
            isRolling
          )}${renderStaleBadge(
      o.close_exchange,
      o.close_symbol,
      o.open_exchange,
      o.open_symbol
    )}<span class="signal-badge ${o.signal}">${o.signal}</span></div>
        </div>
        <div class="opp-title"><span>${legLabel}:</span> ${renderExchangeBadge(
      o.close_exchange,
      true
    )} <span class="opp-arrow">→</span> ${renderExchangeBadge(
      o.open_exchange,
      true
    )}</div>
        <div class="opp-steps">
          1. ${closeVerb} ${renderExchangeBadge(
      o.close_exchange,
      true
    )} ${renderFamilyBadge(closeFamily)} ${escapeHtml(
      o.close_symbol
    )} <b>Maker</b> @ ${fmtUsd(o.close_price)} · <b>${closeOrder}</b><br/>
          2. ${openVerb} ${renderExchangeBadge(
      o.open_exchange,
      true
    )} ${renderFamilyBadge(openFamily)} ${escapeHtml(
      o.open_symbol
    )} <b>Taker</b> @ ${fmtUsd(o.open_price)} · <b>${openOrder}</b>
        </div>
        <div class="opp-net-row">
          <span class="opp-net-label">Čistý zisk (Maker–Taker)</span>
          <span class="opp-net-value ${netClass}">${fmtUsd(
      o.net_profit_maker_taker_usd,
      true
    )}</span>
        </div>
        <div class="opp-spread-summary">
          <div class="opp-kv opp-kv-wide"><span>${rollDeltaLabel}</span><span>${fmtUsd(
      rollDeltaPerUnit,
      true
    )}</span></div>
          ${(() => {
            const beRoll =
              o.quantity > 0
                ? o.leg_to_roll === "short"
                  ? rollDeltaPerUnit - o.net_profit_maker_taker_usd / o.quantity
                  : rollDeltaPerUnit + o.net_profit_maker_taker_usd / o.quantity
                : null;
            const d = buildSpreadHistDescriptor(
              o.open_exchange,
              o.open_symbol,
              o.close_exchange,
              o.close_symbol,
              beRoll,
              o.leg_to_roll === "short" ? "higher" : "lower"
            );
            return `${beDeltaRowHtml(
              o.leg_to_roll === "short"
                ? "Roll at · or higher"
                : "Roll at · or lower",
              beRoll
            )}<div class="opp-history-slot" data-hist-key="${escapeHtml(
              d.key
            )}">${getCachedSpreadHistHtml(d.key)}</div>`;
          })()}
        </div>
        <div class="opp-breakdown">
          <div class="opp-kv"><span>Hrubý gap (zisk)</span><span>${fmtUsd(
            o.gross_gap_usd,
            true
          )}</span></div>
          <div class="opp-kv"><span>Poplatok M–T</span><span>-${fmtUsd(
            o.maker_taker_fee_usd
          )}</span></div>
          <div class="opp-kv"><span>Slippage</span><span>-${fmtUsd(
            o.slippage_usd
          )}</span></div>
          ${extraLine}
        </div>
        <div class="opp-funding-box">
          <div><span class="opp-muted-label">Funding 8h:</span> <b>${fmtUsd(
            o.old_combined_funding_8h_usd,
            true
          )}</b> <span class="opp-muted-label">→</span> <b>${fmtUsd(
      o.new_combined_funding_8h_usd,
      true
    )}</b> (<span class="${
      o.funding_delta_8h_usd >= 0 ? "text-pos" : "text-neg"
    }">${fmtUsd(o.funding_delta_8h_usd, true)}/8h</span>)</div>
          ${registerFunding7dRenderer(`roll:${o.id}`, () =>
            renderFunding7dLineForRoll(o)
          )}
          <div class="opp-muted-label">Interval ${o.new_interval_hours}h · Settlement za ${fmtSec(
      o.new_countdown_sec
    )}</div>
        </div>
      </article>
    `;
  }

  function sortActionItems(items, rankBy) {
    items.sort((a, b) => {
      const pa = a.signal === "GO" ? 0 : 1;
      const pb = b.signal === "GO" ? 0 : 1;
      if (pa !== pb) return pa - pb;
      if (rankBy === "funding_7d") {
        const aHas = a.fundingDelta7d !== null && a.fundingDelta7d !== undefined;
        const bHas = b.fundingDelta7d !== null && b.fundingDelta7d !== undefined;
        if (aHas !== bHas) return aHas ? -1 : 1;
        if (aHas && bHas && b.fundingDelta7d !== a.fundingDelta7d) {
          return b.fundingDelta7d - a.fundingDelta7d;
        }
        if (b.fundingDelta !== a.fundingDelta) {
          return b.fundingDelta - a.fundingDelta;
        }
        if (b.netUsd !== a.netUsd) return b.netUsd - a.netUsd;
      } else if (rankBy === "funding") {
        if (b.fundingDelta !== a.fundingDelta) {
          return b.fundingDelta - a.fundingDelta;
        }
        if (b.netUsd !== a.netUsd) return b.netUsd - a.netUsd;
      } else {
        if (b.netUsd !== a.netUsd) return b.netUsd - a.netUsd;
        if (b.fundingDelta !== a.fundingDelta) {
          return b.fundingDelta - a.fundingDelta;
        }
      }
      return a.tieOrder - b.tieOrder;
    });
    return items;
  }

  function getVisibleRollOpportunities(report) {
    const all =
      report.all_roll_opportunities && report.all_roll_opportunities.length
        ? report.all_roll_opportunities
        : report.top_opportunities || [];
    const accId = activeAccountId(report);
    const famMap = getScannerFamilies(accId);
    const filtered = all.filter((o) => {
      const openFam = inferContractFamily(o.open_symbol);
      if (famMap[openFam] === false) return false;
      return isMarketEnabled(o.open_exchange, o.open_symbol, accId);
    });
    if (report.config?.rank_by === "funding_7d") {
      return [...filtered].sort((a, b) => {
        const pa = a.signal === "GO" ? 0 : 1;
        const pb = b.signal === "GO" ? 0 : 1;
        if (pa !== pb) return pa - pb;
        const fa = computeRollFunding7d(a, report);
        const fb = computeRollFunding7d(b, report);
        if ((fa !== null) !== (fb !== null)) return fa !== null ? -1 : 1;
        if (fa !== null && fb !== null && fb.delta !== fa.delta) {
          return fb.delta - fa.delta;
        }
        if (b.funding_delta_8h_usd !== a.funding_delta_8h_usd) {
          return b.funding_delta_8h_usd - a.funding_delta_8h_usd;
        }
        return b.net_profit_maker_taker_usd - a.net_profit_maker_taker_usd;
      });
    }
    return filtered;
  }

  function topRollsForLeg(report, leg) {
    return getVisibleRollOpportunities(report).filter((o) => o.leg_to_roll === leg);
  }

  function getVisibleEntryOpportunities(report) {
    const all =
      report.all_entry_opportunities && report.all_entry_opportunities.length
        ? report.all_entry_opportunities
        : report.entry_opportunities || [];
    const accId = activeAccountId(report);
    const famMap = getScannerFamilies(accId);
    const filtered = all.filter((o) => {
      const longFam = o.long_is_spot
        ? "spot"
        : inferContractFamily(o.long_symbol, o.contract_family);
      const shortFam = inferContractFamily(
        o.short_symbol,
        o.contract_family === "spot_perp" ? "linear" : o.contract_family
      );
      if (famMap[longFam] === false || famMap[shortFam] === false) return false;
      return (
        isMarketEnabled(o.long_exchange, o.long_symbol, accId) &&
        isMarketEnabled(o.short_exchange, o.short_symbol, accId)
      );
    });
    if (report.config?.rank_by === "funding_7d") {
      return [...filtered].sort((a, b) => {
        const pa = a.signal === "GO" ? 0 : 1;
        const pb = b.signal === "GO" ? 0 : 1;
        if (pa !== pb) return pa - pb;
        const fa = computeEntryFunding7d(a);
        const fb = computeEntryFunding7d(b);
        if ((fa !== null) !== (fb !== null)) return fa !== null ? -1 : 1;
        if (fa !== null && fb !== null && fb.comb8h !== fa.comb8h) {
          return fb.comb8h - fa.comb8h;
        }
        if (b.combined_funding_8h_usd !== a.combined_funding_8h_usd) {
          return b.combined_funding_8h_usd - a.combined_funding_8h_usd;
        }
        return b.net_entry_maker_taker_usd - a.net_entry_maker_taker_usd;
      });
    }
    return filtered;
  }

  function getVisibleRollCards(report) {
    const isSpotPerp = report.config.strategy === "spot-perp-rolling";
    const shortTop = topRollsForLeg(report, "short");
    const longTop = isSpotPerp ? [] : topRollsForLeg(report, "long");
    return { longTop, shortTop };
  }

  function saveCarouselScrollPositions() {
    document.querySelectorAll(".carousel-track[data-carousel-id]").forEach((track) => {
      const id = track.getAttribute("data-carousel-id");
      if (id) state.carouselScrollLeft.set(id, track.scrollLeft);
    });
  }

  function updateCarouselUi(row) {
    const track = row.querySelector(".carousel-track");
    const controls = row.querySelector(".carousel-controls");
    if (!track || !controls) return;
    const cards = Array.from(track.querySelectorAll(":scope > .opp-card"));
    const total = cards.length;
    const maxScroll = Math.max(0, track.scrollWidth - track.clientWidth);
    const hasOverflow = total > 0 && maxScroll > 4;
    controls.classList.toggle("hidden", !hasOverflow);
    if (!hasOverflow) return;

    const prevBtn = controls.querySelector(".carousel-prev");
    const nextBtn = controls.querySelector(".carousel-next");
    const posEl = controls.querySelector(".carousel-pos");
    const left = track.scrollLeft;
    if (prevBtn) prevBtn.disabled = left <= 4;
    if (nextBtn) nextBtn.disabled = left >= maxScroll - 4;

    if (posEl) {
      const trackRect = track.getBoundingClientRect();
      let firstIdx = -1;
      let lastIdx = -1;
      cards.forEach((card, idx) => {
        const r = card.getBoundingClientRect();
        if (r.right > trackRect.left + 20 && r.left < trackRect.right - 20) {
          if (firstIdx === -1) firstIdx = idx;
          lastIdx = idx;
        }
      });
      if (firstIdx === -1) {
        posEl.textContent = `1–${Math.min(1, total)} z ${total}`;
      } else {
        posEl.textContent = `${firstIdx + 1}–${lastIdx + 1} z ${total}`;
      }
    }
  }

  function initCarousels() {
    if (!carouselResizeBound) {
      carouselResizeBound = true;
      window.addEventListener("resize", () => {
        document.querySelectorAll(".action-row").forEach((row) => updateCarouselUi(row));
      });
    }

    document.querySelectorAll(".action-row").forEach((row) => {
      const track = row.querySelector(".carousel-track[data-carousel-id]");
      if (!track) return;
      const id = track.getAttribute("data-carousel-id");
      if (id && state.carouselScrollLeft.has(id)) {
        const saved = state.carouselScrollLeft.get(id);
        const prevBehavior = track.style.scrollBehavior;
        track.style.scrollBehavior = "auto";
        track.scrollLeft = Math.max(0, Math.min(saved, track.scrollWidth));
        track.style.scrollBehavior = prevBehavior;
      }

      const prevBtn = row.querySelector(".carousel-prev");
      const nextBtn = row.querySelector(".carousel-next");
      const stepScroll = (dir) => {
        const firstCard = track.querySelector(":scope > .opp-card");
        const cardStep = firstCard ? firstCard.getBoundingClientRect().width + 12 : 380;
        const pageStep = Math.max(
          cardStep,
          Math.floor(track.clientWidth / cardStep) * cardStep
        );
        track.scrollBy({ left: dir * pageStep, behavior: "smooth" });
      };

      if (prevBtn) {
        prevBtn.addEventListener("click", () => stepScroll(-1));
      }
      if (nextBtn) {
        nextBtn.addEventListener("click", () => stepScroll(1));
      }

      let rafPending = false;
      track.addEventListener("scroll", () => {
        if (id) state.carouselScrollLeft.set(id, track.scrollLeft);
        if (rafPending) return;
        rafPending = true;
        requestAnimationFrame(() => {
          rafPending = false;
          updateCarouselUi(row);
        });
      });

      updateCarouselUi(row);
    });
  }

  function buildActionRowHtml(carouselId, title, cardsHtml, emptyText) {
    const countBadge =
      cardsHtml.length > 0
        ? `<span class="action-row-count">${cardsHtml.length}</span>`
        : "";
    const body = cardsHtml.length
      ? cardsHtml.join("")
      : `<div class="empty-state">${escapeHtml(emptyText)}</div>`;
    return `
      <div class="action-row">
        <div class="action-row-header">
          <div class="action-row-title"><span>${title}</span>${countBadge}</div>
          <div class="carousel-controls hidden">
            <span class="carousel-pos"></span>
            <button type="button" class="carousel-btn carousel-prev" aria-label="Posunúť doľava" title="Predchádzajúce">‹</button>
            <button type="button" class="carousel-btn carousel-next" aria-label="Posunúť doprava" title="Ďalšie">›</button>
          </div>
        </div>
        <div class="carousel-track" data-carousel-id="${escapeHtml(carouselId)}">${body}</div>
      </div>
    `;
  }

  function renderFilteredPositionActions(report, filters, rankBy) {
    saveCarouselScrollPositions();
    const grid = els.topOpportunitiesGrid;
    grid.classList.remove("single-action");
    if (!filters.roll && !filters.scale_in && !filters.reduce && !filters.open) {
      grid.classList.remove("rows-layout");
      grid.innerHTML =
        '<div class="empty-state">Žiadny filter nie je zapnutý — zapni Roll, Navýšenie, Redukcia alebo Otvorenie.</div>';
      return;
    }

    const isSpotPerp = report.config.strategy === "spot-perp-rolling";
    const longLeg = report.account?.long_leg;
    const shortLeg = report.account?.short_leg;
    const rows = [];

    if (filters.roll) {
      const { longTop, shortTop } = getVisibleRollCards(report);
      if (!isSpotPerp) {
        rows.push(
          buildActionRowHtml(
            "roll-long",
            `Roll LONG nohy${
              longLeg ? ` · ${escapeHtml(longLeg.exchange)}` : ""
            }`,
            longTop.map((o, idx) => buildRollCardHtml(o, idx)),
            "Žiadne roll možnosti pre long nohu (skontroluj zakliknuté burzy)."
          )
        );
      }
      rows.push(
        buildActionRowHtml(
          "roll-short",
          `Roll SHORT ${isSpotPerp ? "perp " : ""}nohy${
            shortLeg ? ` · ${escapeHtml(shortLeg.exchange)}` : ""
          }`,
          shortTop.map((o, idx) => buildRollCardHtml(o, idx)),
          "Žiadne roll možnosti pre short nohu (skontroluj zakliknuté burzy)."
        )
      );
    }

    if (filters.scale_in || filters.reduce) {
      const items = [];
      let order = 0;
      if (filters.scale_in && report.scale_in) {
        const a = report.scale_in;
        items.push({
          signal: a.signal,
          netUsd: Number(a.net_usd || 0),
          fundingDelta: Number(a.delta_funding_8h_usd || 0),
          fundingDelta7d: computeActionFunding7d(a)?.delta ?? null,
          tieOrder: order++,
          html: buildPositionActionCardHtml(a, report.capacity),
        });
      }
      if (filters.reduce && report.reduce) {
        const a = report.reduce;
        items.push({
          signal: a.signal,
          netUsd: Number(a.net_usd || 0),
          fundingDelta: Number(a.delta_funding_8h_usd || 0),
          fundingDelta7d: computeActionFunding7d(a)?.delta ?? null,
          tieOrder: order++,
          html: buildPositionActionCardHtml(a, report.capacity),
        });
      }
      const labels = [];
      if (filters.scale_in) labels.push("Navýšenie");
      if (filters.reduce) labels.push("Redukcia");
      rows.push(
        buildActionRowHtml(
          "scale-reduce",
          labels.join(" · "),
          sortActionItems(items, rankBy).map((i) => i.html),
          "Navýšenie / redukcia nie sú k dispozícii."
        )
      );
    }

    if (filters.open) {
      const entryCoin = report.config?.entry_coin || report.selected_coin || "BTC";
      const visibleEntries = getVisibleEntryOpportunities(report);
      rows.push(
        buildActionRowHtml(
          "open-new",
          `Otvorenie nového páru · ${escapeHtml(entryCoin)}`,
          visibleEntries.map((o, idx) => buildEntryCardHtml(o, idx)),
          "Žiadne možnosti otvorenia (skontroluj zakliknuté burzy alebo filter Linear/Inverse)."
        )
      );
    }

    grid.classList.add("rows-layout");
    grid.innerHTML = rows.join("");
  }

  function renderTopOpportunities(opps) {
    saveCarouselScrollPositions();
    const grid = els.topOpportunitiesGrid;
    grid.classList.remove("single-action");
    grid.classList.add("rows-layout");
    const visible = (opps || []).filter((o) =>
      isMarketEnabled(o.open_exchange, o.open_symbol)
    );
    if (!visible.length) {
      grid.innerHTML =
        '<div class="empty-state">Žiadne roll príležitosti nie sú k dispozícii.</div>';
      return;
    }
    grid.innerHTML = buildActionRowHtml(
      "roll-fallback",
      "Možnosti rollu",
      visible.map((o, idx) => buildRollCardHtml(o, idx)),
      "Žiadne roll príležitosti nie sú k dispozícii."
    );
  }

  function getSortValue(row, key) {
    if (key === "bid") {
      return row.bid !== null && row.bid !== undefined ? row.bid : row.price;
    }
    if (key === "ask") {
      return row.ask !== null && row.ask !== undefined ? row.ask : row.price;
    }
    const fam = inferContractFamily(row.symbol, row.contract_family);
    if (
      fam === "spot" &&
      (key === "funding_rate_8h" ||
        key === "funding_7d_avg_8h" ||
        key === "funding_interval_hours" ||
        key === "countdown_sec")
    ) {
      return null;
    }
    if (key === "funding_7d_avg_8h") {
      return getFunding7dAvg8h(row.exchange, row.symbol);
    }
    return row[key];
  }

  function renderMarketTable(rows) {
    const accId = activeAccountId();
    const famMap = getScannerFamilies(accId);
    const sort = getTableSort(accId);
    if (els.btnScanSpot) {
      els.btnScanSpot.classList.toggle("active", famMap.spot);
      els.btnScanSpot.setAttribute("aria-pressed", String(famMap.spot));
    }
    if (els.btnScanLinear) {
      els.btnScanLinear.classList.toggle("active", famMap.linear);
      els.btnScanLinear.setAttribute("aria-pressed", String(famMap.linear));
    }
    if (els.btnScanInverse) {
      els.btnScanInverse.classList.toggle("active", famMap.inverse);
      els.btnScanInverse.setAttribute("aria-pressed", String(famMap.inverse));
    }

    document.querySelectorAll("#marketTable th[data-sort]").forEach((th) => {
      th.classList.remove("sort-asc", "sort-desc");
      if (th.dataset.sort === sort.key) {
        th.classList.add(sort.asc ? "sort-asc" : "sort-desc");
      }
    });

    const filteredRows = (rows || []).filter((r) => {
      const fam = inferContractFamily(r.symbol, r.contract_family);
      return famMap[fam] !== false;
    });

    if (!filteredRows.length) {
      els.marketTableBody.innerHTML =
        '<tr><td colspan="9" class="empty-state">Žiadne kontrakty pre zvolený filter (Spot / Linear / Inverse).</td></tr>';
      return;
    }

    const sorted = [...filteredRows].sort((a, b) => {
      const va = getSortValue(a, sort.key);
      const vb = getSortValue(b, sort.key);
      if (va === null || va === undefined) return 1;
      if (vb === null || vb === undefined) return -1;
      if (typeof va === "string") {
        return sort.asc ? va.localeCompare(vb) : vb.localeCompare(va);
      }
      return sort.asc ? va - vb : vb - va;
    });

    els.marketTableBody.innerHTML = sorted
      .map((r) => {
        const cls = r.is_current_long
          ? "active-long"
          : r.is_current_short
          ? "active-short"
          : "";
        const tag = r.is_current_long
          ? '<span class="tag tag-long">LONG</span>'
          : r.is_current_short
          ? '<span class="tag tag-short">SHORT</span>'
          : "";

        const bidVal = r.bid !== null && r.bid !== undefined ? r.bid : r.price;
        const askVal = r.ask !== null && r.ask !== undefined ? r.ask : r.price;

        const rowFamily = inferContractFamily(r.symbol, r.contract_family);
        const isSpotRow = rowFamily === "spot";

        const enabled = isMarketEnabled(r.exchange, r.symbol, accId);
        const staleTag = isMarketStale(r.exchange, r.symbol)
          ? ' <span class="fx-badge">STALE</span>'
          : "";
        const fundingCell = isSpotRow
          ? '<td class="num">--</td>'
          : `<td class="num ${
              r.funding_rate_8h >= 0 ? "text-pos" : "text-neg"
            }">${fmtPct(r.funding_rate_8h)}</td>`;
        const f7Cell = isSpotRow
          ? '<td class="num">--</td>'
          : (() => {
              const f7k = marketKey(r.exchange, r.symbol);
              const f7v = getFunding7dAvg8h(r.exchange, r.symbol);
              const f7cls =
                f7v === null ? "" : f7v >= 0 ? " text-pos" : " text-neg";
              return `<td class="num${f7cls}" data-f7d-cell="${escapeHtml(
                f7k
              )}">${f7v !== null ? fmtPct(f7v) : "--"}</td>`;
            })();
        const intervalCell = isSpotRow
          ? '<td class="num">--</td>'
          : `<td class="num">${r.funding_interval_hours}h</td>`;
        const countdownCell = isSpotRow
          ? '<td class="num">--</td>'
          : `<td class="num">${fmtSec(r.countdown_sec)}</td>`;
        return `
          <tr class="${cls}${enabled ? "" : " exchange-disabled"}">
            <td class="col-check"><input type="checkbox" class="exchange-toggle" data-exchange="${escapeHtml(
              r.exchange
            )}" data-symbol="${escapeHtml(r.symbol)}" ${
              enabled ? "checked" : ""
            } title="Zobrazovať tento kontrakt na kartách" /></td>
            <td>${renderExchangeBadge(r.exchange, true)}${tag}${staleTag}</td>
            <td><span class="symbol-cell">${renderFamilyBadge(
              rowFamily
            )}<span>${escapeHtml(r.symbol)}</span></span></td>
            <td class="num">${fmtUsd(bidVal)}</td>
            <td class="num">${fmtUsd(askVal)}</td>
            ${fundingCell}
            ${f7Cell}
            ${intervalCell}
            ${countdownCell}
          </tr>
        `;
      })
      .join("");
  }

  // Event listeners
  els.marketTableBody.addEventListener("change", (e) => {
    const cb = e.target;
    if (!cb || !cb.classList || !cb.classList.contains("exchange-toggle")) return;
    toggleMarket(cb.dataset.exchange, cb.dataset.symbol, cb.checked);
    if (state.report) {
      state.lastAlertedKeys = null;
      renderReport(state.report, { suppressAudio: true });
    }
  });

  els.strategySelect.addEventListener("change", async (e) => {
    if (!state.selectedAccountId || !state.report) return;
    const nextStrategy = e.target.value;
    els.strategySelect.disabled = true;
    try {
      state.lastAlertedKeys = null;
      await updateAccountConfigPatch({ strategy: nextStrategy });
    } catch (err) {
      renderWarnings([`Nepodarilo sa zmeniť stratégiu: ${err.message}`]);
      els.strategySelect.value = state.report.config.strategy;
    } finally {
      els.strategySelect.disabled = false;
    }
  });

  async function applyEntryNotional() {
    if (!state.selectedAccountId || !state.report) return;
    const isCoin = state.report.config.entry_size_unit === "coin";
    const raw = Number(els.entryNotionalInput.value);
    const patch = isCoin
      ? { entry_size_coin: Math.max(0.0001, raw || 1.0) }
      : { entry_notional_usd: Math.max(100, raw || 10000) };
    els.btnApplyNotional.disabled = true;
    try {
      await updateAccountConfigPatch(patch);
    } catch (err) {
      renderWarnings([`Nepodarilo sa uložiť veľkosť pozície: ${err.message}`]);
    } finally {
      els.btnApplyNotional.disabled = false;
    }
  }

  async function setEntryUnit(unit) {
    if (!state.selectedAccountId || !state.report) return;
    if (state.report.config.entry_size_unit === unit) return;
    await updateAccountConfigPatch({ entry_size_unit: unit });
  }

  els.btnEntryUnitUsd.addEventListener("click", () => setEntryUnit("usd"));
  els.btnEntryUnitCoin.addEventListener("click", () => setEntryUnit("coin"));

  function handleFilterToggle(key) {
    if (!state.selectedAccountId) return;
    toggleActionFilter(state.selectedAccountId, key);
    if (state.report) renderReport(state.report, { suppressAudio: true });
  }

  els.btnFilterRoll.addEventListener("click", () => handleFilterToggle("roll"));
  els.btnFilterScaleIn.addEventListener("click", () =>
    handleFilterToggle("scale_in")
  );
  els.btnFilterReduce.addEventListener("click", () =>
    handleFilterToggle("reduce")
  );
  if (els.btnFilterOpen) {
    els.btnFilterOpen.addEventListener("click", () => handleFilterToggle("open"));
  }

  function toggleScannerFamily(fam) {
    const id = activeAccountId();
    if (!id) return;
    const cur = getScannerFamilies(id);
    state.scannerFamiliesByAccount[id] = { ...cur, [fam]: !cur[fam] };
    saveStorageObject(SCANNER_FAMILIES_STORAGE_KEY, state.scannerFamiliesByAccount);
    if (state.report) {
      renderReport(state.report, { suppressAudio: true });
    }
  }
  if (els.btnScanSpot) {
    els.btnScanSpot.addEventListener("click", () => toggleScannerFamily("spot"));
  }
  if (els.btnScanLinear) {
    els.btnScanLinear.addEventListener("click", () => toggleScannerFamily("linear"));
  }
  if (els.btnScanInverse) {
    els.btnScanInverse.addEventListener("click", () => toggleScannerFamily("inverse"));
  }

  async function setScaleUnit(unit) {
    if (!state.selectedAccountId || !state.report) return;
    if (state.report.config.scale_size_unit === unit) return;
    await updateAccountConfigPatch({ scale_size_unit: unit });
  }

  async function applyScaleInSize() {
    if (!state.selectedAccountId || !state.report) return;
    const unit = state.report.config.scale_size_unit || "coin";
    const raw = Number(els.scaleInSizeInput.value);
    const val =
      unit === "usd" ? Math.max(100, raw || 1000) : Math.max(0.0001, raw || 0.5);
    els.btnApplyScaleInSize.disabled = true;
    try {
      await updateAccountConfigPatch({ scale_size_unit: unit, scale_in_size: val });
    } catch (err) {
      renderWarnings([`Nepodarilo sa uložiť veľkosť navýšenia: ${err.message}`]);
    } finally {
      els.btnApplyScaleInSize.disabled = false;
    }
  }

  async function applyReduceSize(overrideVal = null, forceUnit = null) {
    if (!state.selectedAccountId || !state.report) return;
    const unit = forceUnit || state.report.config.scale_size_unit || "coin";
    const raw =
      overrideVal !== null ? Number(overrideVal) : Number(els.reduceSizeInput.value);
    const val =
      unit === "usd" ? Math.max(100, raw || 1000) : Math.max(0.0001, raw || 0.5);
    els.btnApplyReduceSize.disabled = true;
    try {
      await updateAccountConfigPatch({ scale_size_unit: unit, reduce_size: val });
    } catch (err) {
      renderWarnings([`Nepodarilo sa uložiť veľkosť redukcie: ${err.message}`]);
    } finally {
      els.btnApplyReduceSize.disabled = false;
    }
  }

  els.btnScaleUnitCoin.addEventListener("click", () => setScaleUnit("coin"));
  els.btnScaleUnitUsd.addEventListener("click", () => setScaleUnit("usd"));
  els.btnApplyScaleInSize.addEventListener("click", () => applyScaleInSize());
  els.scaleInSizeInput.addEventListener("keydown", async (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      await applyScaleInSize();
    }
  });
  els.btnApplyReduceSize.addEventListener("click", () => applyReduceSize());
  els.reduceSizeInput.addEventListener("keydown", async (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      await applyReduceSize();
    }
  });
  els.btnReduceHalf.addEventListener("click", async () => {
    const qty = state.report?.reduce?.current_qty;
    if (qty > 0) await applyReduceSize(Number((qty * 0.5).toFixed(6)), "coin");
  });
  els.btnReduceAll.addEventListener("click", async () => {
    const qty = state.report?.reduce?.current_qty;
    if (qty > 0) await applyReduceSize(qty, "coin");
  });

  async function updateRankBy(rankBy) {
    if (!state.selectedAccountId || !state.report) return;
    if (state.report.config.rank_by === rankBy) return;
    els.btnRankProfit.disabled = true;
    els.btnRankFunding.disabled = true;
    if (els.btnRankFunding7d) els.btnRankFunding7d.disabled = true;
    try {
      await updateAccountConfigPatch({ rank_by: rankBy });
    } catch (err) {
      renderWarnings([`Nepodarilo sa zmeniť zoradenie: ${err.message}`]);
    } finally {
      els.btnRankProfit.disabled = false;
      els.btnRankFunding.disabled = false;
      if (els.btnRankFunding7d) els.btnRankFunding7d.disabled = false;
    }
  }

  els.btnRankProfit.addEventListener("click", () => updateRankBy("profit"));
  els.btnRankFunding.addEventListener("click", () => updateRankBy("funding"));
  if (els.btnRankFunding7d) {
    els.btnRankFunding7d.addEventListener("click", () => updateRankBy("funding_7d"));
  }

  function setHistoryWindow(win) {
    const id = activeAccountId();
    if (!id || !HISTORY_WINDOWS[win] || getHistoryWindow(id) === win) return;
    state.historyWindowByAccount[id] = win;
    saveStorageObject(HISTORY_WINDOW_STORAGE_KEY, state.historyWindowByAccount);
    if (state.report) {
      renderReport(state.report, { suppressAudio: true });
    }
  }
  if (els.btnHist24h) {
    els.btnHist24h.addEventListener("click", () => setHistoryWindow("24h"));
  }
  if (els.btnHist48h) {
    els.btnHist48h.addEventListener("click", () => setHistoryWindow("48h"));
  }
  if (els.btnHist7d) {
    els.btnHist7d.addEventListener("click", () => setHistoryWindow("7d"));
  }

  els.btnApplyNotional.addEventListener("click", applyEntryNotional);
  els.entryNotionalInput.addEventListener("keydown", async (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      await applyEntryNotional();
    }
  });

  if (els.sourceSelect) {
    els.sourceSelect.addEventListener("change", async (e) => {
      const newSource = e.target.value;
      els.sourceSelect.disabled = true;
      setRefreshing(true);
      try {
        await api("/api/settings", {
          method: "PUT",
          body: JSON.stringify({ data_source: newSource }),
        });
        await api("/api/refresh", { method: "POST" });
        await loadAll(true);
      } catch (err) {
        renderWarnings([`Nepodarilo sa prepnúť zdroj dát: ${err.message}`]);
      } finally {
        els.sourceSelect.disabled = false;
        setRefreshing(false);
      }
    });
  }

  if (els.btnMcpAuth) {
    els.btnMcpAuth.addEventListener("click", async () => {
      const connected = Boolean(state.status?.mcp_auth?.connected);
      if (connected) {
        const proceed = window.confirm(
          "Arbvantage MCP je už pripojené.\nOK = znova autorizovať v Arbvantage\nZrušiť = ponechať aktuálne pripojenie"
        );
        if (!proceed) return;
      }
      els.btnMcpAuth.disabled = true;
      try {
        const res = await api("/api/mcp/auth/start", { method: "POST" });
        if (res?.auth_url) {
          const popup = window.open(res.auth_url, "_blank", "noopener");
          if (!popup) {
            window.location.href = res.auth_url;
          }
        }
      } catch (err) {
        renderWarnings([`Chyba pri spúšťaní MCP prihlásenia: ${err.message}`]);
      } finally {
        els.btnMcpAuth.disabled = false;
      }
    });
  }

  els.btnRefresh.addEventListener("click", async () => {
    setRefreshing(true);
    try {
      await api("/api/refresh", { method: "POST" });
      await loadAll(true);
    } finally {
      setRefreshing(false);
    }
  });

  els.audioToggle.addEventListener("change", async (e) => {
    await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ audio_alerts_enabled: e.target.checked }),
    });
  });

  els.btnToggleSettings.addEventListener("click", () => {
    els.settingsPanel.classList.toggle("hidden");
  });

  els.settingsForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.selectedAccountId || !state.report) return;

    const payload = {
      ...state.report.config,
      maker_fee_rate: Number(els.cfgMakerFee.value) / 100,
      taker_fee_rate: Number(els.cfgTakerFee.value) / 100,
      slippage_bps: Number(els.cfgSlippageBps.value),
      min_net_roll_profit_usd: Number(els.cfgMinProfit.value),
      max_side_notional_usd: Math.max(
        1000,
        Number(els.cfgMaxSideLimit.value) || 200000
      ),
    };

    const intervalSec = Math.max(60, Number(els.cfgIntervalMin.value) * 60);
    await api("/api/settings", {
      method: "PUT",
      body: JSON.stringify({ refresh_interval_sec: intervalSec }),
    });
    const updatedReport = await api(
      `/api/config/${encodeURIComponent(state.selectedAccountId)}`,
      { method: "PUT", body: JSON.stringify(payload) }
    );
    state.report = updatedReport;
    renderReport(updatedReport);
    const status = await api("/api/status");
    state.status = status;
    renderSidebar(status);
    els.settingsPanel.classList.add("hidden");
  });

  document.querySelectorAll("#marketTable th[data-sort]").forEach((th) => {
    th.addEventListener("click", () => {
      const id = activeAccountId();
      const key = th.dataset.sort;
      const cur = getTableSort(id);
      const nextAsc = cur.key === key ? !cur.asc : false;
      setTableSort(id, key, nextAsc);
      if (state.report) {
        renderMarketTable(state.report.market_rows);
      }
    });
  });

  // Live countdown ticker & automatic backend poll check
  setInterval(async () => {
    if (state.report) {
      renderCombinedFunding24h(state.report);
    }
    if (!state.status?.next_refresh_at) return;
    const targetMs = new Date(state.status.next_refresh_at).getTime();
    const diffSec = Math.max(0, Math.floor((targetMs - Date.now()) / 1000));
    els.countdown.textContent = fmtSec(diffSec);
    if (diffSec === 0) {
      await loadAll(true);
    }
  }, 1000);

  syncTopbarHeight();
  window.addEventListener("resize", syncTopbarHeight);
  if (typeof ResizeObserver === "function") {
    const topbarEl = document.querySelector(".topbar");
    if (topbarEl) {
      new ResizeObserver(syncTopbarHeight).observe(topbarEl);
    }
  }

  loadAll(false).catch((err) => {
    renderWarnings([`Chyba pripojenia na server: ${err.message}`]);
  });
})();
