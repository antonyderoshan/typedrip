#!/usr/bin/env python3
"""Write deterministic synthetic JSON arrays of nested records to bench/data/.

usage: gen.py [SIZE_MB ...]      (default: 1 10 100; 1 MB = 1,000,000 bytes)

Same size, same bytes, on every machine and Python version. A smaller file is a
prefix of a larger one (apart from the closing bracket). Writes are streamed, so
memory stays flat.
"""
import json
import os
import random
import sys

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
CITIES = ["Exampleton", "Mocksville", "Testford", "São Placeholder", "例え市"]
PRODUCTS = ["Mug", "T-shirt", "E-book", "Lamp \"Mini\"", "Desk", "Cable 2m"]
STATUS = ["pending", "paid", "shipped", "refunded"]


class Gen:
    def __init__(self, seed):
        # Only random() is used: its sequence is guaranteed stable across versions.
        self.rand = random.Random(seed).random

    def below(self, n):
        return int(self.rand() * n)

    def pick(self, xs):
        return xs[self.below(len(xs))]

    def hexs(self, n):
        return "".join("0123456789abcdef"[self.below(16)] for _ in range(n))

    def when(self):
        return "2026-%02d-%02dT%02d:%02d:%02dZ" % (
            1 + self.below(12), 1 + self.below(28), self.below(24), self.below(60), self.below(60))

    def address(self):
        return {
            "street": "%d Sample Street" % (1 + self.below(999)),
            "city": self.pick(CITIES),
            "postcode": "%05d" % self.below(100000),
            "geo": {"lat": round(self.rand() * 180 - 90, 5), "lng": round(self.rand() * 360 - 180, 5)},
        }

    def line(self):
        out = {
            "sku": "SKU-%05d" % self.below(100000),
            "title": self.pick(PRODUCTS),
            "qty": 1 + self.below(5),
            "unit_price": round(self.rand() * 200, 2),
            "in_stock": self.rand() < 0.9,
        }
        if self.rand() < 0.3:
            out["discount"] = {"code": self.hexs(6).upper(), "percent": self.below(50)}
        return out

    def record(self, i):
        r = self.rand
        rec = {
            "id": i,
            "uuid": "-".join(self.hexs(n) for n in (8, 4, 4, 4, 12)),
            "created_at": self.when(),
            "status": self.pick(STATUS),
            "customer": {
                "id": self.below(1000000),
                "name": "Customer %d" % self.below(1000000),
                "email": "user%d@example.com" % self.below(1000000),
                "phone": None if r() < 0.4 else "+000%09d" % self.below(10**9),
                "address": self.address(),
            },
            "lines": [self.line() for _ in range(1 + self.below(4))],
            "tags": [self.pick(["new", "gift", "bulk", "eu", "priority"]) for _ in range(self.below(4))],
            "total": round(r() * 1000, 2) if r() < 0.9 else self.below(1000),
            "shipped_at": self.when() if r() < 0.5 else None,
            "metrics": {"views": self.below(10000), "ratio": round(r(), 4), "history": [self.below(100) for _ in range(self.below(8))]},
            "external_ref": self.below(10**6) if r() < 0.5 else self.hexs(8) + "-x",
        }
        if r() < 0.2:
            rec["note"] = "Leave at the \u201cfront\u201d desk.\nThen ring, code %d." % self.below(100)
        if r() < 0.001:  # rare shapes: a sampler would miss these
            rec["audit"] = {"by": "system", "reason": self.pick(["manual", "fraud_check"]), "at": self.when()}
        return rec


def path_for(mb):
    return os.path.join(DATA, "records_%gmb.json" % mb)


def generate(mb, seed=20260101):
    os.makedirs(DATA, exist_ok=True)
    path = path_for(mb)
    target = int(mb * 1_000_000)
    gen = Gen(seed)
    dump = json.JSONEncoder(ensure_ascii=False).encode
    size, i, tmp = 2, 0, path + ".tmp"
    with open(tmp, "wb", buffering=1 << 20) as f:
        f.write(b"[\n")
        while size < target:
            i += 1
            row = (b"" if i == 1 else b",\n") + dump(gen.record(i)).encode("utf-8")
            f.write(row)
            size += len(row)
        f.write(b"\n]\n")
    os.replace(tmp, path)
    return path, i


if __name__ == "__main__":
    for a in sys.argv[1:] or ["1", "10", "100"]:
        p, n = generate(float(a))
        print("%s  %d records  %d bytes" % (p, n, os.path.getsize(p)))
