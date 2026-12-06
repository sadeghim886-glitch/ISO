import assert from 'node:assert'
import { toGregorian, toJalali, isLeap, monthLength, label } from '../src/jalali.js'
const eq = (a, b) => assert.deepStrictEqual(a, b)
eq(toGregorian(1403, 1, 1), { gy: 2024, gm: 3, gd: 20 })
eq(toGregorian(1404, 1, 1), { gy: 2025, gm: 3, gd: 21 })
eq(toGregorian(1405, 1, 1), { gy: 2026, gm: 3, gd: 21 })
eq(toJalali(new Date(2026, 10, 23)), { jy: 1405, jm: 9, jd: 2 })
assert(isLeap(1403) && !isLeap(1404)); eq(monthLength(1403, 12), 30); eq(monthLength(1404, 12), 29)
eq(label(1405, 3), '1405-03')
// Cross-check against ICU's Persian calendar over 1380..1440 (every day)
const f = new Intl.DateTimeFormat('en-u-ca-persian-nu-latn', { year: 'numeric', month: 'numeric', day: 'numeric', timeZone: 'UTC' })
let bad = 0, n = 0
for (let t = Date.UTC(2001, 0, 1); t < Date.UTC(2062, 0, 1); t += 86400000) {
  const d = new Date(t), p = Object.fromEntries(f.formatToParts(d).map((x) => [x.type, x.value]))
  const mine = toJalali(new Date(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()))
  n++; if (mine.jy !== +p.year || mine.jm !== +p.month || mine.jd !== +p.day) bad++
}
console.log(`checked ${n} days vs ICU, mismatches: ${bad}`)
assert.strictEqual(bad, 0)
console.log('jalali.js checks passed')
