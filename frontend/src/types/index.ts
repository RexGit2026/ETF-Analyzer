export type Market = 'TW' | 'US'
export type AssetClass = 'EQUITY' | 'BOND' | 'MULTI'
export type ColorScheme = 'tw_red_up' | 'us_green_up'
export type ThemeMode = 'dark' | 'light'

export interface EtfItem {
  id: number
  symbol: string
  market: Market
  asset_class: AssetClass
  name: string
  issuer: string
  currency: string
  adapter_key: string
  adapter_config: Record<string, any>
  update_cadence: 'DAILY' | 'MONTHLY'
  is_active: boolean
  track_holdings: boolean
  is_futures_or_leveraged?: boolean
  created_at: string
  latest_date: string | null
  previous_date: string | null
  latest_metrics_date?: string | null
  snapshot_count: number
  total_holdings: number | null
  source_name: string | null
  latest_aum_native: number | null
  latest_nav: number | null
  latest_shares_outstanding: number | null
  latest_unit_change: number | null
  latest_premium_discount_pct: number | null
  latest_daily_flow_native: number | null
  metrics_count: number
}

export interface DiffItem {
  constituent_key: string
  holding_type: 'EQUITY' | 'BOND' | 'CASH' | 'DERIVATIVE' | 'OTHER'
  ticker: string | null
  isin_or_cusip: string | null
  name: string
  currency: string
  sector: string | null
  country: string | null
  coupon_rate: number | null
  maturity_date: string | null
  credit_rating: string | null
  status: string
  weight_from: number
  weight_to: number
  delta_weight_pct: number
  qty_from: number | null
  qty_to: number | null
  delta_qty: number | null
  delta_qty_pct: number | null
  shares_from: number | null
  shares_to: number | null
  par_value_from: number | null
  par_value_to: number | null
  market_value_from: number | null
  market_value_to: number | null
  basket_ratio_from: number | null
  basket_ratio_to: number | null
  basket_delta_pct: number | null
  est_flow_native: number | null
  est_flow_twd: number | null
}

export interface EtfDiffResponse {
  etf: EtfItem
  from_date: string | null
  to_date: string | null
  available_dates: string[]
  has_comparison: boolean
  has_three_factor: boolean
  shares_outstanding_from: number | null
  shares_outstanding_to: number | null
  etf_unit_delta_pct: number | null
  summary: {
    total_items: number
    new_count: number
    removed_count: number
    increased_count: number
    decreased_count: number
    flow_driven_count: number
    price_drift_count: number
    unchanged_count: number
    cr10_to: number
    cr10_from: number
    hhi_to: number
    hhi_from: number
  }
  items: DiffItem[]
}

export interface AumAttributionResponse {
  etf: EtfItem
  has_data: boolean
  available_dates: string[]
  message?: string
  latest_metric: any
  summary: {
    from_date: string
    to_date: string
    data_points: number
    currency: string
    aum_start: number
    aum_end: number
    total_change_native: number
    price_contrib_native: number
    flow_contrib_native: number
    total_change_twd: number
    price_contrib_twd: number
    flow_contrib_twd: number
    total_growth_pct: number
    price_contrib_pct: number
    flow_contrib_pct: number
    price_driver_share_pct: number
    flow_driver_share_pct: number
    shares_start: number
    shares_end: number
    unit_delta: number
    unit_delta_pct: number
    nav_start: number
    nav_end: number
    nav_delta_pct: number
    residual: number
    behavior_tag: string
  } | null
  waterfall: Array<{ label: string; value: number; kind: 'total' | 'price' | 'flow' }>
  series: Array<{
    as_of_date: string
    nav: number
    market_price: number | null
    shares_outstanding: number
    aum_native: number
    premium_discount_pct: number | null
    daily_aum_change?: number
    daily_flow_contrib?: number
    daily_price_contrib?: number
    cum_flow_contrib?: number
    cum_price_contrib?: number
    cum_total_change?: number
  }>
}

export interface SyncStatus {
  running: boolean
  started_at: string | null
  finished_at: string | null
  current_symbol: string | null
  completed: number
  total: number
  results: Array<{ symbol: string; status: string; as_of_date?: string; source?: string; rows?: number; error?: string }>
  last_error: string | null
}

export interface PortfolioItemInput {
  etf_id: number
  input_mode: 'WEIGHT' | 'AMOUNT'
  weight_pct: number
  amount_native: number
  currency: string
}

export interface AlertRule {
  id: number
  name: string
  etf_id: number | null
  etf_symbol?: string | null
  etf_name?: string | null
  trigger_new_entry: boolean
  trigger_removed: boolean
  weight_delta_threshold_pct: number
  shares_delta_threshold_pct: number
  is_enabled: boolean
}

export interface AlertEvent {
  id: number
  etf_id: number
  etf_symbol: string
  etf_name: string
  from_date: string
  to_date: string
  constituent_key: string
  constituent_name: string
  event_type: string
  weight_delta: number | null
  shares_delta_pct: number | null
  message: string
  is_read: boolean
  created_at: string
}

export interface WatchlistEntry {
  symbol: string
  market: Market
  name: string
  category: string
  note: string
}

export interface WatchlistGroup {
  id: string
  name: string
  market: 'TW' | 'US' | 'MIX'
  description: string
  is_preset: boolean
  items: WatchlistEntry[]
}

export interface ChipRow {
  date: string
  open: number
  high: number
  low: number
  close: number
  nav: number | null
  premium_discount_pct: number | null
  prev_close: number | null
  change: number
  change_pct: number
  volume: number
  amount_yi: number | null
  ma5: number | null
  ma10: number | null
  ma20: number | null
  ma60: number | null
  ma120: number | null
  ma240: number | null
  vol_ma5: number | null
  vol_ma20: number | null
  foreign_buy: number | null
  foreign_sell: number | null
  foreign_net: number | null
  foreign_cum: number | null
  creation_buy: number | null
  creation_sell: number | null
  creation_net: number | null
  creation_cum: number | null
  issued_lots: number | null
  dealer_buy: number | null
  dealer_sell: number | null
  dealer_net: number | null
  dealer_cum: number | null
  dealer_self_buy: number | null
  dealer_self_sell: number | null
  dealer_self_net: number | null
  dealer_self_cum: number | null
  dealer_hedge_buy: number | null
  dealer_hedge_sell: number | null
  dealer_hedge_net: number | null
  dealer_hedge_cum: number | null
  margin_buy: number | null
  margin_sell: number | null
  margin_net: number | null
  margin_cum: number | null
  margin_balance: number | null
  short_buy: number | null
  short_sell: number | null
  short_net: number | null
  short_balance: number | null
  sbl_balance: number | null
  sbl_balance_chg: number | null
  sbl_short_balance: number | null
  sbl_short_chg: number | null
  sbl_ratio_pct: number | null
  [key: string]: string | number | null
}

export interface ChipPeriodDef {
  key: string
  label: string
  days: number | null
}

export interface ChipTable1Row {
  id: string
  label: string
  values: Record<string, { lots: number | null; pct_vol: number | null; est_yi: number | null }>
  streak: string
  latest_balance_lots: number | null
  latest_balance_yi: number | null
  is_score?: boolean
  is_subrow?: boolean
}

export interface ChipTable2Row {
  id: string
  label: string
  fmt: 'price' | 'pct'
  values: Record<string, number | null>
}

export interface ChipSummary {
  periods: ChipPeriodDef[]
  table1: ChipTable1Row[]
  table2: ChipTable2Row[]
  latest_close: number | null
  latest_sbl_ratio_pct: number | null
  score_weights_note: string
  custom_range_label: string
}

export interface ChipPayload {
  status: string
  etf_id: number
  target: string
  name: string
  market: Market
  asset_class: AssetClass
  primary_unit: 'lots' | 'shares'
  start_date: string
  end_date: string
  rows: ChipRow[]
  summary: ChipSummary
  frvp: any
  sources_meta: {
    token_tier: string
    missing_official_dates: number
    price: string
    nav?: string
    insti: string
    creation: string
    margin: string
    sbl: string
    coverage: Record<string, number>
    updated_at: string
  }
}

export interface BenchmarkMeta {
  code: string
  name: string
  yf: string
}

export interface PerformanceRow {
  etf_id: number
  symbol: string
  name: string
  issuer: string
  market: Market
  asset_class: AssetClass
  latest_aum_native: number | null
  has_data: boolean
  latest_date: string | null
  latest_close: number | null
  first_date: string | null
  r_1m: number | null
  r_3m: number | null
  r_6m: number | null
  r_ytd: number | null
  r_1y: number | null
  r_2y: number | null
  r_3y: number | null
  r_5y: number | null
}

export interface PerformanceTableResponse {
  scope: string
  cached_count: number
  total_active_count: number
  benchmarks: BenchmarkMeta[]
  rows: PerformanceRow[]
  generated_at: string
}

export interface RelativePerfSeries {
  code: string
  name: string
  kind: 'benchmark' | 'etf'
  start_date: string
  end_date: string
  start_close: number
  end_close: number
  total_return_pct: number
  max_drawdown_pct: number
  volatility_pct: number | null
  values: Array<number | null>
}

export interface RelativePerfResponse {
  period: string
  start_date: string
  end_date: string
  dates: string[]
  benchmarks: BenchmarkMeta[]
  series: RelativePerfSeries[]
}
