#!/usr/bin/env python3
"""Time typedrip against quicktype on generated JSON. Python stdlib only.

usage: bench.py [--typedrip PATH] [--quicktype PATH] [--sizes 1,10,100] [--runs 7]
                [--lang ts] [--out bench/results] [--note TEXT] [--clean]

Writes OUT.md and OUT.json. Each tool gets one untimed warm-up per size, then the
timed runs are interleaved round by round, with the order rotated each round.
quicktype is started as `node <entry point>`, so npx and shell shims cost it nothing.
CPU time and peak RSS come from wait4 for that one process. CPU time is user plus
system over all threads, and suffers less than wall time when the machine is busy.

Environment: TYPEDRIP, QUICKTYPE (its dist/index.js or bin link), NODE.
"""
import argparse
import hashlib
import json
import os
import platform
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
import gen

NO_INFERENCE = ["--no-maps", "--no-enums", "--no-date-times", "--no-integer-strings",
                "--no-uuids", "--no-boolean-strings"]


def run_once(cmd, out_path, timeout):
    """Run cmd with stdout to out_path. Returns seconds, peak RSS and any error."""
    with open(out_path, "wb") as out, tempfile.TemporaryFile() as err:
        start = time.perf_counter()
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        timed_out = threading.Event()

        def kill():
            timed_out.set()
            p.kill()

        timer = threading.Timer(timeout, kill)
        timer.start()
        _, status, usage = os.wait4(p.pid, 0)
        secs = time.perf_counter() - start
        timer.cancel()
        p.returncode = os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") \
            else (-os.WTERMSIG(status) if os.WIFSIGNALED(status) else os.WEXITSTATUS(status))
        err.seek(0)
        stderr = err.read().decode("utf-8", "replace").strip()
    rss = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    res = {"seconds": secs, "cpu_seconds": usage.ru_utime + usage.ru_stime, "rss_bytes": rss, "exit": p.returncode, "error": None}
    if timed_out.is_set():
        res["error"] = "killed by the harness after %g s" % timeout
    elif p.returncode < 0:
        res["error"] = "killed by %s\n%s" % (signal.Signals(-p.returncode).name, stderr)
    elif p.returncode:
        res["error"] = "exit %d\n%s" % (p.returncode, stderr)
    else:
        with open(out_path, "rb") as f:
            text = f.read()
        res["lines"] = text.count(b"\n")
        res["sha1"] = hashlib.sha1(text).hexdigest()
        if b"Root" not in text:
            res["error"] = "exit 0, but the output has no type called Root\n%s" % stderr
    if res["error"]:
        res["error"] = res["error"].strip()
    return res


def capture(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return (r.stdout or r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return "unknown (%s)" % e


def machine():
    if sys.platform == "darwin":
        cpu, mem = capture(["sysctl", "-n", "machdep.cpu.brand_string"]), int(capture(["sysctl", "-n", "hw.memsize"]))
        osv = "macOS " + capture(["sw_vers", "-productVersion"])
    else:
        cpu, mem = platform.processor() or platform.machine(), os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        osv = platform.platform()
    return {"cpu": cpu, "cores": os.cpu_count(), "memory_gib": round(mem / 2**30, 1), "os": osv, "arch": platform.machine()}


def runs_for(warm_seconds, runs):
    if warm_seconds > 30:
        return 1
    if warm_seconds > 4:
        return min(runs, 3)
    return runs


def secs(x):
    return "%.0f ms" % (x * 1000) if x < 1 else "%.2f s" % x


def markdown(r):
    m, v = r["machine"], r["versions"]
    out = ["# Benchmark", ""]
    if r["note"]:
        out += ["> " + r["note"], ""]
    out += [
        "%s, %d cores, %s GiB RAM, %s. %s." % (m["cpu"], m["cores"], m["memory_gib"], m["os"],
                                              ", ".join("%s %s" % kv for kv in v.items())),
        "Load average %.1f at the start and %.1f at the end. %s." % (r["load_start"], r["load_end"], r["date"]),
        "", "Output language: `%s`. One untimed warm-up per tool and size, then interleaved runs." % r["lang"], "",
        "| Input | Tool | Runs | Median wall | Range | Median CPU | Peak RSS (max) | Output lines |",
        "|---|---|---:|---:|---:|---:|---:|---:|"]
    errors = []
    for x in r["results"]:
        if x["error"]:
            errors.append(x)
            out.append("| %g MB | %s | %d | **failed** after %s | | | %.0f MB | |" % (
                x["size_mb"], x["tool"], x["runs"], secs(x["failed_after"]), x["rss_bytes"] / 1e6))
        else:
            out.append("| %g MB | %s | %d | %s | %s to %s | %s | %.0f MB | %d |" % (
                x["size_mb"], x["tool"], x["runs"], secs(x["median"]), secs(x["min"]), secs(x["max"]), secs(x["cpu_median"]),
                x["rss_bytes"] / 1e6, x["lines"]))
    for x in errors:
        out += ["", "**%s on %g MB failed:**" % (x["tool"], x["size_mb"]), "", "```", x["error"][-4000:], "```"]
    slow = sorted({x["size_mb"] for x in r["results"] if not x["error"] and x["runs"] < r["runs_requested"]})
    if slow:
        out += ["", "Cases that took over 4 s in warm-up got 3 runs and those over 30 s got 1, instead of %d (inputs affected: %s)." % (
            r["runs_requested"], ", ".join("%g MB" % s for s in slow))]
    if any(x["unstable_output"] for x in r["results"]):
        out += ["", "Warning: output differed between runs of the same tool."]
    out += ["", "Commands:", ""] + ["- %s: `%s`" % (n, c) for n, c in r["commands"].items()]
    out += ["", "\"types only\" turns off every quicktype inference pass that has a flag, and asks for bare types "
            "without conversion code. MB is 1,000,000 bytes. Times include process start-up. CPU is user plus system time over all threads.", ""]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--typedrip", default=os.environ.get("TYPEDRIP"))
    ap.add_argument("--quicktype", default=os.environ.get("QUICKTYPE") or shutil.which("quicktype"))
    ap.add_argument("--sizes", default="1,10,100")
    ap.add_argument("--runs", type=int, default=7)
    ap.add_argument("--lang", default="ts", choices=["ts", "py", "go", "rust", "blood"])
    ap.add_argument("--timeout", type=float, default=180)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "results"))
    ap.add_argument("--note", default="", help="printed at the top of the report")
    ap.add_argument("--clean", action="store_true", help="delete input files this run generated")
    a = ap.parse_args()

    node = os.environ.get("NODE") or shutil.which("node")
    tools, versions = {}, {}
    if a.typedrip:
        path = os.path.abspath(a.typedrip)
        if not os.access(path, os.X_OK):
            sys.exit("not an executable: " + path)
        tools["typedrip"] = [path, "--lang", a.lang]
        with open(path, "rb") as f:
            versions["typedrip"] = "binary sha256 " + hashlib.sha256(f.read()).hexdigest()[:12]
    if a.quicktype:
        if not node:
            sys.exit("node not found; set NODE")
        base = [node, os.path.realpath(a.quicktype), "--lang", a.lang, "--src-lang", "json", "--top-level", "Root"]
        types_only = ["--just-types"] if a.lang in ("ts", "py", "go") else []
        tools["quicktype (default)"] = base
        tools["quicktype (types only)"] = base + NO_INFERENCE + types_only
        got = capture(base[:2] + ["--version"]).splitlines()
        versions["quicktype"] = got[0].replace("quicktype version ", "") if got else "unknown"
        versions["node"] = capture([node, "--version"])
    if not tools:
        sys.exit("nothing to run: pass --typedrip and/or --quicktype")
    versions["Python"] = platform.python_version()

    report = {"date": time.strftime("%Y-%m-%d %H:%M %z"), "note": a.note, "lang": a.lang, "machine": machine(),
              "versions": versions, "runs_requested": a.runs, "load_start": os.getloadavg()[0],
              "commands": {n: " ".join([os.path.basename(c[0])] + [os.path.basename(x) if os.path.isabs(x) else x
                                       for x in c[1:]] + ["FILE"]) for n, c in tools.items()},
              "results": []}
    made = []
    with tempfile.TemporaryDirectory() as tmp:
        for mb in [float(s) for s in a.sizes.split(",")]:
            path = gen.path_for(mb)
            if not os.path.exists(path):
                print("generating %g MB" % mb, file=sys.stderr)
                gen.generate(mb)
                made.append(path)
            samples = {n: [] for n in tools}
            plan, failed = {}, {}
            out = os.path.join(tmp, "out")
            for name, cmd in tools.items():
                w = run_once(cmd + [path], out, a.timeout)
                print("%g MB  %-24s warm-up %s%s" % (mb, name, secs(w["seconds"]), "  FAILED" if w["error"] else ""), file=sys.stderr)
                if w["error"]:
                    failed[name] = w
                    plan[name] = 0
                else:
                    plan[name] = runs_for(w["seconds"], a.runs)
            names = list(tools)
            for rnd in range(max(plan.values())):
                k = rnd % len(names)
                for name in names[k:] + names[:k]:
                    if rnd < plan[name] and name not in failed:
                        s = run_once(tools[name] + [path], out, a.timeout)
                        if s["error"]:
                            failed[name] = s
                        samples[name].append(s)
            for name in names:
                row = {"size_mb": mb, "input_bytes": os.path.getsize(path), "tool": name, "error": None,
                       "runs": len(samples[name]), "unstable_output": False}
                if name in failed:
                    f = failed[name]
                    row.update(error=f["error"], exit=f["exit"], failed_after=f["seconds"], rss_bytes=f["rss_bytes"])
                else:
                    ts = [s["seconds"] for s in samples[name]]
                    row.update(median=statistics.median(ts), min=min(ts), max=max(ts), seconds=ts,
                               cpu_median=statistics.median(s["cpu_seconds"] for s in samples[name]),
                               rss_bytes=max(s["rss_bytes"] for s in samples[name]), lines=samples[name][0]["lines"],
                               unstable_output=len({s["sha1"] for s in samples[name]}) > 1)
                report["results"].append(row)
    report["load_end"] = os.getloadavg()[0]
    if a.clean:
        for p in made:
            os.remove(p)
    with open(a.out + ".json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
        f.write("\n")
    md = markdown(report)
    with open(a.out + ".md", "w", encoding="utf-8") as f:
        f.write(md)
    print(md)
    return 1 if any(x["error"] and x["tool"] == "typedrip" for x in report["results"]) else 0


if __name__ == "__main__":
    sys.exit(main())
