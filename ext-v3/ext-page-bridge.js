// Added for Manifest V3: extension pages can no longer be injected via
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
