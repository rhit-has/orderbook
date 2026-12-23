import { useEffect, useState } from 'react'
import { CandlestickChart, ChartSpline, Maximize2, Minimize2 } from 'lucide-react'
import { useSize } from './common'
import { num, price, time, type Market, type Level } from './api'

export function PriceChart({ data, interval, change }: { data: Market; interval:number; change:(i:number)=>void }) {
  const [line, setLine] = useState(false)
  const [wide, setWide] = useState(false)
  const [pointer, point] = useState<number | null>(null)
  const { ref, w, h } = useSize()
  useEffect(() => {
    if (!wide) return
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') setWide(false) }
    document.addEventListener('keydown',key)
    return () => document.removeEventListener('keydown', key)
  }, [wide])
  const bars = data.candles
  const n = bars.length
  const min = Math.min(...bars.map(v=>v.low))
  const max = Math.max(...bars.map(v=>v.high))
  const volume = Math.max(1,...bars.map(v=>v.volume))
  const high = max + Math.max(1,(max-min)*.06)
  const low = min - Math.max(1,(max-min)*.06)
  const width = Math.max(2,w-72)
  const step = (width-15)/(n+1)
  const base = h-30
  const floor = h*.71
  const x = (i:number) => 10 + (i+.5)*step
  const y = (v:number) => 9 + (high-v)/(high-low)*(floor-9)
  const vheight = (v:number) => (v/volume)*h*.15
  const tickCount = Math.max(2,Math.min(7,Math.floor(width/88)))
  const labels = Array.from({length:tickCount},(_,i)=>Math.round((i+.5)*(n-1)/tickCount))
  const index = pointer === null ? n-1 : Math.max(0,Math.min(n-1,Math.floor((pointer-10)/step)))
  const bar = bars[index]
  const current = bars.at(-1)!
  const outline = bars.map((v,i)=>x(i)+','+y(v.close)).join(' ')
  const lastColor = current.close>=current.open ? 'var(--buy)' : 'var(--sell)'
  return <section className={'panel price-panel'+(wide?' wide':'')} aria-label="Price chart">
    <div className="panel-head">
      <h2>Price chart</h2>
      <div className="row chart-actions">
        <div className="row timeframes">{[1,5,15,60].map(i=>
          <button aria-pressed={interval===i} key={i} onClick={()=>change(i)}>{i===60?'1h':i+'m'}</button>)}</div>
        <i className="divider"/>
        <button className="icon" aria-label="Candlestick chart" aria-pressed={!line} onClick={()=>setLine(false)}><CandlestickChart/></button>
        <button className="icon" aria-label="Line chart" aria-pressed={line} onClick={()=>setLine(true)}><ChartSpline/></button>
        <i className="divider"/>
        <button className="icon" aria-label={wide?'Exit expanded view':'Expand chart'} onClick={()=>setWide(!wide)}>{wide?<Minimize2/>:<Maximize2/>}</button>
      </div>
    </div>
    <div className={'ohlc row mono '+(bar.close>=bar.open?'green':'red')}>
      {Object.entries({O:bar.open,H:bar.high,L:bar.low,C:bar.close}).map(([label,value])=>
        <span key={label}><b>{label}</b>{price(value)}</span>)}
      <span><b>Vol</b>{num(bar.volume)}</span>
    </div>
    <div className="plot" ref={ref} onPointerMove={e=>point(e.clientX-e.currentTarget.getBoundingClientRect().left)}
      onPointerLeave={()=>point(null)}>
      {w>0 && h>0 && <svg width={w} height={h} role="img" aria-label={'Simulated '+interval+' minute price and volume'}>
        <defs><linearGradient id="price-fill" x1="0" x2="0" y1="0" y2="1"><stop stopColor="var(--buy)" stopOpacity=".28"/><stop offset="1" stopColor="var(--buy)" stopOpacity="0"/></linearGradient></defs>
        {Array.from({length:6},(_,i)=>Math.round(low+(high-low)*i/5)).map((v,i)=><g key={i}>
          <path className="gridline" d={'M0 '+y(v)+'h'+width}/>
          {Math.abs(y(v)-y(current.close))>20&&<text x={w-10} y={y(v)+4} textAnchor="end">{price(v)}</text>}
        </g>)}
        {labels.map(i=><g key={i}>
          <path className="gridline" d={'M'+x(i)+' 0V'+base}/>
          <text x={x(i)} y={h-9} textAnchor="middle">{time(bars[i].time,false)}</text>
        </g>)}
        <path className="gridline" d={'M0 '+base+'h'+width+'V0'}/>
        {bars.map((v,i)=>{
          const color = v.close>=v.open?'var(--buy)':'var(--sell)'
          const size = Math.max(1,step*.71)
          return <g key={v.time} fill={color}>
            {!line && <>
              <line x1={x(i)} y1={y(v.low)} x2={x(i)} y2={y(v.high)} stroke={color} strokeWidth={1.15}/>
              <rect x={x(i)-size/2} y={y(Math.max(v.close,v.open))} width={size} height={Math.max(1.4,Math.abs(y(v.open)-y(v.close)))}/>
            </>}
            <rect x={x(i)-size/2} y={base-vheight(v.volume)} width={size} height={vheight(v.volume)} opacity=".49"/>
          </g>
        })}
        {line && <>
          <polygon points={x(0)+','+floor+' '+outline+' '+x(n-1)+','+floor} fill="url(#price-fill)"/>
          <polyline points={outline} fill="none" stroke="var(--buy)" strokeWidth="2.2" strokeLinejoin="round"/>
        </>}
        <path stroke={lastColor} strokeDasharray="4 4" opacity=".8" d={'M0 '+y(current.close)+'h'+width}/>
        <rect x={width} y={y(current.close)-11} width="67" height="22" rx="4" fill={lastColor}/>
        <text x={width+33.5} y={y(current.close)+4} textAnchor="middle" className="price-label">{price(current.close)}</text>
        {pointer!==null && <g>
          <path d={'M'+x(index)+' 0V'+base} stroke="#a2b2c4" strokeDasharray="4 3"/>
          <circle cx={x(index)} cy={y(bar.close)} r="4" stroke="#15202b" fill="white"/>
          <rect x={Math.max(0,x(index)-31)} y={base+2} width="62" height="25" rx="3" fill="#445061"/>
          <text x={Math.max(31,x(index))} y={h-10} textAnchor="middle" style={{fill:'white'}}>{time(bar.time,false)}</text>
        </g>}
      </svg>}
    </div>
  </section>
}

function accumulate(levels: Level[]) {
  let total = 0
  return levels.slice(0,18).map(([px,size])=>({px, total:total+=size}))
}

export function Depth({data, pick}:{data:Market; pick:(px:number)=>void}) {
  const {ref,w,h} = useSize()
  const [selected,setSelected] = useState<number | null>(null)
  const bid=accumulate(data.bids), ask=accumulate(data.asks)
  const b=bid.at(-1)?.total??0, a=ask.at(-1)?.total??0
  const ratio=Math.round(100*b/(a+b||1))
  const base=h-29, count=Math.max(bid.length,ask.length,1)
  const gap=(w-10)/(count*2)
  const y=(v:number)=>base-v/Math.max(a,b,1)*(base-19)
  const x=(i:number,side:number)=>w/2+side*(i+.5)*gap
  const picked=selected==null?null:(selected<w/2?bid:ask)[Math.floor(Math.abs(w/2-selected)/gap)]
  return <section className="panel depth-panel">
    <div className="panel-head"><h2>Market depth</h2><span className="subtle">{count} levels</span></div>
    <div className="ratio"><span className="green">Bids {ratio}%</span><span className="red">Asks {100-ratio}%</span></div>
    <div className="bar"><i style={{width:ratio+'%'}}/></div>
    <div ref={ref} className="plot depth" onPointerMove={e=>setSelected(e.clientX-e.currentTarget.getBoundingClientRect().left)}
      onPointerLeave={()=>setSelected(null)} onClick={()=>picked&&pick(picked.px)}>
      {w>0&&h>30&&<svg width={w} height={h} role="img" aria-label="Cumulative bid and ask depth by price level">
        {[.25,.5,.75,1].map(v=><path key={v} className="gridline" d={'M0 '+(base*v)+'H'+w}/>)}
        {[bid,ask].map((levels,idx)=>{
          if (!levels.length) return null
          const dir=idx===0?-1:1, color=idx===0?'var(--buy)':'var(--sell)'
          let path='M'+(w/2+dir*3)+' '+base
          levels.forEach((v,i)=>{path+='H'+x(i,dir)+'V'+y(v.total)})
          return <g key={idx}>
            <path fill={color} opacity=".16" d={path+'V'+base+'Z'}/>
            <path fill="none" stroke={color} strokeWidth="2" d={path}/>
            <text x={idx?w-3:3} y={h-7} textAnchor={idx?'end':'start'}>{price(levels.at(-1)!.px)}</text>
          </g>
        })}
        <text x={w/2} y={h-7} textAnchor="middle">{price(data.last)}</text>
      </svg>}
      {picked&&<div className="depth-tip">{price(picked.px)} USD · {num(picked.total)} shares</div>}
    </div>
  </section>
}
