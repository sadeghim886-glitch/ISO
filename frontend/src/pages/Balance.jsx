import { useEffect, useState } from 'react'
import { api } from '../api'
import { MONTHS, today, label, fa } from '../jalali'

const STATUS = { ok: ['متعادل', 'ok'], check_meters: ['بررسی کنتور', 'bad'], isolated: ['بدون ورودی', 'bad'] }
const pct = (n) => (n == null ? '—' : fa(n, { maximumFractionDigits: 1 }) + '٪')

export default function Balance() {
  const t = today()
  const [diagrams, setDiagrams] = useState([])
  const [did, setDid] = useState('')
  const [year, setYear] = useState(t.jy)
  const [month, setMonth] = useState(t.jm)
  const [design, setDesign] = useState(false)       // true: use design/manual values (no period)
  const [res, setRes] = useState(null)
  const [err, setErr] = useState('')
  const [needPeriods, setNeedPeriods] = useState(false)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api('/flow/diagrams').then((d) => { setDiagrams(d); if (d[0]) setDid(d[0].id) }).catch((e) => setErr(e.message))
  }, [])

  async function load() {
    setBusy(true); setErr(''); setNeedPeriods(false)
    try {
      const q = design ? '' : `?period=${label(year, month)}`
      setRes(await api(`/flow/diagrams/${did}/balance${q}`))
    } catch (e) {
      setRes(null); setErr(e.message)
      if (/not defined/.test(e.message)) setNeedPeriods(true)
    } finally { setBusy(false) }
  }

  async function generate() {
    setBusy(true)
    try { await api(`/periods/generate?year=${year}`, { method: 'POST' }); await load() }
    catch (e) { setErr(e.message); setBusy(false) }
  }

  return (
    <section>
      <div className="card">
        <div className="bar">
          <select value={did} onChange={(e) => setDid(e.target.value)}>
            {diagrams.length === 0 && <option value="">نموداری وجود ندارد (در تب PFD بسازید)</option>}
            {diagrams.map((d) => <option key={d.id} value={d.id}>{d.name} (نسخه {fa(d.version)})</option>)}
          </select>
          <label><input type="checkbox" checked={design} onChange={(e) => setDesign(e.target.checked)} /> مقادیر طراحی (بدون دوره)</label>
          {!design && <>
            <select value={month} onChange={(e) => setMonth(+e.target.value)}>
              {MONTHS.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
            </select>
            <input type="number" value={year} min="1300" max="1600" style={{ width: 90 }} onChange={(e) => setYear(+e.target.value)} />
          </>}
          <button disabled={!did || busy} onClick={load}>محاسبه ترازنامه</button>
        </div>
        {err && <div className="err">{err}</div>}
        {needPeriods && <button disabled={busy} onClick={generate}>تعریف ماه‌های سال {fa(year, { useGrouping: false })} و تلاش دوباره</button>}
      </div>

      {res && <>
        <div className="kv">
          <div><b>{fa(res.system_input_kw, { maximumFractionDigits: 0 })} kW</b><span>کل ورودی</span></div>
          <div><b>{fa(res.useful_output_kw, { maximumFractionDigits: 0 })} kW</b><span>خروجی مفید</span></div>
          <div><b>{fa(res.system_loss_kw, { maximumFractionDigits: 0 })} kW</b><span>کل تلفات</span></div>
          <div><b>{pct(res.system_efficiency == null ? null : res.system_efficiency * 100)}</b><span>راندمان کل</span></div>
          <div><b>{fa(res.metered_flows)} / {fa(res.manual_flows)}</b><span>جریان اندازه‌گیری‌شده / دستی</span></div>
        </div>
        <div className="card scroll">
          <table>
            <thead><tr><th>گره</th><th>ورودی</th><th>خروجی</th><th>تلفات</th><th>خطای بستن</th><th>سهم ورودی تخمینی</th><th>وضعیت</th></tr></thead>
            <tbody>{res.nodes.map((n) => {
              const [txt, cls] = STATUS[n.status] || [n.status, '']
              return (
                <tr key={n.node}>
                  <td>{n.label}</td><td>{fa(n.in_kw, { maximumFractionDigits: 0 })}</td><td>{fa(n.out_kw, { maximumFractionDigits: 0 })}</td>
                  <td>{fa(n.loss_kw, { maximumFractionDigits: 0 })}</td><td>{pct(n.closure_pct)}</td><td>{pct(n.estimated_input_pct)}</td>
                  <td className={cls}>{txt}</td>
                </tr>)
            })}</tbody>
          </table>
          <div className="sub">تلورانس بستن: {fa(res.tolerance_pct)}٪ · توان بدون توجیه: {fa(res.unaccounted_kw, { maximumFractionDigits: 0 })} kW</div>
        </div>
      </>}
    </section>
  )
}
