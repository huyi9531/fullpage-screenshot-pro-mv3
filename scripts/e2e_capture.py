# -*- coding: utf-8 -*-
"""End-to-end check for ext-v3 in a throwaway Chrome 159 profile.

Steps:
1. Serve scripts/site/long.html (8 x 500px colored sections) on 127.0.0.1
2. Launch Chrome with CDP + empty profile
3. Extensions.loadUnpacked ext-v3
4. Open long page, wait for it, Extensions.triggerAction on its tab target
5. Wait for capture.html tab, check image dimensions + pixel colors
6. Click 下载图片 and check the PNG lands in the download dir
7. Trigger action on the capture.html tab itself (extension-page bridge path)
8. Print every exception / console error seen in popup, capture page, SW
"""
import functools
import http.server
import json
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import urllib.request

from websockets.sync.client import connect

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SITE = os.path.join(HERE, "site")
EXT = os.path.join(ROOT, "ext-v3")
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
HTTP_PORT = 8123
CDP_PORT = 9232


class CDP:
    def __init__(self, url):
        self.ws = connect(url, max_size=64 * 1024 * 1024)
        self.cond = threading.Condition()
        self.pending = {}
        self.events = []
        self.n = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while True:
            try:
                msg = json.loads(self.ws.recv())
            except Exception:
                break
            if "id" in msg:
                with self.cond:
                    self.pending[msg["id"]] = msg
                    self.cond.notify_all()
            else:
                self.events.append(msg)

    def send(self, method, params=None, session_id=None, timeout=20):
        with self.cond:
            self.n += 1
            i = self.n
        msg = {"id": i, "method": method, "params": params or {}}
        if session_id:
            msg["sessionId"] = session_id
        self.ws.send(json.dumps(msg))
        deadline = time.time() + timeout
        with self.cond:
            while i not in self.pending:
                left = deadline - time.time()
                if left <= 0:
                    raise TimeoutError(method)
                self.cond.wait(left)
            return self.pending.pop(i)

    def attach(self, target_id):
        r = self.send("Target.attachToTarget", {"targetId": target_id, "flatten": True})
        sid = r["result"]["sessionId"]
        self.send("Runtime.enable", {}, sid)
        self.send("Log.enable", {}, sid)
        return sid

    def evaluate(self, sid, expr, await_promise=True, user_gesture=False):
        r = self.send("Runtime.evaluate", {
            "expression": expr, "returnByValue": True,
            "awaitPromise": await_promise,
            "userGesture": user_gesture,
        }, sid)
        res = r.get("result", {})
        if "exceptionDetails" in res:
            return {"__exception__": res["exceptionDetails"]}
        return res.get("result", {}).get("value")

    def targets(self):
        return self.send("Target.getTargets", {"filter": [
            {"type": "tab", "exclude": False},
            {"type": "page", "exclude": False},
            {"type": "service_worker", "exclude": False},
        ]})["result"]["targetInfos"]


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    w, h = struct.unpack(">II", head[16:24])
    return w, h


def main():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=SITE)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", HTTP_PORT), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    profile = tempfile.mkdtemp(prefix="chrome-e2e-")
    dl_dir = os.path.join(profile, "downloads")
    os.makedirs(dl_dir, exist_ok=True)

    proc = subprocess.Popen([
        CHROME,
        f"--user-data-dir={profile}",
        f"--remote-debugging-port={CDP_PORT}",
        "--enable-unsafe-extension-debugging",
        "--no-first-run",
        "--no-default-browser-check",
        "--window-size=1280,800",
        "about:blank",
    ])

    try:
        ws_url = None
        for _ in range(100):
            try:
                v = json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/version"))
                ws_url = v["webSocketDebuggerUrl"]
                break
            except Exception:
                time.sleep(0.2)
        assert ws_url, "no CDP"

        cdp = CDP(ws_url)

        r = cdp.send("Extensions.loadUnpacked", {"path": EXT})
        print("loadUnpacked:", r)
        ext_id = r["result"]["id"]

        cdp.send("Browser.setDownloadBehavior", {
            "behavior": "allow", "downloadPath": dl_dir, "eventsEnabled": True,
        })

        # ---------------- step 4: open long page
        url = f"http://127.0.0.1:{HTTP_PORT}/long.html"
        t = cdp.send("Target.createTarget", {"url": url})
        target_id = t["result"]["targetId"]
        sid = cdp.attach(target_id)
        for _ in range(100):
            dims = cdp.evaluate(sid, "JSON.stringify({t:document.title,ih:innerHeight,iw:innerWidth,dpr:devicePixelRatio,sh:document.documentElement.scrollHeight})")
            try:
                d = json.loads(dims)
                if d.get("t") == "Long Test Page":
                    break
            except Exception:
                pass
            time.sleep(0.2)
        print("page dims:", dims)

        def tab_target(prefix):
            for ti in cdp.targets():
                if ti["type"] == "tab" and ti.get("url", "").startswith(prefix):
                    return ti["targetId"]
            return None

        tab_id = tab_target(url)
        print("tab target:", tab_id)
        r = cdp.send("Extensions.triggerAction", {"id": ext_id, "targetId": tab_id})
        print("triggerAction:", r)

        # ---------------- step 5: wait capture tab
        cap_url_prefix = f"chrome-extension://{ext_id}/capture.html"
        cap_tid = cap_sid = None
        t0 = time.time()
        while time.time() - t0 < 45:
            time.sleep(0.4)
            for ti in cdp.targets():
                if ti["type"] == "page" and ti.get("url", "").startswith(cap_url_prefix):
                    cap_tid = ti["targetId"]
                    break
            if cap_tid:
                break
        print(f"capture tab after {time.time()-t0:.1f}s: {cap_tid}")
        assert cap_tid, "capture.html did not open"

        cap_sid = cdp.attach(cap_tid)
        time.sleep(1.0)
        info = cdp.evaluate(cap_sid, r"""
            (() => {
              const img = document.querySelector('#image img');
              if (!img) return JSON.stringify({imgs: Array.from(document.images).map(i => i.src.slice(0, 100))});
              const w = img.naturalWidth, h = img.naturalHeight;
              const c = document.createElement('canvas'); c.width = 1; c.height = 1;
              const ctx = c.getContext('2d');
              ctx.drawImage(img, 0, 100, 1, 1, 0, 0, 1, 1);
              const top = Array.from(ctx.getImageData(0, 0, 1, 1).data);
              ctx.drawImage(img, 0, h - 100, 1, 1, 0, 0, 1, 1);
              const bottom = Array.from(ctx.getImageData(0, 0, 1, 1).data);
              return JSON.stringify({src: img.src, w, h, top, bottom});
            })()
        """)
        print("capture image:", info)

        print("perm downloads contains:", cdp.evaluate(cap_sid, "new Promise(r=>chrome.permissions.contains({permissions:['downloads']}, x=>r(x)))"))
        print("probe downloads.download:", cdp.evaluate(cap_sid, "new Promise(r=>chrome.downloads.download({url:'data:text/plain,hello',filename:'probe.txt'}, id=>r(JSON.stringify({id, err: chrome.runtime.lastError && chrome.runtime.lastError.message}))))"))

        # ---------------- step 6: click download
        dr = cdp.evaluate(cap_sid, "document.querySelector('#btn-download') ? (document.querySelector('#btn-download').click(), 'clicked') : 'no #btn-download'", user_gesture=True)
        print("download click:", dr)
        dl_png = None
        t0 = time.time()
        while time.time() - t0 < 15:
            time.sleep(0.5)
            for fn in os.listdir(dl_dir):
                p = os.path.join(dl_dir, fn)
                if os.path.isfile(p) and fn.lower().endswith(".png"):
                    dl_png = p
            if dl_png:
                break
        if dl_png:
            print("downloaded:", os.path.basename(dl_png), os.path.getsize(dl_png), png_size(dl_png))
        else:
            print("downloaded: NOTHING", os.listdir(dl_dir))

        # ---------------- step 7: trigger action while capture tab is active
        print("\n--- bridge path: trigger action on capture tab ---")
        cap_tab_id = tab_target(cap_url_prefix)
        print("capture tab target:", cap_tab_id)
        r = cdp.send("Extensions.triggerAction", {"id": ext_id, "targetId": cap_tab_id})
        print("triggerAction#2:", r)
        t0 = time.time()
        new_cap = None
        while time.time() - t0 < 25:
            time.sleep(0.5)
            for ti in cdp.targets():
                u = ti.get("url", "")
                if ti["type"] == "page" and u.startswith(cap_url_prefix) and ti["targetId"] != cap_tid:
                    new_cap = (ti["targetId"], u)
            if new_cap:
                break
        print("new capture tab:", new_cap[:2] if new_cap else None)
        if new_cap:
            s2 = cdp.attach(new_cap[0])
            time.sleep(1.0)
            print("new capture text:", (cdp.evaluate(s2, "document.body.innerText.slice(0,200)") or "")[:200])
            print("new capture img:", cdp.evaluate(s2, "(()=>{const i=document.querySelector('#image img');return i?JSON.stringify({w:i.naturalWidth,h:i.naturalHeight,src:i.src.slice(0,90)}):'no img'})()"))

        # --- extra: PDF export & editor page on the original capture tab (front tab is now the new capture tab, so switch back via target activate)
        cdp.send("Target.activateTarget", {"targetId": cap_tid})
        time.sleep(1.0)
        pdf_dr = cdp.evaluate(cap_sid, "(()=>{const b=document.querySelector('#btn-downloadpdf'); if(!b) return 'no #btn-downloadpdf'; b.click(); return 'clicked'})()", user_gesture=True)
        print("pdf click:", pdf_dr)
        time.sleep(6)
        print("downloads now:", sorted(os.listdir(dl_dir)))

        ed = cdp.evaluate(cap_sid, "(()=>{const b=document.querySelector('#btn-editor'); if(!b) return 'no #btn-editor'; b.click(); return 'clicked'})()", user_gesture=True)
        print("editor click:", ed)
        time.sleep(3)
        for ti in cdp.targets():
            if ti["type"] == "page" and "/editor.html" in ti.get("url", ""):
                esid = cdp.attach(ti["targetId"])
                time.sleep(1.5)
                print("editor text:", (cdp.evaluate(esid, "document.body.innerText.slice(0,160)") or "").replace("\n", " | ")[:200])

        # ---------------- step 8: errors
        print("\n=== exceptions / log errors / console errors ===")
        for ev in cdp.events:
            m = ev.get("method")
            p = ev.get("params", {})
            if m == "Runtime.exceptionThrown":
                d = p.get("exceptionDetails", {})
                txt = d.get("exception", {}).get("description") or d.get("text")
                print("EXCEPTION:", (txt or "")[:600].replace("\n", " | "))
            elif m == "Log.entryAdded":
                e = p.get("entry", {})
                if e.get("level") in ("error", "warning") and "favicon" not in (e.get("url") or ""):
                    print("LOG:", e.get("level"), (e.get("text") or "")[:300])
            elif m == "Runtime.consoleAPICalled" and p.get("type") != "error":
                args = p.get("args", [])
                t = " ".join(str(a.get("value", "")) for a in args)[:500]
                if "Content Security Policy" in t or "Refused" in t or "unsafe-eval" in t:
                    print("CONSOLE." + str(p.get("type")).upper() + ":", t)
            elif m == "Runtime.consoleAPICalled" and p.get("type") == "error":
                args = p.get("args", [])
                parts = []
                for a in args:
                    if "value" in a:
                        parts.append(str(a.get("value"))[:300])
                    else:
                        parts.append(json.dumps({k: a.get(k) for k in ("description", "className", "preview")}, ensure_ascii=False)[:700])
                t = " | ".join(parts)[:800]
                if "reportElt" not in t:
                    print("CONSOLE.ERROR:", t)

        keep = os.path.join(ROOT, "e2e-out")
        os.makedirs(keep, exist_ok=True)
        for fn in os.listdir(dl_dir):
            shutil.copy2(os.path.join(dl_dir, fn), os.path.join(keep, fn))
        print("\nartifacts in", keep, os.listdir(keep))

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        time.sleep(0.5)
        shutil.rmtree(profile, ignore_errors=True)
        httpd.shutdown()


if __name__ == "__main__":
    main()
