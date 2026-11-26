"""Verify this interpreter can serve as the arivis External Python Interpreter.

    pixi run arivis-check
Prints versions and whether a running arivis answers the IPC handshake (optional).
"""
import importlib
import os
import sys

REQUIRED = ["numpy", "scipy", "skimage", "win32api", "win32gui", "arivis", "arivis_operation", "arivis_parameter", "gcseg", "gcseg_arivis"]


def main():
    print("python:", sys.executable)
    print("version:", sys.version.split()[0], "(arivis Pro 4.4 requires 3.8)")
    ok = sys.version_info[:2] == (3, 8)
    for name in REQUIRED:
        try:
            m = importlib.import_module(name)
            print("  OK  %-18s %s" % (name, getattr(m, "__version__", "")))
        except Exception as e:                       # noqa: BLE001
            ok = False
            print("  FAIL %-17s %s" % (name, e))
    try:
        from arivis.private.TryGetConnectionProperties import getconnectionproperties
        got, msg, data = getconnectionproperties()
        print("arivis session:", ("connected (%s)" % data) if got else "not reachable - %s" % msg)
    except Exception as e:                           # noqa: BLE001
        print("arivis session check skipped:", e)
    print("\nPaste this into arivis > Extras > Preferences > Scripting > External Python Interpreter:")
    print("  " + sys.executable)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
