import { useEffect, useState, type FormEvent } from 'react'
import { ArrowDown, ArrowDownRight, ArrowUp, ArrowUpRight, Check, ChevronDown, Clock3, Inbox,
  Minus, Pause, Pencil, Play, Plus, RotateCcw, StepForward, X } from 'lucide-react'
import { api, money, num, percent, price, time, tone, type Market, type Side, type Level, type Order } from './api'
import { PriceChart, Depth } from './Charts'
import { Modal } from './common'

type Action = 'pause'|'resume'|'step'|'reset'
type Tab = 'Recent trades' | 'Open orders' | 'Order history'

function Ticker({data,control,busy}:{data:Market;control:(a:Action)=>void;busy:boolean}) {
  const delta=data.last-data.open
  return <section className="panel ticker">
    <div className="instrument row">
      <svg width="41" height="41" viewBox="0 0 42 42" aria-hidden="true">
        <rect x="1" y="1" width="40" height="40" rx="12" fill="#183936"/>
        <path d="M21 7 34 15 21 23 8 15Z" fill="#6df5cf"/>
        <path d="M8 20L21 28 34 20M8 26L21 34 34 26" fill="none" stroke="#47c4a6" strokeWidth="3.3" strokeLinejoin="round"/>
      </svg>
      <div><h1>{data.symbol}<span> / USD</span></h1><small>Simulated equity</small></div>
    </div>
    <div className="ticker-price">
      <strong className="mono">${price(data.last)}</strong>
      <span className={'row '+tone(delta)}>{delta>=0?<ArrowUpRight size={16}/>:<ArrowDownRight size={16}/>}
        {delta>=0?'+':''}{percent(delta/data.open)} <span className="muted">24h</span></span>
    </div>
    <div className="stats">
      {[['24h high',price(data.high)],['24h low',price(data.low)],['24h volume',num(data.volume)]].map(([label,value])=>
        <div key={label}><small>{label}</small><div className="mono">{value}</div></div>)}
    </div>
    <div className="playback row">
      <span className="clock mono row"><Clock3 size={15}/>{time(data.time)} UTC</span>
      <button className="quiet play" disabled={busy} onClick={()=>control(data.running?'pause':'resume')}>
        {data.running?<Pause size={14} fill="currentColor"/>:<Play size={14} fill="currentColor"/>}
        {data.running?'Pause':'Resume'}
      </button>
      {!data.running&&<button className="quiet icon" aria-label="Step forward" title="Advance six simulated seconds" disabled={busy} onClick={()=>control('step')}><StepForward/></button>}
      <button className="quiet icon" aria-label="Reset simulation" title="Reset simulation" disabled={busy} onClick={()=>control('reset')}><RotateCcw/></button>
    </div>
  </section>
}

function aggregate(levels:Level[], size:number, isBid:boolean) {
  const grouped = new Map<number,number>()
  for (const [p,q] of levels) {
    const key=(isBid?Math.floor(p/size):Math.ceil(p/size))*size
    grouped.set(key,(grouped.get(key)??0)+q)
  }
  let total=0
  return Array.from(grouped).slice(0,8).map(([p,q])=>({p,q,total:total+=q}))
}

function Book({data,pick}:{data: Market; pick:(px:number)=>void}) {
  const [group,setGroup]=useState(1)
  const bids=aggregate(data.bids,group,true), asks=aggregate(data.asks,group,false)
  const max=Math.max(1,...bids.concat(asks).map(v=>v.total))
  const spread=bids.length&&asks.length?data.asks[0][0]-data.bids[0][0]:null
  const up=data.last>=(data.trades[1]?.price??data.last)
  function ladder(side:Side) {
    return <div className={'ladder '+side}>
      {(side==='buy'?bids:asks).map(({p,q,total})=>
        <button key={p} className="book-row mono" onClick={()=>pick(p)} title={'Set limit price to $'+price(p)}>
          <i style={{width:100*total/max+'%'}}/><span>{price(p)}</span><span>{num(q)}</span><span>{num(total)}</span>
        </button>)}
      {!(side==='buy'?bids:asks).length&&<small className="empty-side">No {side==='buy'?'bids':'asks'}</small>}
    </div>
  }
  return <section className="panel book">
    <div className="panel-head">
      <h2>Order book</h2>
      <label className="select small-select"><select aria-label="Price grouping" value={group} onChange={e=>setGroup(+e.target.value)}>
        {[1,2,5,10].map(n=><option value={n} key={n}>{price(n)}</option>)}
      </select><ChevronDown/></label>
    </div>
    <div className="book-head"><span>Price (USD)</span><span>Size</span><span>Total</span></div>
    {ladder('sell')}
    <div className="spread row between">
      <strong className={'mono row '+(up?'green':'red')}>{price(data.last)}{up?<ArrowUp size={16}/>:<ArrowDown size={16}/>}</strong>
      <small>Spread <b className="mono">{spread==null?'—':'$'+price(spread)}</b></small>
    </div>
    {ladder('buy')}
  </section>
}

function NumberField({label,value,update,decimal=false}:{label:string;value:string;update:(s:string)=>void;decimal?:boolean}) {
  const multiplier=decimal?100:1
  function step(delta:number){
    const n=Math.max(1,Math.round((Number(value)||0)*multiplier)+delta)
    update(decimal?price(n):String(n))
  }
  return <div className="field">
    <label htmlFor={decimal?'price':'quantity'}>{label}</label>
    <div className="field-control">
      <button type="button" aria-label={'Decrease '+label.toLowerCase()} onClick={()=>step(-1)}><Minus/></button>
      <input id={decimal?'price':'quantity'} inputMode={decimal?'decimal':'numeric'} className="mono"
        autoComplete="off" value={value} onFocus={e=>e.target.select()} onChange={e=>update(e.target.value)}/>
      <span>{decimal?'USD':'Shares'}</span>
      <button type="button" aria-label={'Increase '+label.toLowerCase()} onClick={()=>step(1)}><Plus/></button>
    </div>
  </div>
}

export function Terminal({data,interval,change,refresh,offline}:{
  data:Market;interval:number;change:(i:number)=>void;refresh:()=>void;offline:boolean
}) {
  const [tab,show]=useState<Tab>('Recent trades')
  const [side,setSide]=useState<Side>('buy')
  const [draftPrice,setLimit]=useState<string|null>(price(data.bids[0]?.[0]??data.last))
  const limit=draftPrice??price(data.bids[0]?.[0]??data.last)
  useEffect(()=>{
    if(draftPrice===null&&!data.running)setLimit(limit)
  },[draftPrice,data.running,limit])
  const [size,setSize]=useState('10')
  const [busy,setBusy]=useState(false)
  const [editing,edit]=useState<number|null>(null)
  const [message,notify]=useState<{text:string;error?:boolean}|null>(null)
  const [reset,confirmReset]=useState(false)
  const orders=data.orders.filter(o=>o.remaining>0)
  const chosen=orders.find(o=>o.id===editing)
  const cents=Math.round(+limit*100)
  const validPrice=/^\d+(\.\d{1,2})?$/.test(limit)&&cents>0&&cents<=1000000
  const validQty=/^\d+$/.test(size)&&+size>0&&+size<=100000
  const disabled=busy||offline
  const quote=(s:Side)=>price((s==='buy'?data.bids:data.asks)[0]?.[0]??data.last)
  const selectSide=(s:Side)=>{setSide(s);setLimit(quote(s))}
  const endEdit=()=>{edit(null);setSize('10');setLimit(quote(side))}
  useEffect(()=>{
    if(!message)return
    const timer=setTimeout(()=>notify(null),3800)
    return ()=>clearTimeout(timer)
  },[message])

  async function mutate(path:string,method:string,body:unknown,done:(id:number)=>void) {
    if(disabled)return
    setBusy(true)
    try {
      const result=await api<{id:number}>(path,method,body)
      done(result.id)
      refresh()
    } catch(e) {
      notify({text:(e as Error).message,error:true})
    } finally {setBusy(false)}
  }
  function control(action:Action,approved=false) {
    if(action==='reset'&&!approved){confirmReset(true);return}
    void mutate('/market/control','POST',{action},()=>{
      if(action==='reset'){
        confirmReset(false);edit(null);show('Recent trades');setSide('buy');setSize('10')
        setLimit(null);notify({text:'Simulation reset and paused.'})
      }
    })
  }
  function submit(e:FormEvent) {
    e.preventDefault()
    if(!validPrice||!validQty||editing!==null&&!chosen)return
    const body={price:cents,quantity:+size}
    void mutate(editing?'/orders/'+editing:'/orders',editing?'PATCH':'POST',editing?body:{side,...body},id=>{
      notify({text:'Order #'+id+(editing?' updated':' submitted')+' · '+size+' shares at $'+price(cents)})
      if(editing)endEdit()
      show('Order history')
    })
  }
  function startEdit(o:Order) {
    edit(o.id);setSide(o.side);setLimit(price(o.price));setSize(String(o.remaining))
    document.getElementById('price')?.focus()
  }
  function cancel(id:number) {
    void mutate('/orders/'+id,'DELETE',undefined,()=>{
      if(editing===id)endEdit()
      notify({text:'Order #'+id+' canceled'})
    })
  }
  const pick=(p:number)=>{setLimit(price(p)); if(innerWidth<760)document.getElementById('ticket')?.scrollIntoView({behavior:'smooth',block:'center'})}
  const active=tab==='Open orders'?orders:data.orders
  return <>
    <Ticker data={data} busy={disabled} control={control}/>
    <div className="terminal">
      <PriceChart data={data} interval={interval} change={change}/>
      <Book data={data} pick={pick}/>
      <form className={'panel ticket '+side} id="ticket" onSubmit={submit}>
        <div className="panel-head">
          <h2>{editing?'Edit order #'+editing:'Place order'}</h2>
          {editing?<button className="link" type="button" onClick={endEdit}>Discard</button>:<span className="limit-tag">Limit</span>}
        </div>
        <div className="form-body">
          <div className="segment">{(['buy','sell'] as Side[]).map(s=>
            <button key={s} type="button" disabled={!!editing} aria-pressed={side===s} onClick={()=>selectSide(s)}>{s==='buy'?'Buy':'Sell'}</button>)}</div>
          <div className="price-field">
            <NumberField label="Limit price" decimal value={limit} update={setLimit}/>
            <div className="quotes row">
              {data.bids.length>0&&<button type="button" onClick={()=>setLimit(quote('buy'))}>Bid <b className="green">{quote('buy')}</b></button>}
              {data.asks.length>0&&<button type="button" onClick={()=>setLimit(quote('sell'))}>Ask <b className="red">{quote('sell')}</b></button>}
            </div>
          </div>
          <div>
            <NumberField label={editing?'Remaining quantity':'Quantity'} value={size} update={setSize}/>
            <div className="sizes">{[10,25,50,100].map(q=>
              <button className="mono" type="button" key={q} aria-pressed={size===String(q)} onClick={()=>setSize(String(q))}>{q}</button>)}</div>
          </div>
          <div className="subtotal row between">
            <span>Order value</span><strong className="mono">{validPrice&&validQty?money(cents*Number(size)/100):'—'}</strong>
          </div>
          <div>
            {(!validPrice||!validQty||(editing&&!chosen))&&<div className="field-error" role="alert">
              {editing&&!chosen?'Order closed. Discard to continue.':!validPrice?'Enter $0.01–$10,000 with up to two decimals.':'Enter 1–100,000 whole shares.'}
            </div>}
            <button className="submit" disabled={disabled||!validPrice||!validQty||!!editing&&!chosen}>
              {editing?'Update order':(side==='buy'?'Buy ':'Sell ')+data.symbol}
            </button>
          </div>
        </div>
      </form>
      <section className="panel tape">
        <div className="tabs">{(['Recent trades','Open orders','Order history'] as Tab[]).map(t=>
          <button key={t} aria-pressed={t===tab} onClick={()=>show(t)}>{t}{t==='Open orders'&&<span>{orders.length}</span>}</button>)}</div>
        <div className="table-scroll" key={tab}>
          {tab==='Recent trades'?<table>
            <thead><tr><th>Time (UTC)</th><th>Side</th><th>Price (USD)</th><th>Size</th><th>Value (USD)</th></tr></thead>
            <tbody>{data.trades.map(t=>
              <tr key={t.buy_id+'-'+t.sell_id}><td>{time(t.time)}</td><td><SideLabel side={t.side}/></td>
              <td className={t.side==='buy'?'green':'red'}>{price(t.price)}</td><td>{num(t.quantity)}</td>
              <td>{money(t.quantity*t.price/100).slice(1)}</td></tr>)}</tbody>
          </table>:active.length?<table className="orders">
            <thead><tr><th>Order</th><th>Side</th><th>Limit (USD)</th><th>Size</th><th>Filled</th><th>Remaining</th><th>Status</th><th>Actions</th></tr></thead>
            <tbody>{active.map(o=><tr key={o.id}>
              <td>#{o.id}</td><td><SideLabel side={o.side}/></td><td>{price(o.price)}</td><td>{num(o.quantity)}</td>
              <td>{num(o.filled)}</td><td>{num(o.remaining)}</td><td className="status">{o.status}</td>
              <td>{o.remaining>0?<div className="actions">
                <button className="icon" disabled={disabled} onClick={()=>startEdit(o)} aria-label={'Edit order '+o.id} title="Edit order"><Pencil/></button>
                <button className="icon" disabled={disabled} onClick={()=>cancel(o.id)} aria-label={'Cancel order '+o.id} title="Cancel order"><X/></button>
              </div>:'—'}</td>
            </tr>)}</tbody>
          </table>:<div className="empty"><Inbox/><h3>{tab==='Open orders'?'No open orders':'No orders yet'}</h3>
            <p>{tab==='Open orders'?'Unfilled limit orders appear here.':'Submit a simulated limit order to see it here.'}</p></div>}
        </div>
      </section>
      <Depth data={data} pick={pick}/>
    </div>
    {message&&<div role="status" className={'toast '+(message.error?'error':'')}>
      {message.error?<X size={17}/>:<Check size={17}/>} {message.text}
      <button className="icon" aria-label="Dismiss" onClick={()=>notify(null)}><X/></button></div>}
    {reset&&<Modal title="Reset simulation?" close={()=>confirmReset(false)}>
      <p>This clears simulated orders and trades for every connected tab. The market will pause at its starting point. Saved research runs stay intact.</p>
      <div className="row dialog-buttons">
        <button className="quiet" onClick={()=>confirmReset(false)}>Keep session</button>
        <button className="danger" disabled={busy} onClick={()=>control('reset',true)}>Reset market</button>
      </div>
    </Modal>}
  </>
}

function SideLabel({side}:{side:Side}){
  return <span className={'side-label row '+(side==='buy'?'green':'red')}>
    {side==='buy'?<ArrowUpRight size={15}/>:<ArrowDownRight size={15}/>}{side==='buy'?'Buy':'Sell'}</span>
}
