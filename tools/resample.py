"""Generate mirrored 24-point Blackman-windowed sinc phases for 376/375."""
from math import cos, pi, sin

for phase in range(189):
    values=[]
    for n in range(24):
        x=n-11-phase/376
        weight=.42+.5*cos(pi*x/12)+.08*cos(2*pi*x/12)
        values.append(weight*(sin(pi*x)/(pi*x) if x else 1))
    # Correct integer rounding at the centre so constant input stays exact.
    row=[round(v*16384/sum(values)) for v in values]
    row[11]+=16384-sum(row)
    assert sum(row)==16384 and max(map(abs,row))<32768
    assert sum(map(abs,row))*32768+8192 < 2**31
    print("{"+",".join(map(str,row))+"},")
