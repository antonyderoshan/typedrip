# Benchmark

Apple M1, 8 cores, 16.0 GiB RAM, macOS 26.1. typedrip binary sha256 61ba13de70b0, quicktype 27.0.0, node v26.12.1, Python 3.15.2.
Load average 7.4 at the start and 5.4 at the end. 2026-12-31 16:01 +0530.

Output language: `ts`. One untimed warm-up per tool and size, then interleaved runs.

| Input | Tool | Runs | Median wall | Range | Median CPU | Peak RSS (max) | Output lines |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 MB | typedrip | 7 | 5 ms | 4 ms to 5 ms | 3 ms | 3 MB | 63 |
| 1 MB | quicktype (default) | 7 | 298 ms | 283 ms to 302 ms | 455 ms | 134 MB | 360 |
| 1 MB | quicktype (types only) | 7 | 277 ms | 271 ms to 368 ms | 431 ms | 129 MB | 63 |
| 10 MB | typedrip | 7 | 18 ms | 18 ms to 20 ms | 17 ms | 12 MB | 63 |
| 10 MB | quicktype (default) | 7 | 819 ms | 791 ms to 865 ms | 1.39 s | 246 MB | 360 |
| 10 MB | quicktype (types only) | 7 | 772 ms | 766 ms to 870 ms | 1.29 s | 247 MB | 63 |
| 100 MB | typedrip | 7 | 162 ms | 159 ms to 172 ms | 159 ms | 102 MB | 63 |
| 100 MB | quicktype (default) | 3 | 6.30 s | 6.07 s to 7.19 s | 7.73 s | 1250 MB | 475 |
| 100 MB | quicktype (types only) | 3 | 6.75 s | 6.43 s to 7.26 s | 8.79 s | 1349 MB | 63 |

Cases that took over 4 s in warm-up got 3 runs and those over 30 s got 1, instead of 7 (inputs affected: 100 MB).

Commands:

- typedrip: `typedrip --lang ts FILE`
- quicktype (default): `node index.js --lang ts --src-lang json --top-level Root FILE`
- quicktype (types only): `node index.js --lang ts --src-lang json --top-level Root --no-maps --no-enums --no-date-times --no-integer-strings --no-uuids --no-boolean-strings --just-types FILE`

"types only" turns off every quicktype inference pass that has a flag, and asks for bare types without conversion code. MB is 1,000,000 bytes. Times include process start-up. CPU is user plus system time over all threads.
