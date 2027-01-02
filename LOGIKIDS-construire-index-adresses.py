import argparse
import csv
import gzip
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path

COARSE = 256
BUCKETS = 4096
VERSION = "2026-12"
SOURCE = "https://www150.statcan.gc.ca/n1/pub/46-26-0002/462600022022001-eng.htm"

PROVINCES = {
    "10", "11", "12", "13", "24", "35", "46",
    "47", "48", "59", "60", "61", "62"
}

POSTAL = re.compile(
    r"^[ABCEGHJ-NPRSTVXY][0-9][ABCEGHJ-NPRSTV-Z][0-9][ABCEGHJ-NPRSTV-Z][0-9]$"
)

def rows(z):
    for name in z.namelist():
        if not re.fullmatch(
            r"Addresses/Address_\d{2}(?:_part_\d+)?\.csv", name
        ):
            continue
        with z.open(name) as f:
            with io.TextIOWrapper(
                f, encoding="utf-8-sig", newline=""
            ) as t:
                yield from csv.DictReader(t)

def record(d):
    code = d["PROV_CODE"].strip()
    n = d["CIVIC_NO"].strip()

    if code not in PROVINCES:
        return None

    if not re.fullmatch(r"\d{1,8}", n):
        return None

    num = int(n)
    suffix = d["CIVIC_NO_SUFFIX"].strip()
    name = d["OFFICIAL_STREET_NAME"].strip()
    typ = d["OFFICIAL_STREET_TYPE"].strip()
    dr = d["OFFICIAL_STREET_DIR"].strip()

    city = (
        d["MAIL_MUN_NAME"].strip()
        or d["CSD_FRE_NAME"].strip()
    )

    if not name or not city:
        return None

    parts = (typ, name, dr) if code == "24" else (name, typ, dr)
    street = " ".join(p for p in parts if p)

    p = d["MAIL_POSTAL_CODE"].strip().upper().replace(" ", "")
    postal = p[:3] + " " + p[3:] if POSTAL.fullmatch(p) else ""
    apt = d["APT_NO_LABEL"].strip()

    return num, [n + suffix, street, city, code, postal, apt, name]

def build(source, out, allow_partial=False):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)

    if (out / "manifest.json").exists():
        raise RuntimeError("Choisir un répertoire vide")

    with tempfile.TemporaryDirectory(prefix="nar-index-") as temp:

        fpaths = [
            Path(temp) / f"{i}.jsonl"
            for i in range(COARSE)
        ]

        handles = [
            p.open("w", encoding="utf-8")
            for p in fpaths
        ]

        counts = {}

        try:
            with zipfile.ZipFile(source) as z:
                for d in rows(z):
                    r = record(d)

                    if r is None:
                        continue

                    num, fields = r
                    counts[fields[3]] = counts.get(fields[3], 0) + 1

                    handles[num % COARSE].write(
                        json.dumps(
                            [num % BUCKETS, *fields],
                            ensure_ascii=False,
                            separators=(",", ":")
                        ) + "\n"
                    )

        finally:
            for h in handles:
                h.close()

        if not allow_partial and set(counts) != PROVINCES:
            raise RuntimeError("Couverture provinciale incomplète")

        size = 0
        files = 0

        for path in fpaths:
            groups = {}

            with path.open(encoding="utf-8") as f:
                for line in f:
                    b, *fields = json.loads(line)
                    groups.setdefault(b, set()).add(tuple(fields))

            for b, group in groups.items():
                target = out / f"{b:04d}.json.gz"

                with gzip.open(
                    target, "wt", encoding="utf-8", compresslevel=6
                ) as gz:
                    json.dump(
                        sorted(group),
                        gz,
                        ensure_ascii=False,
                        separators=(",", ":")
                    )

                size += target.stat().st_size
                files += 1

        manifest = {
            "version": VERSION,
            "source": SOURCE,
            "buckets": BUCKETS,
            "provinces": counts,
            "bytes": size,
            "files": files,
            "complete": set(counts) == PROVINCES,
            "licence": "Licence ouverte de Statistique Canada"
        }

        (out / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False),
            encoding="utf-8"
        )

        print(json.dumps(manifest, ensure_ascii=False))

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("source", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--test-partiel", action="store_true")
    a = p.parse_args()

    build(a.source, a.out, a.test_partiel)
