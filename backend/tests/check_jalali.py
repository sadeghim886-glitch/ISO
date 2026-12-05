import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from datetime import date, timedelta
import jalali as J

# Known anchors (Nowruz and today's date)
assert J.to_gregorian(1403, 1, 1) == date(2024, 3, 20)
assert J.to_gregorian(1404, 1, 1) == date(2025, 3, 21)
assert J.to_gregorian(1405, 1, 1) == date(2026, 3, 21)
assert J.to_jalali(date(2026, 11, 23)) == (1405, 9, 2)
assert J.is_leap(1403) and not J.is_leap(1404) and not J.is_leap(1405)
assert J.month_length(1403, 12) == 30 and J.month_length(1404, 12) == 29
# Round trip over 80 years, consecutive days must be consecutive Jalali days
d = date(1980, 1, 1); prev = J.to_jalali(d)
while d < date(2060, 1, 1):
    d += timedelta(days=1); cur = J.to_jalali(d)
    assert J.to_gregorian(*cur) == d
    ok = (cur[0], cur[1], cur[2]) == (prev[0], prev[1], prev[2] + 1) or cur[2] == 1
    assert ok, (d, prev, cur)
    prev = cur
# Periods are contiguous and cover the year
ps = J.month_periods(1405)
assert len(ps) == 12 and all(ps[i][2] == ps[i + 1][1] for i in range(11))
assert ps[0][1].isoformat() == "2026-03-20T20:30:00+00:00"      # 00:00 Tehran (UTC+3:30) on 21 Mar
print("jalali checks passed")
