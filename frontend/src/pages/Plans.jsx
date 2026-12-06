import { useState } from 'react'
import { api } from '../api'
import { fa } from '../jalali'
import { Msg, useAction, useLoad } from '../ui'

const NEXT = { planned: 'in_progress', in_progress: 'done', done: 'verified' }
const FA = { planned: 'برنامه‌ریزی‌شده', in_progress: 'در حال انجام', done: 'انجام‌شده', verified: 'راستی‌آزمایی‌شده', cancelled: 'لغو' }

export default function Plans() {
  const objs = useLoad('/objectives')
  const plans = useLoad('/action-plans')
  const enpis = useLoad('/enpis')
  const { err, msg, run } = useAction()
  const [o, setO] = useState({ title: '' })
  const [tg, setTg] = useState({ objective: '', enpi: '', pct: '' })
  const [pl, setPl] = useState({ title: '', verification_method: '', expected_saving_kwh: '' })
  const [task, setTask] = useState({ plan: '', title: '' })
  const [saving, setSaving] = useState({})
  const reload = () => { objs.reload(); plans.reload() }

  const addObj = run(async () => { await api('/objectives', { method: 'POST', body: { title: o.title } }); setO({ title: '' }); reload() }, 'هدف ثبت شد.')
  const addTarget = run(async () => {
    await api(`/objectives/${tg.objective}/targets`, { method: 'POST', body: { enpi_id: tg.enpi || null, target_pct: +tg.pct } }); reload()
  }, 'هدف کمی ثبت شد.')
  const addPlan = run(async () => {
    await api('/action-plans', { method: 'POST', body: { title: pl.title, verification_method: pl.verification_method, expected_saving_kwh: pl.expected_saving_kwh ? +pl.expected_saving_kwh : null } })
    setPl({ title: '', verification_method: '', expected_saving_kwh: '' }); reload()
  }, 'برنامه اقدام ثبت شد.')
  const addTask = run(async () => { await api(`/action-plans/${task.plan}/tasks`, { method: 'POST', body: { title: task.title } }); setTask({ plan: task.plan, title: '' }); reload() })
  const advance = (t) => run(async () => {
    const to = NEXT[t.state]
    const body = { state: to }
    if (to === 'verified') body.verified_saving_kwh = +saving[t.id]
    await api(`/tasks/${t.id}`, { method: 'PATCH', body }); reload()
  })()

  return (
    <section>
      <Msg err={err || objs.err || plans.err} msg={msg} />
      <div className="card">
        <h2>اهداف و هدف‌های کمی (بند ۶٫۲)</h2>
        {(objs.data || []).map((ob) => (
          <div key={ob.id} style={{ marginBottom: 8 }}>
            <b>{ob.title}</b> <span className="sub">{ob.state}</span>
            {ob.targets.map((t) => (
              <div key={t.id} className="sub">
                ↳ هدف {t.target_pct != null ? fa(t.target_pct) + '٪ صرفه‌جویی' : fa(t.target_value)} · محقق‌شده:{' '}
                <span className={t.progress.met ? 'ok' : 'bad'}>{t.progress.achieved_pct == null ? 'بدون داده EnPI' : fa(t.progress.achieved_pct, { maximumFractionDigits: 1 }) + '٪'}</span>
              </div>))}
          </div>))}
        <div className="bar">
          <input placeholder="عنوان هدف جدید" value={o.title} onChange={(e) => setO({ title: e.target.value })} />
          <button disabled={!o.title.trim()} onClick={addObj}>افزودن هدف</button>
        </div>
        <div className="bar">
          <select value={tg.objective} onChange={(e) => setTg({ ...tg, objective: e.target.value })}>
            <option value="">هدف…</option>{(objs.data || []).map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}
          </select>
          <select value={tg.enpi} onChange={(e) => setTg({ ...tg, enpi: e.target.value })}>
            <option value="">EnPI (اختیاری)</option>{(enpis.data || []).map((x) => <option key={x.id} value={x.id}>{x.code} — {x.name}</option>)}
          </select>
          <input type="number" placeholder="درصد صرفه‌جویی" style={{ width: 120 }} value={tg.pct} onChange={(e) => setTg({ ...tg, pct: e.target.value })} />
          <button disabled={!tg.objective || !tg.pct} onClick={addTarget}>افزودن هدف کمی</button>
        </div>
      </div>

      <div className="card">
        <h2>برنامه‌های اقدام</h2>
        {(plans.data || []).map((p) => (
          <div key={p.id} style={{ marginBottom: 12 }}>
            <b>{p.title}</b> <span className="sub">{FA[p.state]} · صرفه‌جویی مورد انتظار {p.expected_saving_kwh == null ? '—' : fa(p.expected_saving_kwh)} kWh · راستی‌آزمایی‌شده {fa(p.verified_saving_kwh)} kWh · هزینه واقعی {fa(p.actual_cost)}</span>
            <div className="sub">روش راستی‌آزمایی: {p.verification_method}</div>
            {p.tasks.map((t) => (
              <div key={t.id} className="bar">
                <span>• {t.title}</span><span className="sub">{FA[t.state]}</span>
                {NEXT[t.state] && <>
                  {NEXT[t.state] === 'verified' && <input type="number" placeholder="صرفه‌جویی تأییدشده (kWh)" style={{ width: 170 }} value={saving[t.id] || ''} onChange={(e) => setSaving({ ...saving, [t.id]: e.target.value })} />}
                  <button disabled={NEXT[t.state] === 'verified' && !saving[t.id]} onClick={() => advance(t)}>← {FA[NEXT[t.state]]}</button>
                </>}
              </div>))}
          </div>))}
        <div className="bar">
          <input placeholder="عنوان برنامه" value={pl.title} onChange={(e) => setPl({ ...pl, title: e.target.value })} />
          <input placeholder="روش راستی‌آزمایی" value={pl.verification_method} onChange={(e) => setPl({ ...pl, verification_method: e.target.value })} />
          <input type="number" placeholder="صرفه‌جویی مورد انتظار kWh" style={{ width: 190 }} value={pl.expected_saving_kwh} onChange={(e) => setPl({ ...pl, expected_saving_kwh: e.target.value })} />
          <button disabled={!pl.title.trim() || !pl.verification_method.trim()} onClick={addPlan}>افزودن برنامه</button>
        </div>
        <div className="bar">
          <select value={task.plan} onChange={(e) => setTask({ ...task, plan: e.target.value })}>
            <option value="">برنامه…</option>{(plans.data || []).map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}
          </select>
          <input placeholder="عنوان وظیفه" value={task.title} onChange={(e) => setTask({ ...task, title: e.target.value })} />
          <button disabled={!task.plan || !task.title.trim()} onClick={addTask}>افزودن وظیفه</button>
        </div>
      </div>
    </section>
  )
}
