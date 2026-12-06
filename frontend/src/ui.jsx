import { useCallback, useEffect, useState } from 'react'
import { api } from './api'

export function useLoad(path) {
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const load = useCallback(() => api(path).then((d) => { setData(d); setErr('') }).catch((e) => setErr(e.message)), [path])
  useEffect(() => { load() }, [load])
  return { data, err, reload: load }
}

export function useAction() {
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const run = (fn, ok) => async () => { setErr(''); setMsg(''); try { await fn(); if (ok) setMsg(ok) } catch (e) { setErr(e.message) } }
  return { err, msg, run }
}

export const Msg = ({ err, msg }) => (<>{msg && <div className="ok">{msg}</div>}{err && <div className="err">{err}</div>}</>)
export const Pill = ({ children, bad }) => <span className={bad ? 'bad' : 'sub'}>{children}</span>
// Date → 'YYYY-MM-DD' for API date fields from a Jalali triple
import { toGregorian } from './jalali'
export const gdate = (jy, jm, jd) => { const g = toGregorian(jy, jm, jd); return `${g.gy}-${String(g.gm).padStart(2, '0')}-${String(g.gd).padStart(2, '0')}` }
