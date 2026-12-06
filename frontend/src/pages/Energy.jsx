import { useState } from 'react'
import { api } from '../api'
import { MONTHS, fa, today, isoTehran, monthLength } from '../jalali'
import { Msg, gdate, useAction, useLoad } from '../ui'

export default function Energy() {
  const t = today()
  const [year, setYear] = useState(t.jy)
  const [m1, setM1] = useState(1)
  const [m2, setM2] = useState(Math.max(1, t.jm - 1))
  const [thr, setThr] = useState(80)
  const [par, setPar] = useState(null)
  const [sel, setSel] = useState({})
  const [name, setName] = useState('')
  const seus = useLoad('/seu')
  const { err, msg, run } = useAction()

  const range = () => {
    const ny = m2 === 12 ? year + 1 : year, nm = m2 === 12 ? 1 : m2 + 1
    return `start=${encodeURIComponent(isoTehran(year, m1, 1))}&end=${encodeURIComponent(isoTehran(ny, nm, 1))}`
  }
  const calc = run(async () => {
    const p = await api(`/energy/pareto?${range()}&threshold_pct=${thr}`)
    setPar(p); setSel(Object.fromEntries(p.items.filter((i) => i.significant).map((i) => [i.id, true])))
  })
  const review = run(async () => {
    const r = await api('/energy/reviews', { method: 'POST', body: { period_start: gdate(year, m1, 1), period_end: gdate(year, m2, monthLength(year, m2)), threshold_pct: +thr, methodology: 'Pareto بر اساس مصرف کنتورهای برگ' } })
    return r
  }, 'بازنگری انرژی ثبت شد (پیش‌نویس).')
  const createSeu = run(async () => {
    const ids = Object.keys(sel).filter((k) => sel[k])
    await api('/seu', { method: 'POST', body: { name, meter_ids: ids, significance_criteria: { threshold_pct: +thr } } })
    setName(''); seus.reload()
  }, 'SEU ساخته شد.')
  const chosen = Object.values(sel).filter(Boolean).length

  return (
    <section>
      <div className="card">
        <h2>بازنگری انرژی و پارتو (بند ۶٫۳)</h2>
        <div className="bar">
          <input type="number" value={year} style={{ width: 90 }} onChange={(e) => setYear(+e.target.value)} />
          <select value={m1} onChange={(e) => setM1(+e.target.value)}>{MONTHS.map((m, i) => <option key={m} value={i + 1}>از {m}</option>)}</select>
          <select value={m2} onChange={(e) => setM2(+e.target.value)}>{MONTHS.map((m, i) => <option key={m} value={i + 1}>تا {m}</option>)}</select>
          <label className="f">آستانه تجمعی ٪<input type="number" value={thr} min="1" max="100" style={{ width: 80 }} onChange={(e) => setThr(e.target.value)} /></label>
          <button onClick={calc}>محاسبه پارتو</button>
          <button onClick={review}>ثبت بازنگری انرژی</button>
        </div>
        <Msg err={err} msg={msg} />
        {par && <>
          <div className="sub">کل مصرف: {fa(par.total_kwh / 1000, { maximumFractionDigits: 0 })} MWh · معیار: تا {fa(thr)}٪ سهم تجمعی (معیار سازمانی؛ در بازنگری ثبت می‌شود)</div>
          <div className="scroll"><table>
            <thead><tr><th></th><th>کنتور</th><th>حامل</th><th>مصرف (MWh)</th><th>سهم</th><th>تجمعی</th><th style={{ width: '30%' }}></th></tr></thead>
            <tbody>{par.items.map((i) => (
              <tr key={i.id}>
                <td><input type="checkbox" checked={!!sel[i.id]} onChange={(e) => setSel({ ...sel, [i.id]: e.target.checked })} /></td>
                <td>{i.name}</td><td>{i.carrier}</td><td>{fa(i.kwh / 1000, { maximumFractionDigits: 1 })}</td>
                <td>{fa(i.share_pct, { maximumFractionDigits: 1 })}٪</td><td>{fa(i.cumulative_pct, { maximumFractionDigits: 0 })}٪</td>
                <td><div style={{ height: 8, width: `${i.share_pct}%`, background: i.significant ? 'var(--ac)' : 'var(--bd)', borderRadius: 4 }} /></td>
              </tr>))}</tbody>
          </table></div>
          <div className="bar">
            <input placeholder="نام SEU (مثلاً: کوره قوس)" value={name} onChange={(e) => setName(e.target.value)} />
            <button disabled={!name.trim() || !chosen} onClick={createSeu}>ساخت SEU از {fa(chosen)} کنتور انتخابی</button>
          </div>
        </>}
      </div>
      <div className="card scroll">
        <h2>فهرست SEUها</h2>
        <Msg err={seus.err} />
        <table>
          <thead><tr><th>نام</th><th>مصرف سالانه (MWh)</th><th>سهم</th><th>خط مبنا</th></tr></thead>
          <tbody>{(seus.data || []).map((s) => (
            <tr key={s.id}>
              <td>{s.name}<div className="sub" dir="ltr">{s.id}</div></td>
              <td>{s.annual_kwh == null ? '—' : fa(s.annual_kwh / 1000, { maximumFractionDigits: 1 })}</td>
              <td>{s.share_pct == null ? '—' : fa(s.share_pct, { maximumFractionDigits: 1 }) + '٪'}</td>
              <td>{s.baseline ? `نسخه ${fa(s.baseline.version)} · ${s.baseline.state} · R² ${fa(s.baseline.r2, { maximumFractionDigits: 2 })}` : 'ندارد'}</td>
            </tr>))}</tbody>
        </table>
        <div className="sub">شناسه SEU را برای برازش خط مبنا در تب «خط مبنا و EnPI» استفاده کنید.</div>
      </div>
    </section>
  )
}
