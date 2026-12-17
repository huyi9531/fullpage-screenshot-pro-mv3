# -*- coding: utf-8 -*-
"""Build ext-v3/ from orig-10.8.5/: Manifest V2 -> V3 patches for Chrome 159.

Run from anywhere:
    python scripts/patch_ext.py
Reads ../orig-10.8.5, writes ../ext-v3 (removed and recreated).
"""
import json
import os
import re
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "orig-10.8.5")
DST = os.path.join(ROOT, "ext-v3")


def read(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
        f.write(text)


def sub_exact(text, old, new, label):
    n = text.count(old)
    assert n >= 1, f"pattern not found: {label}"
    return text.replace(old, new)


# ---------------------------------------------------------------- manifest
def build_manifest():
    m = json.loads(read(os.path.join(SRC, "manifest.json")))
    logo = m["icons"]["128"]
    new = {
        "manifest_version": 3,
        "name": m["name"],
        "version": m["version"],
        "default_locale": m["default_locale"],
        "description": m["description"],
        "minimum_chrome_version": "110",
        "icons": m["icons"],
        "action": {
            "default_icon": logo,
            "default_popup": m["browser_action"]["default_popup"],
        },
        "background": {"service_worker": "js/sw.js"},
        "commands": {
            "_execute_action": m["commands"]["_execute_browser_action"],
        },
        "permissions": [
            "activeTab",
            "storage",
            "unlimitedStorage",
            "history",
            "contextMenus",
            "management",
            "bookmarks",
            "tabs",
            "cookies",
            "notifications",
            "downloads",
            "webNavigation",
            "scripting",
        ],
        "host_permissions": ["<all_urls>", "file:///*"],
        "content_security_policy": {
            "extension_pages": "script-src 'self'; object-src 'self'"
        },
        "web_accessible_resources": [
            {"resources": ["p/*"], "matches": ["<all_urls>"]}
        ],
        "options_page": m.get("options_page", "options.html"),
        "key": m.get("key"),
    }
    return json.dumps(new, ensure_ascii=False, indent=2) + "\n"


# ------------------------------------------------------------ executeScript
# Minified wrapper (identical in popup.fa1ad58d.js and capture.841320d8.js)
MIN_OLD = (
    "exports.executeScript=function(e,r){return new Promise(function(t,o){"
    'chrome.tabs.executeScript(e,r,function(e){var r=chrome.runtime.lastError;'
    'return r?o(n(r,"executeScript")):t(e)})})}'
)

MIN_NEW = (
    "exports.executeScript=function(e,r){return new Promise(function(t,o){"
    "try{var _tg={tabId:e},_oj={target:_tg};"
    'if("number"==typeof r.frameId)_tg.frameIds=[r.frameId];'
    "if(r.allFrames)_tg.allFrames=!0;"
    "if(r.file)_oj.files=Array.isArray(r.file)?r.file:[r.file];"
    "if(r.code){"
    'if(r.code.indexOf("window.innerWidth")>=0&&r.code.indexOf("window.innerHeight")>=0){'
    "_oj.func=function(){return[window.innerWidth,window.innerHeight]}}"
    'else{throw new Error("unsupported executeScript code")}}'
    "chrome.scripting.executeScript(_oj).then("
    "function(res){t(res.map(function(x){return x.result}))},"
    "function(err){o(err)})"
    "}catch(err){o(err)}})}"
)

# Beautified wrapper in options.f918b07a.js
OPT_RE = re.compile(
    r"exports\.executeScript = function \(e, r\) \{\s*"
    r"return new Promise\(function \(t, o\) \{\s*"
    r"chrome\.tabs\.executeScript\(e, r, function \(e\) \{.*?\}\)\s*\}\)\s*\}"
    , re.S,
)

OPT_NEW = """exports.executeScript = function (e, r) {
            return new Promise(function (t, o) {
                try {
                    var _tg = {tabId: e}, _oj = {target: _tg};
                    if ("number" == typeof r.frameId) _tg.frameIds = [r.frameId];
                    if (r.allFrames) _tg.allFrames = !0;
                    if (r.file) _oj.files = Array.isArray(r.file) ? r.file : [r.file];
                    if (r.code) {
                        if (r.code.indexOf("window.innerWidth") >= 0 && r.code.indexOf("window.innerHeight") >= 0) {
                            _oj.func = function () { return [window.innerWidth, window.innerHeight] }
                        } else {
                            throw new Error("unsupported executeScript code")
                        }
                    }
                    chrome.scripting.executeScript(_oj).then(function (res) {
                        t(res.map(function (x) { return x.result }))
                    }, function (err) { o(err) })
                } catch (err) { o(err) }
            })
        }"""


# -------------------------------------------------------------- inject H()
MIN_H_OLD = (
    'function H(e,t,r){let a=""===e.url;if(L(e)){let t,a=chrome.runtime.getURL(r);'
    'try{t=chrome.extension.getViews({type:"tab",tabId:e.id})}catch(i){'
    't=chrome.extension.getViews({type:"tab"})}'
    'let o=t.filter(t=>t.location.href===e.url);'
    'return o.length||n.default.error("No matching window found for: "+e.url),'
    'Promise.all(o.map(e=>new Promise((t,r)=>{let n=e.document.createElement("script");'
    'n.src=a,n.addEventListener("load",t,!1),e.document.body.appendChild(n)})))}{'
    'let n={file:r};return"number"==typeof t&&(n.frameId=t,t>0&&(n.matchAboutBlank=!0)),'
    'a&&(n.matchAboutBlank=!0),l.executeScript(e.id,n)}}'
)

MIN_H_NEW = (
    'function H(e,t,r){let a=""===e.url;'
    "if(L(e)){return new Promise(function(t,o){"
    "chrome.tabs.sendMessage(e.id,{__mv3InjectScript:r},function(){"
    "var x=chrome.runtime.lastError;x?o(x):t()})})}"
    "let n={file:r};return\"number\"==typeof t&&(n.frameId=t),a&&(n.matchAboutBlank=!0),"
    "l.executeScript(e.id,n)}"
)

OPT_H_RE = re.compile(
    r"function H\(e, t, r\) \{\s*let a = \"\" === e\.url;\s*if \(L\(e\)\) \{.*?"
    r"\n\s*\{\s*let n = \{file: r\};.*?\}\s*\n\s*\}", re.S,
)

OPT_H_NEW = """function H(e, t, r) {
            let a = "" === e.url;
            if (L(e)) {
                return new Promise(function (t, o) {
                    chrome.tabs.sendMessage(e.id, {__mv3InjectScript: r}, function () {
                        var x = chrome.runtime.lastError;
                        x ? o(x) : t()
                    })
                })
            }
            {
                let n = {file: r};
                return "number" == typeof t && (n.frameId = t), a && (n.matchAboutBlank = !0), l.executeScript(e.id, n)
            }
        }"""


# ------------------------------------------------------------------- bridge
BRIDGE = """// Added for Manifest V3: extension pages can no longer be injected via
// chrome.extension.getViews(). The popup sends a message asking the extension
// page to load a script into itself.
chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
  if (!msg || !msg.__mv3InjectScript) return;
  try {
    var s = document.createElement('script');
    s.src = chrome.runtime.getURL(msg.__mv3InjectScript);
    s.onload = function () { sendResponse({ ok: true }); };
    s.onerror = function () { sendResponse({ ok: false, error: 'load failed' }); };
    document.body.appendChild(s);
  } catch (err) {
    sendResponse({ ok: false, error: String(err) });
  }
  return true;
});
"""

SW_STUB = """// Manifest V3 service worker.
// The original background script had no chrome.* calls; it is replaced by a
// no-op worker so the extension can load under MV3.
"""

PAGES_TO_ARM = [
    "popup.html", "capture.html", "options.html", "editor.html",
    "welcome.html", "index.html", "p/index.html", "p/_api.html",
]


def patch_js(name, func):
    p = os.path.join(DST, name)
    t = read(p)
    t2 = func(t)
    write(p, t2)
    print("patched", name)


def main():
    if os.path.exists(DST):
        shutil.rmtree(DST)
    shutil.copytree(SRC, DST)

    write(os.path.join(DST, "manifest.json"), build_manifest())
    print("manifest written")

    # 1) getURL -> runtime.getURL everywhere
    for name in ("popup.fa1ad58d.js", "capture.841320d8.js", "options.f918b07a.js",
                 "editor.d669ab84.js"):
        patch_js(name, lambda t: sub_exact(t, "chrome.extension.getURL(", "chrome.runtime.getURL(", "getURL"))

    # 2) executeScript wrappers
    for name in ("popup.fa1ad58d.js", "capture.841320d8.js"):
        patch_js(name, lambda t: sub_exact(t, MIN_OLD, MIN_NEW, "min wrapper"))

    def opt_wrapper(t):
        t2, n = OPT_RE.subn(OPT_NEW, t, count=1)
        assert n == 1, "options executeScript wrapper not matched"
        return t2
    patch_js("options.f918b07a.js", opt_wrapper)

    # 3) H() extension-page injection
    patch_js("popup.fa1ad58d.js", lambda t: sub_exact(t, MIN_H_OLD, MIN_H_NEW, "min H"))

    def opt_h(t):
        t2, n = OPT_H_RE.subn(OPT_H_NEW, t, count=1)
        assert n == 1, "options H() not matched"
        return t2
    patch_js("options.f918b07a.js", opt_h)

    # 4) bridge + service worker
    write(os.path.join(DST, "ext-page-bridge.js"), BRIDGE)
    write(os.path.join(DST, "js", "sw.js"), SW_STUB)

    # 5) arm extension pages with the bridge
    for page in PAGES_TO_ARM:
        p = os.path.join(DST, page)
        if not os.path.exists(p):
            print("skip missing", page)
            continue
        t = read(p)
        if "ext-page-bridge.js" in t:
            continue
        i = t.find("</head>")
        if i >= 0:
            t = t[:i] + '<script src="/ext-page-bridge.js"></script>\n' + t[i:]
        else:
            i = t.find("<body>")
            assert i >= 0, f"{page}: no </head> or <body>"
            t = t[:i + len("<body>")] + '<script src="/ext-page-bridge.js"></script>' + t[i + len("<body>"):]
        write(p, t)
        print("armed", page)

    # 6) popup's inline handler would be blocked by MV3 CSP; drop it
    pp = os.path.join(DST, "popup.html")
    t = read(pp)
    t = t.replace(' onclick="return false"', "")
    write(pp, t)
    print("done ->", DST)


if __name__ == "__main__":
    main()
