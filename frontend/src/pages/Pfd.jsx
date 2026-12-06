import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { fa } from '../jalali'

export default function Pfd() {
  const [list, setList] = useState([])
  const [did, setDid] = useState('')
  const [meta, setMeta] = useState(null)
  const [name, setName] = useState('')
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const frame = useRef(null)
  const graph = useRef(null)          // latest graph reported by the editor

  const run = (fn) => async () => { setErr(''); setMsg(''); try { await fn() } catch (e) { setErr(e.message) } }
  const refresh = async (select) => {
    const d = await api('/flow/diagrams')
    setList(d)
    if (select) setDid(select); else if (!did && d[0]) setDid(d[0].id)
  }
  useEffect(() => { refresh().catch((e) => setErr(e.message)) }, [])  // eslint-disable-line

  useEffect(() => {
    const h = (e) => {
      if (e.origin !== location.origin || e.source !== frame.current?.contentWindow) return
      if (e.data?.source === 'enms-pfd' && e.data.type === 'change') graph.current = e.data.graph
    }
    addEventListener('message', h)
    return () => removeEventListener('message', h)
  }, [])

  const post = (g) => frame.current?.contentWindow?.postMessage({ source: 'enms-host', type: 'load', graph: g }, location.origin)

  const open = run(async () => {
    const d = await api(`/flow/diagrams/${did}`)
    setMeta({ name: d.name, version: d.version, state: d.state })
    post({ nodes: d.nodes, edges: d.edges })
  })
  const save = run(async () => {
    if (!graph.current) throw new Error('هنوز نموداری از ویرایشگر دریافت نشده است')
    const r = await api(`/flow/diagrams/${did}`, { method: 'PUT', body: graph.current })
    setMeta((m) => ({ ...m, version: r.version }))
    setMsg(`ذخیره شد (نسخه ${fa(r.version)}، ${fa(r.nodes)} بلوک، ${fa(r.edges)} جریان)`)
  })
  const create = run(async () => {
    const r = await api('/flow/diagrams', { method: 'POST', body: { name } })
    setName(''); await refresh(r.id); setMeta({ name, version: 1, state: 'draft' }); setMsg('نمودار ساخته شد؛ طراحی کنید و ذخیره بزنید.')
  })
  const approve = run(async () => {
    await api(`/flow/diagrams/${did}/approve`, { method: 'POST' })
    setMeta((m) => ({ ...m, state: 'approved' })); setMsg('نمودار تأیید و قفل شد.')
  })
  const clone = run(async () => {
    const r = await api(`/flow/diagrams/${did}/clone`, { method: 'POST' })
    await refresh(r.id); setMsg(`پیش‌نویس جدید ساخته شد (نسخه ${fa(r.version)}). «بارگذاری» را بزنید.`)
  })

  return (
    <section>
      <div className="card">
        <div className="bar">
          <select value={did} onChange={(e) => setDid(e.target.value)}>
            {list.length === 0 && <option value="">نموداری وجود ندارد</option>}
            {list.map((d) => <option key={d.id} value={d.id}>{d.name} · نسخه {fa(d.version)} · {d.state}</option>)}
          </select>
          <button disabled={!did} onClick={open}>بارگذاری</button>
          <button disabled={!did || meta?.state === 'approved'} onClick={save}>ذخیره</button>
          <button disabled={!did || meta?.state === 'approved'} onClick={approve}>تأیید و قفل</button>
          <button disabled={!did} onClick={clone}>نسخه جدید (کپی)</button>
        </div>
        <div className="bar">
          <input placeholder="نام نمودار جدید" value={name} onChange={(e) => setName(e.target.value)} />
          <button disabled={!name.trim()} onClick={create}>ساخت نمودار</button>
          {meta && <span className="sub">{meta.name} · نسخه {fa(meta.version)} · {meta.state === 'approved' ? 'تأییدشده (فقط‌خواندنی)' : 'پیش‌نویس'}</span>}
        </div>
        {msg && <div className="ok">{msg}</div>}
        {err && <div className="err">{err}</div>}
      </div>
      <iframe ref={frame} className="pfd" title="PFD editor" src="/pfd-editor.html" />
    </section>
  )
}
