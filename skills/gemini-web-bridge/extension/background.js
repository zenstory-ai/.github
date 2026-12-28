// MV3 Service Worker: keeps a loopback WebSocket to local gemini_bridge.py server
// and routes RPC commands to this Chrome profile's gemini.google.com tab.
const DEFAULT_WS_URL = 'ws://127.0.0.1:18765/ws';
const GEMINI_URL = 'https://gemini.google.com/app';
const ALARM_NAME = 'gwb-keepalive';

let ws = null;
let clientId = '';
let pingTimer = null;

async function getConfig() {
  const saved = await chrome.storage.local.get(['clientId', 'profileAlias', 'wsUrl', 'lastEmail']);
  if (saved.clientId) {
    clientId = saved.clientId;
  } else if (!clientId) {
    clientId = 'ext_' + Math.random().toString(36).slice(2, 10);
    await chrome.storage.local.set({ clientId });
  }
  const wsUrl =
    typeof saved.wsUrl === 'string' && /^ws:\/\/(127\.0\.0\.1|localhost)(:\d+)?(\/.*)?$/i.test(saved.wsUrl.trim())
      ? saved.wsUrl.trim()
      : DEFAULT_WS_URL;
  return {
    clientId,
    profileAlias: typeof saved.profileAlias === 'string' ? saved.profileAlias.trim() : '',
    wsUrl,
    lastEmail: typeof saved.lastEmail === 'string' ? saved.lastEmail.trim() : '',
  };
}

async function findGeminiTab() {
  const tabs = await chrome.tabs.query({ url: 'https://gemini.google.com/*' });
  if (tabs.length) {
    return tabs.find((t) => t.active) || tabs[0];
  }
  return null;
}

async function sendToTab(tabId, cmd, params = {}) {
  return new Promise((resolve) => {
    chrome.tabs.sendMessage(tabId, { cmd, params }, (resp) => {
      if (chrome.runtime.lastError) {
        resolve({ ok: false, error: `tab message failed: ${chrome.runtime.lastError.message}` });
      } else {
        resolve(resp || { ok: false, error: 'empty response from content script' });
      }
    });
  });
}

async function gatherHello() {
  const cfg = await getConfig();
  const tab = await findGeminiTab();
  let st = {};
  if (tab) {
    st = await sendToTab(tab.id, 'status', {});
  }
  const email = st.email || cfg.lastEmail || '';
  if (st.email && st.email !== cfg.lastEmail) {
    await chrome.storage.local.set({ lastEmail: st.email });
  }
  return {
    type: 'hello',
    client_id: cfg.clientId,
    profile_alias: cfg.profileAlias,
    tab_id: tab ? tab.id : null,
    url: st.url || (tab ? tab.url : ''),
    email,
    model: st.model || null,
    model_ok: Boolean(st.model_ok),
    search_google: Boolean(st.search_google),
    has_composer: Boolean(st.has_composer),
  };
}

async function handleRpc(req) {
  const { id, cmd, params = {} } = req;
  try {
    if (cmd === 'reload_ext') {
      sendJson({ type: 'response', id, payload: { ok: true, reloading: true } });
      setTimeout(() => chrome.runtime.reload(), 150);
      return;
    }
    if (cmd === 'set_alias') {
      const alias = typeof params.alias === 'string' ? params.alias.trim() : '';
      await chrome.storage.local.set({ profileAlias: alias });
      const info = await gatherHello();
      sendJson({ ...info, type: 'heartbeat' });
      sendJson({ type: 'response', id, payload: { ok: true, profile_alias: alias } });
      return;
    }
    if (cmd === 'navigate') {
      const targetUrl = params.url || GEMINI_URL;
      let tab = await findGeminiTab();
      if (tab) {
        if (tab.url === targetUrl) {
          await chrome.tabs.reload(tab.id);
        } else {
          await chrome.tabs.update(tab.id, { url: targetUrl });
        }
      } else {
        tab = await chrome.tabs.create({ url: targetUrl, active: false });
      }
      sendJson({ type: 'response', id, payload: { ok: true, tab_id: tab.id, url: targetUrl } });
      return;
    }

    const tab = await findGeminiTab();
    if (!tab) {
      sendJson({
        type: 'response',
        id,
        payload: { ok: false, error: 'no gemini.google.com page open in this Chrome profile' },
      });
      return;
    }
    const payload = await sendToTab(tab.id, cmd, params);
    sendJson({ type: 'response', id, payload });
  } catch (err) {
    sendJson({ type: 'response', id, payload: { ok: false, error: String(err) } });
  }
}

function sendJson(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(obj));
  }
}

async function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  const cfg = await getConfig();
  try {
    ws = new WebSocket(cfg.wsUrl);
  } catch {
    return;
  }

  ws.onopen = async () => {
    const hello = await gatherHello();
    sendJson(hello);
    if (pingTimer) clearInterval(pingTimer);
    pingTimer = setInterval(async () => {
      if (!ws || ws.readyState !== WebSocket.OPEN) return;
      const info = await gatherHello();
      sendJson({ ...info, type: 'heartbeat' });
    }, 20000);
  };

  ws.onmessage = (ev) => {
    let msg = null;
    try {
      msg = JSON.parse(ev.data);
    } catch {
      return;
    }
    if (msg && msg.type === 'rpc') {
      void handleRpc(msg);
    }
  };

  ws.onclose = () => {
    if (pingTimer) {
      clearInterval(pingTimer);
      pingTimer = null;
    }
    ws = null;
  };

  ws.onerror = () => {
    try {
      ws?.close();
    } catch {}
  };
}

chrome.alarms.create(ALARM_NAME, { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM_NAME) void connect();
});

chrome.runtime.onInstalled.addListener(() => void connect());
chrome.runtime.onStartup.addListener(() => void connect());
chrome.tabs.onUpdated.addListener((_tabId, info, tab) => {
  if (info.status === 'complete' && tab.url && tab.url.startsWith('https://gemini.google.com/')) {
    void connect();
    if (ws && ws.readyState === WebSocket.OPEN) {
      gatherHello().then((h) => sendJson({ ...h, type: 'heartbeat' }));
    }
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === 'sleep') {
    setTimeout(() => sendResponse({ ok: true }), Math.max(0, Number(msg.ms) || 0));
    return true;
  }
});

void connect();
