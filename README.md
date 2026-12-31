[![typedrip: know when an API changes, before your code breaks](docs/typedrip.png)](docs/typedrip.mp4)

# typedrip

Know when an API changes, before your code breaks. And get types from any JSON. One small binary, written in [Blood](https://github.com/anomalyco/blood).

[Watch the 25-second film](docs/typedrip.mp4)

## Catch API changes

```sh
$ typedrip diff old.json new.json
BREAKING  [].id     was integer, now string
BREAKING  [].email  can now be null
BREAKING  [].plan   removed
BREAKING  [].price  was integer, now decimal
ok        [].trial  new field, boolean

5 changes, 4 breaking
```

Values are ignored; only fields and types count. It exits with 1 when a change can break code that reads the data, so it works in CI:

```sh
curl -s https://api.example.com/users | typedrip diff saved.json -
```

Add `--json` for scripts and agents. It only knows what your samples show: a field that is `null` in one sample and text in the other is reported even if the API always allowed both. Save several responses in one file, one per line, for fewer false alarms.

## Get types from JSON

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

The files are generated arrays of nested records. A single JSON document is memory-mapped, so typedrip's peak is about the size of the input. Full results: [bench/results.md](bench/results.md). Run it yourself with `python3 bench/bench.py --typedrip ./typedrip`.

**Very large input.** JSON lines (logs, exports) are read in pieces, so memory stays flat. Single runs with 1 GB of generated records on the same Mac:

| 1 GB input | typedrip | quicktype |
|---|---|---|
| JSON lines | 1.9 s, 2 MB | not measured |
| One big array | 4.7 s, 1 GB | out of memory at Node's default 4 GB heap limit |

quicktype did finish a 500 MB array, in 26 s with 3.6 GB.

**quicktype does much more.** It has over 30 output languages, JSON Schema and GraphQL input, enums, date detection and conversion code. Use typedrip when you want plain types quickly, or your file is big.

## What it works out

- Keys that are sometimes missing become optional, and values that are sometimes `null` become nullable.
- Mixed integers and decimals become a decimal type. Other mixes become a union where the language has one.
- Objects keyed by ids, dates, versions, paths or status codes become dictionaries, not one type per key.
- Lists give singular names: `users` holds `User`.

## Build

You need Blood 0.0.28 and Clang 16 or newer (on a Mac, Xcode Command Line Tools).

```sh
git clone https://github.com/antonyderoshan/typedrip && cd typedrip
blood test
blood build
./typedrip --help
```

## Limits

- It is new, and Blood itself is pre-alpha, so a later Blood release may not build this code.
- Built and tested on an Apple silicon Mac only so far.
- Strings are always strings: no dates, UUIDs or enums.
- Nesting deeper than 128 levels is refused.
- Recursive data gives `Node`, `Node2` and so on, not one recursive type.
- **Go:** mixed types become `any`, which rounds integers above 2^53. Struct tags can't name some keys (quotes, commas, emoji, some scripts); those fields are skipped, with a comment.
- **Rust:** needs `serde` and `serde_json`. A key that can be missing or `null` loses the difference when written back.
- **Blood:** mixed types become `std.json.Value`. An empty key is skipped, with a comment.

## Checks

`bench/compile_check.py` runs every file in `fixtures/` through all five languages, compiles the result with the real compiler, and decodes the original JSON into it.

The film and the image are code too: see `media/` (`npm install`, `node sound.mjs out/sound.wav`, `node render.mjs film out/film.mp4 out/sound.wav`; needs Chrome and FFmpeg).

## License

[MIT](LICENSE). typedrip is an independent project, not affiliated with Anomaly or quicktype.
