import { useEffect, useState } from 'react'
import { ChevronDown, ChevronLeft, ChevronRight, FolderOpen, RefreshCw } from 'lucide-react'
import { api, dateLabel, money, num, percent, tone, type Run, type RunInfo, type Metrics } from './api'
import { useSize } from './common'

const stats: [keyof Metrics,string][]=[
  ['cagr','Annual growth'],['sharpe','Sharpe ratio'],['volatility','Annual volatility'],['max_drawdown','Max drawdown'],
]
const metric=(key:keyof Metrics,n:number|null)=>key==='sharpe'?n?.toFixed(2)??'—':percent(n)

function History({run,index,select}:{run:Run;index:number;select:(i:number)=>void}){
  const {ref,w,h}=useSize()
  const [drawdown,toggle]=useState(false)
  const [hover,preview]=useState<number|null>(null)
  const s=run.series, last=s.length-1
  const i=Math.min(hover??index,last)
  const day=s[i]
  const values=drawdown?s.map(d=>-d.drawdown):s.map(d=>d.equity)
  const rules=s.map(d=>d.rules)
  const max=drawdown?0:Math.max(...values,...rules)
  const min=drawdown?Math.min(-.01,...values):Math.min(max-1,...values,...rules)
  const range=max-min||1
  const width=Math.max(w-78,1)
  const x=(n:number)=>12+width*n/(last||1)
  const y=(v:number)=>14+(max-v)/range*(h-50)
  const at=(target:HTMLElement,clientX:number)=>Math.max(0,Math.min(last,Math.round((clientX-target.getBoundingClientRect().left-12)*last/width)))
  const line=(data:number[])=>data.map((v,j)=>x(j)+','+y(v)).join(' ')
  const ticks=Math.max(2,Math.min(8,Math.floor(width/100)))
  const color=drawdown?'var(--sell)':'var(--buy)'
  return <section className="panel history">
    <div className="panel-head">
      <h2>Performance</h2>
      <div className="timeframes row">
        <button aria-pressed={!drawdown} onClick={()=>toggle(false)}>Equity</button>
        <button aria-pressed={drawdown} onClick={()=>toggle(true)}>Drawdown</button>
      </div>
    </div>
    <div className="legend row">
      <b>{dateLabel(day.date)}</b>
      <span style={{color}}>Full strategy <strong className="mono">{drawdown?percent(-day.drawdown):money(day.equity)}</strong></span>
      {!drawdown&&<span className="baseline">Rules only <strong className="mono">{money(day.rules)}</strong></span>}
    </div>
    <div ref={ref} className="plot" onPointerMove={e=>preview(at(e.currentTarget,e.clientX))}
      onPointerLeave={()=>preview(null)} onClick={e=>select(at(e.currentTarget,e.clientX))}>
      {w>0&&h>50&&<svg width={w} height={h} role="img" aria-label={drawdown?'Drawdown by session':'Strategy and rules-only equity by session'}>
        {Array.from({length:5},(_,j)=>max-j*range/4).map((v,j)=><g key={j}>
          <path className="gridline" d={'M12 '+y(v)+'h'+width}/>
          <text textAnchor="end" x={w-5} y={y(v)+4}>{drawdown?percent(v,1):'$'+(range>=4000?num(v/1000)+'k':v.toFixed(range<4?2:0))}</text>
        </g>)}
        {Array.from({length:ticks},(_,j)=>Math.round((j+.5)*last/ticks)).map((n,j)=>
          <text key={j} x={x(n)} y={h-10} textAnchor="middle">{s[n].date.slice(0,7)}</text>)}
        {!drawdown&&<polyline points={line(rules)} fill="none" stroke="var(--blue)" strokeWidth="1.6"/>}
        <polyline points={line(values)} fill="none" stroke={color} strokeWidth="1.8" strokeLinejoin="round"/>
        <path d={'M'+x(index)+' 6V'+(h-29)} stroke="#92a3b8" strokeDasharray="4 3"/>
        <circle cx={x(index)} cy={y(values[index])} r="4.5" fill={color} stroke="white"/>
        {hover!=null&&<circle cx={x(i)} cy={y(values[i])} r="4" fill="white"/>}
      </svg>}
    </div>
    <div className="scrub row">
      <button className="icon quiet" disabled={!index} aria-label="Previous session" onClick={()=>select(index-1)}><ChevronLeft/></button>
      <input type="range" aria-label="Trading session" aria-valuetext={s[index].date} min="0" max={last}
        value={index} onChange={e=>select(+e.target.value)}/>
      <button className="icon quiet" disabled={index===last} aria-label="Next session" onClick={()=>select(index+1)}><ChevronRight/></button>
      <button className="link" onClick={()=>select(last)}>Latest</button>
    </div>
  </section>
}

function Report({id}:{id:string}){
  const [run,load]=useState<Run|null>(null)
  const [date,select]=useState('')
  const [error,fail]=useState('')
  useEffect(()=>{
    const ctl=new AbortController()
    const timer=setTimeout(()=>{
      api<Run>('/research/'+encodeURIComponent(id)+(date?'?date='+date:''),'GET',undefined,ctl.signal)
        .then(data=>{if(!ctl.signal.aborted){load(data);fail('')}})
        .catch(e=>{if(!ctl.signal.aborted)fail(e.message)})
    },date?130:0)
    return ()=>{clearTimeout(timer);ctl.abort()}
  },[id,date])
  if(error)return <div className="offline" role="alert">{error} Refresh the list of saved runs.</div>
  if(!run)return <div className="empty">Loading research…</div>
  const current=date?run.series.findIndex(s=>s.date===date):run.series.length-1
  if(current<0)return <div role="alert">This run changed. Refresh to load the new sessions.</div>
  const day=run.series[current]
  return <>
    <div className="range-label">{dateLabel(run.start)} – {dateLabel(run.end)} · {num(run.series.length)} sessions</div>
    <div className="metrics">
      {stats.map(([key,label])=><section className="panel" key={key}>
        <small>{label}</small>
        <strong className="mono">{metric(key,run.metrics[key])}</strong>
        <small>Rules only <span className="mono baseline">{metric(key,run.baseline[key])}</span></small>
      </section>)}
    </div>
    <History run={run} index={current} select={i=>select(run.series[i].date)}/>
    <section className="panel decisions">
      <div className="panel-head"><h2>Decisions · {dateLabel(day.date)}</h2>
        <small>Gross exposure {percent(day.gross)} · Turnover {percent(day.turnover)}</small></div>
      <div className="table-scroll">
        {run.decisions.length&&run.decisions[0].date===day.date?<table>
          <thead><tr><th>Symbol</th><th>Signal</th><th>High vol. prob.</th><th>Trend prob.</th><th>Predicted return</th>
            <th>Risk scale</th><th>Weight</th><th>Shares</th><th>Order</th></tr></thead>
          <tbody>{run.decisions.map(d=><tr key={d.symbol}>
            <td>{d.symbol}</td><td>{d.signal?.toFixed(2)??'—'}</td><td>{percent(d.p_high_vol)}</td>
            <td>{percent(d.p_trend)}</td><td>{percent(d.pred_return)}</td><td>{d.risk_scale?.toFixed(2)??'—'}</td>
            <td>{percent(d.weight)}</td><td>{d.shares==null?'—':num(d.shares)}</td>
            <td className={tone(d.order??0)}>{d.order==null?'—':(d.order>0?'+':'')+num(d.order)}</td>
          </tr>)}</tbody>
        </table>:<div className="empty">{run.decisions.length?'Loading decisions…':'No decisions recorded for this session.'}</div>}
      </div>
    </section>
  </>
}

export function Research(){
  const [runs,setRuns]=useState<RunInfo[]|null>(null)
  const [id,pick]=useState('')
  const [version,refresh]=useState(0)
  const [error,fail]=useState('')
  useEffect(()=>{
    const ctl=new AbortController()
    api<RunInfo[]>('/research','GET',undefined,ctl.signal).then(list=>{
      if(!ctl.signal.aborted){
        setRuns(list);pick(prev=>list.some(r=>r.id===prev)?prev:list[0]?.id??'');fail('')
      }
    }).catch(e=>{if(!ctl.signal.aborted)fail(e.message)})
    return ()=>ctl.abort()
  },[version])
  return <div className="research">
    <div className="report-controls row between">
      <h1>Strategy research</h1>
      <div className="row">
        {!!runs?.length&&<label className="select"><select aria-label="Saved run" value={id} onChange={e=>pick(e.target.value)}>
          {runs.map(r=><option key={r.id} value={r.id}>{r.label}</option>)}
        </select><ChevronDown/></label>}
        <button className="icon quiet" aria-label="Refresh runs" onClick={()=>refresh(v=>v+1)}><RefreshCw/></button>
      </div>
    </div>
    {error?<div role="alert" className="offline">{error}</div>:!runs?<div className="empty">Finding saved runs…</div>:
      id?<Report key={id+'-'+version} id={id}/>:<div className="empty panel">
        <FolderOpen/><h2>No saved runs yet</h2>
        <p>Run <code>python run.py demo</code> from the project root and refresh to explore a simulated backtest.</p>
        <button className="quiet" onClick={()=>refresh(v=>v+1)}>Refresh</button>
      </div>}
  </div>
}
