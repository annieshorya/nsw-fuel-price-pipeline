"""Convert FuelCheck monthly price-history .xlsx files to CSV for the Snowflake RAW.PRICE_HISTORY load.

- finds the header row (some months have title rows above it)
- writes dates as YYYY-MM-DD HH:MM:SS (the first format stg_price_history tries)
- skips fully blank rows; leaves every other value as-is (cleaning happens in dbt)
usage: python xlsx_to_csv.py <out_dir> file1.xlsx [file2.xlsx ...]
"""
import csv, datetime as dt, sys
from collections import Counter
from pathlib import Path
import openpyxl

HEADER = ["ServiceStationName", "Address", "Suburb", "Postcode", "Brand", "FuelCode", "PriceUpdatedDate", "Price"]

def fmt(v):
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, float) and v.is_integer():
        return str(int(v)) if abs(v) > 1000 else repr(v)   # postcodes as 2549, prices keep .0
    return str(v).strip()

out_dir = Path(sys.argv[1])
for p in map(Path, sys.argv[2:]):
    ws = openpyxl.load_workbook(p, read_only=True).worksheets[0]
    rows = ws.iter_rows(values_only=True)
    for skipped, r in enumerate(rows):
        if r and [str(c).strip() if c else "" for c in r[:8]] == HEADER:
            break
    else:
        sys.exit(f"{p.name}: header row not found")
    n, blank, types = 0, 0, Counter()
    out = out_dir / (p.stem.lower() + ".csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        for r in rows:
            r = list(r[:8]) + [None] * (8 - len(r[:8]))
            if all(c is None or str(c).strip() == "" for c in r):
                blank += 1
                continue
            types[type(r[6]).__name__] += 1
            w.writerow([fmt(c) for c in r])
            n += 1
    print(f"{out.name}: {n:,} rows (header after {skipped} title rows, {blank} blank skipped, date types {dict(types)})")
