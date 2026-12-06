// Jalali calendar (port of jalaali-js; validated against Python backend and Intl).
const BREAKS = [-61, 9, 38, 199, 426, 686, 756, 818, 1111, 1181, 1210, 1635, 2060, 2097, 2192, 2262, 2324, 2394, 2456, 3178]
const div = (a, b) => ~~(a / b)
const mod = (a, b) => a - ~~(a / b) * b

function jalCal(jy) {
  const gy = jy + 621
  let leapJ = -14, jp = BREAKS[0], jump = 0
  if (jy < jp || jy >= BREAKS[BREAKS.length - 1]) throw new Error('Invalid Jalali year ' + jy)
  for (let i = 1; i < BREAKS.length; i++) {
    const jm = BREAKS[i]
    jump = jm - jp
    if (jy < jm) break
    leapJ += div(jump, 33) * 8 + div(mod(jump, 33), 4)
    jp = jm
  }
  let n = jy - jp
  leapJ += div(n, 33) * 8 + div(mod(n, 33) + 3, 4)
  if (mod(jump, 33) === 4 && jump - n === 4) leapJ += 1
  const leapG = div(gy, 4) - div((div(gy, 100) + 1) * 3, 4) - 150
  const march = 20 + leapJ - leapG
  if (jump - n < 6) n = n - jump + div(jump + 4, 33) * 33
  let leap = mod(mod(n + 1, 33) - 1, 4)
  if (leap === -1) leap = 4
  return { leap, gy, march }
}
const g2d = (gy, gm, gd) => {
  const d = div((gy + div(gm - 8, 6) + 100100) * 1461, 4) + div(153 * mod(gm + 9, 12) + 2, 5) + gd - 34840408
  return d - div(div(gy + 100100 + div(gm - 8, 6), 100) * 3, 4) + 752
}
const d2g = (jdn) => {
  let j = 4 * jdn + 139361631
  j += div(div(4 * jdn + 183187720, 146097) * 3, 4) * 4 - 3908
  const i = div(mod(j, 1461), 4) * 5 + 308
  const gd = div(mod(i, 153), 5) + 1, gm = mod(div(i, 153), 12) + 1
  return { gy: div(j, 1461) - 100100 + div(8 - gm, 6), gm, gd }
}
const j2d = (jy, jm, jd) => {
  const r = jalCal(jy)
  return g2d(r.gy, 3, r.march) + (jm - 1) * 31 - div(jm, 7) * (jm - 7) + jd - 1
}
const d2j = (jdn) => {
  const gy = d2g(jdn).gy
  let jy = gy - 621
  const r = jalCal(jy)
  let k = jdn - g2d(gy, 3, r.march)
  if (k >= 0) {
    if (k <= 185) return { jy, jm: 1 + div(k, 31), jd: mod(k, 31) + 1 }
    k -= 186
  } else {
    jy -= 1; k += 179
    if (r.leap === 1) k += 1
  }
  return { jy, jm: 7 + div(k, 30), jd: mod(k, 30) + 1 }
}

export const MONTHS = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند']
export const isLeap = (jy) => jalCal(jy).leap === 0
export const monthLength = (jy, jm) => (jm <= 6 ? 31 : jm <= 11 ? 30 : isLeap(jy) ? 30 : 29)
export const toGregorian = (jy, jm, jd) => { const { gy, gm, gd } = d2g(j2d(jy, jm, jd)); return { gy, gm, gd } }
export const toJalali = (date) => d2j(g2d(date.getFullYear(), date.getMonth() + 1, date.getDate()))
export const today = () => toJalali(new Date())
export const label = (jy, jm) => `${jy}-${String(jm).padStart(2, '0')}`
export const fa = (n, o = {}) => Number(n).toLocaleString('fa-IR', o)
export const normDigits = (s) => String(s).replace(/[۰-۹]/g, (d) => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d)).replace(/[٠-٩]/g, (d) => '٠١٢٣٤٥٦٧٨٩'.indexOf(d)).replace(/٫/g, '.')
// ISO instant for local midnight of a Jalali day in Tehran (UTC+03:30; Iran abolished DST in 2022)
export const isoTehran = (jy, jm, jd) => {
  const { gy, gm, gd } = toGregorian(jy, jm, jd)
  return `${gy}-${String(gm).padStart(2, '0')}-${String(gd).padStart(2, '0')}T00:00:00+03:30`
}
