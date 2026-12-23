import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ChartCandlestick, ChartNoAxesCombined, CircleHelp, ExternalLink } from 'lucide-react'
import '@fontsource-variable/inter'
import '@fontsource/ibm-plex-mono/latin-400.css'
import './styles.css'
import './layout.css'
import mark from './mark.svg'
import { api, type Market } from './api'
import { Modal } from './common'
import { Terminal } from './Terminal'
import { Research } from './Research'

function App() {
  const [research,setResearch]=useState(location.hash==='#research')
  const [market,setMarket]=useState<Market|null>(null)
  const [interval,change]=useState(1)
  const [error,fail]=useState('')
  const [version,refresh]=useState(0)
  const [help,explain]=useState(false)
  const [recover,confirmRecovery]=useState(false)
  const [recovering,setRecovering]=useState(false)
  const [recoveryError,setRecoveryError]=useState('')
  async function restart(){
    setRecovering(true)
    try{
      await api('/market/control','POST',{action:'reset'})
      setMarket(null)
      confirmRecovery(false)
      refresh(v=>v+1)
    }catch(e){setRecoveryError((e as Error).message)}
    finally{setRecovering(false)}
  }
  useEffect(()=>{
    const update=()=>setResearch(location.hash==='#research')
    window.addEventListener('hashchange',update)
    return ()=>window.removeEventListener('hashchange',update)
  },[])
  useEffect(()=>{
    const controller=new AbortController()
    const signal=controller.signal
    let timer:number
    async function poll(){
      try{
        const result=await api<Market>('/market?interval='+interval,'GET',undefined,signal)
        if(!signal.aborted){setMarket(result);fail('')}
      }catch(e){
        if(!signal.aborted)fail((e as Error).message)
      }
      if(!signal.aborted)timer=window.setTimeout(poll,research?6000:1200)
    }
    void poll()
    return ()=>{controller.abort();clearTimeout(timer)}
  },[interval,version,research])
  return <>
    <header><div className="topbar row">
      <a className="brand row" href="#terminal"><img src={mark} alt=""/>Orderbook</a>
      <nav className="row">
        <a href="#terminal" aria-current={!research?'page':undefined}><ChartCandlestick/>Terminal</a>
        <a href="#research" aria-current={research?'page':undefined}><ChartNoAxesCombined/>Research</a>
      </nav>
      <div className="utilities row">
        <span className={'connection row '+(error?'red':market?'green':'muted')}><i/>{error?'Offline':market?'Engine online':'Connecting'}</span>
        <i className="divider"/>
        <a href="/docs" target="_blank" rel="noreferrer" className="row">API docs<ExternalLink size={15}/></a>
        <button className="icon" aria-label="Dashboard guide" onClick={()=>explain(true)}><CircleHelp/></button>
      </div>
    </div></header>
    <main>
      {!!error&&!research&&<div role="alert" className="offline row between">
        <span>Engine disconnected. {error} · Retrying automatically…</span>
        <button className="quiet" onClick={()=>{setRecoveryError('');confirmRecovery(true)}}>Reset engine</button>
      </div>}
      {research?<Research/>:market?
        <Terminal data={market} interval={interval} change={change} refresh={()=>refresh(v=>v+1)} offline={!!error}/>:
        !error&&<div className="empty">Connecting to the simulation…</div>}
    </main>
    {recover&&<Modal title="Reset engine?" close={()=>confirmRecovery(false)}>
      <p>Resetting starts a new paused market and clears simulated orders in all tabs.</p>
      {recoveryError&&<p role="alert">{recoveryError}</p>}
      <div className="row dialog-buttons">
        <button className="quiet" onClick={()=>confirmRecovery(false)}>Keep session</button>
        <button className="danger" disabled={recovering} onClick={restart}>Reset market</button>
      </div>
    </Modal>}
    {help&&<Modal title="Dashboard guide" close={()=>explain(false)}>
      <h3>Try a simulated order</h3>
      <p>Pause the market. Choose Buy, click the best ask and submit one share to see a fill. Choose a lower bid to leave an order open, then edit or cancel it under Open orders.</p>
      <h3>Explore the book</h3>
      <p>Hover over a candle to read its open, high, low, close and volume. The depth chart totals shares from the best price outward. Step advances the simulation by six seconds.</p>
      <h3>Review a backtest</h3>
      <p>Open Research to compare a saved strategy with its rules-only baseline. Select a session on the chart to inspect that day's decisions.</p>
      <p className="muted">All tabs share one simulated market. Restarting clears orders. No broker is connected.</p>
    </Modal>}
  </>
}

createRoot(document.getElementById('root')!).render(<App/>)
