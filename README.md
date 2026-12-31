# typedrip

Paste in JSON, get types out. One small binary, written in [Blood](https://github.com/anomalyco/blood).

```sh
$ echo '[{"id":1,"email":null},{"id":2,"email":"b@x.io","admin":true}]' | typedrip --name Users
export interface User {
  id: number;
  email: string | null;
  admin?: boolean;
}

export type Users = User[];
```

It writes **TypeScript, Python, Go, Rust and Blood**:

```sh
curl -s https://api.example.com/users | typedrip --name Users
typedrip data.json --lang rust > types.rs
typedrip day1.ndjson day2.ndjson --lang go    # files and lines are merged into one type
```

## Speed

Against [quicktype](https://github.com/glideapps/quicktype) 27.0.0 with its extra inference turned off, on an Apple M1, TypeScript output, median times including start-up:

| Input | typedrip | quicktype | typedrip peak memory | quicktype peak memory |
|---|---:|---:|---:|---:|
| 1 MB | 5 ms | 277 ms | 3 MB | 129 MB |
| 10 MB | 18 ms | 772 ms | 12 MB | 247 MB |
| 100 MB | 162 ms | 6.75 s | 102 MB | 1349 MB |

The files are generated arrays of nested records. Files are memory-mapped, so typedrip's peak is about the size of the input. Full results: [bench/results.md](bench/results.md). Run it yourself with `python3 bench/bench.py --typedrip ./typedrip`.

**quicktype does much more.** It has over 30 output languages, JSON Schema and GraphQL input, enums, date detection and conversion code. Use typedrip when you want plain types quickly, or your file is big.

## What it works out

- Keys that are sometimes missing become optional, and values that are sometimes `null` become nullable.
- Mixed integers and decimals become a decimal type. Other mixes become a union where the language has one.
- Objects keyed by ids, dates, versions, paths or status codes become dictionaries, not one type per key.
- Lists give singular names: `users` holds `User`.

## Build

You need Blood 0.0.28 and Clang 16 or newer (on a Mac, Xcode Command Line Tools).

```sh
blood test
blood build
./typedrip --help
```

## Limits

- It is new, and Blood itself is pre-alpha, so a later Blood release may not build this code.
- Strings are always strings: no dates, UUIDs or enums.
- Nesting deeper than 128 levels is refused.
- Recursive data gives `Node`, `Node2` and so on, not one recursive type.
- **Go:** mixed types become `any`, which rounds integers above 2^53. Struct tags can't name some keys (quotes, commas, emoji, some scripts); those fields are skipped, with a comment.
- **Rust:** needs `serde` and `serde_json`. A key that can be missing or `null` loses the difference when written back.
- **Blood:** mixed types become `std.json.Value`. An empty key is skipped, with a comment.

## Checks

`bench/compile_check.py` runs every file in `fixtures/` through all five languages, compiles the result with the real compiler, and decodes the original JSON into it.
