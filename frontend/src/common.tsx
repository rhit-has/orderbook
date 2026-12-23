import { useEffect, useRef, useState, type ReactNode } from 'react'
import { X } from 'lucide-react'

export function useSize() {
  const ref = useRef<HTMLDivElement>(null)
  const [size, set] = useState({ w: 0, h: 0 })
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => {
      const {width,height} = entry.contentRect
      set({ w: Math.floor(width), h: Math.floor(height) })
    })
    observer.observe(ref.current!)
    return () => observer.disconnect()
  }, [])
  return {ref,...size}
}

export function Modal({ title, close, children }: { title:string; close:()=>void; children:ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const el = ref.current!
    el.showModal()
    return () => el.close()
  }, [])
  return <dialog ref={ref} onCancel={close} aria-label={title} onClick={e=>{if(e.target===ref.current)close()}}>
    <div className="dialog-content">
      <div className="row between"><h2>{title}</h2>
        <button className="icon" aria-label="Close" onClick={close}><X size={18}/></button>
      </div>
      {children}
    </div>
  </dialog>
}
