"""R1 real-kernel benchmark runner.

This module deliberately keeps the R1 protocol separate from the frozen
generated-data experiment.  It consumes ``cases.py`` and ``sources.py`` from
this directory, creates a fresh batch, and exposes two explicit phases.

The screen phase generates and concretely checks all P/A/B/AB sources, then
runs two stable rounds for P/A/B at every configured analysis point.  It seals
the P/A/B result before any AB analysis.  The combine phase verifies that seal
and the generated-source hashes, then runs AB for every source and joins the
four-version patterns without dropping samples.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
import platform
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from itertools import product
from pathlib import Path
from typing import Any, Iterable


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EXPERIMENT = next((path for path in (HERE, *HERE.parents)
                   if (path / "build.py").is_file()), None)
if EXPERIMENT is None:  # pragma: no cover - import-time configuration error
    raise RuntimeError(f"cannot locate experiment root from {HERE}")
RUN_ROOT = EXPERIMENT / "runs" / "review_v1" / "R1"
DEFAULT_BINARY = EXPERIMENT / "out" / "build" / "fdulang"
DEFAULT_JOBS = 4
REPEATS = 2
VARIANTS = ("P", "A", "B", "AB")
SCREEN_VARIANTS = ("P", "A", "B")
REQUIRED_REGISTRATION = ("protocol.md", "cases.py", "sources.py", "grid.cpp", "upstream.sha256")
SOURCE_LINKS = {
    "curl": "https://github.com/curl/curl/blob/57495c64871d18905a0941db9196ef90bafe9a29/lib/strcase.c",
    "lua": "https://github.com/lua/lua/blob/1ab3208a1fceb12fca8f24ba57d6e13c5bff15e3/lobject.c",
    "uv": "https://github.com/libuv/libuv/blob/8fb9cb919489a48880680a56efecff6a7dfb4504/src/unix/core.c",
    "stb": "https://github.com/nothings/stb/blob/21866938dc8288aec83f31bb02e655a0d3847cd7/stb_image.h#L2484-L2492",
}

sys.path.insert(0, str(EXPERIMENT))
import analysis_runs as ar  # noqa: E402
from build import sha, write_json  # noqa: E402


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def require(condition: Any, message: Any) -> None:
    if not condition:
        raise ValueError(message)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def json_line(stream, value: dict[str, Any]) -> None:
    stream.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")


def write_table(path: Path, rows: list[dict[str, Any]]) -> None:
    require(rows, f"empty table: {path}")
    fields = list(rows[0])
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _load_inputs():
    cases_module = importlib.import_module("extensions.review_v1.R1.cases")
    sources_module = importlib.import_module("extensions.review_v1.R1.sources")
    cases = list(cases_module.CASES)
    panels = tuple(cases_module.PANELS)
    render = cases_module.render
    require(panels == ("wrapper", "dedup"), f"unexpected panels: {panels}")
    require([c.get("name") for c in cases] == ["curl", "lua", "uv", "stb"],
            "R1 requires the registered curl/lua/uv/stb order")
    require(all(len(c.get("properties", ())) == 3 for c in cases),
            "R1 requires three properties per candidate")
    return cases, panels, render, sources_module


def _registered_files() -> dict[str, str]:
    result = {}
    for name in REQUIRED_REGISTRATION:
        path = HERE / name
        require(path.is_file(), f"missing registration input: {path}")
        result[name] = digest(path)
    return result


def _registration(cases, panels, sources_module, binary: Path) -> dict[str, Any]:
    files = _registered_files()
    result = {
        "created_utc": now_utc(),
        "runner_sha256": digest(Path(__file__)),
        "implementation_sha256": files,
        "binary": binary.name,
        "binary_sha256": digest(binary),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "panels": list(panels),
        "variants": list(VARIANTS),
        "configs": [dict(domain=d, k=k) for d, k in ar.CONFIGS],
        "repeats": REPEATS,
        "cases": [
            {
                "name": c["name"],
                "ranges": [list(r) for r in c["ranges"]],
                "witness": c["witness"],
                "properties": [{"id": p["id"], "formula": p["formula"],
                                "source": p.get("source") or p.get("source_url") or c.get("source") or c.get("source_url") or SOURCE_LINKS[c["name"]]}
                               for p in c["properties"]],
            }
            for c in cases
        ],
    }
    prepare = getattr(sources_module, "prepare", None)
    require(callable(prepare), "sources.py must export prepare(out: Path)")
    result["source_prepare"] = "sources.prepare(out)"
    return result


def _safe_id(value: Any) -> str:
    text = str(value)
    require(text and all(ch.isalnum() or ch in "_-" for ch in text),
            f"unsafe identifier: {text!r}")
    return text


def _program_path(batch: Path, case_name: str, prop_id: str, panel: str, variant: str) -> Path:
    return batch / "programs" / _safe_id(case_name) / _safe_id(prop_id) / _safe_id(panel) / f"{variant}.fdulang"


def _test_path(batch: Path, case_name: str, prop_id: str, panel: str, variant: str) -> Path:
    return batch / "tests" / _safe_id(case_name) / _safe_id(prop_id) / _safe_id(panel) / f"{variant}.test.fdulang"


def _source_key(case_name: str, prop_id: str, panel: str, variant: str) -> tuple[str, str, str, str]:
    return case_name, prop_id, panel, variant


def _source_record(case: dict[str, Any], prop: dict[str, Any], panel: str,
                   variant: str, file: Path, test_file: Path) -> dict[str, Any]:
    source = (prop.get("source") or prop.get("source_url") or
              case.get("source") or case.get("source_url") or SOURCE_LINKS.get(case["name"]))
    require(source, f"missing registered source link for {case['name']}:{prop['id']}")
    return {
        "case": case["name"], "property": prop["id"], "formula": prop["formula"],
        "panel": panel, "variant": variant, "file": file.relative_to(file.parents[4]).as_posix(),
        "test_file": test_file.relative_to(test_file.parents[4]).as_posix(),
        "sha256": digest(file), "test_sha256": digest(test_file),
        "witness": int(case["witness"]),
        "source": source,
    }


def generate_sources(batch: Path, cases, panels, render) -> list[dict[str, Any]]:
    records = []
    for case, panel, prop, variant in product(cases, panels, case_properties(cases), VARIANTS):
        if prop["case"] != case["name"]:
            continue
        source = render(case, prop["property"], panel, variant, check=False)
        test_source = render(case, prop["property"], panel, variant, check=True)
        file = _program_path(batch, case["name"], prop["property"]["id"], panel, variant)
        test_file = _test_path(batch, case["name"], prop["property"]["id"], panel, variant)
        file.parent.mkdir(parents=True, exist_ok=True)
        test_file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(source, encoding="utf-8")
        test_file.write_text(test_source, encoding="utf-8")
        records.append(_source_record(case, prop["property"], panel, variant, file, test_file))
    require(len(records) == len(cases) * 3 * len(panels) * 4,
            f"expected 96 generated sources, got {len(records)}")
    by_key = {(r["case"], r["property"], r["panel"], r["variant"]): r for r in records}
    for case in cases:
        for prop in case["properties"]:
            for pair in (("dedup", "A", "wrapper", "P"),
                         ("dedup", "AB", "wrapper", "B")):
                left = batch / by_key[case["name"], prop["id"], pair[0], pair[1]]["file"]
                right = batch / by_key[case["name"], prop["id"], pair[2], pair[3]]["file"]
                require(left.read_bytes() == right.read_bytes(),
                        f"registered cross-panel source mismatch: {left} != {right}")
    return records


def case_properties(cases) -> Iterable[dict[str, Any]]:
    for case in cases:
        for prop in case["properties"]:
            yield {"case": case["name"], "property": prop}


def _abort_sites(raw: dict[str, Any]) -> list[dict[str, Any]]:
    sites = raw.get("abort_sites")
    require(isinstance(sites, list) and sites, raw)
    return sites


def classify_sites(source: bytes, raw: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return logical Q− and Q+ site records from a course ``check`` result."""
    sites = _abort_sites(raw)
    positive = [s for s in sites if s.get("function") == "main"]
    negative = [s for s in sites if s.get("function") != "main"]
    require(len(positive) == 1 and negative, "expected one main Q+ and at least one Q-")
    for site in sites:
        offset = site.get("location", {}).get("offset")
        require(isinstance(offset, int) and source[offset:].startswith(b"abort;"),
                f"abort offset is not a byte location: {site}")
    q_neg = tuple((s["id"], s["function"], s["location"]["offset"]) for s in negative)
    q_pos = (positive[0]["id"], positive[0]["function"], positive[0]["location"]["offset"])
    return {"ids": [s[0] for s in q_neg], "sites": q_neg}, {"id": q_pos[0], "site": q_pos}


def _check_and_witness(binary: Path, batch: Path, record: dict[str, Any]) -> dict[str, Any]:
    rel = Path(record["file"])
    source_path = batch / rel
    check_result = ar.invoke(binary, batch, ["check", rel.as_posix()])
    require(check_result["status"] == "checked", (record, check_result))
    source = source_path.read_bytes()
    q_neg, q_pos = classify_sites(source, check_result["raw"])
    run_result = ar.invoke(binary, batch, ["run", rel.as_posix()], f"{record['witness']}\n")
    require(run_result["status"] == "abort" and
            run_result["raw"].get("abort_id") == q_pos["id"],
            (record, "Q+ witness", run_result))
    return dict(record, sites={"q_neg": q_neg, "q_pos": q_pos},
                check=check_result["raw"], witness_run=run_result["raw"],
                concrete_status="passed")


def _grid_check(grid: Path, batch: Path, record: dict[str, Any]) -> dict[str, Any]:
    test = batch / record["test_file"]
    args = [str(grid), record["case"], record["property"], str(test)]
    before = time.perf_counter()
    proc = subprocess.run(args, cwd=batch, text=True, capture_output=True, timeout=600)
    elapsed = (time.perf_counter() - before) * 1000
    require(proc.returncode == 0, {"args": args, "stdout": proc.stdout, "stderr": proc.stderr})
    try:
        result = json.loads(proc.stdout)
    except ValueError as exc:
        raise ValueError((args, proc.stdout, proc.stderr)) from exc
    for key in ("checks", "zero_hits", "sum", "mismatches"):
        require(isinstance(result.get(key), int), (record, result))
    require(result["checks"] > 0 and result["zero_hits"] > 0 and result["mismatches"] == 0,
            (record, result))
    return dict(record, grid=result, grid_wall_ms=elapsed)


def concrete_check(binary: Path, grid: Path, batch: Path,
                   records: list[dict[str, Any]], jobs: int) -> list[dict[str, Any]]:
    def worker(record):
        checked = _check_and_witness(binary, batch, record)
        return _grid_check(grid, batch, checked)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        result = list(pool.map(worker, records))
    require(len(result) == 96, len(result))
    with (batch / "concrete.jsonl").open("w", encoding="utf-8") as stream:
        for row in result:
            json_line(stream, row)
    return result


def _analysis_one(binary: Path, batch: Path, record: dict[str, Any], domain: str, k: int):
    sites = set(record["sites"]["q_neg"]["sites"])
    sites.add(tuple(record["sites"]["q_pos"]["site"]))
    result = ar.analyze(binary, batch, record["file"], domain, k, sites)
    reported = set(result.get("reported", [])) if result.get("status") == "ok" else set()
    qneg_ids = set(record["sites"]["q_neg"]["ids"])
    qpos_id = record["sites"]["q_pos"]["id"]
    result.update(
        case=record["case"], property=record["property"], panel=record["panel"],
        variant=record["variant"], config=f"{domain}:k{k}",
        fp=int(bool(reported & qneg_ids)) if result.get("status") == "ok" else None,
        q_pos=int(qpos_id in reported) if result.get("status") == "ok" else None,
    )
    return result


def _run_round(binary: Path, batch: Path, records: list[dict[str, Any]], variants: tuple[str, ...],
               round_no: int, jobs: int, stream) -> list[dict[str, Any]]:
    selected = [r for r in records if r["variant"] in variants]
    tasks = [(r, d, k) for r in selected for d, k in ar.CONFIGS]
    def worker(task):
        record, domain, k = task
        return _analysis_one(binary, batch, record, domain, k)
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        output = []
        for order, result in enumerate(pool.map(worker, tasks), 1):
            row = dict(result, round=round_no, order=order, recorded_utc=now_utc())
            json_line(stream, row)
            output.append(row)
    return output


def _collapse_rounds(rows: list[dict[str, Any]]) -> dict[tuple, dict[str, Any]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row["case"], row["property"], row["panel"], row["variant"], row["config"])].append(row)
    collapsed = {}
    for key, group in grouped.items():
        states = {(r.get("status"), tuple(r.get("reported", [])), r.get("fp"), r.get("q_pos")) for r in group}
        stable = len(states) == 1 and all(r.get("status") == "ok" for r in group)
        sample = group[0]
        collapsed[key] = dict(sample, stable=int(stable), repeats=len(group),
                              status="ok" if stable else "unstable")
    return collapsed


def _validate_rounds(rows: list[dict[str, Any]], records: list[dict[str, Any]],
                     variants: tuple[str, ...], phase: str) -> None:
    expected = {(r["case"], r["property"], r["panel"], r["variant"], f"{d}:k{k}")
                for r in records if r["variant"] in variants for d, k in ar.CONFIGS}
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row["case"], row["property"], row["panel"], row["variant"], row["config"])].append(row)
    require(set(grouped) == expected, f"{phase}: incomplete analysis key set")
    for key, group in grouped.items():
        require(len(group) == REPEATS and {r.get("round") for r in group} == {1, 2},
                f"{phase}: missing or duplicate rounds for {key}")
        require(all(r.get("status") == "ok" for r in group),
                f"{phase}: failed analysis for {key}")
        require(all(r.get("q_pos") == 1 for r in group),
                f"{phase}: missing Q+ for {key}")
        require(len({tuple(r.get("reported", [])) for r in group}) == 1 and
                len({r.get("fp") for r in group}) == 1,
                f"{phase}: unstable reported set for {key}")


def _primary_rows(records, collapsed, panel: str) -> list[dict[str, Any]]:
    result = []
    for case, prop, p in product(sorted({r["case"] for r in records}),
                                 sorted({r["property"] for r in records if r["panel"] == panel}),
                                 (panel,)):
        cells = {}
        for variant in VARIANTS:
            key = (case, prop, p, variant, "octagon:k1")
            if key in collapsed:
                cells[variant] = collapsed[key]
        if len(cells) != 3:
            continue
        metadata = next(r for r in records if r["case"] == case and r["property"] == prop and
                        r["panel"] == panel and r["variant"] == "P")
        def bit(variant):
            cell = cells[variant]
            return int(cell["status"] != "ok" or cell["fp"] != 0 or cell["q_pos"] != 1)
        eligible = all(cells[v]["status"] == "ok" and cells[v]["fp"] == 0 and cells[v]["q_pos"] == 1
                       for v in SCREEN_VARIANTS)
        result.append({
            "panel": panel, "case": case, "property": prop,
            "P": bit("P"), "A": bit("A"), "B": bit("B"), "AB": "",
            "pattern": "".join(str(bit(v)) for v in SCREEN_VARIANTS) + "?",
            "eligible": int(eligible), "exclusion_reason": "" if eligible else _reason(cells),
            "port_status": "passed", "witness": metadata["witness"],
            "source": metadata["source"],
        })
    return result


def _reason(cells) -> str:
    reasons = []
    for variant in SCREEN_VARIANTS:
        cell = cells[variant]
        if cell["status"] != "ok":
            reasons.append(f"{variant}:{cell['status']}")
        elif cell["fp"]:
            reasons.append(f"{variant}:Q-")
        elif not cell["q_pos"]:
            reasons.append(f"{variant}:Q+")
    return "|".join(reasons)


def _pre_ab_rows(collapsed) -> list[dict[str, Any]]:
    rows = []
    for key, cell in sorted(collapsed.items()):
        case, prop, panel, variant, config = key
        rows.append({"case": case, "property": prop, "panel": panel, "variant": variant,
                     "config": config, "status": cell["status"], "fp": cell["fp"],
                     "q_pos": cell["q_pos"], "stable": cell["stable"],
                     "repeats": cell["repeats"], "reported": " ".join(cell.get("reported", []))})
    return rows


def _seal_pre_ab(batch: Path, registration: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    write_table(batch / "pre_ab.csv", rows)
    for variant in SCREEN_VARIANTS:
        write_table(batch / f"pre_ab_{variant}.csv", [r for r in rows if r["variant"] == variant])
    artifact_names = (
        "registration.json", "source_prepare.json", "manifest.json", "concrete.jsonl",
        "raw_static.jsonl", "pre_screening.csv", "pre_ab.csv", "pre_ab_P.csv",
        "pre_ab_A.csv", "pre_ab_B.csv", "pre_dedup.csv", "dedup_seal.json",
    )
    seal = {"sealed_utc": now_utc(), "registration_sha256": digest(batch / "registration.json"),
            "pre_ab_sha256": digest(batch / "pre_ab.csv"),
            "eligible_sha256": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest(),
            "eligible_locked": True, "registration": registration["implementation_sha256"],
            "configs": [dict(domain=d, k=k) for d, k in ar.CONFIGS],
            "artifacts": {name: digest(batch / name) for name in artifact_names},
        }
    write_json(batch / "pre_ab_seal.json", seal)
    return seal


def _check_batch_is_sealed(batch: Path) -> dict[str, Any]:
    seal_path = batch / "pre_ab_seal.json"
    require(seal_path.is_file(), "combine requires screen phase seal")
    seal = json.loads(seal_path.read_text(encoding="utf-8"))
    require(seal.get("eligible_locked") is True, seal)
    require(seal.get("pre_ab_sha256") == digest(batch / "pre_ab.csv"), "pre_ab changed")
    require(seal.get("registration_sha256") == digest(batch / "registration.json"),
            "registration changed")
    require(seal.get("configs") == [dict(domain=d, k=k) for d, k in ar.CONFIGS],
            "analysis configuration changed")
    for name, checksum in seal.get("artifacts", {}).items():
        require(digest(batch / name) == checksum, f"sealed artifact changed: {name}")
    require(not (batch / "final_seal.json").exists(), "combine already completed")
    return seal


def _verify_registration(batch: Path, binary: Path) -> dict[str, Any]:
    path = batch / "registration.json"
    require(path.is_file(), "missing registration.json")
    registration = json.loads(path.read_text(encoding="utf-8"))
    require(registration.get("runner_sha256") == digest(Path(__file__)),
            "runner changed after screen")
    require(registration.get("implementation_sha256") == _registered_files(),
            "R1 implementation files changed after screen")
    require(registration.get("binary_sha256") == digest(binary),
            "analyzer binary changed after screen")
    return registration


def _summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for panel in sorted({r["panel"] for r in rows}):
        group = [r for r in rows if r["panel"] == panel]
        eligible = [r for r in group if int(r["eligible"])]
        hits = [r for r in eligible if r.get("pattern") == "0001"]
        result.append({"panel": panel, "functions": len({r["case"] for r in group}),
                       "properties": len(group),
                       "P_through": sum(str(r["P"]) == "0" for r in group),
                       "PAB_single_through": sum(str(r["pattern"][:3]) == "000" for r in group),
                       "eligible": len(eligible), "hits": len(hits),
                       "rate": len(hits) / len(eligible) if eligible else None})
    return result


def _quartet_rows(static: dict[tuple, dict[str, Any]], combined: dict[tuple, dict[str, Any]],
                  records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    keys = {(r["case"], r["property"], r["panel"]) for r in records if r["variant"] == "P"}
    for case, prop, panel in sorted(keys):
        for domain, k in ar.CONFIGS:
            config = f"{domain}:k{k}"
            cells = {}
            for variant in SCREEN_VARIANTS:
                cells[variant] = static[case, prop, panel, variant, config]
            cells["AB"] = combined[case, prop, panel, "AB", config]
            bits = {v: int(cells[v]["fp"]) for v in VARIANTS}
            rows.append({"case": case, "property": prop, "panel": panel,
                         "domain": domain, "k": k, **bits,
                         "pattern": "".join(str(bits[v]) for v in VARIANTS),
                         "eligible": int(all(bits[v] == 0 for v in SCREEN_VARIANTS))})
    return rows


def _base_setup(batch: Path, binary: Path):
    cases, panels, render, sources_module = _load_inputs()
    require(binary.is_file(), binary)
    require(not batch.exists() or not any(batch.iterdir()), f"use a fresh batch: {batch}")
    batch.mkdir(parents=True, exist_ok=True)
    registration = _registration(cases, panels, sources_module, binary)
    write_json(batch / "registration.json", registration)
    prepare = sources_module.prepare
    source_meta = prepare(batch)
    write_json(batch / "source_prepare.json", source_meta)
    return cases, panels, render, sources_module, registration


def screen(batch: Path, binary: Path, jobs: int = DEFAULT_JOBS) -> dict[str, Any]:
    cases, panels, render, sources_module, registration = _base_setup(batch, binary)
    records = generate_sources(batch, cases, panels, render)
    write_json(batch / "manifest.json", records)
    grid = batch / "grid"
    require(grid.is_file(), grid)
    records = concrete_check(binary, grid, batch, records, jobs)
    raw_path = batch / "raw_static.jsonl"
    all_rows = []
    with raw_path.open("w", encoding="utf-8") as stream:
        for panel in ("dedup", "wrapper"):
            panel_records = [r for r in records if r["panel"] == panel]
            panel_rows = []
            for repeat in range(1, REPEATS + 1):
                panel_rows.extend(_run_round(binary, batch, panel_records,
                                             SCREEN_VARIANTS, repeat, jobs, stream))
            _validate_rounds(panel_rows, panel_records, SCREEN_VARIANTS, f"screen:{panel}")
            all_rows.extend(panel_rows)
            if panel == "dedup":
                dedup_collapsed = _collapse_rounds(panel_rows)
                dedup_rows = _pre_ab_rows(dedup_collapsed)
                write_table(batch / "pre_dedup.csv", dedup_rows)
                write_json(batch / "dedup_seal.json", {
                    "sealed_utc": now_utc(),
                    "registration_sha256": digest(batch / "registration.json"),
                    "pre_dedup_sha256": digest(batch / "pre_dedup.csv"),
                    "rows": len(dedup_rows),
                })
    collapsed = _collapse_rounds(all_rows)
    pre_rows = _pre_ab_rows(collapsed)
    primary = []
    for panel in panels:
        primary.extend(_primary_rows(records, collapsed, panel))
    write_table(batch / "pre_screening.csv", primary)
    _seal_pre_ab(batch, registration, pre_rows)
    summary = {"status": "screened", "finished_utc": now_utc(), "configs": len(ar.CONFIGS),
               "rounds": REPEATS, "programs": len(records), "summary": _summary(primary)}
    write_json(batch / "summary.json", summary)
    (batch / "commands.log").write_text(
        f"python -B extensions/review_v1/R1/run_r1.py --phase screen --batch {batch.name}\n",
        encoding="utf-8")
    return summary


def combine(batch: Path, binary: Path, jobs: int = DEFAULT_JOBS) -> dict[str, Any]:
    _check_batch_is_sealed(batch)
    registration = _verify_registration(batch, binary)
    cases, panels, render, _sources = _load_inputs()
    manifest = json.loads((batch / "manifest.json").read_text(encoding="utf-8"))
    require(len(manifest) == 96, "invalid manifest size")
    for row in manifest:
        require(digest(batch / row["file"]) == row["sha256"], (row, "source changed"))
    records = [json.loads(line) for line in (batch / "concrete.jsonl").read_text().splitlines()]
    require(len(records) == 96, "invalid concrete record size")
    for record in records:
        record["sites"]["q_neg"]["sites"] = [tuple(s) for s in record["sites"]["q_neg"]["sites"]]
        record["sites"]["q_pos"]["site"] = tuple(record["sites"]["q_pos"]["site"])
        require(digest(batch / record["file"]) == record["sha256"], (record, "concrete source changed"))
    raw_path = batch / "raw_ab.jsonl"
    rows = []
    with raw_path.open("w", encoding="utf-8") as stream:
        for repeat in range(1, REPEATS + 1):
            rows.extend(_run_round(binary, batch, records, ("AB",), repeat, jobs, stream))
    _validate_rounds(rows, records, ("AB",), "combine:AB")
    collapsed = _collapse_rounds(rows)
    with (batch / "pre_screening.csv").open(encoding="utf-8") as stream:
        old = list(csv.DictReader(stream))
    by_key = {(r["panel"], r["case"], r["property"]): r for r in old}
    expected_ab = {(r["case"], r["property"], r["panel"], "AB", "octagon:k1") for r in records}
    require(expected_ab <= set(collapsed), "missing AB primary rows")
    for key, row in collapsed.items():
        case, prop, panel, variant, config = key
        if config != "octagon:k1":
            continue
        out = by_key[panel, case, prop]
        out["AB"] = str(int(row["fp"]))
        out["AB_status"] = row["status"]
        out["AB_q_pos"] = row["q_pos"]
        out["pattern"] = out["P"] + out["A"] + out["B"] + out["AB"]
    final = list(by_key.values())
    write_table(batch / "screening.csv", final)
    static = _collapse_rounds([json.loads(line) for line in (batch / "raw_static.jsonl").read_text().splitlines()])
    quartet_rows = _quartet_rows(static, collapsed, records)
    require(len(quartet_rows) == 240, f"expected 240 quartet rows, got {len(quartet_rows)}")
    primary_quartets = {(r["panel"], r["case"], r["property"]): r
                        for r in quartet_rows if r["domain"] == "octagon" and r["k"] == 1}
    require(len(primary_quartets) == 24, "invalid primary quartet count")
    for row in final:
        quartet = primary_quartets[row["panel"], row["case"], row["property"]]
        require(row["pattern"] == quartet["pattern"] and int(row["eligible"]) == quartet["eligible"],
                f"screening/quartet mismatch: {row}")
    write_table(batch / "quartets.csv", quartet_rows)
    summary = {"status": "passed", "finished_utc": now_utc(), "configs": len(ar.CONFIGS),
               "rounds": REPEATS, "programs": len(records), "summary": _summary(final)}
    write_json(batch / "summary.json", summary)
    final_artifacts = {
        name: digest(batch / name)
        for name in ("registration.json", "manifest.json", "concrete.jsonl", "raw_static.jsonl",
                     "raw_ab.jsonl", "pre_screening.csv", "pre_ab.csv", "screening.csv", "quartets.csv",
                     "pre_ab_seal.json")
    }
    write_json(batch / "final_seal.json", {"finished_utc": now_utc(), "artifacts": final_artifacts,
                                           "registration_sha256": digest(batch / "registration.json")})
    with (batch / "commands.log").open("a", encoding="utf-8") as stream:
        stream.write(f"python -B extensions/review_v1/R1/run_r1.py --phase combine --batch {batch.name}\n")
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("screen", "combine"), required=True)
    parser.add_argument("--batch", required=True)
    parser.add_argument("--binary", type=Path, default=DEFAULT_BINARY)
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    args = parser.parse_args(argv)
    require(args.jobs > 0, "jobs must be positive")
    batch = (RUN_ROOT / args.batch).resolve()
    result = screen(batch, args.binary.resolve(), args.jobs) if args.phase == "screen" else combine(batch, args.binary.resolve(), args.jobs)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
