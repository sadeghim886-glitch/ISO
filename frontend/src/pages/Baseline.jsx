import { useState } from 'react'
import { api } from '../api'
import { fa, label, isoTehran, normDigits } from '../jalali'

function parseCsv(txt) {
  const lines = normDigits(txt).trim().split(/\r?\n/).filter(Boolean)
  if (lines.length < 2) throw new Error('حداقل یک سطر سربرگ و یک سطر داده لازم است')
  const sep = lines[0].includes('\t') ? '\t' : ','
  const head = lines[0].split(sep).map((s) => s.trim())
  if (head[0] !== 'period' || head[1] !== 'actual' || head.length < 3)
    throw new Error('سربرگ باید با period,actual شروع شود و حداقل یک متغیر مؤثر داشته باشد')
  return lines.slice(1).map((ln, i) => {
    const c = ln.split(sep).map((s) => s.trim())
    if (c.length !== head.length) throw new Error(`سطر ${i + 2}: تعداد ستون‌ها با سربرگ برابر نیست`)
    if (!/^\d{4}-\d{2}$/.test(c[0])) throw new Error(`سطر ${i + 2}: دوره باید مثل 1404-03 باشد`)
    const actual = Number(c[1])
    const vars = {}
    for (let k = 2; k < head.length; k++) {
      const v = Number(c[k])
      if (!Number.isFinite(v)) throw new Error(`سطر ${i + 2}: مقدار «${head[k]}» عدد نیست`)
      vars[head[k]] = v
    }
    if (!Number.isFinite(actual)) throw new Error(`سطر ${i + 2}: مصرف عدد نیست`)
    return { period: c[0], actual, vars }
  })
}

function bounds(rows) {
  const ps = rows.map((r) => r.period).sort()
  const [y1, m1] = ps[0].split('-').map(Number)
  let [y2, m2] = ps[ps.length - 1].split('-').map(Number)
  m2 += 1; if (m2 > 12) { m2 = 1; y2 += 1 }
  return { period_start: isoTehran(y1, m1, 1), period_end: isoTehran(y2, m2, 1) }
}

function sample() {
  const prod = [820, 900, 950, 1010, 1100, 1150, 1120, 1080, 1000, 940, 880, 850]
  const noise = [350, -420, 180, -90, 260, -310, 120, 400, -200, 150, -380, 90]
  const base = prod.map((p, i) => `${label(1404, i + 1)},${Math.round(52000 + 410 * p + noise[i])},${p}`)
  const rep = prod.slice(0, 6).map((p, i) => `${label(1405, i + 1)},${Math.round((52000 + 410 * p + noise[i]) * (i < 2 ? 0.98 : 0.92))},${p}`)
  return ['period,actual,production', ...base].join('\n') + '|||' + ['period,actual,production', ...rep].join('\n')
}

function Cusum({ rows }) {
  const W = 320, H = 150, p = 14
  const v = rows.map((r) => r.cusum)
  const lo = Math.min(0, ...v), hi = Math.max(0, ...v), sp = hi - lo || 1
  const X = (i) => p + (rows.length === 1 ? 0 : (i / (rows.length - 1)) * (W - 2 * p))
  const Y = (y) => H - p - ((y - lo) / sp) * (H - 2 * p)
  return (
    <svg className="ch" viewBox={`0 0 ${W} ${H}`}>
      <line x1={p} x2={W - p} y1={Y(0)} y2={Y(0)} stroke="var(--bd)" />
      <polyline fill="none" stroke="var(--ac)" strokeWidth="2" points={rows.map((r, i) => `${X(i)},${Y(r.cusum)}`).join(' ')} />
      {rows.map((r, i) => <circle key={r.period} cx={X(i)} cy={Y(r.cusum)} r="3" fill="var(--ac)" />)}
    </svg>
  )
}

export default function Baseline() {
  const [seu, setSeu] = useState('')
  const [baseTxt, setBaseTxt] = useState('')
  const [repTxt, setRepTxt] = useState('')
  const [fit, setFit] = useState(null)
  const [override, setOverride] = useState('')
  const [approved, setApproved] = useState(false)
  const [ev, setEv] = useState(null)
  const [err, setErr] = useState('')
  const [note, setNote] = useState('')

  const guard = (fn) => async () => { setErr(''); setNote(''); try { await fn() } catch (e) { setErr(e.message) } }

  const doFit = guard(async () => {
    const data = parseCsv(baseTxt)
    setApproved(false); setEv(null)
    setFit(await api('/baselines/fit', { method: 'POST', body: { seu_id: seu.trim(), data, ...bounds(data) } }))
  })
  const doApprove = guard(async () => {
    await api(`/baselines/${fit.baseline_id}/approve`, { method: 'POST', body: override ? { override_reason: override } : {} })
    setApproved(true); setNote('خط مبنا تأیید شد و از این پس تغییرناپذیر است.')
  })
  const doEval = guard(async () => {
    setEv(await api('/enpi/evaluate', { method: 'POST', body: { baseline_id: fit.baseline_id, data: parseCsv(repTxt) } }))
  })
  const fill = () => { const [b, r] = sample().split('|||'); setBaseTxt(b); setRepTxt(r) }
  const fmt = (n, d = 0) => fa(n, { maximumFractionDigits: d })

  return (
    <section>
      <div className="card">
        <h2>۱) برازش خط مبنا (EnB)</h2>
        <div className="bar">
          <label className="f">شناسه SEU (UUID)<input dir="ltr" style={{ width: 300 }} value={seu} onChange={(e) => setSeu(e.target.value)} /></label>
          <button onClick={fill}>پر کردن با داده نمونه</button>
        </div>
        <label className="f">داده دوره مبنا (CSV: period,actual,متغیر۱,…؛ ارقام فارسی هم پذیرفته می‌شود)
          <textarea value={baseTxt} onChange={(e) => setBaseTxt(e.target.value)} placeholder={'period,actual,production\n1404-01,388000,820'} />
        </label>
        <div className="bar"><button disabled={!seu || !baseTxt} onClick={doFit}>برازش مدل</button></div>
        {fit && <>
          <div className="kv">
            <div><b>{fa(fit.r2, { maximumFractionDigits: 3 })}</b><span>R²</span></div>
            <div><b>{fa(fit.cv_rmse * 100, { maximumFractionDigits: 1 })}٪</b><span>CV(RMSE)</span></div>
            <div><b>{fa(fit.n)}</b><span>تعداد مشاهدات</span></div>
            <div><b>نسخه {fa(fit.version)}</b><span>پیش‌نویس</span></div>
          </div>
          <div className="sub" dir="ltr">E = {fmt(fit.intercept)} {Object.entries(fit.betas).map(([k, b]) => `+ ${fmt(b, 2)}×${k}`).join(' ')}</div>
          {fit.warnings.map((w) => <div key={w} className="warn">⚠ {w}</div>)}
          {!approved && <div className="bar">
            {fit.warnings.length > 0 && <input placeholder="دلیل تأیید با وجود هشدار (حداقل ۱۰ نویسه)" style={{ minWidth: 280 }} value={override} onChange={(e) => setOverride(e.target.value)} />}
            <button onClick={doApprove}>تأیید خط مبنا</button>
          </div>}
        </>}
      </div>

      {approved && <div className="card">
        <h2>۲) ارزیابی EnPI و CUSUM</h2>
        <label className="f">داده دوره گزارش (همان قالب CSV)
          <textarea value={repTxt} onChange={(e) => setRepTxt(e.target.value)} />
        </label>
        <div className="bar"><button disabled={!repTxt} onClick={doEval}>ارزیابی</button></div>
        {ev && <>
          <div className="kv">
            <div><b className={ev.total_saving >= 0 ? 'ok' : 'bad'}>{fmt(ev.total_saving)}</b><span>صرفه‌جویی کل (واحد مصرف)</span></div>
            <div><b>{ev.saving_pct == null ? '—' : fa(ev.saving_pct, { maximumFractionDigits: 1 }) + '٪'}</b><span>درصد صرفه‌جویی</span></div>
          </div>
          <Cusum rows={ev.rows} />
          <div className="scroll"><table>
            <thead><tr><th>دوره</th><th>واقعی</th><th>مورد انتظار</th><th>انحراف</th><th>CUSUM</th></tr></thead>
            <tbody>{ev.rows.map((r) => <tr key={r.period}><td>{r.period}</td><td>{fmt(r.actual)}</td><td>{fmt(r.expected)}</td><td>{fmt(r.deviation)}</td><td>{fmt(r.cusum)}</td></tr>)}</tbody>
          </table></div>
        </>}
      </div>}
      {note && <div className="ok">{note}</div>}
      {err && <div className="err">{err}</div>}
    </section>
  )
}
