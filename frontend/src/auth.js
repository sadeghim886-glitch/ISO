import Keycloak from 'keycloak-js'

const disabled = import.meta.env.VITE_AUTH_DISABLED === 'true'
let kc = null

export async function initAuth() {
  if (disabled) return { name: 'Dev User' }
  kc = new Keycloak({ url: import.meta.env.VITE_KC_URL, realm: import.meta.env.VITE_KC_REALM, clientId: import.meta.env.VITE_KC_CLIENT })
  await kc.init({ onLoad: 'login-required', pkceMethod: 'S256', checkLoginIframe: false })
  return { name: kc.tokenParsed?.name || kc.tokenParsed?.preferred_username || '' }
}

export async function getToken() {
  if (!kc) return null
  try { await kc.updateToken(30) } catch { kc.login() }
  return kc.token
}

export const logout = () => (kc ? kc.logout() : location.reload())
