import { useEffect, useState } from 'react'
import { api } from './api'
import { logout } from './auth'
import { MONTHS, today, fa } from './jalali'
import Balance from './pages/Balance'
import Baseline from './pages/Baseline'
import Pfd from './pages/Pfd'
import Energy from './pages/Energy'
import Plans from './pages/Plans'
import Quality from './pages/Quality'
import Docs from './pages/Docs'

const TABS = [['energy', 'بازنگری و SEU'], ['baseline', 'خط مبنا و EnPI'], ['balance', 'ترازنامه انرژی'], ['pfd', 'PFD'],
  ['plans', 'اهداف و اقدام‌ها'], ['quality', 'ممیزی و CAPA'], ['docs', 'مستندات']]

export default function App({ user }) {
  const [tab, setTab] = useState('energy')
  const [me, setMe] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => { api('/me').then(setMe).catch((e) => setErr(e.message)) }, [])
  const t = today()
  return (
    <div className="app">
      <header>
        <h1>مدیریت انرژی ISO 50001</h1>
        <div className="sub">
          امروز: {fa(t.jd)} {MONTHS[t.jm - 1]} {fa(t.jy, { useGrouping: false })} · {user.name}
          {me && <> · نقش‌ها: {me.roles.join('، ') || '—'}</>}
          {' · '}<button className="link" onClick={logout}>خروج</button>
        </div>
        {err && <div className="err">{err}</div>}
      </header>
      <nav className="tabs">
        {TABS.map(([k, n]) => <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{n}</button>)}
      </nav>
      {tab === 'energy' && <Energy />}
      {tab === 'balance' && <Balance />}
      {tab === 'baseline' && <Baseline />}
      {tab === 'pfd' && <Pfd />}
      {tab === 'plans' && <Plans />}
      {tab === 'quality' && <Quality />}
      {tab === 'docs' && <Docs />}
    </div>
  )
}
