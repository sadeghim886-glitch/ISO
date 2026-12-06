import { useState } from 'react'
import { api } from '../api'
import { fa } from '../jalali'
import { Msg, useAction, useLoad } from '../ui'

export default function Docs() {
  const docs = useLoad('/documents')
  const train = useLoad('/training-records/expiring?days=60')
  const { err, msg, run } = useAction()
  const [d, setD] = useState({ code: '', title: '', doc_type: 'procedure' })
  const [v, setV] = useState({ doc: '', key: '', note: '' })
  const reload = () => docs.reload()

  const create = run(async () => { await api('/documents', { method: 'POST', body: d }); setD({ code: '', title: '', doc_type: 'procedure' }); reload() }, 'مدرک ثبت شد.')
  const addVer = run(async () => { await api(`/documents/${v.doc}/versions`, { method: 'POST', body: { storage_key: v.key, change_note: v.note || null } }); setV({ doc: '', key: '', note: '' }); reload() }, 'نسخه جدید (پیش‌نویس) ثبت شد.')
  const approve = (id) => run(async () => { await api(`/document-versions/${id}/approve`, { method: 'POST' }); reload() })()
  const date = (s) => (s ? new Date(s).toLocaleDateString('fa-IR') : '—')

  return (
    <section>
      <Msg err={err || docs.err} msg={msg} />
      <div className="card scroll">
        <h2>اطلاعات مستند (بند ۷٫۵)</h2>
        <table>
          <thead><tr><th>کد</th><th>عنوان</th><th>نسخه جاری</th><th>بازنگری بعدی</th><th></th></tr></thead>
          <tbody>{(docs.data || []).map((x) => (
            <tr key={x.id}>
              <td>{x.code}</td><td>{x.title}</td><td>{x.current_version ? fa(x.current_version) : 'تأییدنشده'}</td>
              <td className={x.overdue ? 'bad' : ''}>{date(x.next_review)}{x.overdue ? ' (معوق)' : ''}</td>
              <td>{x.pending_version_id && <button onClick={() => approve(x.pending_version_id)}>تأیید پیش‌نویس</button>}</td>
            </tr>))}</tbody>
        </table>
        <div className="bar">
          <input placeholder="کد (EnMS-P-01)" style={{ width: 130 }} value={d.code} onChange={(e) => setD({ ...d, code: e.target.value })} />
          <input placeholder="عنوان" value={d.title} onChange={(e) => setD({ ...d, title: e.target.value })} />
          <select value={d.doc_type} onChange={(e) => setD({ ...d, doc_type: e.target.value })}>
            <option value="policy">سیاست</option><option value="procedure">رویه</option><option value="record">سابقه</option><option value="form">فرم</option></select>
          <button disabled={!d.code.trim() || !d.title.trim()} onClick={create}>ثبت مدرک</button>
        </div>
        <div className="bar">
          <select value={v.doc} onChange={(e) => setV({ ...v, doc: e.target.value })}>
            <option value="">مدرک…</option>{(docs.data || []).map((x) => <option key={x.id} value={x.id}>{x.code}</option>)}</select>
          <input placeholder="کلید فایل در فضای ذخیره‌سازی" dir="ltr" value={v.key} onChange={(e) => setV({ ...v, key: e.target.value })} />
          <input placeholder="شرح تغییر" value={v.note} onChange={(e) => setV({ ...v, note: e.target.value })} />
          <button disabled={!v.doc || !v.key.trim()} onClick={addVer}>ثبت نسخه</button>
        </div>
        <div className="sub">بارگذاری خود فایل به فضای ذخیره‌سازی (MinIO/S3) هنوز پیاده نشده؛ فقط کلید و چک‌سام ثبت می‌شود.</div>
      </div>
      <div className="card">
        <h2>آموزش‌های در آستانه انقضا (۶۰ روز)</h2>
        {(train.data || []).length === 0 && <div className="sub">موردی نیست.</div>}
        {(train.data || []).map((t) => <div key={t.id} className="sub">• {t.title} — تا {date(t.valid_until)}</div>)}
      </div>
    </section>
  )
}
