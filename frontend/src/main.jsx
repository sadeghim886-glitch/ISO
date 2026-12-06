import React from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import { initAuth } from './auth'
import './styles.css'

const root = createRoot(document.getElementById('root'))
initAuth()
  .then((user) => root.render(<App user={user} />))
  .catch((e) => root.render(<p className="err">ورود ناموفق: {String(e?.message || e)}</p>))
