#!/bin/sh
# Run the kernels whose compilers exist. A missing compiler is SKIP, never PASS.
set -eu
cd "$(dirname "$0")"
fail=0
note() { printf '%s\n' "$1"; }

if command -v rustc >/dev/null 2>&1; then
  rustc --edition 2021 -O -o /tmp/unfold-fnv fnv1a64.rs
  got=$(printf 'UNFOLD\n' | /tmp/unfold-fnv)
  test "$got" = "be894d81acb83219"
  note "PASS rust fnv1a64 $got"
else
  note "SKIP rustc is not installed"
fi

if command -v gcc >/dev/null 2>&1; then
  gcc -std=c17 -O2 -o /tmp/unfold-reduce column_reduce.c
  got=$(printf '12\n3\n7\n9\n4\n' | /tmp/unfold-reduce)
  test "$got" = "5 35 3 12"
  note "PASS c column_reduce $got"
else
  note "SKIP gcc is not installed"
fi

if command -v g++ >/dev/null 2>&1; then
  g++ -std=c++20 -O2 -o /tmp/unfold-csv csv_record.cpp
  printf 'acacia\037baobab, fig\03712\n' > /tmp/unfold-csv-expected
  /tmp/unfold-csv 'acacia,"baobab, fig",12' > /tmp/unfold-csv-out
  printf 'acacia\037baobab, fig\03712\n' > /tmp/unfold-csv-expected
  cmp -s /tmp/unfold-csv-out /tmp/unfold-csv-expected
  note "PASS c++ csv_record"
else
  note "SKIP g++ is not installed"
fi

node --input-type=module << 'JS'
import { escapeHtml } from "./preview_escape.mjs";
const amp = String.fromCharCode(38);
const expected = `${amp}lt;b ${amp}amp; ${amp}quot;c${amp}quot;${amp}gt;`;
const got = escapeHtml('<b & "c">');
if (got !== expected) {
  console.error(got);
  process.exit(1);
}
JS
note "PASS javascript preview_escape"

node --experimental-strip-types assemble_document.ts "Field notes" 5 3 | grep -qx "2 5 3"
note "PASS typescript assemble_document"

python3 - << 'PY'
import sqlite3
from pathlib import Path
text = Path("observation.sql").read_text(encoding="utf-8")
create, select = text.split("SELECT", 1)
db = sqlite3.connect(":memory:")
db.executescript(create)
db.executemany(
    "INSERT INTO observation (plot, species, count) VALUES (?, ?, ?)",
    [("A", "acacia", 12), ("A", "baobab", 3), ("B", "acacia", 7), ("B", "fig", 9), ("C", "baobab", 4)],
)
rows = db.execute("SELECT " + select).fetchall()
expect = [("acacia", 2, 19, 7, 12), ("baobab", 2, 7, 3, 4), ("fig", 1, 9, 9, 9)]
if rows != expect:
    raise SystemExit(rows)
print("PASS sql observation", rows)
PY

if command -v go >/dev/null 2>&1; then
  got=$(printf 'naïve\n' | go run utf8_census.go)
  test "$got" = "7 6"
  note "PASS go utf8_census $got"
else
  note "SKIP go is not installed"
fi

if command -v dotnet >/dev/null 2>&1; then
  dotnet new console -n pathpol -o /tmp/unfold-pathpol --force >/dev/null
  cp path_policy.cs /tmp/unfold-pathpol/Program.cs
  dotnet run --project /tmp/unfold-pathpol -- notes/field.csv | grep -qx "accept relative-posix"
  note "PASS csharp path_policy"
else
  note "SKIP dotnet is not installed"
fi

if command -v solc >/dev/null 2>&1; then
  solc --bin basis_points.sol >/dev/null
  note "PASS solc basis_points compiled"
else
  note "SKIP solc is not installed; basis_points.sol was not compiled"
fi

note "done"
exit "$fail"
