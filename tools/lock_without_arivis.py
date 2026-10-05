"""Re-lock pixi.lock on a machine without arivis (Linux): the Windows-only arivis wheel is a local path dependency
that pixi must read to solve, so put a metadata-identical stub at that (relative) path, run `pixi lock`, remove it.

    python tools/lock_without_arivis.py      (any Python 3; nothing is installed from the stub)

The lock stores only the wheel's path + metadata (no hash), so the entry is identical to one locked on Windows
(the "./" pixi prefixes to the path on POSIX is stripped afterwards).
"""
import os
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    toml = open(os.path.join(ROOT, "pixi.toml"), encoding="utf-8").read()
    wheel = re.search(r'arivis-vision4d\s*=\s*\{\s*path\s*=\s*"([^"]+)"', toml).group(1)
    if os.path.exists(wheel):                      # real arivis install: nothing to fake
        return subprocess.call(["pixi", "lock"], cwd=ROOT)
    name, version = os.path.basename(wheel).split("-")[:2]
    stub = os.path.join(ROOT, wheel)               # Windows absolute path = relative path on POSIX
    top = os.path.join(ROOT, wheel.split("/")[0])
    os.makedirs(os.path.dirname(stub), exist_ok=True)
    di = "%s-%s.dist-info" % (name, version)
    with zipfile.ZipFile(stub, "w") as z:
        z.writestr(di + "/METADATA", "Metadata-Version: 2.1\nName: %s\nVersion: %s\nRequires-Python: >=3.7\n"
                   "Requires-Dist: pywin32\nRequires-Dist: numpy\n" % (name.replace("_", "-"), version))
        z.writestr(di + "/WHEEL", "Wheel-Version: 1.0\nGenerator: stub\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        z.writestr(di + "/RECORD", "")
    try:
        rc = subprocess.call(["pixi", "lock"], cwd=ROOT)
    finally:
        shutil.rmtree(top, ignore_errors=True)
    # on POSIX pixi records the path as "./C:/..."; restore the Windows absolute path the Windows lock expects
    lock = os.path.join(ROOT, "pixi.lock")
    text = open(lock, encoding="utf-8").read()
    with open(lock, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace("pypi: ./" + wheel, "pypi: " + wheel))
    return rc


if __name__ == "__main__":
    sys.exit(main())
