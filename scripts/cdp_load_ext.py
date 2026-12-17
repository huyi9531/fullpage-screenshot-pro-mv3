# -*- coding: utf-8 -*-
"""Try loading an unpacked extension into a throwaway Chrome profile over CDP.

Usage: python cdp_load_ext.py <ext_dir> [--keep]
Prints the CDP response for Extensions.loadUnpacked and any extension errors.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

from websockets.sync.client import connect

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORT = 9229


def main():
    ext_dir = os.path.abspath(sys.argv[1])
    keep = "--keep" in sys.argv
    user_dir = tempfile.mkdtemp(prefix="chrome-ext-test-")
    proc = subprocess.Popen(
        [
            CHROME,
            f"--user-data-dir={user_dir}",
            f"--remote-debugging-port={PORT}",
            "--no-first-run",
            "--no-default-browser-check",
            "--enable-unsafe-extension-debugging",
            "--enable-unsafe-swiftshader",
            "about:blank",
        ]
    )
    ws_url = None
    for _ in range(100):
        try:
            v = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version"))
            ws_url = v["webSocketDebuggerUrl"]
            break
        except Exception:
            time.sleep(0.2)
    if not ws_url:
        print("Chrome did not expose CDP")
        proc.kill()
        return 1

    print("Chrome:", v.get("Browser"))

    with connect(ws_url, max_size=32 * 1024 * 1024) as ws:
        counter = iter(range(1, 10_000))

        def cmd(method, params=None):
            i = next(counter)
            ws.send(json.dumps({"id": i, "method": method, "params": params or {}}))
            while True:
                m = json.loads(ws.recv())
                if m.get("id") == i:
                    return m

        r = cmd("Extensions.loadUnpacked", {"path": ext_dir})
        print("loadUnpacked:", json.dumps(r, ensure_ascii=False))
        time.sleep(1.0)
        r2 = cmd("Extensions.getExtensions")
        print("getExtensions:", json.dumps(r2, ensure_ascii=False)[:2000])

    if not keep:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        time.sleep(0.5)
        shutil.rmtree(user_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
