"""Convert the shared hand-drawn camera grid to a compact palette index."""
from pathlib import Path
import sys

rows = Path(sys.argv[1]).read_text(encoding="ascii").splitlines()
assert len(rows) == 28
assert all(len(row) == 66 and row.isdigit() for row in rows)
for row in rows:
    print(",".join(str(int(row[i]) * 16 + int(row[i + 1])) for i in range(0, 66, 2)) + ",")
