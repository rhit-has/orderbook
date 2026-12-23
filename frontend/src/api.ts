export type Side = 'buy' | 'sell'
export type Level = [number,number]
export interface Order {
  filled: number
  id: number; time: number; side: Side; price: number; quantity: number; remaining: number
  status: 'open' | 'filled' | 'partial' | 'canceled'
}
export interface Candle {
  time: number; open: number; high: number; low: number; close: number; volume: number
}
export interface Market {
  symbol: string; time: number; version: number; running: boolean
  last: number; open: number; high: number; low: number; volume: number
  bids: Level[]; asks: Level[]; candles: Candle[]; orders: Order[]
  trades: { time: number; price: number; quantity: number; side: Side; buy_id: number; sell_id: number }[]
}

export interface RunInfo { id: string; label: string; kind: string; start: string; end: string }
export interface Metrics { cagr: number; volatility: number | null; sharpe: number | null; max_drawdown: number }
export interface Session {
  date: string; equity: number; rules: number; drawdown: number; gross: number | null; turnover: number | null
}
export interface Decision {
  date: string
  symbol: string; signal: number | null; weight: number | null; shares: number | null; order: number | null
  p_high_vol: number | null; p_trend: number | null; pred_return: number | null; risk_scale: number | null
}
export interface Run extends RunInfo {
  series: Session[]; metrics: Metrics; baseline: Metrics; decisions: Decision[]
}

export async function api<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const res = await fetch('/api' + path, {
    method, signal, headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    const problem = await res.json().catch(() => null)
    const detail = problem?.detail
    throw new Error(typeof detail === 'string' ? detail : detail?.[0]?.msg || 'Request failed (' + res.status + ')')
  }
  return res.json()
}

const numberFormat = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })
export const num = (x: number) => numberFormat.format(x)
export const price = (cents: number) => (cents / 100).toFixed(2)
export const money = (value: number) => value.toLocaleString('en-US', {style:'currency', currency:'USD'})
export const percent = (value: number | null, digits = 2) => value == null ? '—' : (value * 100).toFixed(digits) + '%'
export const time = (t: number, seconds = true) => new Date(t * 1000).toISOString().slice(11, seconds ? 19 : 16)
export const dateLabel = (date: string) => new Date(date + 'T00:00:00Z').toLocaleDateString('en-US', {
  month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC',
})
export const tone = (x: number) => x > 0 ? 'green' : x < 0 ? 'red' : ''
