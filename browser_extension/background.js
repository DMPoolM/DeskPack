const HOST = "com.deskpack.browser";
const INTERNAL = /^(chrome|edge|devtools|chrome-extension):\/\//i;
let port = null;
let connecting = false;
let retryTimer = null;

function setConnectionState(state, detail = "") {
  const connected = state === "connected";
  chrome.action.setBadgeText({text: connected ? "" : "!"});
  chrome.action.setBadgeBackgroundColor({color: connected ? "#1f6b4f" : "#a33a32"});
  chrome.action.setTitle({title: connected ? "DeskPack 已连接" : `DeskPack 未连接${detail ? `：${detail}` : ""}`});
}

function scheduleReconnect() {
  if (retryTimer !== null) return;
  retryTimer = setTimeout(() => {
    retryTimer = null;
    connect();
  }, 5000);
}

async function identity() {
  const stored = await chrome.storage.local.get(["installationId", "profileLabel"]);
  if (!stored.installationId) {
    stored.installationId = crypto.randomUUID();
    await chrome.storage.local.set({installationId: stored.installationId});
  }
  return stored;
}

function browserName() {
  return navigator.userAgent.includes("Edg/") ? "edge" : "chrome";
}

async function captureWindows() {
  const windows = await chrome.windows.getAll({populate: true, windowTypes: ["normal"]});
  const result = [];
  for (const window of windows) {
    if (window.incognito) continue;
    const groups = await chrome.tabGroups.query({windowId: window.id});
    const tabs = window.tabs.filter(tab => tab.url && (!INTERNAL.test(tab.url))).map(tab => ({
      url: tab.url, title: tab.title || "", index: tab.index, active: tab.active,
      pinned: tab.pinned, group_key: tab.groupId >= 0 ? String(tab.groupId) : null
    }));
    if (!tabs.length) continue;
    result.push({
      browserWindowId: window.id,
      title: (window.tabs.find(tab => tab.active) || {}).title || "",
      focused: window.focused,
      state: window.state,
      bounds: {left: window.left || 0, top: window.top || 0, width: window.width || 800, height: window.height || 600},
      tabs,
      groups: groups.map(group => ({key: String(group.id), title: group.title || "", color: group.color, collapsed: group.collapsed}))
    });
  }
  return result;
}

async function restoreWindows(saved) {
  const existingWindows = await chrome.windows.getAll({populate: true, windowTypes: ["normal"]});
  const existingUrls = new Map();
  for (const win of existingWindows) for (const tab of win.tabs) if (tab.url) existingUrls.set(tab.url, tab);
  const createdResourceIds = [];
  for (const wanted of saved) {
    const missing = wanted.tabs.filter(tab => !existingUrls.has(tab.url));
    if (!missing.length) continue;
    const created = await chrome.windows.create({
      url: missing.map(tab => tab.url), left: wanted.rect.left, top: wanted.rect.top,
      width: Math.max(200, wanted.rect.right - wanted.rect.left),
      height: Math.max(150, wanted.rect.bottom - wanted.rect.top),
      state: wanted.state === "minimized" ? "minimized" : "normal"
    });
    const tabs = await chrome.tabs.query({windowId: created.id});
    for (let i = 0; i < tabs.length; i++) {
      const spec = missing[i];
      if (spec && spec.pinned) await chrome.tabs.update(tabs[i].id, {pinned: true});
      if (spec) existingUrls.set(spec.url, tabs[i]);
    }
    const grouped = new Map();
    missing.forEach((spec, i) => {
      if (spec.group_key && tabs[i]) {
        if (!grouped.has(spec.group_key)) grouped.set(spec.group_key, []);
        grouped.get(spec.group_key).push(tabs[i].id);
      }
    });
    for (const [key, tabIds] of grouped) {
      const groupId = await chrome.tabs.group({tabIds, createProperties: {windowId: created.id}});
      const group = wanted.groups.find(item => item.key === key);
      if (group) await chrome.tabGroups.update(groupId, {title: group.title, color: group.color, collapsed: group.collapsed});
    }
    const activeIndex = missing.findIndex(tab => tab.active);
    if (activeIndex >= 0 && tabs[activeIndex]) await chrome.tabs.update(tabs[activeIndex].id, {active: true});
    if (wanted.state === "maximized") await chrome.windows.update(created.id, {state: "maximized"});
    createdResourceIds.push(wanted.resource_id);
  }
  return createdResourceIds;
}

async function closeWindows(saved) {
  const wantedUrls = new Set(saved.flatMap(win => win.tabs.map(tab => tab.url)));
  const windows = await chrome.windows.getAll({populate: true, windowTypes: ["normal"]});
  for (const win of windows) {
    const urls = win.tabs.filter(tab => !INTERNAL.test(tab.url || "")).map(tab => tab.url);
    if (urls.length && urls.every(url => wantedUrls.has(url))) await chrome.windows.remove(win.id);
  }
}

async function handle(message) {
  try {
    if (message.type === "capture") return {type: "result", requestId: message.requestId, ok: true, windows: await captureWindows()};
    if (message.type === "restore_windows") { const createdResourceIds = await restoreWindows(message.windows || []); return {type: "result", requestId: message.requestId, ok: true, createdResourceIds}; }
    if (message.type === "close_windows") { await closeWindows(message.windows || []); return {type: "result", requestId: message.requestId, ok: true}; }
    return {type: "result", requestId: message.requestId, ok: false, error: "unknown request"};
  } catch (error) {
    return {type: "result", requestId: message.requestId, ok: false, error: String(error)};
  }
}

async function connect() {
  if (port || connecting) return;
  connecting = true;
  try {
    const info = await identity();
    const nativePort = chrome.runtime.connectNative(HOST);
    port = nativePort;
    nativePort.onMessage.addListener(message => {
      if (message.type === "host_status") {
        setConnectionState(message.ok ? "connected" : "disconnected", message.error || "");
        return;
      }
      if (message.type === "result" && !message.requestId) {
        setConnectionState("disconnected", message.error || "Native Host 不可用");
        scheduleReconnect();
        return;
      }
      handle(message).then(response => {
        if (port === nativePort) nativePort.postMessage(response);
      }).catch(error => setConnectionState("disconnected", String(error)));
    });
    nativePort.onDisconnect.addListener(() => {
      // Reading lastError prevents Chrome from reporting an unchecked runtime error.
      const detail = chrome.runtime.lastError?.message || "连接已断开";
      if (port === nativePort) port = null;
      setConnectionState("disconnected", detail);
      scheduleReconnect();
    });
    nativePort.postMessage({type: "hello", browser: browserName(), installationId: info.installationId, profileLabel: info.profileLabel || ""});
  } catch (error) {
    port = null;
    setConnectionState("disconnected", String(error));
    scheduleReconnect();
  } finally {
    connecting = false;
  }
}

chrome.runtime.onInstalled.addListener(connect);
chrome.runtime.onStartup.addListener(connect);
// Service Worker 空闲约 30 秒即挂起,setTimeout 重连会一并丢失;
// 周期 alarm 能唤醒 SW 并触发 connect,保证后启动的 DeskPack 也能被连上。
chrome.alarms.create("deskpack-reconnect", {periodInMinutes: 1});
chrome.alarms.onAlarm.addListener(alarm => {
  if (alarm.name === "deskpack-reconnect") connect();
});
connect();
