import { useState } from 'react'
import { api } from '../api'
import { fa } from '../jalali'
import { Msg, useAction, useLoad } from '../ui'

const NEXT = { open: 'analysis', analysis: 'action', action: 'verification', verification: 'closed' }
const ST = { open: 'باز', analysis: 'تحلیل علت', action: 'اقدام', verification: 'راستی‌آزمایی', closed: 'بسته' }
const SEV = { observation: 'مشاهده', minor: 'جزئی', major: 'عمده' }

export default function Quality() {
  const audits = useLoad('/audits')
  const ncs = useLoad('/nonconformities')
  const mr = useLoad('/management-reviews/preview')
  const { err, msg, run } = useAction()
  const reload = () => { audits.reload(); ncs.reload(); mr.reload() }
  const [a, setA] = useState({ title: '', scope: '' })
  const [f, setF] = useState({ audit: '', clause: '', description: '', severity: 'minor' })
  const [nc, setNc] = useState('')
  const [rc, setRc] = useState({})        // root cause drafts per NC
  const [cp, setCp] = useState({})        // CAPA drafts per NC
  const [vf, setVf] = useState({})        // verification notes per CAPA

  const planAudit = run(async () => { await api('/audits', { method: 'POST', body: { title: a.title, scope: a.scope || null } }); setA({ title: '', scope: '' }); reload() })
  const addFinding = run(async () => {
    const r = await api(`/audits/${f.audit}/findings`, { method: 'POST', body: { iso_clause: f.clause || null, description: f.description, severity: f.severity } })
    setF({ ...f, description: '' }); reload(); return r
  }, 'یافته ثبت شد (برای جزئی/عمده خودکار عدم‌انطباق ساخته می‌شود).')
  const addNc = run(async () => { await api('/nonconformities', { method: 'POST', body: { description: nc, source: 'manual' } }); setNc(''); reload() })
  const advance = (n) => run(async () => { await api(`/nonconformities/${n.id}/advance`, { method: 'POST', body: { to: NEXT[n.state], root_cause: rc[n.id] || undefined } }); reload() })()
  const addCapa = (n) => run(async () => {
    const d = cp[n.id] || {}
    await api(`/nonconformities/${n.id}/capa`, { method: 'POST', body: { kind: d.kind || 'corrective', description: d.description } }); setCp({ ...cp, [n.id]: {} }); reload()
  })()
  const doneCapa = (id) => run(async () => { await api(`/capa/${id}/complete`, { method: 'POST' }); reload() })()
  const verifyCapa = (id, ok) => run(async () => { await api(`/capa/${id}/verify`, { method: 'POST', body: { effective: ok, note: vf[id] || '' } }); reload() })()
  const createMr = run(async () => { await api('/management-reviews', { method: 'POST', body: { held_on: new Date().toISOString().slice(0, 10), outputs: {} } }); reload() }, 'بازنگری مدیریت ثبت شد.')

  return (
    <section>
      <Msg err={err || audits.err || ncs.err} msg={msg} />
      <div className="card">
        <h2>ممیزی داخلی (بند ۹٫۲)</h2>
        {(audits.data || []).map((x) => (
          <div key={x.id} className="sub">• {x.title} · {x.state} · مشاهده {fa(x.findings.observation)} / جزئی {fa(x.findings.minor)} / عمده {fa(x.findings.major)}</div>))}
        <div className="bar">
          <input placeholder="عنوان ممیزی" value={a.title} onChange={(e) => setA({ ...a, title: e.target.value })} />
          <input placeholder="دامنه" value={a.scope} onChange={(e) => setA({ ...a, scope: e.target.value })} />
          <button disabled={!a.title.trim()} onClick={planAudit}>برنامه‌ریزی ممیزی</button>
        </div>
        <div className="bar">
          <select value={f.audit} onChange={(e) => setF({ ...f, audit: e.target.value })}>
            <option value="">ممیزی…</option>{(audits.data || []).map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}
          </select>
          <input placeholder="بند (مثلاً 6.6)" style={{ width: 110 }} value={f.clause} onChange={(e) => setF({ ...f, clause: e.target.value })} />
          <input placeholder="شرح یافته" value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
          <select value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value })}>{Object.entries(SEV).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <button disabled={!f.audit || !f.description.trim()} onClick={addFinding}>ثبت یافته</button>
        </div>
      </div>

      <div className="card">
        <h2>عدم‌انطباق و اقدام اصلاحی (بند ۱۰٫۲)</h2>
        {(ncs.data || []).map((n) => (
          <div key={n.id} style={{ borderBottom: '1px solid var(--bd)', padding: '8px 0' }}>
            <b>{n.description}</b> <span className="sub">{SEV[n.severity] || '—'} · {ST[n.state]}</span>
            {n.state === 'analysis' && <div className="bar"><input style={{ minWidth: 260 }} placeholder="علت ریشه‌ای" value={rc[n.id] ?? n.root_cause ?? ''} onChange={(e) => setRc({ ...rc, [n.id]: e.target.value })} /></div>}
            {n.root_cause && n.state !== 'analysis' && <div className="sub">علت ریشه‌ای: {n.root_cause}</div>}
            {n.capa.map((x) => (
              <div key={x.id} className="bar">
                <span>↳ [{x.kind}] {x.description}</span>
                {!x.done_at && n.state !== 'closed' && <button onClick={() => doneCapa(x.id)}>انجام شد</button>}
                {x.done_at && !x.effectiveness_checked && <>
                  <input placeholder="یادداشت اثربخشی" style={{ width: 170 }} value={vf[x.id] || ''} onChange={(e) => setVf({ ...vf, [x.id]: e.target.value })} />
                  <button disabled={(vf[x.id] || '').length < 3} onClick={() => verifyCapa(x.id, true)}>اثربخش</button>
                </>}
                {x.effectiveness_checked && <span className="ok">اثربخشی تأیید شد</span>}
              </div>))}
            {n.state === 'action' && <div className="bar">
              <select value={(cp[n.id] || {}).kind || 'corrective'} onChange={(e) => setCp({ ...cp, [n.id]: { ...cp[n.id], kind: e.target.value } })}>
                <option value="correction">اصلاح</option><option value="corrective">اصلاحی</option><option value="preventive">پیشگیرانه</option></select>
              <input placeholder="شرح اقدام" value={(cp[n.id] || {}).description || ''} onChange={(e) => setCp({ ...cp, [n.id]: { ...cp[n.id], description: e.target.value } })} />
              <button disabled={!(cp[n.id] || {}).description} onClick={() => addCapa(n)}>افزودن CAPA</button>
            </div>}
            {NEXT[n.state] && <button onClick={() => advance(n)}>← {ST[NEXT[n.state]]}</button>}
          </div>))}
        <div className="bar">
          <input placeholder="شرح عدم‌انطباق جدید" style={{ minWidth: 260 }} value={nc} onChange={(e) => setNc(e.target.value)} />
          <button disabled={!nc.trim()} onClick={addNc}>ثبت</button>
        </div>
      </div>

      <div className="card">
        <h2>ورودی‌های بازنگری مدیریت (بند ۹٫۳)</h2>
        {mr.data && <div className="kv">
          <div><b>{fa(mr.data.targets_met)} / {fa(mr.data.targets_total)}</b><span>اهداف محقق‌شده</span></div>
          <div><b>{fa(mr.data.overdue_capa)}</b><span>CAPA معوق</span></div>
          <div><b>{fa(mr.data.approved_baselines)}</b><span>خط مبنای تأییدشده</span></div>
          <div><b>{fa(Object.entries(mr.data.nonconformities_by_state).filter(([k]) => k !== 'closed').reduce((s, [, v]) => s + v, 0))}</b><span>عدم‌انطباق باز</span></div>
        </div>}
        <button onClick={createMr}>ثبت بازنگری مدیریت با این ورودی‌ها</button>
      </div>
    </section>
  )
}
