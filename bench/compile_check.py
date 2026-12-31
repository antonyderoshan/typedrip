#!/usr/bin/env python3
"""Check generated types with the real compilers. Python stdlib only.

usage: compile_check.py --typedrip PATH [--lang ts,py,go,rust,blood] [--only NAME,...]
                        [--work DIR] [--blood-decode] [--ndjson-root line|array]
       compile_check.py --quicktype PATH ...      (harness self-test, no typedrip needed)

Every file in fixtures/ goes through every language, then:
  check   ts: tsc --strict      py: import, then resolve every annotation
          go: go vet, gofmt -l  rust: cargo check, one crate with a module per fixture
          blood: blood check
  decode  the original JSON must fit the generated Root type:
          ts: assigned as a typed literal   py: checked against the TypedDicts
          go, rust: decoded, encoded again and compared (go also refuses unknown fields)
          blood: std.json.decode in a test, only with --blood-decode (slow)

Exits 1 if anything fails, including a missing compiler. At most 4 jobs run at once.
Tools come from PATH, or from TSC, PYTHON, GO, GOFMT, CARGO, BLOOD, NODE. The rest of
the environment (GOCACHE, CARGO_HOME, RUSTUP_HOME, ...) is passed on. cargo needs the
network, or a filled CARGO_HOME, for serde and serde_json.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
from bench import NO_INFERENCE

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(os.path.dirname(HERE), "fixtures")
LANGS = ["ts", "py", "go", "rust", "blood"]
EXT = {"ts": "ts", "py": "py", "go": "go", "rust": "rs", "blood": "blood"}
QUICKTYPE_FLAGS = {"ts": ["--just-types"], "py": ["--just-types"], "go": ["--just-types-and-package"], "rust": [], "blood": []}


def tool(env, name):
    return os.environ.get(env) or shutil.which(name) or name


def run(cmd, cwd=None, env=None, timeout=600):
    """Returns (exit code, stdout, stderr); 127 when the program is missing."""
    try:
        p = subprocess.run(cmd, cwd=cwd, env=dict(os.environ, **(env or {})), stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")
    except FileNotFoundError:
        return 127, "", "not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "", "timed out after %d s: %s" % (timeout, " ".join(cmd))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


class Results:
    def __init__(self):
        self.cells = {}  # (lang, name) -> {"check": ..., "decode": ..., "why": [...]}

    def cell(self, lang, name):
        return self.cells.setdefault((lang, name), {"gen": "-", "check": "-", "decode": "-", "why": []})

    def ok(self, lang, name, stage, mark="ok"):
        c = self.cell(lang, name)
        if c[stage] != "FAIL":
            c[stage] = mark

    def fail(self, lang, name, stage, why):
        c = self.cell(lang, name)
        c[stage] = "FAIL"
        c["why"].append("%s: %s" % (stage, why.strip()[:1500]))


class Fixture:
    def __init__(self, file, ndjson_root):
        self.path = os.path.join(FIXTURES, file)
        self.name = re.sub(r"\W", "_", os.path.splitext(file)[0])
        with open(self.path, encoding="utf-8") as f:
            text = f.read()
        if file.endswith(".ndjson"):
            docs = [json.loads(line) for line in text.splitlines() if line.strip()]
            self.docs = docs if ndjson_root == "line" else [docs]
        else:
            self.docs = [json.loads(text)]


# ---- comparing a decoded and re-encoded document with the original ----

def go_key_ok(k):
    """encoding/json ignores a struct tag with any other name, so Go cannot map such keys."""
    return bool(k) and all(c in "!#$%&()*+-./:;<=>?@[]^_{|}~ " or unicodedata.category(c)[0] == "L"
                           or unicodedata.category(c) == "Nd" for c in k)


def prune(v, dropped):
    if isinstance(v, dict):
        dropped.update(k for k in v if not go_key_ok(k))
        return {k: prune(x, dropped) for k, x in v.items() if go_key_ok(k)}
    return [prune(x, dropped) for x in v] if isinstance(v, list) else v


def difference(a, b, is_empty, at="$"):
    """The first path where b differs from a. Object members that are empty count as missing."""
    if isinstance(a, dict) and isinstance(b, dict):
        for k in list(a) + [k for k in b if k not in a]:
            x, y = a.get(k), b.get(k)
            if is_empty(x) and is_empty(y):
                continue
            d = difference(x, y, is_empty, "%s[%s]" % (at, json.dumps(k, ensure_ascii=False)))
            if d:
                return d
        return None
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return next(filter(None, (difference(x, y, is_empty, "%s[%d]" % (at, i))
                                  for i, (x, y) in enumerate(zip(a, b)))), None)
    num = (int, float)
    if isinstance(a, num) and isinstance(b, num) and not isinstance(a, bool) and not isinstance(b, bool):
        same = float(a) == float(b) if isinstance(a, float) or isinstance(b, float) or abs(a) >= 2**63 else a == b
    else:
        same = type(a) is type(b) and a == b
    return None if same else "%s was %s, came back as %s" % (at, json.dumps(a)[:80], json.dumps(b)[:80])


def judge(res, lang, fx, docs, got, is_empty, mark="ok"):
    """got is the decoder program's answer: {"error": str} or {"docs": [json text]}."""
    if got.get("error"):
        return res.fail(lang, fx.name, "decode", got["error"])
    for a, text in zip(docs, got.get("docs") or []):
        d = difference(a, json.loads(text), is_empty) if text else None
        if d:
            return res.fail(lang, fx.name, "decode", "value changed: " + d)
    if len(got.get("docs") or []) != len(docs):
        return res.fail(lang, fx.name, "decode", "decoder returned %d of %d documents" % (len(got.get("docs") or []), len(docs)))
    res.ok(lang, fx.name, "decode", mark)


def blame(output, pattern, names):
    """Group compiler output lines by the fixture named in them."""
    hit = {}
    for line in output.splitlines():
        m = re.search(pattern, line)
        if m and m.group(1) in names:
            hit.setdefault(m.group(1), []).append(line)
    return {n: "\n".join(lines[:8]) for n, lines in hit.items()}


# ---- one checker per language: (results, {name: (fixture, source)}, work dir, args) ----

def check_ts(res, items, d, args):
    left = dict(items)
    decode = set(items)
    write(d + "/package.json", '{"type":"module"}\n')
    for n, (fx, src) in items.items():
        write("%s/f_%s.ts" % (d, n), src)
        lines = ['import type { Root } from "./f_%s.js";' % n]
        lines += ["export const v%d: Root = %s;" % (i, json.dumps(doc)) for i, doc in enumerate(fx.docs)]
        write("%s/check_%s.ts" % (d, n), "\n".join(lines) + "\n")
    # tsc hides type errors while any file has a syntax error, so go again without the bad files.
    while left:
        files = ["f_%s.ts" % n for n in left] + ["check_%s.ts" % n for n in left if n in decode]
        write(d + "/tsconfig.json", json.dumps({"compilerOptions": {
            "strict": True, "noEmit": True, "target": "es2022", "module": "nodenext", "moduleDetection": "force",
            "lib": ["es2022"], "types": []}, "files": files}))
        code, out, err = run([tool("TSC", "tsc"), "-p", d, "--pretty", "false"], cwd=d)
        if code == 0:
            break
        bad = blame(out, r"\bf_(\w+)\.ts\(", left)
        bad_decode = blame(out, r"\bcheck_(\w+)\.ts\(", left)
        if not bad and not bad_decode:
            for n in left:
                res.fail("ts", n, "check", "tsc failed: " + (out + err))
            return
        for n, why in bad.items():
            res.fail("ts", n, "check", why)
            del left[n]
        for n, why in bad_decode.items():
            if n not in bad:
                res.fail("ts", n, "decode", why)
            decode.discard(n)
    for n in left:
        res.ok("ts", n, "check")
        if n in decode:
            res.ok("ts", n, "decode")


PY_DRIVER = r'''
import dataclasses, importlib, json, sys, traceback, types, typing
sys.path.insert(0, sys.argv[1])
def bad(t, v, at):
    """Where v does not fit type t, or None."""
    o, a = typing.get_origin(t), typing.get_args(t)
    if isinstance(t, getattr(typing, "TypeAliasType", ())): return bad(t.__value__, v, at)
    if o in (typing.Required, typing.NotRequired) : return bad(a[0], v, at)
    if t is typing.Any or t is object: return None
    if o in (typing.Union, getattr(types, "UnionType", None)):
        why = [bad(x, v, at) for x in a]
        return None if None in why else why[0] if len(why) == 1 else "%s: %r fits none of %s" % (at, v, t)
    if o is list or t is list:
        if not isinstance(v, list): return "%s: %r is not a list" % (at, v)
        return next(filter(None, (bad(a[0], x, "%s[%d]" % (at, i)) for i, x in enumerate(v))), None) if a else None
    if o is dict:
        if not isinstance(v, dict): return "%s: %r is not a dict" % (at, v)
        return next(filter(None, (bad(a[1], x, "%s[%r]" % (at, k)) for k, x in v.items())), None)
    if typing.is_typeddict(t):
        if not isinstance(v, dict): return "%s: %r is not a %s" % (at, v, t.__name__)
        h = typing.get_type_hints(t, include_extras=True)
        for k in v:
            if k not in h: return "%s: key %r is not in %s" % (at, k, t.__name__)
        for k in h:
            if k not in v:
                if k in t.__required_keys__: return "%s: %s requires %r" % (at, t.__name__, k)
            else:
                w = bad(h[k], v[k], "%s[%r]" % (at, k))
                if w: return w
        return None
    if t is None or t is type(None): return None if v is None else "%s: %r is not None" % (at, v)
    if t is float: return None if type(v) in (int, float) else "%s: %r is not a float" % (at, v)
    if t in (int, str, bool): return None if type(v) is t else "%s: %r is not %s" % (at, v, t.__name__)
    raise NotImplementedError(str(t))
out = {}
for name, docs in json.load(open(sys.argv[2], encoding="utf-8")).items():
    r = out[name] = {}
    try:
        m = importlib.import_module("f_" + name)
        for x in list(vars(m).values()):
            if isinstance(x, type) and x.__module__ == m.__name__: typing.get_type_hints(x, include_extras=True)
    except BaseException:
        r["check"] = traceback.format_exc(limit=-2); continue
    if not hasattr(m, "Root"):
        r["decode"] = "the module does not define Root"; continue
    try:
        r["decode"] = next(filter(None, (bad(typing.get_type_hints(types.SimpleNamespace(__annotations__={"r": m.Root}), vars(m), include_extras=True)["r"], v, "$") for v in docs)), None)
    except NotImplementedError: r["skip"] = True
    except BaseException: r["decode"] = traceback.format_exc(limit=-2)
print(json.dumps(out))
'''


def check_py(res, items, d, args):
    for n, (_, src) in items.items():
        write("%s/mods/f_%s.py" % (d, n), src)
    write(d + "/driver.py", PY_DRIVER)
    write(d + "/docs.json", json.dumps({n: fx.docs for n, (fx, _) in items.items()}))
    code, out, err = run([tool("PYTHON", "python3"), "-B", d + "/driver.py", d + "/mods", d + "/docs.json"])
    try:
        got = json.loads(out.splitlines()[-1])
    except (ValueError, IndexError):
        got = {n: {"check": "python failed (exit %d): %s" % (code, err)} for n in items}
    for n in items:
        r = got[n]
        if r.get("check"):
            res.fail("py", n, "check", r["check"])
            continue
        res.ok("py", n, "check")
        if r.get("decode"):
            res.fail("py", n, "decode", r["decode"])
        elif not r.get("skip"):
            res.ok("py", n, "decode")


GO_MAIN = """package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
)

type result struct {
	Error string   `json:"error,omitempty"`
	Docs  []string `json:"docs,omitempty"`
}

var decoders = map[string]func([]byte) ([]byte, error){}

func strict(data []byte, v any) error {
	d := json.NewDecoder(bytes.NewReader(data))
	d.DisallowUnknownFields()
	return d.Decode(v)
}

func main() {
	raw, err := os.ReadFile(os.Args[1])
	if err != nil {
		panic(err)
	}
	var docs map[string][]json.RawMessage
	if err := json.Unmarshal(raw, &docs); err != nil {
		panic(err)
	}
	out := map[string]result{}
	for name, f := range decoders {
		var r result
		for i, doc := range docs[name] {
			text, err := f(doc)
			if err != nil {
				r.Error = fmt.Sprintf("document %d: %v", i, err)
				break
			}
			r.Docs = append(r.Docs, string(text))
		}
		out[name] = r
	}
	json.NewEncoder(os.Stdout).Encode(out)
}
"""

GO_ONE = """package main

import (
	"encoding/json"

	gen "check/gen_%s"
)

func init() {
	decoders["%s"] = func(data []byte) ([]byte, error) {
		var v gen.Root
		if err := strict(data, &v); err != nil {
			return nil, err
		}
		return json.Marshal(v)
	}
}
"""


def check_go(res, items, d, args):
    go, env = tool("GO", "go"), {"GOFLAGS": "-p=1", "GOTOOLCHAIN": "local", "GOWORK": "off"}
    beside = os.path.join(os.path.dirname(go), "gofmt")
    gofmt = os.environ.get("GOFMT") or (beside if os.path.isabs(go) and os.path.exists(beside) else tool("GOFMT", "gofmt"))
    write(d + "/go.mod", "module check\n\ngo 1.21\n")
    for n, (_, src) in items.items():
        write("%s/gen_%s/types.go" % (d, n), src)
    good = set(items)
    code, out, err = run([gofmt, "-l", "."], cwd=d)
    unformatted, broken = blame(out, r"gen_(\w+)/", items), blame(err, r"gen_(\w+)/", items)
    if code and not broken:
        broken = {n: "gofmt failed: " + err for n in items}
    for n in unformatted:
        res.fail("go", n, "check", "gofmt -l lists this file")  # still worth vetting and decoding
    for n, why in broken.items():
        res.fail("go", n, "check", "gofmt: " + why)
    code, out, err = run([go, "vet", "./..."], cwd=d, env=env)
    if code:
        bad = blame(out + err, r"gen_(\w+)/", items) or {n: "go vet failed: " + out + err for n in items}
        for n, why in bad.items():
            res.fail("go", n, "check", "go vet: " + why)
            good.discard(n)
    good -= set(broken)
    for n in good:
        res.ok("go", n, "check")
    # Decode. A program cannot import a package called main, so rename the clause.
    docs, dropped = {}, {}
    write(d + "/main.go", GO_MAIN)
    for n in good:
        fx, src = items[n]
        write("%s/gen_%s/types.go" % (d, n), re.sub(r"(?m)^package \w+", "package gen", src, count=1))
        write("%s/check_%s.go" % (d, n), GO_ONE % (n, n))
        dropped[n] = set()
        docs[n] = [prune(x, dropped[n]) for x in fx.docs]
    write(d + "/docs.json", json.dumps(docs))
    while good:
        code, out, err = run([go, "build", "-gcflags=-e", "-o", d + "/decode", "."], cwd=d, env=env)
        if code == 0:
            break
        bad = blame(out + err, r"(?:check_|gen_)(\w+?)(?:\.go|/)", good) or {n: "go build failed: " + out + err for n in good}
        for n, why in bad.items():
            res.fail("go", n, "decode", why)
            good.discard(n)
            os.remove("%s/check_%s.go" % (d, n))
    if good:
        code, out, err = run([d + "/decode", d + "/docs.json"])
        got = json.loads(out) if code == 0 else {}
        for n in good:
            judge(res, "go", items[n][0], docs[n], got.get(n, {"error": "decoder crashed: " + err}),
                  lambda v: v in (None, "", 0, False) or v == [] or v == {}, "ok*" if dropped[n] else "ok")
            if dropped[n]:
                res.cell("go", n)["dropped"] = sorted(dropped[n])


RUST_MAIN = """#![allow(dead_code)]
%s
use std::collections::BTreeMap;

fn check<T: serde::de::DeserializeOwned>(docs: &[Box<serde_json::value::RawValue>], enc: fn(&T) -> String) -> serde_json::Value {
    let mut out = Vec::new();
    for (i, d) in docs.iter().enumerate() {
        match serde_json::from_str::<T>(d.get()) {
            Ok(v) => out.push(enc(&v)),
            Err(e) => return serde_json::json!({ "error": format!("document {i}: {e}") }),
        }
    }
    serde_json::json!({ "docs": out })
}

fn main() {
    let text = std::fs::read_to_string(std::env::args().nth(1).unwrap()).unwrap();
    let docs: BTreeMap<String, Vec<Box<serde_json::value::RawValue>>> = serde_json::from_str(&text).unwrap();
    let mut out = BTreeMap::new();
%s
    println!("{}", serde_json::to_string(&out).unwrap());
}
"""


def check_rust(res, items, d, args):
    cargo, env = tool("CARGO", "cargo"), {"CARGO_BUILD_JOBS": "1", "CARGO_INCREMENTAL": "0", "CARGO_TERM_COLOR": "never"}
    if "CARGO_TARGET_DIR" not in os.environ:
        env["CARGO_TARGET_DIR"] = d + "/target"
    if os.path.isabs(cargo):  # so that cargo finds the rustc next to it
        env["PATH"] = os.path.dirname(cargo) + os.pathsep + os.environ.get("PATH", "")
    write(d + "/Cargo.toml", '[package]\nname = "check"\nversion = "0.0.0"\nedition = "2021"\n\n[workspace]\n\n[dependencies]\n'
          'serde = { version = "1", features = ["derive"] }\n'
          'serde_json = { version = "1", features = ["raw_value", "float_roundtrip"] }\n\n[profile.dev]\ndebug = 0\n')
    for n, (_, src) in items.items():
        write("%s/src/f_%s.rs" % (d, n), src)
    write(d + "/docs.json", json.dumps({n: fx.docs for n, (fx, _) in items.items()}))

    def errors(cmd, names):
        """Runs cargo; returns {name: message} for rustc errors, or None when it succeeded."""
        code, out, err = run([cargo] + cmd + ["--message-format=json"], cwd=d, env=env)
        if code == 0:
            return None
        bad = {}
        for line in out.splitlines():
            m = json.loads(line).get("message") if line.startswith("{") else None
            if isinstance(m, dict) and m.get("level") == "error":
                for span in m["spans"]:
                    hit = re.search(r"\bf_(\w+)\.rs$", span["file_name"])
                    name = hit.group(1) if hit else None
                    if not hit and span["text"]:  # an error in main.rs names the module on that line
                        hit = re.search(r"\bf_(\w+)::", span["text"][0]["text"])
                        name = hit.group(1) if hit else None
                    if name in names:
                        bad.setdefault(name, m["rendered"])
        return bad or {n: "cargo %s failed: %s" % (cmd[0], err[-1200:]) for n in names}

    # An unresolved name in one module can hide type errors in another: repeat without the bad ones.
    good = set(items)
    while good:
        write(d + "/src/main.rs", "#![allow(dead_code)]\n%s\nfn main() {}\n" % "\n".join("mod f_%s;" % n for n in sorted(good)))
        bad = errors(["check"], good)
        if bad is None:
            break
        for n, why in bad.items():
            res.fail("rust", n, "check", why)
            good.discard(n)
    for n in good:
        res.ok("rust", n, "check")
    while good:
        calls = []
        for n in sorted(good):
            src = items[n][1]
            can_encode = "derive(" not in src or re.search(r"\bSerialize\b", src)
            enc = "|v| serde_json::to_string(v).unwrap()" if can_encode else "|_| String::new()"
            calls.append('    out.insert("%s", check::<f_%s::Root>(&docs["%s"], %s));' % (n, n, n, enc))
        write(d + "/src/main.rs", RUST_MAIN % ("\n".join("mod f_%s;" % n for n in sorted(good)), "\n".join(calls)))
        bad = errors(["build"], good)
        if bad is None:
            break
        for n, why in bad.items():
            res.fail("rust", n, "decode", why)
            good.discard(n)
    if good:
        target = os.environ.get("CARGO_TARGET_DIR") or env["CARGO_TARGET_DIR"]
        code, out, err = run([os.path.join(target, "debug", "check"), d + "/docs.json"])
        got = json.loads(out) if code == 0 else {}
        for n in good:
            judge(res, "rust", items[n][0], items[n][0].docs, got.get(n, {"error": "decoder crashed: " + err}), lambda v: v is None)


def check_blood_one(res, n, fx, src, d, args):
    blood = tool("BLOOD", "blood")
    write(d + "/package.blood", 'Package {\n    name: "check"\n    version: "0.0.0"\n}\n')
    write(d + "/types.blood", src)
    code, out, err = run([blood, "--no-color", "check"], cwd=d)
    if code:
        return res.fail("blood", n, "check", out + err)
    res.ok("blood", n, "check")
    if not args.blood_decode:
        return
    ns = re.search(r"(?m)^namespace (\S+)", src)
    test = ["namespace " + ns.group(1) if ns else "", 'test "the fixture decodes" {']
    for i, doc in enumerate(fx.docs):
        test += ['    let v%d = std.json.decode<Root>(r####"%s"####)?' % (i, json.dumps(doc)), "    let _ = std.json.encode(v%d)" % i]
    write(d + "/types_tests.blood", "\n".join(test + ["}"]) + "\n")
    code, out, err = run([blood, "--no-color", "test"], cwd=d)
    if code:
        res.fail("blood", n, "decode", out + err)
    else:
        res.ok("blood", n, "decode")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--typedrip", default=os.environ.get("TYPEDRIP"))
    ap.add_argument("--quicktype", help="check quicktype's output instead, to test this harness")
    ap.add_argument("--lang", default=",".join(LANGS))
    ap.add_argument("--only", default="", help="fixture names without extension")
    ap.add_argument("--work", help="keep generated files here (default: a temporary directory)")
    ap.add_argument("--blood-decode", action="store_true")
    ap.add_argument("--ndjson-root", choices=["line", "array"], default="line",
                    help="what Root describes for NDJSON input: each line, or the array of all lines")
    args = ap.parse_args()
    if not args.typedrip and not args.quicktype:
        ap.error("pass --typedrip PATH")
    langs = [x for x in args.lang.split(",") if x]
    if set(langs) - set(LANGS):
        ap.error("unknown language in " + args.lang)
    only = set(filter(None, args.only.split(",")))
    fixtures = [Fixture(f, args.ndjson_root) for f in sorted(os.listdir(FIXTURES)) if f.endswith((".json", ".ndjson"))]
    fixtures = [f for f in fixtures if not only or f.name in only]
    if not fixtures:
        ap.error("no fixtures match")
    if args.quicktype:
        base = [tool("NODE", "node"), os.path.realpath(args.quicktype), "--src-lang", "json", "--top-level", "Root"] + NO_INFERENCE
    else:
        base = [os.path.abspath(args.typedrip)]

    start, res = time.time(), Results()
    temp = None if args.work else tempfile.TemporaryDirectory(prefix="typedrip-check-")
    work = os.path.abspath(args.work) if args.work else os.path.realpath(temp.name)
    items = {x: {} for x in langs}

    def generate(job):
        lang, fx = job
        cmd = base + ["--lang", lang] + (QUICKTYPE_FLAGS[lang] if args.quicktype else []) + [fx.path]
        code, out, err = run(cmd, timeout=60)
        if code or not out.strip():
            res.fail(lang, fx.name, "gen", "exit %d\n%s" % (code, err or "no output"))
            return None
        res.ok(lang, fx.name, "gen")
        return lang, fx, out

    with ThreadPoolExecutor(4) as pool:
        for made in pool.map(generate, [(x, f) for x in langs for f in fixtures]):
            if made:
                items[made[0]][made[1].name] = (made[1], made[2])
        jobs = []
        for lang, check in (("rust", check_rust), ("go", check_go), ("ts", check_ts), ("py", check_py)):
            if items.get(lang):
                shutil.rmtree(os.path.join(work, lang), ignore_errors=True)
                jobs.append(pool.submit(check, res, items[lang], os.path.join(work, lang), args))
        for n, (fx, src) in items.get("blood", {}).items():
            d = os.path.join(work, "blood", n)
            shutil.rmtree(d, ignore_errors=True)
            jobs.append(pool.submit(check_blood_one, res, n, fx, src, d, args))
        for j in jobs:
            j.result()
    if temp:
        temp.cleanup()

    print("| Fixture | " + " | ".join(langs) + " |\n|---|" + "---|" * len(langs))
    failed = 0
    for fx in fixtures:
        row = []
        for lang in langs:
            c = res.cell(lang, fx.name)
            failed += "FAIL" in (c["gen"], c["check"], c["decode"])
            row.append("gen FAIL" if c["gen"] == "FAIL" else "%s / %s" % (c["check"], c["decode"]))
        print("| %s | %s |" % (fx.name, " | ".join(row)))
    print("\nEach cell is compiler check / decoding the fixture. `-` means not run.")
    for (lang, n), c in sorted(res.cells.items()):
        if c.get("dropped"):
            print("`ok*` %s %s: keys that encoding/json cannot name in a struct tag were left out: %s"
                  % (lang, n, json.dumps(c["dropped"], ensure_ascii=False)))
    for (lang, n), c in sorted(res.cells.items()):
        for why in c["why"]:
            print("\n--- %s %s %s" % (lang, n, why))
    print("\n%d of %d passed in %.0f s" % (len(langs) * len(fixtures) - failed, len(langs) * len(fixtures), time.time() - start))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
