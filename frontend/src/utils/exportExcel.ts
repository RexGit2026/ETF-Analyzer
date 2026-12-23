import * as XLSX from 'xlsx'
import type { EtfItem } from '../types'

function sanitizeFilename(name: string): string {
  return (name || '全部清單').replace(/[\\/:*?"<>|\s]+/g, '_').trim() || '全部清單'
}

function autoFitCols(ws: XLSX.WorkSheet, rows: any[][], minW = 10, maxW = 40) {
  if (!rows.length) return
  const colCount = rows[0].length
  ws['!cols'] = Array.from({ length: colCount }, (_, ci) => {
    let maxLen = minW
    for (let ri = 0; ri < Math.min(rows.length, 200); ri++) {
      const s = String(rows[ri][ci] ?? '')
      let w = 0
      for (let k = 0; k < s.length; k++) w += s.charCodeAt(k) > 127 ? 2 : 1
      if (w + 2 > maxLen) maxLen = w + 2
    }
    return { wch: Math.min(maxLen, maxW) }
  })
}

export function downloadDashboardXlsxClient(
  items: EtfItem[],
  noteMap: Map<string, string>,
  groupName = '全部清單',
) {
  const headers = [
    '代號', '名稱', '群組備註', '市場', '資產類型', '期貨/槓反', '發行商', '幣別',
    '最新規模(原幣)', '最新規模(億元)', '淨值(NAV)', '折溢價(%)', '單日申贖流向(原幣)',
    '成分檔數', '最新持股日期', '快照期數', '資料來源', '規模更新日',
  ]
  const aoa: any[][] = [headers]
  for (const e of items) {
    const aum = e.latest_aum_native
    const aumYi = typeof aum === 'number' ? Number((aum / 1e8).toFixed(2)) : null
    const pd = typeof e.latest_premium_discount_pct === 'number' ? Number(e.latest_premium_discount_pct.toFixed(2)) : null
    aoa.push([
      String(e.symbol || ''),
      e.name || '',
      noteMap.get(String(e.symbol || '').toUpperCase()) || '',
      e.market || '',
      e.asset_class === 'BOND' ? '債券型' : (e.asset_class === 'MULTI' ? '多重資產' : '股票型'),
      e.is_futures_or_leveraged ? '是' : '',
      e.issuer || '',
      e.currency || '',
      typeof aum === 'number' ? aum : null,
      aumYi,
      typeof e.latest_nav === 'number' ? e.latest_nav : null,
      pd !== null ? pd / 100 : null,
      typeof e.latest_daily_flow_native === 'number' ? e.latest_daily_flow_native : null,
      typeof e.total_holdings === 'number' ? e.total_holdings : null,
      e.latest_date || '',
      e.snapshot_count ?? 0,
      e.source_name || '',
      e.latest_metrics_date || '',
    ])
  }
  const ws = XLSX.utils.aoa_to_sheet(aoa)
  // Force ticker column strictly to text so '0050' preserves leading zero
  for (let r = 1; r < aoa.length; r++) {
    const ref = XLSX.utils.encode_cell({ r, c: 0 })
    if (ws[ref]) {
      ws[ref].t = 's'
      ws[ref].z = '@'
    }
    const pdRef = XLSX.utils.encode_cell({ r, c: 11 })
    if (ws[pdRef] && typeof ws[pdRef].v === 'number') ws[pdRef].z = '0.00%'
    const aumRef = XLSX.utils.encode_cell({ r, c: 8 })
    if (ws[aumRef] && typeof ws[aumRef].v === 'number') ws[aumRef].z = '#,##0'
    const flowRef = XLSX.utils.encode_cell({ r, c: 12 })
    if (ws[flowRef] && typeof ws[flowRef].v === 'number') ws[flowRef].z = '#,##0'
  }
  autoFitCols(ws, aoa)
  ws['!autofilter'] = { ref: ws['!ref'] || 'A1:R1' }
  const wb = XLSX.utils.book_new()
  XLSX.utils.book_append_sheet(wb, ws, 'ETF總覽清單')
  const dt = new Date().toISOString().slice(0, 10)
  XLSX.writeFile(wb, `ETF總覽_${sanitizeFilename(groupName)}_${dt}.xlsx`)
}

export function downloadReverseLookupXlsxClient(lookupRes: any) {
  const wb = XLSX.utils.book_new()
  const s = lookupRes?.summary
  if (s) {
    const sumAoa: any[][] = [
      ['項目', '數值'],
      ['查詢關鍵字', lookupRes.query || ''],
      ['主標的代號', s.target_ticker || ''],
      ['主標的名', s.target_name || ''],
      ['持有 ETF 總檔數', s.etf_count ?? 0],
      ['精確揭露股數 ETF 檔數', s.exact_etf_count ?? 0],
      ['權重反推估算 ETF 檔數', s.estimated_etf_count ?? 0],
      ['精確合計股數', s.total_exact_shares ?? 0],
      ['精確＋估算合計股數', s.total_combined_shares ?? 0],
      ['已發行總股數', s.issued_shares ?? ''],
      ['精確占比(%)', s.exact_pct_of_issued ?? ''],
      ['含估算總占比(%)', s.combined_pct_of_issued ?? ''],
      ['最新收盤價', s.latest_price ?? ''],
      ['合計估計市值', s.total_est_market_value ?? ''],
      ['單期淨增減股數', s.total_delta_shares ?? ''],
    ]
    const wsSum = XLSX.utils.aoa_to_sheet(sumAoa)
    autoFitCols(wsSum, sumAoa)
    XLSX.utils.book_append_sheet(wb, wsSum, '籌碼彙總')
  }

  const headers = [
    'ETF 代號', 'ETF 名稱', '市場', '成分代號', '成分名稱', '類型',
    '最新權重(%)', '權重Δ(%)', '持有數量', '估算?', '數量增減', '占發行股數(%)', '估計市值', '基準日',
  ]
  const aoa: any[][] = [headers]
  for (const m of lookupRes?.matches || []) {
    const effQty = m.effective_qty ?? m.qty ?? null
    aoa.push([
      String(m.etf_symbol || ''),
      m.etf_name || '',
      m.market || '',
      String(m.ticker || ''),
      m.name || '',
      m.holding_type || '',
      m.weight_pct ?? null,
      m.delta_weight_pct ?? null,
      effQty,
      m.qty_is_estimated ? '估' : '',
      m.delta_qty ?? null,
      m.pct_of_issued ?? null,
      m.est_market_value ?? null,
      m.as_of_date || '',
    ])
  }
  const ws = XLSX.utils.aoa_to_sheet(aoa)
  for (let r = 1; r < aoa.length; r++) {
    const c0 = XLSX.utils.encode_cell({ r, c: 0 })
    if (ws[c0]) { ws[c0].t = 's'; ws[c0].z = '@' }
    const c3 = XLSX.utils.encode_cell({ r, c: 3 })
    if (ws[c3]) { ws[c3].t = 's'; ws[c3].z = '@' }
  }
  autoFitCols(ws, aoa)
  ws['!autofilter'] = { ref: ws['!ref'] || 'A1:N1' }
  XLSX.utils.book_append_sheet(wb, ws, 'ETF持股明細')
  const dt = new Date().toISOString().slice(0, 10)
  XLSX.writeFile(wb, `個股反查_${sanitizeFilename(lookupRes?.query || 'export')}_${dt}.xlsx`)
}

export function downloadPortfolioXlsxClient(result: any, portfolioName = 'default') {
  const wb = XLSX.utils.book_new()
  const ccy = result?.display_currency || 'TWD'

  const h1 = ['ETF 代號', '名稱', '市場', '幣別', '組合權重%', `換算金額(${ccy})`, '最新持股日']
  const aoa1: any[][] = [h1]
  for (const a of result?.allocations || []) {
    aoa1.push([String(a.symbol || ''), a.name || '', a.market || '', a.etf_currency || '', a.portfolio_weight_pct ?? null, a.display_value ?? null, a.as_of_date || ''])
  }
  const ws1 = XLSX.utils.aoa_to_sheet(aoa1)
  autoFitCols(ws1, aoa1)
  XLSX.utils.book_append_sheet(wb, ws1, '投資組合配置')

  const h2 = ['識別鍵', '代號', '名稱', '類型', '幣別', '產業', '真實總權重%', `真實金額(${ccy})`, '來源 ETF']
  const aoa2: any[][] = [h2]
  for (const h of result?.holdings || []) {
    const srcs = (h.sources || []).map((s: any) => `${s.symbol}(${Number(s.contrib_pct).toFixed(2)}%)`).join(', ')
    aoa2.push([h.constituent_key || '', String(h.ticker || ''), h.name || '', h.holding_type || '', h.currency || '', h.sector || '', h.effective_weight_pct ?? null, h.effective_value ?? null, srcs])
  }
  const ws2 = XLSX.utils.aoa_to_sheet(aoa2)
  autoFitCols(ws2, aoa2)
  XLSX.utils.book_append_sheet(wb, ws2, '穿透個股總曝險')

  const h3 = ['維度', '類別', '權重%']
  const aoa3: any[][] = [h3]
  for (const x of result?.asset_class_split || []) aoa3.push(['資產類別', x.name, x.weight_pct])
  for (const x of result?.currency_split || []) aoa3.push(['幣別', x.name, x.weight_pct])
  for (const x of result?.sector_split || []) aoa3.push(['產業', x.name, x.weight_pct])
  const ws3 = XLSX.utils.aoa_to_sheet(aoa3)
  autoFitCols(ws3, aoa3)
  XLSX.utils.book_append_sheet(wb, ws3, '資產與產業分布')

  XLSX.writeFile(wb, `投資組合透視_${sanitizeFilename(portfolioName)}_${new Date().toISOString().slice(0, 10)}.xlsx`)
}
