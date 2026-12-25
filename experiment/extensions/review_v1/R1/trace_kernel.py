"""Independent post-hoc trace of R1 kernel contexts.

The script copies the frozen diagnostic solver source, changes only the
function filter from the original probe/check/calc/choose set to ``kernel``,
builds that variant in a fresh directory under ``实验/tmp``, and analyzes the
six requested target/configuration families.  Existing R1 artifacts are read
only.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


HERE = Path(__file__).resolve().parent
EXPERIMENT = next(path for path in (HERE, *HERE.parents)
                  if (path / "build.py").is_file())
BATCH = EXPERIMENT / "runs" / "review_v1" / "R1" / "relations_001"
BASE_SOLVER = EXPERIMENT / "out" / "build" / "solver_trace.cpp"
RAW_STATIC = BATCH / "raw_static.jsonl"
RAW_AB = BATCH / "raw_ab.jsonl"
MANIFEST = BATCH / "manifest.json"
CONFIG = {"domain": "octagon", "mode": "inter", "widen_delay": 2,
          "max_contexts": 10000, "max_iterations": 1000000}
TARGETS = ("curl:p3", "stb:p1", "stb:p2")
REQUESTS = {
    "dedup": (("B", 1), ("AB", 1), ("AB", 2)),
    "wrapper": (("B", 2), ("AB", 2), ("AB", 3)),
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def json_write(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()]


def load_records() -> tuple[list[dict], list[dict], list[dict]]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return manifest, load_jsonl(RAW_STATIC), load_jsonl(RAW_AB)


def make_variant(tmp_root: Path) -> tuple[Path, str, str]:
    original = BASE_SOLVER.read_text(encoding="utf-8")
    old = 'if (cfg.name!="probe" && cfg.name!="check" && cfg.name!="calc" && cfg.name!="choose") continue;'
    new = 'if (cfg.name!="kernel") continue;'
    if original.count(old) != 1:
        raise RuntimeError("solver filter line was not found exactly once")
    generated = original.replace(old, new)
    generated_path = tmp_root / "solver_trace_kernel.cpp"
    generated_path.write_text(generated, encoding="utf-8")
    if generated.count(new) != 1 or generated.count(old) != 0:
        raise RuntimeError("kernel replacement changed more than the filter line")
    return generated_path, sha(BASE_SOLVER), sha(generated_path)


def build_variant(tmp_root: Path, generated_path: Path) -> Path:
    sys.path.insert(0, str(EXPERIMENT))
    import build  # type: ignore  # noqa: PLC0415
    return Path(build.build(tmp_root / "build", jobs=4, variant="kernel",
                            replacements={"interprocedural.cpp": generated_path}))


def target_parts(target: str) -> tuple[str, str]:
    case, prop = target.split(":", 1)
    return case, prop


def expected_rows(static: list[dict], combined: list[dict], case: str,
                  prop: str, panel: str, variant: str, k: int) -> list[dict]:
    source = combined if variant == "AB" else static
    rows = [r for r in source
            if (r.get("case"), r.get("property"), r.get("panel"),
                r.get("variant"), r.get("domain"), r.get("k")) ==
            (case, prop, panel, variant, "octagon", k)]
    if sorted(r.get("round") for r in rows) != [1, 2]:
        raise RuntimeError(f"expected exactly rounds 1 and 2 for {case}:{prop}:{panel}:{variant}:k{k}")
    if any(r.get("status") != "ok" or r.get("q_pos") != 1 for r in rows):
        raise RuntimeError(f"frozen raw result is not successful for {case}:{prop}:{panel}:{variant}:k{k}")
    if len({json.dumps(r.get("reported", []), sort_keys=True) for r in rows}) != 1:
        raise RuntimeError("frozen reported sets differ between rounds")
    if len({json.dumps(r.get("raw", {}).get("abort_sites", []), sort_keys=True)
            for r in rows}) != 1:
        raise RuntimeError("frozen abort sites differ between rounds")
    return rows


def run_one(binary: Path, rel: str, k: int) -> tuple[dict, list[dict]]:
    args = [str(binary), "analyze", rel, "--domain", "octagon", "--mode", "inter",
            "--widen-delay", "2", "--max-contexts", "10000",
            "--max-iterations", "1000000", "--k", str(k), "--json"]
    proc = subprocess.run(args, cwd=BATCH, text=True, capture_output=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"kernel analysis failed {args}\nstdout={proc.stdout}\nstderr={proc.stderr}")
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"invalid kernel analyzer JSON: {proc.stdout!r}") from exc
    events = []
    for line in proc.stderr.splitlines():
        if line.strip():
            events.append(json.loads(line))
    return result, events


def context_rows(result: dict, events: list[dict], expected: list[dict],
                 manifest_record: dict, case: str, prop: str, panel: str,
                 variant: str, k: int) -> tuple[list[dict], dict]:
    entries = [e for e in events if e.get("function") == "kernel" and e.get("event") == "entry"]
    if not entries:
        raise RuntimeError(f"no kernel entry events for {case}:{prop}:{panel}:{variant}:k{k}")
    expected_raw = expected[0]["raw"]
    if result.get("status") != "success":
        raise RuntimeError(f"diagnostic result not success: {result}")
    for row in expected:
        if (row["file"] != manifest_record["file"] or row["raw"]["source"] != row["file"]
                or result.get("source") != row["file"] or result.get("config") != row["raw"]["config"]
                or row["exit_code"] != 0 or row["raw"]["status"] != "success"
                or row["reported"] != row["raw"]["may_abort"] or row["reported"] != result["may_abort"]):
            raise RuntimeError("source, configuration, status or reports differ from the frozen analysis")
    qpos = [s["id"] for s in result["abort_sites"] if s["function"] == "main"]
    if len(qpos) != 1 or qpos[0] not in result["may_abort"]:
        raise RuntimeError("diagnostic lost Q+")
    if result.get("may_abort") != expected_raw.get("may_abort"):
        raise RuntimeError("diagnostic alerts differ from frozen raw result")
    if expected[0].get("q_pos") != 1 or expected[1].get("q_pos") != 1:
        raise RuntimeError("frozen Q+ was not reported")
    if result.get("abort_sites") != expected_raw.get("abort_sites"):
        raise RuntimeError("diagnostic abort sites differ from frozen raw result")
    source = BATCH / manifest_record["file"]
    if sha(source) != manifest_record["sha256"]:
        raise RuntimeError(f"source hash changed: {source}")
    rows = []
    for index, event in enumerate(entries, 1):
        x = event.get("vars", {}).get("x")
        returns = event.get("returns")
        if not isinstance(event.get("calls"), list) or x is None or returns is None:
            raise RuntimeError(f"incomplete kernel entry event: {event}")
        rows.append({
            "case": case, "property": prop, "panel": panel, "variant": variant,
            "domain": "octagon", "k": k, "context_index": index,
            "calls": json.dumps(event["calls"], separators=(",", ":")),
            "x_lo": x[0], "x_hi": x[1],
            "returns_lo": returns[0], "returns_hi": returns[1],
            "entry_node": event.get("node"), "source_sha256": manifest_record["sha256"],
        })
    summary = {
        "case": case, "property": prop, "panel": panel, "variant": variant,
        "domain": "octagon", "k": k, "source": manifest_record["file"],
        "source_sha256": manifest_record["sha256"],
        "kernel_contexts": len(entries),
        "alerts": result.get("may_abort"),
        "q_pos": all(row.get("q_pos") == 1 for row in expected),
        "abort_sites_match": result.get("abort_sites") == expected_raw.get("abort_sites"),
        "entry_events": entries,
    }
    return rows, summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="fresh diagnostic directory")
    OUT = parser.parse_args().out.resolve()
    if OUT.exists() and any(OUT.iterdir()):
        raise RuntimeError(f"refusing to overwrite non-empty output: {OUT}")
    OUT.mkdir(parents=True, exist_ok=True)
    manifest, static, combined = load_records()
    by_manifest = {(r["case"], r["property"], r["panel"], r["variant"]): r
                   for r in manifest}
    (EXPERIMENT / "tmp").mkdir(exist_ok=True)
    tmp_root = Path(tempfile.mkdtemp(prefix="kernel-trace.", dir=EXPERIMENT / "tmp"))
    generated_path, original_sha, generated_sha = make_variant(tmp_root)
    shutil.copy2(BASE_SOLVER, OUT / "solver_trace.original.cpp")
    shutil.copy2(generated_path, OUT / "solver_trace.kernel.cpp")
    binary = build_variant(tmp_root, generated_path)
    commands = []
    all_raw = []
    all_contexts = []
    summaries = []
    for target in TARGETS:
        case, prop = target_parts(target)
        for panel, requests in REQUESTS.items():
            for variant, k in requests:
                key = (case, prop, panel, variant)
                m = by_manifest[key]
                rows = expected_rows(static, combined, case, prop, panel, variant, k)
                rel = m["file"]
                cmd = [str(binary), "analyze", rel, "--domain", "octagon", "--mode", "inter",
                       "--widen-delay", "2", "--max-contexts", "10000",
                       "--max-iterations", "1000000", "--k", str(k), "--json"]
                commands.append("cd " + str(BATCH) + " && " + " ".join(cmd))
                result, events = run_one(binary, rel, k)
                context, summary = context_rows(result, events, rows, m, case, prop,
                                                panel, variant, k)
                all_contexts.extend(context)
                summaries.append(summary)
                all_raw.append({"case": case, "property": prop, "panel": panel,
                                "variant": variant, "domain": "octagon", "k": k,
                                "source": rel, "source_sha256": m["sha256"],
                                "result": result, "events": events,
                                "frozen_rounds": [{"round": r["round"], "reported": r["reported"],
                                                   "fp": r["fp"], "q_pos": r["q_pos"],
                                                   "abort_sites": r["raw"]["abort_sites"]}
                                                  for r in rows]})
    fields = list(all_contexts[0])
    with (OUT / "contexts.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(all_contexts)
    with (OUT / "raw_trace.jsonl").open("w", encoding="utf-8") as stream:
        for row in all_raw:
            stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    (OUT / "commands.log").write_text("\n".join(commands) + "\n", encoding="utf-8")
    json_write(OUT / "source_hashes.json", {
        "original_solver_trace_sha256": original_sha,
        "generated_solver_trace_sha256": generated_sha,
        "generated_binary_sha256": sha(binary),
        "generated_source": str(generated_path),
        "temporary_build_root": str(tmp_root),
        "runner_sha256": sha(Path(__file__)),
    })
    json_write(OUT / "summary.json", {
        "status": "passed", "created_utc": utc_now(), "runs": len(all_raw),
        "contexts": len(all_contexts), "targets": list(TARGETS),
        "requests": {k: [list(v) for v in value] for k, value in REQUESTS.items()},
        "domain": "octagon", "configuration": CONFIG,
        "original_solver_trace": str(BASE_SOLVER),
        "generated_solver_trace": str(OUT / "solver_trace.kernel.cpp"),
        "generated_binary": str(binary), "temporary_build_root": str(tmp_root),
        "summaries": summaries,
    })
    print(json.dumps({"status": "passed", "runs": len(all_raw),
                      "contexts": len(all_contexts), "output": str(OUT),
                      "binary": str(binary)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
