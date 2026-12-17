"""Build MeshFix Web (the program for phones) into one folder.

    python tools/build_web.py [--out build/web] [--no-cargo]

1. cargo builds crates/meshfix-wasm for wasm32-unknown-unknown (release).
2. wasm-bindgen (the same version as the crate wasm-bindgen in
   crates/meshfix-wasm/Cargo.toml) writes OUT/pkg.
3. The files of web/ go to OUT. The cache name of sw.js gets the version
   and a hash of the files, so a phone gets each new release.

OUT is a static site: GitHub Pages serves it (.github/workflows/build.yml),
and any web server can serve it. It needs HTTPS (or localhost) for the
service worker.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
FILES = ["index.html", "style.css", "app.js", "view.js", "formats.js", "i18n.js",
         "worker.js", "sw.js", "manifest.webmanifest"]


def version() -> str:
    text = (ROOT / "app" / "meshfix_studio" / "__init__.py").read_text("utf-8")
    return re.search(r'__version__ = "([^"]+)"', text).group(1)


def run(cmd):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "build" / "web"))
    ap.add_argument("--no-cargo", action="store_true",
                    help="use the .wasm of the last cargo build")
    args = ap.parse_args()
    out = Path(args.out).resolve()
    wasm = ROOT / "target" / "wasm32-unknown-unknown" / "release" / "meshfix_wasm.wasm"
    if not args.no_cargo:
        run(["cargo", "build", "-p", "meshfix-wasm", "--release",
             "--target", "wasm32-unknown-unknown"])
    if out.exists():
        shutil.rmtree(out)
    (out / "icons").mkdir(parents=True)
    bindgen = shutil.which("wasm-bindgen")
    if not bindgen:
        print("wasm-bindgen is not on PATH: cargo install wasm-bindgen-cli "
              "--version <the version of crates/meshfix-wasm>", file=sys.stderr)
        return 1
    run([bindgen, "--target", "web", "--no-typescript", "--out-dir",
         out / "pkg", wasm])
    for name in FILES:
        shutil.copy2(WEB / name, out / name)
    for icon in (WEB / "icons").iterdir():
        shutil.copy2(icon, out / "icons" / icon.name)
    (out / ".nojekyll").write_text("")
    h = hashlib.sha256()
    for p in sorted(out.rglob("*")):
        if p.is_file() and p.name != "sw.js":
            h.update(p.relative_to(out).as_posix().encode())
            h.update(p.read_bytes())
    tag = f"{version()}-{h.hexdigest()[:10]}"
    sw = (out / "sw.js").read_text("utf-8")
    sw = sw.replace('const VERSION = "dev";', f'const VERSION = "{tag}";')
    (out / "sw.js").write_text(sw, "utf-8", newline="\n")
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    print(f"MeshFix Web {tag}: {out} ({size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
