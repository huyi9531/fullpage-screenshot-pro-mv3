# 一键完整网页截图Pro 10.8.5 → Chrome（MV3 迁移）

360 极速浏览器 X 里的「一键完整网页截图Pro 10.8.5」是 Manifest V2 扩展，Chrome 159 已彻底不支持 MV2（`loadUnpacked` 会报「使用了不受支持的清单版本」）。
本仓库把它迁移成 Manifest V3，可直接装进 Chrome。

> 仓库：https://github.com/huyi9531/fullpage-screenshot-pro-mv3 — 克隆后加载 `ext-v3/` 即可。

## 怎么装进你的 Chrome

1. 地址栏打开 `chrome://extensions`
2. 右上角打开「**开发者模式**」
3. 点「**加载未打包的扩展程序**」，选本仓库的 `ext-v3/` 目录（本机路径：`D:\Development\WorkSpace\20261217-chrome-fullpage-screenshot\ext-v3`）
4. 点工具栏拼图图标 → 把「一键完整网页截图Pro」**固定到工具栏**
5. 平时点扩展图标（或按 `Alt+Shift+P`）→ 自动整页截图并打开结果页
6. 要截 `file://` 本地网页时：扩展详情页里打开「**允许访问文件网址**」

**注意**
- 加载后**不要移动/改名 `ext-v3` 文件夹**（Chrome 记住的是这个路径，移动后扩展会失效，需要重新加载新路径）。
- Chrome 启动时若弹「停用开发者模式扩展程序」提示，选**保留**。
- 扩展 ID 保持原样 `plhjenkelgjbleakakfpfedcmmoicjgc`（manifest 里原 key 保留了）。

## 实测结果（Chrome 159.0.8154.59，全新临时 profile）

| 项 | 结果 |
|---|---|
| CDP `Extensions.loadUnpacked` 加载 ext-v3 | ✅ 成功，ID 不变 |
| 4000px 高测试页 → 整页截图 | ✅ 1584×5000（DPR 1.25）；顶 / 底像素抽查 `#1d4ed8` / `#312e81` 与页面一致，8 段全在 |
| 下载 PNG | ✅ 198262 字节，1584×5000 |
| 下载 PDF | ✅ 产出 pdf 文件 |
| 在 capture.html 上再触发截图（扩展页路径） | ✅ 新截图 1584×883 |
| 打开 Editor 页 | ✅ 正常渲染 |
| JS 异常 / CSP 报错 | ✅ 0 条（只剩原扩展自带的无害 canvas warning） |

复现：

```
python scripts/patch_ext.py    # orig-10.8.5 → ext-v3（幂等，可重复跑）
python scripts/e2e_capture.py  # 空 profile 启 Chrome + CDP 跑完整流程，产出在 e2e-out/
```

`e2e-out/screencapture-*.png` 是测试截出来的整页图，`e2e-out/*.pdf` 是导出的 PDF。

## 改了什么（对照 `orig-10.8.5/`）

- **manifest.json**：`manifest_version: 3`
  - `browser_action` → `action`，`commands._execute_browser_action` → `_execute_action`
  - `background.persistent` 脚本 → `background.service_worker: js/sw.js`（空壳；原 background.js 没有任何 chrome API 调用）
  - `permissions` 去掉 `webRequest` / `webRequestBlocking`；`<all_urls>`、`file:///*` 移到 `host_permissions`；新增 `scripting`
  - `content_security_policy` 改为 MV3 对象形式且只留 `script-src 'self'`（去掉 `unsafe-eval`）
  - `web_accessible_resources` 改成 MV3 对象数组；删掉 360 的 `update_url`
- **4 个 bundle**（popup / capture / options / editor）：`chrome.extension.getURL` → `chrome.runtime.getURL`
- **`chrome.tabs.executeScript` 包装器 → `chrome.scripting.executeScript`**（popup / capture / options 各一份）
  - `{file}` → `files: [file]` + `frameIds`；`{code:"[window.innerWidth, window.innerHeight]"}` → `func: () => [...]`
- **扩展页注入**：原 `chrome.extension.getViews` 在 MV3 不存在 → 新增 `ext-page-bridge.js`，所有扩展页面加载它；popup 发 `chrome.tabs.sendMessage({__mv3InjectScript})`，目标扩展页自己 `<script>` 加载 `js/page/index.js`
- **HTML**：各页面 head 里加 bridge 引用；删除 `popup.html` 的内联 `onclick`（MV3 CSP 禁内联事件）
- 新增 `js/sw.js`（空 service worker）

## 未验证 / 限制

- 全流程是通过 CDP `Extensions.triggerAction` + `userGesture` 模拟跑通的；**真人鼠标点图标 / 快捷键**未亲手重放（机制一样，风险低）
- 编辑器里付费导出（Sign up to Export）、截图保存/删除等次要路径未逐一点击
- iframe / 多 frame 页面（原 `matchAboutBlank`）未测；MV3 scripting 没有 matchAboutBlank 参数，已忽略
- 12000px+ 超大页（扩展会分片）未测
