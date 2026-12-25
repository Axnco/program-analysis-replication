"""Build the course analyzer in a separate directory without editing course sources."""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parent
CODE = ROOT.parent / "code"
PLAN = ROOT.parent / "实验方案"
CXX = os.environ.get("CXX", "c++")
FLAGS = ["-std=c++17", "-O2", "-Wall", "-Wextra", "-Wpedantic"]
SOURCES = ["frontend.cpp", "ir.cpp", "runtime.cpp", "analysis.cpp", "interprocedural.cpp",
           "domains/interval_support.cpp", "domains/octagon_support.cpp",
           "labs/lab1_interval.cpp", "labs/lab2_octagon.cpp", "labs/lab3_context.cpp", "main.cpp"]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build(out, jobs=4, variant="fdulang", replacements=None):
    out = Path(out).resolve()
    out.mkdir(exist_ok=True, parents=True)
    src = CODE / "src"
    binary = out / variant
    replacements = replacements or {}
    cpp = [replacements.get(name, src / name) for name in SOURCES]
    headers = sorted((CODE / "include").rglob("*.hpp")) + sorted(src.rglob("*.hpp"))
    compiler = subprocess.check_output([CXX, "--version"], text=True).strip()
    includes = ["-I", str(CODE / "include"), "-I", str(src)]
    info = {"compiler": compiler, "flags": FLAGS, "platform": platform.platform(),
            "machine": platform.machine(), "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
            "headers": {str(h.relative_to(CODE)):sha(h) for h in headers},
            "sources": {name:sha(file) for name,file in zip(SOURCES,cpp)}}
    context = json.dumps({k:v for k,v in info.items() if k!="sources"}, sort_keys=True)

    def compile_unit(file):
        key = hashlib.sha256((context + sha(file)).encode()).hexdigest()[:20]
        obj = out / (file.stem + "-" + key + ".o")
        if not obj.exists():
            temp = obj.with_suffix(".part")
            subprocess.run([CXX, *FLAGS, *includes, "-c", str(file), "-o", str(temp)], check=True)
            temp.replace(obj)
        return obj

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        objects = list(pool.map(compile_unit, cpp))
    link = [CXX, *map(str,objects), "-o", str(binary)]
    subprocess.run(link, check=True)
    subprocess.run([str(binary), "--help"], check=True, capture_output=True)
    info["binary_sha256"] = sha(binary)
    write_json(out / (variant + ".json"),info)
    return binary


if __name__ == "__main__":
    print(build(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT / 'out/build'))
