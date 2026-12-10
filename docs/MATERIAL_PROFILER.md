# Material profiler

`app/domains/material` measures text the caller already holds.

It classifies CSV, TSV, JSON, Markdown, or prose. For a table it records column names, whether each column is an integer or text, and the data-row count. It returns the SHA-256 of the UTF-8 bytes. Expected failures use `Result`: empty input, a NUL byte, a character cap of 400000, a row cap of 5000, a column cap of 32, broken JSON, and CSV rows that do not match the header.

The profiler does not call a model, does not open a database, and does not save a workspace. A missing model still fails closed in the existing materializer. This domain is not wired into `app.main`.

`register_domain` only adds a health check. The check profiles the fixed text `plot,count\nA,1\n` and raises if that profile fails.

## Language kernels

`ci/language-kernels/` holds ten programs. Each one owns one function:

| Language | File | Function |
| --- | --- | --- |
| Python | `app/domains/material/profile.py` | Classify and measure caller-supplied text |
| TypeScript | `assemble_document.ts` | Build a two-metric document from integer counts |
| JavaScript | `preview_escape.mjs` | Escape `& < > "` for HTML text |
| Rust | `fnv1a64.rs` | FNV-1a 64 of stdin |
| C | `column_reduce.c` | Exact count, sum, min, and max of integers on stdin |
| C++ | `csv_record.cpp` | Split one RFC 4180 record |
| Go | `utf8_census.go` | Reject invalid UTF-8 and count bytes and code points |
| C# | `path_policy.cs` | Accept only a relative path without credential-like names |
| SQL | `observation.sql` | Group example observations by species |
| Solidity | `basis_points.sol` | Floor of `amount * bps / 10000` for `bps` from 0 through 10000 |

`check.sh` runs a compiler only when it is installed. A missing compiler is printed as `SKIP`. It is not a pass. The script does not fetch toolchains and does not report a skipped language as verified.
