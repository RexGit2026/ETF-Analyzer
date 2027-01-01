import type { AumAttributionResponse, DiffItem, EtfDiffResponse, EtfItem, PortfolioItemInput } from '../types'

interface StaticEtfBundle {
  etf: EtfItem
  snapshots: Array<{ as_of_date: string; source_name: string; total_holdings: number }>
  holdings_by_date: Record<string, any[]>
  metrics: Array<any>
  prices: Record<string, [number, string]>
}

const BASE = `${import.meta.env.BASE_URL || '/'}static-data/`
const bundleCache = new Map<number, StaticEtfBundle>()
let manifestCache: any = null
let stockSharesCache: Record<string, { ticker: string | null; name: string; issued_shares: number | null; close_price: number | null; currency: string }> | null = null
let reverseIndexCache: { tw_dir: Record<string, string>; items: any[] } | null = null
let leaderboardCache: any = null
let resonanceCache: any = null

async function fetchJson<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`)
  if (!res.ok) throw new Error(`Static data not found: ${path}`)
  return res.json() as Promise<T>
}

export async function getManifest() {
  if (!manifestCache) manifestCache = await fetchJson<any>('manifest.json')
  return manifestCache
}

export async function getStockSharesMap() {
  if (!stockSharesCache) {
    stockSharesCache = await fetchJson<any>('stock_shares.json').catch(() => ({}))
  }
  return stockSharesCache || {}
}

export async function getReverseIndex() {
  if (!reverseIndexCache) {
    reverseIndexCache = await fetchJson<any>('reverse_index.json').catch(() => null)
  }
  return reverseIndexCache
}

export async function computeStaticAumLeaderboard(lookbackDays = 30) {
  if (!leaderboardCache) leaderboardCache = await fetchJson<any>('aum_leaderboard.json')
  const byDays = leaderboardCache?.by_days
  if (byDays && byDays[String(lookbackDays)]) return byDays[String(lookbackDays)]
  return leaderboardCache
}

export async function computeStaticResonance(params: {
  market?: string
  lookbackDays?: number
  symbols?: string[]
  holdingType?: string
  minEtfCount?: number
  sortBy?: 'etf_count' | 'flow'
  keyword?: string
}) {
  if (!resonanceCache) resonanceCache = await fetchJson<any>('resonance.json')
  const days = String(params.lookbackDays || 14)
  const base = resonanceCache?.by_days?.[days] || resonanceCache || { consensus_buys: [], consensus_sells: [], compared_etfs: 0 }
  const market = (params.market || 'ALL').toUpperCase()
  const ht = (params.holdingType || 'ALL').toUpperCase()
  const symSet = params.symbols && params.symbols.length > 0 ? new Set(params.symbols.map((s) => s.toUpperCase())) : null
  const minCnt = Math.max(1, params.minEtfCount || 1)
  const sortBy = params.sortBy || 'etf_count'
  const kw = (params.keyword || '').trim().toLowerCase()

  const filterList = (list: any[]) => {
    const out: any[] = []
    for (const item of list || []) {
      if ((ht === 'EQUITY' || ht === 'BOND') && String(item.holding_type || '').toUpperCase() !== ht) continue
      if (kw && !`${item.ticker || ''} ${item.name || ''}`.toLowerCase().includes(kw)) continue
      const etfs = (item.etfs || []).filter((x: any) => {
        if (market !== 'ALL' && x.market && String(x.market).toUpperCase() !== market) return false
        if (symSet && !symSet.has(String(x.symbol || '').toUpperCase())) return false
        return true
      })
      if (etfs.length < minCnt) continue
      const totalFlow = etfs.reduce((s: number, x: any) => s + Number(x.est_flow_twd || 0), 0)
      out.push({
        ...item,
        etfs,
        etf_count: etfs.length,
        total_est_flow_twd: Number(totalFlow.toFixed(2)),
      })
    }
    out.sort((a, b) =>
      sortBy === 'flow'
        ? (Math.abs(b.total_est_flow_twd) - Math.abs(a.total_est_flow_twd)) || (b.etf_count - a.etf_count)
        : (b.etf_count - a.etf_count) || (Math.abs(b.total_est_flow_twd) - Math.abs(a.total_est_flow_twd)),
    )
    return out.slice(0, 30)
  }

  return {
    ...base,
    market,
    lookback_days: Number(days),
    consensus_buys: filterList(base.consensus_buys),
    consensus_sells: filterList(base.consensus_sells),
  }
}

export async function getStaticEtfs(trackedOnly = true): Promise<EtfItem[]> {
  const list = await fetchJson<EtfItem[]>('etfs.json')
  return trackedOnly ? list.filter((e) => e.track_holdings !== false) : list
}

export async function getStaticBundle(etfId: number): Promise<StaticEtfBundle> {
  const cached = bundleCache.get(etfId)
  if (cached) return cached
  const data = await fetchJson<StaticEtfBundle>(`etfs/${etfId}.json`)
  bundleCache.set(etfId, data)
  return data
}

const EX_SUFFIX_MARKET: Record<string, string> = {
  US: 'US', UN: 'US', UQ: 'US', UW: 'US', UP: 'US',
  TT: 'TW', TW: 'TW', TWO: 'TW',
  JP: 'JP', JT: 'JP',
  HK: 'HK',
  KS: 'KR', KP: 'KR', KR: 'KR',
  CH: 'CN',
  LN: 'UK', GY: 'DE', GR: 'DE', FP: 'FR',
  IN: 'IN', IS: 'IN', VN: 'VN', IM: 'IT', NA: 'NL',
  AU: 'AU', SQ: 'ES', SM: 'ES', NO: 'NO',
  SE: 'CH', SW: 'CH', DC: 'DK', FH: 'FI',
  BB: 'BE', SP: 'SG', SG: 'SG', PW: 'PL',
}

const EX_SUFFIX_RE = /^([A-Z0-9./\-]+?)(\s+|\.)(US|UN|UQ|UW|UP|TT|TW|TWO|JP|JT|HK|KS|KP|KR|CH|CN|LN|GY|GR|FP|IN|IS|VN|IM|NA|AU|SQ|SM|NO|SE|SW|SS|SZ|DC|FH|BB|SP|SG|PW)$/
const DASH_SUFFIX_RE = /^([A-Z0-9\-]+)-(US|JP|HK|CH|KS|IN|TW|TWO)$/

function parseExchangeTicker(rawTicker?: string | null): [string | null, string | null] {
  if (!rawTicker) return [null, null]
  let t = String(rawTicker).trim().toUpperCase()
  if (!t || t === '-' || t === '--' || t === 'N/A' || t === 'NONE' || t === 'NAN') return [null, null]
  t = t.replace(/\s+EQUITY$/, '').trim()
  const m = t.match(EX_SUFFIX_RE)
  if (m) {
    const [, rawBase, sep, suf] = m
    let base = rawBase.replace(/[./]/g, '-').trim()
    let mkt: string | null = null
    if (suf === 'CN') mkt = /^\d{6}$/.test(base) ? 'CN' : 'CA'
    else if (suf === 'SS') mkt = sep === '.' && /^\d{6}$/.test(base) ? 'CN' : 'SE'
    else if (suf === 'SZ') mkt = sep === '.' && /^\d{6}$/.test(base) ? 'CN' : null
    else mkt = EX_SUFFIX_MARKET[suf] || null
    if (mkt === 'HK' && /^\d{1,5}$/.test(base)) base = base.padStart(4, '0')
    return [mkt, base]
  }
  const base = t.replace(/[./]/g, '-').trim()
  return [null, base || null]
}

export function canonicalizeHoldingKey(constituentKey: string, ticker?: string | null, holdingType = 'EQUITY'): string {
  const ck = String(constituentKey || '').trim()
  const ht = String(holdingType || 'EQUITY').toUpperCase()
  if (ht === 'CASH' || ht === 'DERIVATIVE' || ht === 'BOND' || ck.startsWith('CASH:') || ck.startsWith('DERIV:') || ck.startsWith('BOND:') || ck.startsWith('ISIN:')) {
    return ck
  }
  const [tkMkt, tkBase] = parseExchangeTicker(ticker)
  if (tkMkt && tkBase) return `${tkMkt}:${tkBase}`

  const colonIdx = ck.indexOf(':')
  if (colonIdx > 0) {
    const prefix = ck.slice(0, colonIdx)
    const rest = ck.slice(colonIdx + 1)
    if (/^[A-Za-z]{2}$/.test(prefix)) {
      const [ckMkt, ckBase] = parseExchangeTicker(rest)
      if (ckMkt && ckBase) return `${ckMkt}:${ckBase}`
      const md = rest.trim().toUpperCase().match(DASH_SUFFIX_RE)
      if (md) {
        let dbase = md[1]
        const dmkt = EX_SUFFIX_MARKET[md[2]] || md[2]
        if (dmkt === 'HK' && /^\d{1,5}$/.test(dbase)) dbase = dbase.padStart(4, '0')
        return `${dmkt}:${dbase}`
      }
    }
  }
  if (tkBase && !tkBase.includes(' ') && !tkBase.includes('_')) {
    if (/^\d{4,6}[A-Z]?$/.test(tkBase)) return `TW:${tkBase}`
    if (/^[A-Z][A-Z0-9\-]{0,9}$/.test(tkBase)) return `US:${tkBase}`
  }
  return ck
}

function holdingQty(h: any): number | null {
  if (!h) return null
  if (h.holding_type === 'BOND' && h.par_value !== null && h.par_value !== undefined) return Number(h.par_value)
  if (h.shares !== null && h.shares !== undefined) return Number(h.shares)
  if (h.par_value !== null && h.par_value !== undefined) return Number(h.par_value)
  return null
}

function concMetrics(weights: number[]): [number, number] {
  const pos = weights.filter((w) => w > 0).sort((a, b) => b - a)
  const cr10 = pos.slice(0, 10).reduce((s, w) => s + w, 0)
  const hhi = pos.reduce((s, w) => s + w * w, 0)
  return [Number(cr10.toFixed(4)), Number(hhi.toFixed(2))]
}

export async function computeStaticDiff(
  etfId: number,
  fromDate?: string,
  toDate?: string,
  excludeCash = false,
): Promise<EtfDiffResponse> {
  const bundle = await getStaticBundle(etfId)
  const manifest = await getManifest()
  const fxRate = Number(manifest?.fx?.rate || 32)
  const avail = bundle.snapshots.map((s) => s.as_of_date)

  if (avail.length === 0) {
    return {
      etf: bundle.etf,
      from_date: null,
      to_date: null,
      available_dates: [],
      has_comparison: false,
      has_three_factor: false,
      shares_outstanding_from: null,
      shares_outstanding_to: null,
      etf_unit_delta_pct: null,
      summary: {
        total_items: 0, new_count: 0, removed_count: 0, increased_count: 0, decreased_count: 0,
        flow_driven_count: 0, price_drift_count: 0, unchanged_count: 0,
        cr10_to: 0, cr10_from: 0, hhi_to: 0, hhi_from: 0,
      },
      items: [],
    }
  }

  const rTo = toDate && avail.includes(toDate) ? toDate : avail[0]
  const older = avail.filter((d) => d < rTo)
  const rFrom = fromDate && avail.includes(fromDate) ? fromDate : (older[0] || rTo)
  const hasComp = rFrom !== rTo

  const mapByDate = (dt: string) => {
    const m = new Map<string, any>()
    for (const h of bundle.holdings_by_date[dt] || []) {
      if (excludeCash && (h.holding_type === 'CASH' || h.holding_type === 'DERIVATIVE')) continue
      const rawKey = String(h.constituent_key)
      const ck = canonicalizeHoldingKey(rawKey, h.ticker, h.holding_type)
      const prev = m.get(ck)
      if (prev) {
        prev.weight_pct = Number(prev.weight_pct || 0) + Number(h.weight_pct || 0)
        if (h.shares !== null && h.shares !== undefined) prev.shares = Number(prev.shares || 0) + Number(h.shares)
        if (h.par_value !== null && h.par_value !== undefined) prev.par_value = Number(prev.par_value || 0) + Number(h.par_value)
        if (h.market_value !== null && h.market_value !== undefined) prev.market_value = Number(prev.market_value || 0) + Number(h.market_value)
      } else {
        m.set(ck, { ...h, constituent_key: ck, _raw_key: rawKey })
      }
    }
    return m
  }

  const hTo = mapByDate(rTo)
  const hFrom = hasComp ? mapByDate(rFrom) : new Map<string, any>()
  const mByDate = new Map(bundle.metrics.map((m) => [m.as_of_date, m]))
  const sFrom = hasComp ? Number(mByDate.get(rFrom)?.shares_outstanding || 0) || null : null
  const sTo = Number(mByDate.get(rTo)?.shares_outstanding || 0) || null
  const has3 = Boolean(hasComp && sFrom && sTo)
  const unitDeltaPct = has3 && sFrom && sTo ? Number((((sTo - sFrom) / sFrom) * 100).toFixed(4)) : null

  const keys = new Set([...hTo.keys(), ...hFrom.keys()])
  let newCnt = 0, remCnt = 0, incCnt = 0, decCnt = 0, flowCnt = 0, driftCnt = 0, unchCnt = 0
  const items: DiffItem[] = []

  for (const key of keys) {
    const rf = hFrom.get(key)
    const rt = hTo.get(key)
    const ref = rt || rf
    const wFrom = rf ? Number(rf.weight_pct) : 0
    const wTo = rt ? Number(rt.weight_pct) : 0
    const dw = Number((wTo - wFrom).toFixed(4))
    const qFrom = holdingQty(rf)
    const qTo = holdingQty(rt)
    const dq = qFrom !== null && qTo !== null ? qTo - qFrom : null
    const dqPct = dq !== null && qFrom && qFrom > 0 ? Number(((dq / qFrom) * 100).toFixed(4)) : null
    const brFrom = qFrom !== null && sFrom ? qFrom / sFrom : null
    const brTo = qTo !== null && sTo ? qTo / sTo : null
    const brDelta = brFrom && brTo && brFrom > 0 ? Number((((brTo - brFrom) / brFrom) * 100).toFixed(4)) : null

    let status = 'SNAPSHOT'
    if (hasComp) {
      if (!rf && rt) { status = 'NEW'; newCnt++ }
      else if (rf && !rt) { status = 'REMOVED'; remCnt++ }
      else if (dq === null || !qFrom || Math.abs(dq) / Math.abs(qFrom) <= 0.0005) {
        if (Math.abs(dw) > 0.0001) { status = 'PRICE_DRIFT_ONLY'; driftCnt++ }
        else { status = 'UNCHANGED'; unchCnt++ }
      } else if (has3 && brDelta !== null && Math.abs(unitDeltaPct || 0) > 0.05 && Math.abs(brDelta) <= 0.5) {
        status = 'FLOW_DRIVEN'; flowCnt++
      } else if (has3 && brDelta !== null) {
        if (brDelta > 0) { status = 'ACTIVE_INCREASED'; incCnt++ } else { status = 'ACTIVE_DECREASED'; decCnt++ }
      } else {
        if (dq > 0) { status = 'INCREASED'; incCnt++ } else { status = 'DECREASED'; decCnt++ }
      }
    }

    let estFlow: number | null = null
    const rawKey = String(ref._raw_key || key)
    const pxInfo = bundle.prices[key] || bundle.prices[rawKey]
    if (hasComp && ref.holding_type === 'EQUITY' && pxInfo && dq !== null) {
      const [px, pxCcy] = pxInfo
      estFlow = pxCcy === bundle.etf.currency ? dq * px : (pxCcy === 'USD' ? dq * px * fxRate : (dq * px) / fxRate)
    }
    const estFlowTwd = estFlow !== null ? estFlow * (bundle.etf.currency === 'USD' ? fxRate : 1) : null

    items.push({
      constituent_key: key,
      holding_type: ref.holding_type,
      ticker: ref.ticker,
      isin_or_cusip: ref.isin_or_cusip,
      name: ref.name,
      currency: ref.currency || bundle.etf.currency,
      sector: ref.sector,
      country: ref.country,
      coupon_rate: ref.coupon_rate ?? null,
      maturity_date: ref.maturity_date ?? null,
      credit_rating: ref.credit_rating ?? null,
      status,
      weight_from: Number(wFrom.toFixed(4)),
      weight_to: Number(wTo.toFixed(4)),
      delta_weight_pct: dw,
      qty_from: qFrom,
      qty_to: qTo,
      delta_qty: dq !== null ? Number(dq.toFixed(4)) : null,
      delta_qty_pct: dqPct,
      shares_from: rf?.shares ?? null,
      shares_to: rt?.shares ?? null,
      par_value_from: rf?.par_value ?? null,
      par_value_to: rt?.par_value ?? null,
      market_value_from: rf?.market_value ?? null,
      market_value_to: rt?.market_value ?? null,
      basket_ratio_from: brFrom,
      basket_ratio_to: brTo,
      basket_delta_pct: brDelta,
      est_flow_native: estFlow !== null ? Number(estFlow.toFixed(2)) : null,
      est_flow_twd: estFlowTwd !== null ? Number(estFlowTwd.toFixed(2)) : null,
    })
  }
  items.sort((a, b) => (b.weight_to - a.weight_to) || (b.weight_from - a.weight_from))
  const [cr10To, hhiTo] = concMetrics([...hTo.values()].map((x) => Number(x.weight_pct)))
  const [cr10From, hhiFrom] = hasComp ? concMetrics([...hFrom.values()].map((x) => Number(x.weight_pct))) : [0, 0]

  return {
    etf: bundle.etf,
    from_date: rFrom,
    to_date: rTo,
    available_dates: avail,
    has_comparison: hasComp,
    has_three_factor: has3,
    shares_outstanding_from: sFrom,
    shares_outstanding_to: sTo,
    etf_unit_delta_pct: unitDeltaPct,
    summary: {
      total_items: items.length, new_count: newCnt, removed_count: remCnt,
      increased_count: incCnt, decreased_count: decCnt, flow_driven_count: flowCnt,
      price_drift_count: driftCnt, unchanged_count: unchCnt,
      cr10_to: cr10To, cr10_from: cr10From, hhi_to: hhiTo, hhi_from: hhiFrom,
    },
    items,
  }
}

export async function computeStaticAumAttribution(etfId: number, fromDate?: string, toDate?: string): Promise<AumAttributionResponse> {
  const bundle = await getStaticBundle(etfId)
  const manifest = await getManifest()
  const fxRate = Number(manifest?.fx?.rate || 32)
  const fxMult = bundle.etf.currency === 'USD' ? fxRate : 1
  const allDates = bundle.metrics.map((m) => m.as_of_date)

  const filtered = bundle.metrics
    .filter((m) => (!fromDate || m.as_of_date >= fromDate) && (!toDate || m.as_of_date <= toDate))
    .map((m) => {
      let nav = Number(m.nav || m.market_price || 0) || null
      let shares = Number(m.shares_outstanding || 0) || null
      let aum = Number(m.aum_native || 0) || null
      if (!aum && nav && shares) aum = nav * shares
      if (!nav && aum && shares) nav = aum / shares
      if (!shares && aum && nav) shares = aum / nav
      return nav && shares && aum ? { ...m, nav, shares_outstanding: shares, aum_native: aum } : null
    })
    .filter(Boolean) as any[]

  if (filtered.length < 2) {
    return {
      etf: bundle.etf,
      has_data: false,
      available_dates: allDates,
      message: '至少需要兩個交易日／申報期的規模與單位數紀錄才能拆解價格與申購贖回貢獻度。',
      latest_metric: filtered[filtered.length - 1] || null,
      summary: null,
      waterfall: [],
      series: filtered,
    }
  }

  const start = filtered[0]
  const end = filtered[filtered.length - 1]
  let cumFlow = 0, cumPrice = 0
  const series = [{ ...start, daily_aum_change: 0, daily_flow_contrib: 0, daily_price_contrib: 0, cum_flow_contrib: 0, cum_price_contrib: 0, cum_total_change: 0 }]
  for (let i = 1; i < filtered.length; i++) {
    const prev = filtered[i - 1], cur = filtered[i]
    const dtot = cur.aum_native - prev.aum_native
    const dflow = (cur.shares_outstanding - prev.shares_outstanding) * cur.nav
    const dprice = dtot - dflow
    cumFlow += dflow; cumPrice += dprice
    series.push({ ...cur, daily_aum_change: dtot, daily_flow_contrib: dflow, daily_price_contrib: dprice, cum_flow_contrib: cumFlow, cum_price_contrib: cumPrice, cum_total_change: cur.aum_native - start.aum_native })
  }
  const totalChg = end.aum_native - start.aum_native
  cumPrice = totalChg - cumFlow
  const absDenom = Math.abs(cumPrice) + Math.abs(cumFlow)
  const behaviorTag = cumPrice < 0 && cumFlow > 0 ? '越跌越買（逢低申購）'
    : cumPrice > 0 && cumFlow < 0 ? '越漲越賣（獲利贖回）'
    : cumPrice > 0 && cumFlow > 0 ? '價量齊揚（追價流入）'
    : cumPrice < 0 && cumFlow < 0 ? '價跌量縮（同步失血）' : '持平整理'

  return {
    etf: bundle.etf,
    has_data: true,
    available_dates: allDates,
    latest_metric: end,
    summary: {
      from_date: start.as_of_date, to_date: end.as_of_date, data_points: filtered.length,
      currency: bundle.etf.currency, aum_start: start.aum_native, aum_end: end.aum_native,
      total_change_native: totalChg, price_contrib_native: cumPrice, flow_contrib_native: cumFlow,
      total_change_twd: totalChg * fxMult, price_contrib_twd: cumPrice * fxMult, flow_contrib_twd: cumFlow * fxMult,
      total_growth_pct: (totalChg / start.aum_native) * 100,
      price_contrib_pct: (cumPrice / start.aum_native) * 100,
      flow_contrib_pct: (cumFlow / start.aum_native) * 100,
      price_driver_share_pct: absDenom ? (Math.abs(cumPrice) / absDenom) * 100 : 0,
      flow_driver_share_pct: absDenom ? (Math.abs(cumFlow) / absDenom) * 100 : 0,
      shares_start: start.shares_outstanding, shares_end: end.shares_outstanding,
      unit_delta: end.shares_outstanding - start.shares_outstanding,
      unit_delta_pct: ((end.shares_outstanding - start.shares_outstanding) / start.shares_outstanding) * 100,
      nav_start: start.nav, nav_end: end.nav,
      nav_delta_pct: ((end.nav - start.nav) / start.nav) * 100,
      residual: 0, behavior_tag: behaviorTag,
    },
    waterfall: [
      { label: `期初規模 (${start.as_of_date})`, value: start.aum_native, kind: 'total' },
      { label: '價格/淨值貢獻', value: cumPrice, kind: 'price' },
      { label: '申購/贖回貢獻', value: cumFlow, kind: 'flow' },
      { label: `期末規模 (${end.as_of_date})`, value: end.aum_native, kind: 'total' },
    ],
    series,
  }
}

export async function computeStaticBreakdown(etfId: number, asOfDate?: string, compareDate?: string) {
  const bundle = await getStaticBundle(etfId)
  const avail = bundle.snapshots.map((s) => s.as_of_date)
  if (!avail.length) return { etf: bundle.etf, has_data: false, available_dates: [] }
  const rTo = asOfDate && avail.includes(asOfDate) ? asOfDate : avail[0]
  const older = avail.filter((d) => d < rTo)
  const rFrom = compareDate && avail.includes(compareDate) ? compareDate : (older[0] || null)
  const rowsTo = bundle.holdings_by_date[rTo] || []
  const rowsFrom = rFrom ? (bundle.holdings_by_date[rFrom] || []) : []
  const HT_ZH: Record<string, string> = { EQUITY: '股票', BOND: '債券', DERIVATIVE: '期貨/衍生性商品', CASH: '現金及約當資產', OTHER: '其他資產' }

  const secTo = new Map<string, number>(), secFrom = new Map<string, number>()
  const ctyTo = new Map<string, number>(), ratTo = new Map<string, number>()
  const atTo = new Map<string, { weight: number; mv: number; count: number }>(), atFrom = new Map<string, number>()
  const matBuckets: Record<string, number> = { '<3Y': 0, '3-7Y': 0, '7-10Y': 0, '10-20Y': 0, '20Y+': 0, '未知/現金': 0 }
  const refMs = new Date(rTo).getTime()
  let cpnSum = 0, cpnW = 0

  for (const r of rowsTo) {
    const w = Number(r.weight_pct || 0)
    const ht = r.holding_type || 'OTHER'
    const curAt = atTo.get(ht) || { weight: 0, mv: 0, count: 0 }
    curAt.weight += w; curAt.mv += Number(r.market_value || 0); curAt.count += 1
    atTo.set(ht, curAt)
    const sec = r.sector || (ht === 'BOND' ? '債券' : (ht === 'CASH' || ht === 'DERIVATIVE' ? '現金/期貨' : '未分類'))
    secTo.set(sec, (secTo.get(sec) || 0) + w)
    const cty = r.country || (bundle.etf.market === 'TW' && ht === 'EQUITY' ? 'Taiwan' : '未知')
    ctyTo.set(cty, (ctyTo.get(cty) || 0) + w)
    if (r.credit_rating) ratTo.set(r.credit_rating, (ratTo.get(r.credit_rating) || 0) + w)
    if (r.coupon_rate !== null && r.coupon_rate !== undefined && w > 0) { cpnSum += Number(r.coupon_rate) * w; cpnW += w }
    if (r.maturity_date && ht === 'BOND') {
      const yrs = (new Date(r.maturity_date).getTime() - refMs) / (365.25 * 86400000)
      const bk = yrs < 3 ? '<3Y' : yrs < 7 ? '3-7Y' : yrs < 10 ? '7-10Y' : yrs < 20 ? '10-20Y' : '20Y+'
      matBuckets[bk] += w
    } else if (ht === 'BOND') matBuckets['未知/現金'] += w
  }
  for (const r of rowsFrom) {
    const w = Number(r.weight_pct || 0)
    const ht = r.holding_type || 'OTHER'
    atFrom.set(ht, (atFrom.get(ht) || 0) + w)
    const sec = r.sector || (ht === 'BOND' ? '債券' : (ht === 'CASH' || ht === 'DERIVATIVE' ? '現金/期貨' : '未分類'))
    secFrom.set(sec, (secFrom.get(sec) || 0) + w)
  }

  const allSec = new Set([...secTo.keys(), ...secFrom.keys()])
  const sectors = [...allSec].map((s) => ({
    name: s,
    weight_to: Number((secTo.get(s) || 0).toFixed(2)),
    weight_from: rFrom ? Number((secFrom.get(s) || 0).toFixed(2)) : null,
    delta: rFrom ? Number(((secTo.get(s) || 0) - (secFrom.get(s) || 0)).toFixed(2)) : null,
  })).sort((a, b) => b.weight_to - a.weight_to)

  const allHt = new Set([...atTo.keys(), ...atFrom.keys()])
  const asset_summary = [...allHt].map((ht) => ({
    holding_type: ht,
    label: HT_ZH[ht] || ht,
    count: atTo.get(ht)?.count || 0,
    weight_to: Number((atTo.get(ht)?.weight || 0).toFixed(2)),
    weight_from: rFrom ? Number((atFrom.get(ht) || 0).toFixed(2)) : null,
    delta: rFrom ? Number(((atTo.get(ht)?.weight || 0) - (atFrom.get(ht) || 0)).toFixed(2)) : null,
    market_value_to: atTo.get(ht)?.mv || null,
  })).sort((a, b) => b.weight_to - a.weight_to)

  const concentration_history = [...avail].reverse().map((dt) => {
    const ws = (bundle.holdings_by_date[dt] || []).filter((x) => x.holding_type !== 'CASH' && x.holding_type !== 'DERIVATIVE').map((x) => Number(x.weight_pct || 0))
    const [cr10, hhi] = concMetrics(ws)
    return { as_of_date: dt, cr10, hhi, count: ws.length }
  })

  return {
    etf: bundle.etf,
    has_data: true,
    as_of_date: rTo,
    compare_date: rFrom,
    available_dates: avail,
    sectors,
    asset_summary,
    countries: [...ctyTo.entries()].map(([name, w]) => ({ name, weight_pct: Number(w.toFixed(2)) })).sort((a, b) => b.weight_pct - a.weight_pct),
    maturity_buckets: Object.entries(matBuckets).map(([bucket, w]) => ({ bucket, weight_pct: Number(w.toFixed(2)) })),
    credit_ratings: [...ratTo.entries()].map(([name, w]) => ({ name, weight_pct: Number(w.toFixed(2)) })).sort((a, b) => b.weight_pct - a.weight_pct),
    weighted_avg_coupon_pct: cpnW > 0 ? Number((cpnSum / cpnW).toFixed(3)) : null,
    concentration_history,
  }
}

export async function computeStaticOverlap(etfIds: number[], excludeCash = true) {
  const bundles = (await Promise.all(etfIds.map((id) => getStaticBundle(id).catch(() => null)))).filter(Boolean) as StaticEtfBundle[]
  const valid = bundles.filter((b) => b.snapshots.length > 0)
  const wMaps = valid.map((b) => {
    const dt = b.snapshots[0].as_of_date
    const m = new Map<string, any>()
    for (const h of b.holdings_by_date[dt] || []) {
      if (excludeCash && (h.holding_type === 'CASH' || h.holding_type === 'DERIVATIVE')) continue
      const ck = canonicalizeHoldingKey(h.constituent_key, h.ticker, h.holding_type)
      m.set(ck, { ...h, constituent_key: ck, weight_pct: (m.get(ck)?.weight_pct || 0) + Number(h.weight_pct || 0) })
    }
    return m
  })
  const matrix: number[][] = []
  const count_matrix: number[][] = []
  const pairs: any[] = []
  for (let i = 0; i < valid.length; i++) {
    const rp: number[] = [], rc: number[] = []
    for (let j = 0; j < valid.length; j++) {
      const ha = wMaps[i], hb = wMaps[j]
      if (i === j) { rp.push(100); rc.push(ha.size); continue }
      let ov = 0; const shared: any[] = []
      for (const [k, va] of ha.entries()) {
        const vb = hb.get(k)
        if (!vb) continue
        const minW = Math.min(Math.max(0, va.weight_pct), Math.max(0, vb.weight_pct))
        ov += minW
        shared.push({ constituent_key: k, ticker: va.ticker || vb.ticker, name: va.name, weight_a: va.weight_pct, weight_b: vb.weight_pct, overlap_weight: minW })
      }
      rp.push(Number(ov.toFixed(2))); rc.push(shared.length)
      if (i < j) {
        shared.sort((a, b) => b.overlap_weight - a.overlap_weight)
        pairs.push({ etf_a: valid[i].etf.symbol, etf_b: valid[j].etf.symbol, etf_a_id: valid[i].etf.id, etf_b_id: valid[j].etf.id, overlap_pct: Number(ov.toFixed(2)), shared_count: shared.length, top_shared: shared.slice(0, 30) })
      }
    }
    matrix.push(rp); count_matrix.push(rc)
  }
  return { etfs: valid.map((b) => ({ id: b.etf.id, symbol: b.etf.symbol, name: b.etf.name, market: b.etf.market })), matrix, count_matrix, pairs: pairs.sort((a, b) => b.overlap_pct - a.overlap_pct) }
}

export async function computeStaticPortfolioLookthrough(items: PortfolioItemInput[], displayCcy: 'TWD' | 'USD' = 'TWD', excludeCash = false) {
  const manifest = await getManifest()
  const fxRate = Number(manifest?.fx?.rate || 32)
  const hasAmount = items.some((i) => i.input_mode === 'AMOUNT' && i.amount_native > 0)
  const resolved: any[] = []
  for (const item of items) {
    const b = await getStaticBundle(item.etf_id).catch(() => null)
    if (!b) continue
    let val = 0
    if (hasAmount) {
      val = item.currency === displayCcy ? item.amount_native : (item.currency === 'USD' ? item.amount_native * fxRate : item.amount_native / fxRate)
    } else val = Math.max(0, item.weight_pct)
    if (val > 0) resolved.push({ bundle: b, display_value: val })
  }
  const total = resolved.reduce((s, r) => s + r.display_value, 0)
  const agg = new Map<string, any>(), assetSplit = new Map<string, number>(), ccySplit = new Map<string, number>(), secSplit = new Map<string, number>()
  for (const r of resolved) {
    const pw = total > 0 ? r.display_value / total : 0
    const dt = r.bundle.snapshots[0]?.as_of_date
    const rows: any[] = (dt ? r.bundle.holdings_by_date[dt] : []) || []
    const filt = excludeCash ? rows.filter((x: any) => x.holding_type !== 'CASH' && x.holding_type !== 'DERIVATIVE') : rows
    const sumW = filt.reduce((s: number, x: any) => s + Math.max(0, Number(x.weight_pct || 0)), 0)
    const nf = excludeCash && sumW > 0 ? 100 / sumW : 1
    for (const h of filt) {
      const contrib = pw * Math.max(0, Number(h.weight_pct || 0)) * nf
      if (contrib <= 0) continue
      const ck = canonicalizeHoldingKey(h.constituent_key, h.ticker, h.holding_type), ht = h.holding_type || 'OTHER', hc = h.currency || r.bundle.etf.currency
      const sec = h.sector || (ht === 'BOND' ? '固定收益/債券' : ht === 'CASH' ? '現金/約當現金' : '未分類')
      assetSplit.set(ht, (assetSplit.get(ht) || 0) + contrib)
      ccySplit.set(hc, (ccySplit.get(hc) || 0) + contrib)
      secSplit.set(sec, (secSplit.get(sec) || 0) + contrib)
      const cur = agg.get(ck) || { constituent_key: ck, ticker: h.ticker, name: h.name, holding_type: ht, currency: hc, sector: sec, effective_weight_pct: 0, effective_value: 0, sources: [] }
      cur.effective_weight_pct += contrib
      if (hasAmount) cur.effective_value += (contrib / 100) * total
      cur.sources.push({ symbol: r.bundle.etf.symbol, contrib_pct: contrib })
      agg.set(ck, cur)
    }
  }
  const holdings = [...agg.values()].sort((a, b) => b.effective_weight_pct - a.effective_weight_pct)
  return {
    display_currency: displayCcy, has_amount: hasAmount, fx_rate: fxRate, fx_date: manifest?.fx?.rate_date, fx_source: manifest?.fx?.source,
    total_value: hasAmount ? total : 100, total_effective_weight_pct: holdings.reduce((s, h) => s + h.effective_weight_pct, 0),
    holdings: holdings.slice(0, 100),
    asset_class_split: [...assetSplit.entries()].map(([name, w]) => ({ name, weight_pct: Number(w.toFixed(2)) })).sort((a, b) => b.weight_pct - a.weight_pct),
    currency_split: [...ccySplit.entries()].map(([name, w]) => ({ name, weight_pct: Number(w.toFixed(2)) })).sort((a, b) => b.weight_pct - a.weight_pct),
    sector_split: [...secSplit.entries()].map(([name, w]) => ({ name, weight_pct: Number(w.toFixed(2)) })).sort((a, b) => b.weight_pct - a.weight_pct).slice(0, 15),
  }
}

const FOREIGN_ETF_KEYWORDS = [
  '日本', '日經', '東證', '中國', '香港', '恒生', '滬深', '上証', 'A50', '深証',
  '韓國', 'KOSPI', '美國', '標普', 'S&P', 'NASDAQ', '納斯達克', '那斯達克',
  '道瓊', '費城', '北美', '歐洲', '印度', '越南', '澳洲', '全球', '世界',
  '亞太', 'FANG', 'MAG7', 'ARK',
]
const FOREIGN_TICKER_SUFFIXES = [
  ' JP', ' JT', ' HK', ' CH', ' CN', ' KS', ' KR', ' US', ' LN',
  ' GY', ' FP', ' AU', ' SG', ' IN', ' VN', ' SS', ' SZ',
]

function isForeignEquityEtf(name: string, market: string): boolean {
  if (String(market).toUpperCase() === 'US') return true
  const nm = String(name || '').toUpperCase()
  return FOREIGN_ETF_KEYWORDS.some((k) => nm.includes(k.toUpperCase()))
}

function hasForeignTickerSuffix(ticker: string | null | undefined): boolean {
  if (!ticker) return false
  const up = String(ticker).trim().toUpperCase()
  return FOREIGN_TICKER_SUFFIXES.some((s) => up.endsWith(s))
}

function normalizeTwName(name: string): string {
  return (name || '')
    .trim()
    .replace(/\u3000/g, '')
    .replace(/ /g, '')
    .replace(/臺/g, '台')
    .replace(/[*＊]+$/, '')
    .toUpperCase()
}

export async function computeStaticReverseLookup(q: string, targetMarket = 'AUTO') {
  const query = q.trim()
  if (!query) return { query: '', target_market: targetMarket, total: 0, summary: null, matches: [] }
  const tm = (targetMarket || 'AUTO').toUpperCase()
  const qNorm = query.replace(/臺/g, '台').toLowerCase()
  const qNormStrict = normalizeTwName(query)
  const qUp = query.toUpperCase()
  const comboM = query.match(/^(\d{4,6}[A-Z]?)\s*([^\d\s].*)$/)
  const comboTicker = comboM ? comboM[1].toUpperCase() : null
  const isPureDigits = /^\d+$/.test(query)
  const isAlphaTk = /^[A-Za-z][A-Za-z0-9.\-]{0,9}$/.test(query)
  const isLongCode = qUp.length >= 8 && /^[A-Z0-9:-]+$/.test(qUp)

  const [revIdx, sharesMap, manifest] = await Promise.all([
    getReverseIndex(),
    getStockSharesMap(),
    getManifest().catch(() => ({ fx: { rate: 32 } })),
  ])
  const fxRate = Number(manifest?.fx?.rate || 32)

  // Expand TW ticker <-> name using tw_dir embedded in reverse_index.json
  const twDir = revIdx?.tw_dir || {}
  const dirMatches: Array<[string, string]> = []
  const lookupTk = comboTicker || qUp
  if (tm !== 'US') {
    for (const [tk, nm] of Object.entries(twDir)) {
      const nmNormStrict = normalizeTwName(String(nm))
      if (tk.toUpperCase() === lookupTk || nmNormStrict === qNormStrict) {
        dirMatches.push([tk.toUpperCase(), String(nm)])
      }
    }
  }
  const exactTickers = new Set<string>()
  const exactDirNames = new Set<string>()
  const nameTerms = new Set<string>()
  for (const [tk, nm] of dirMatches) {
    exactTickers.add(tk)
    exactDirNames.add(normalizeTwName(nm))
    nameTerms.add(nm.replace(/臺/g, '台').toLowerCase())
  }
  if (comboTicker) exactTickers.add(comboTicker)
  if (/^[A-Za-z0-9.\-]{1,10}$/.test(query)) exactTickers.add(qUp)
  if (!(isPureDigits && dirMatches.length > 0)) nameTerms.add(qNorm)
  const resolvedExactTw = dirMatches.length > 0
  const isPureTickerQuery = /^[A-Za-z0-9.\-]{1,10}$/.test(query) || Boolean(comboTicker)

  const effectiveTm = tm === 'AUTO'
    ? (dirMatches.length > 0 ? 'TW' : (isAlphaTk ? 'ALL' : 'AUTO'))
    : tm

  const matches: any[] = []
  const items = revIdx?.items || []
  for (const it of items) {
    const tickerUp = String(it.tk || '').toUpperCase()
    const ckUp = String(it.ck || '').toUpperCase()
    const isinUp = String(it.ic || '').toUpperCase()
    const nameNorm = String(it.nm || '').replace(/臺/g, '台').toLowerCase()
    const ht = String(it.ht || '')

    let matched = false
    for (const tk of exactTickers) {
      const alpha = /^[A-Za-z][A-Za-z0-9.\-]{0,9}$/.test(tk)
      if (
        tickerUp === tk ||
        ckUp === tk || ckUp === `TW:${tk}` || ckUp === `US:${tk}` ||
        (alpha && (tickerUp.startsWith(`${tk} `) || ckUp.startsWith(`TW:${tk} `) || ckUp.startsWith(`US:${tk} `)))
      ) {
        matched = true
        break
      }
    }
    if (!matched && (isinUp === qUp || ckUp === `BOND:${qUp}` || (isLongCode && isinUp.includes(qUp)))) {
      matched = true
    }
    if (!matched && (!isPureDigits || ht !== 'BOND')) {
      for (const nt of nameTerms) {
        if (nameNorm.includes(nt)) { matched = true; break }
      }
    }
    if (!matched) continue

    // Guard against substring name collisions when querying an exact TW stock (e.g. 1303 南亞 vs 2408 南亞科 / 8046 南亞電路)
    let tkClean = tickerUp ? tickerUp.split(' ')[0] : ''
    if (!tkClean) {
      const mCk = ckUp.match(/^(?:TW|US):(\d{4,6}[A-Z]?)$/)
      if (mCk) tkClean = mCk[1]
    }
    if (resolvedExactTw && ht === 'EQUITY') {
      if (tkClean) {
        if (!exactTickers.has(tkClean)) continue
      } else {
        if (!exactDirNames.has(normalizeTwName(String(it.nm || '')))) continue
      }
    } else if (isPureTickerQuery && exactTickers.size > 0 && ht === 'EQUITY') {
      const matchedIsin = isinUp === qUp || (isLongCode && isinUp.includes(qUp))
      if (tkClean && !exactTickers.has(tkClean) && !matchedIsin) continue
    }

    const isForeignEtf = isForeignEquityEtf(it.enm, it.emk)
    if (ht === 'EQUITY') {
      if (effectiveTm === 'TW') {
        if (hasForeignTickerSuffix(it.tk)) continue
        if (isForeignEtf && nameTerms.size > 0 && ![...nameTerms].some((nt) => !/^\d+$/.test(nt) && nameNorm.includes(nt))) continue
      } else if (effectiveTm === 'US') {
        const isUs = ckUp.startsWith('US:') || tickerUp.endsWith(' US') || String(it.emk).toUpperCase() === 'US'
        if (!isUs) continue
      }
    }

    const ck = String(it.ck)
    const sInfo = sharesMap[ck]
    const closePx = sInfo?.close_price ?? null
    const pxCcy = String(sInfo?.currency || it.ec || 'TWD').toUpperCase()
    const etfCcy = String(it.ec || (it.emk === 'TW' ? 'TWD' : 'USD')).toUpperCase()
    const etfAum = Number(it.aum || 0)
    const exactQty = it.q !== null && it.q !== undefined ? Number(it.q) : null
    const wTo = Number(it.w || 0)
    let effectiveQty = exactQty
    let qtyIsEstimated = false
    if (ht === 'EQUITY' && (!effectiveQty || effectiveQty <= 0) && etfAum > 0 && closePx && closePx > 0 && wTo > 0) {
      let aumInPxCcy = etfAum
      if (etfCcy !== pxCcy) aumInPxCcy = (etfCcy === 'USD' && pxCcy === 'TWD') ? etfAum * fxRate : etfAum / fxRate
      effectiveQty = Math.round(((aumInPxCcy * wTo) / 100) / closePx)
      qtyIsEstimated = true
    }
    let issued = hasForeignTickerSuffix(it.tk) ? null : (sInfo?.issued_shares ?? null)
    if (issued && isForeignEtf && nameTerms.size > 0 && ![...nameTerms].some((nt) => !/^\d+$/.test(nt) && nameNorm.includes(nt))) {
      issued = null
    }
    const pctOfIssued = (effectiveQty !== null && issued && issued > 0) ? Number(((effectiveQty / issued) * 100).toFixed(4)) : null
    const estMv = (effectiveQty !== null && closePx && closePx > 0) ? Number((effectiveQty * closePx).toFixed(2)) : (it.mv ?? null)

    matches.push({
      etf_id: it.eid, etf_symbol: it.sym, etf_name: it.enm, market: it.emk, as_of_date: it.dt, prev_date: it.pdt,
      constituent_key: ck, ticker: it.tk, name: it.nm, holding_type: ht,
      weight_pct: wTo, delta_weight_pct: it.dw ?? null, qty: exactQty, effective_qty: effectiveQty,
      qty_is_estimated: qtyIsEstimated, delta_qty: it.dq ?? null, est_market_value: estMv,
      pct_of_issued: pctOfIssued, issued_shares: issued,
    })
  }
  matches.sort((a, b) => b.weight_pct - a.weight_pct)

  const eqCounts = new Map<string, number>()
  const eqRef = new Map<string, any>()
  for (const m of matches) {
    if (m.holding_type === 'EQUITY') {
      eqCounts.set(m.constituent_key, (eqCounts.get(m.constituent_key) || 0) + 1)
      if (!eqRef.has(m.constituent_key)) eqRef.set(m.constituent_key, m)
    }
  }
  let summary: any = null
  if (eqCounts.size > 0) {
    const primaryKey = [...eqCounts.entries()].sort((a, b) => b[1] - a[1])[0][0]
    const ref = eqRef.get(primaryKey)
    const sInfo = sharesMap[primaryKey]
    const pIssued = hasForeignTickerSuffix(ref.ticker) ? null : (sInfo?.issued_shares ?? ref.issued_shares ?? null)
    const pPrice = sInfo?.close_price ?? null
    const pCcy = sInfo?.currency || (primaryKey.startsWith('TW:') ? 'TWD' : 'USD')
    const seen = new Set<number>()
    let exactCnt = 0, estCnt = 0, missCnt = 0, totExact = 0, totComb = 0, totDelta = 0, hasDelta = false
    for (const m of matches) {
      if (m.constituent_key !== primaryKey || seen.has(m.etf_id)) continue
      seen.add(m.etf_id)
      if (m.qty !== null && m.qty > 0) { exactCnt++; totExact += m.qty; totComb += m.qty }
      else if (m.qty_is_estimated && m.effective_qty !== null) { estCnt++; totComb += m.effective_qty }
      else missCnt++
      if (m.delta_qty !== null && m.delta_qty !== undefined) { totDelta += Number(m.delta_qty); hasDelta = true }
    }
    summary = {
      target_key: primaryKey,
      target_ticker: String(ref.ticker || '').split(' ')[0] || null,
      target_name: ref.name,
      market: primaryKey.startsWith('TW:') ? 'TW' : 'US',
      currency: pCcy,
      multi_target: eqCounts.size > 1,
      distinct_targets: eqCounts.size,
      etf_count: seen.size,
      exact_etf_count: exactCnt,
      estimated_etf_count: estCnt,
      missing_qty_etf_count: missCnt,
      issued_shares: pIssued,
      latest_price: pPrice,
      total_exact_shares: Math.round(totExact),
      total_combined_shares: Math.round(totComb),
      total_delta_shares: hasDelta ? Math.round(totDelta) : null,
      exact_pct_of_issued: pIssued && pIssued > 0 ? Number(((totExact / pIssued) * 100).toFixed(4)) : null,
      combined_pct_of_issued: pIssued && pIssued > 0 ? Number(((totComb / pIssued) * 100).toFixed(4)) : null,
      total_est_market_value: pPrice && pPrice > 0 ? Number((totComb * pPrice).toFixed(2)) : null,
    }
  }
  return { query: q, target_market: effectiveTm, total: matches.length, summary, matches }
}

export function downloadDiffAsCsv(diff: EtfDiffResponse) {
  const headers = ['代號', '名稱', '投資比例(%)', '持有股數/面額', '比例增減(%)', '股數增減', '狀態', '估計買賣金額']
  const lines = [headers.join(',')]
  for (const it of diff.items) {
    lines.push([it.ticker || '', `"${(it.name || '').replace(/"/g, '""')}"`, it.weight_to, it.qty_to ?? '', it.delta_weight_pct, it.delta_qty ?? '', it.status, it.est_flow_native ?? ''].join(','))
  }
  const blob = new Blob(['\uFEFF' + lines.join('\n')], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${diff.etf.symbol}_diff_${diff.to_date || 'latest'}.csv`
  a.click()
  URL.revokeObjectURL(url)
}
