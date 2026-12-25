"""Pinned R1 native references and build helper.

The four reference functions are assembled from the saved upstream snapshots.
Only the small compile adapters are synthesized.  The FDULang sources remain
owned by ``cases.py`` and are checked by ``grid.cpp`` against these references.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CODE = ROOT.parent / "code"

sys.path.insert(0, str(ROOT))
from build import CXX, sha, write_json  # noqa: E402


PINS = {
    "curl": {
        "repo": "curl/curl",
        "rev": "57495c64871d18905a0941db9196ef90bafe9a29",
        "path": "lib/strcase.c",
        "file": "curl/strcase.c",
        "first": 31,
        "last": 75,
        "symbol": "Curl_raw_toupper",
        "license": "curl",
        "license_file": "curl/COPYING",
        "domain": "0..127",
        "native_calls": "strcase.c:95,122,131,155",
        "adaptation": "Extracted touppermap and Curl_raw_toupper only."
                       " Input is restricted to 7-bit ASCII, so C char signedness"
                       " cannot alter the returned value.",
    },
    "lua": {
        "repo": "lua/lua",
        "rev": "1ab3208a1fceb12fca8f24ba57d6e13c5bff15e3",
        "path": "lobject.c",
        "file": "lua/lobject.c",
        "first": 135,
        "last": 138,
        "symbol": "luaO_hexavalue",
        "license": "MIT",
        "license_file": "lua/lua.h",
        "domain": "48..57,65..70,97..102",
        "native_calls": "lobject.c:187,286",
        "adaptation": "The function body is extracted verbatim. The snapshot's lctype.h ASCII table branch is checked"
                       " for these valid ASCII inputs. The adapter uses the"
                       " equivalent ASCII predicates for lisdigit and ltolower"
                       " instead of importing Lua's full runtime table.",
    },
    "uv": {
        "repo": "libuv/libuv",
        "rev": "8fb9cb919489a48880680a56ecff6a7dfb4504",
        "path": "src/unix/core.c",
        "file": "uv/core.c",
        "first": 1423,
        "last": 1426,
        "symbol": "uv_translate_sys_error",
        "license": "MIT",
        "license_file": "uv/LICENSE",
        "domain": "-4095..4095",
        "native_calls": "test/test-error.c:72-79 (Unix and already-negative cases)",
        "adaptation": "The standalone function has no dependency beyond int."
                       " The range includes the documented test values and"
                       " the finite symmetric experiment domain.",
    },
    "stb": {
        "repo": "nothings/stb",
        "rev": "21866938dc8288aec83f31bb02e655a0d3847cd7",
        "path": "stb_image.h",
        "file": "stb/stb_image.h",
        "first": 2484,
        "last": 2492,
        "symbol": "stbi__clamp",
        "license": "MIT OR Unlicense",
        "license_file": "stb/stb_image.h",
        "domain": "-255..510",
        "native_calls": "stb_image.h:2583-2590 (JPEG IDCT output)",
        "adaptation": "The original unsigned-int trick is compiled verbatim"
                       " with a 32-bit unsigned-int assertion.",
    },
}


def _source(path: Path, first: int, last: int) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    return "\n".join(lines[first - 1:last]) + "\n"


def _reference_c() -> str:
    upstream = HERE / "upstream"
    curl = (upstream / PINS["curl"]["file"])
    lua = upstream / PINS["lua"]["file"]
    uv = upstream / PINS["uv"]["file"]
    stb = (upstream / PINS["stb"]["file"])
    curl_lines = curl.read_text(encoding="utf-8").splitlines()
    curl_table = "\n".join(curl_lines[30:48])
    curl_fun = "\n".join(curl_lines[71:75])
    lua_fun = _source(lua, 135, 138)
    uv_fun = _source(uv, 1423, 1426)
    stb_fun = _source(stb, 2484, 2492)
    return f'''#include <limits.h>
#include <stdint.h>

_Static_assert(CHAR_BIT == 8, "R1 requires 8-bit bytes");
_Static_assert(sizeof(unsigned int) == 4, "R1 requires 32-bit unsigned int");

/* curl {PINS["curl"]["rev"]}, lib/strcase.c lines 31-48, 72-75. */
{curl_table}
{curl_fun}

/* Lua {PINS["lua"]["rev"]}, lobject.c lines 135-138.
   The function body below is verbatim. Its two lctype.h macros are adapted
   to equivalent ASCII predicates for the registered valid-character domain. */
static int r1_lisdigit(int c) {{ return c >= '0' && c <= '9'; }}
static int r1_ltolower(int c) {{
    return (c >= 'A' && c <= 'Z') ? c + ('a' - 'A') : c;
}}
#define lisdigit(c) r1_lisdigit(c)
#define ltolower(c) r1_ltolower(c)
{lua_fun}
#undef lisdigit
#undef ltolower

/* libuv {PINS["uv"]["rev"]}, src/unix/core.c lines 1423-1426. */
{uv_fun}

/* stb {PINS["stb"]["rev"]}, stb_image.h lines 2484-2492. */
typedef unsigned char stbi_uc;
#define stbi_inline inline
{stb_fun}
#undef stbi_inline

int reference(int which, int x) {{
    switch (which) {{
    case 0: return (unsigned char)Curl_raw_toupper((char)x);
    case 1: return luaO_hexavalue(x);
    case 2: return uv_translate_sys_error(x);
    case 3: return (int)stbi__clamp(x);
    default: return 0;
    }}
}}
'''


def prepare(out: Path) -> dict:
    """Compile the native reference and concrete FDULang checker."""
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    upstream = HERE / "upstream"
    pinned = (HERE / "upstream.sha256").read_text(encoding="utf-8").splitlines()
    for line in pinned:
        expected, filename = line.split("  ", 1)
        if sha(HERE / filename) != expected:
            raise ValueError(f"Upstream snapshot changed: {filename}")
    records = {}
    for name, pin in PINS.items():
        path = upstream / pin["file"]
        record = {
            "source": f"https://github.com/{pin['repo']}/blob/{pin['rev']}/"
                      f"{pin['path']}#L{pin['first']}-L{pin['last']}",
            "sha256": sha(path),
            "symbol": pin["symbol"],
            "license": pin["license"],
            "license_file": pin["license_file"],
            "lines": [pin["first"], pin["last"]],
            "input_domain": pin["domain"],
            "native_calls": pin["native_calls"],
            "adaptation": pin["adaptation"],
        }
        file_set = {
            "curl": ["curl/strcase.c", "curl/COPYING"],
            "lua": ["lua/lobject.c", "lua/lctype.h", "lua/lua.h", "lua/README.md"],
            "uv": ["uv/core.c", "uv/uv-common.c", "uv/errno.h", "uv/test-error.c", "uv/LICENSE"],
            "stb": ["stb/stb_image.h"],
        }[name]
        record["files"] = {relative: sha(upstream / relative) for relative in file_set}
        records[name] = record
    write_json(out / "sources.json", records)

    cc = os.environ.get("CC", "cc")
    ref_c = out / "reference.c"
    ref_o = out / "reference.o"
    ref_c.write_text(_reference_c(), encoding="utf-8")
    subprocess.run([cc, "-std=c11", "-O2", "-Wall", "-Wextra", "-Wpedantic",
                    "-c", str(ref_c), "-o", str(ref_o)], check=True)

    grid_cpp = HERE / "grid.cpp"
    units = [CODE / "src" / f"{unit}.cpp" for unit in ("frontend", "ir", "runtime")]
    grid = out / "grid"
    subprocess.run([CXX, "-std=c++17", "-O2", "-Wall", "-Wextra", "-Wpedantic",
                    "-I", str(CODE / "include"), "-I", str(CODE / "src"),
                    *map(str, units), str(grid_cpp), str(ref_o), "-o", str(grid)],
                   check=True)
    return {
        "cc": subprocess.check_output([cc, "--version"], text=True).splitlines()[0],
        "cxx": subprocess.check_output([CXX, "--version"], text=True).splitlines()[0],
        "reference_sha256": sha(ref_c),
        "grid_sha256": sha(grid),
        "sources": records,
    }


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "tmp" / "r1-build"
    print(json.dumps(prepare(target), ensure_ascii=False, indent=2))
