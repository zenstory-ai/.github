// Runs in ISOLATED world on https://gemini.google.com/*
// Executes status / ensure / ask / answer / inspect commands from background.js.
(() => {
  'use strict';
  if (window.__gwbContentV1) return;
  window.__gwbContentV1 = true;

  const EDITOR_SELECTOR =
    '.ql-editor[contenteditable="true"], rich-textarea [role="textbox"][contenteditable="true"], [aria-label*="Enter a prompt for Gemini" i][contenteditable="true"]';
  const SEND_SELECTOR =
    'button[aria-label="Send message"], button[aria-label="Send"], button[aria-label="发送消息"], button[aria-label="发送"], button[aria-label="傳送訊息"], button.send-button:not(.stop)';
  const STOP_SELECTOR =
    'button[aria-label*="Stop response" i], button[aria-label*="Stop generating" i], button[aria-label="Stop"], button[aria-label*="停止"], button.send-button.stop';

  const FALLBACK_ERROR_RE =
    /(I encountered an error|hard time fulfilling|I seem to be encountering an error|Something went wrong|我只是一个语言模型|我是一个文本\s*AI|由于程序代码的局限|请恕我爱莫能助|我无法提供这方面的帮助)/i;

  const THINKING_MENU_NEEDLES = [
    'thinking level',
    '思考等级',
    '思考等級',
    '思考深度',
    '思考层级',
    '思考層級',
    '思考级别',
  ];

  const THINKING_LEVEL_SYNONYMS = {
    high: ['high', 'extra thorough', '高'],
    medium: ['medium', 'balanced', 'standard', '中', '标准', '標準', '均衡'],
    low: ['low', 'fast', 'minimal', '低', '快速'],
  };

  const netState = { active: 0, lastStatus: 0, lastStartAt: 0, lastEndAt: 0 };
  document.addEventListener('gwb:net', (ev) => {
    try {
      Object.assign(netState, JSON.parse(ev.detail || '{}'));
    } catch {}
  });

  function sleep(ms) {
    if (!document.hidden) return new Promise((r) => setTimeout(r, ms));
    // Background/occluded Chrome tabs throttle content-script setTimeout up to 60s;
    // delegate sleeping to the MV3 service worker, which is not visibility-throttled.
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage({ type: 'sleep', ms }, () => {
          void chrome.runtime.lastError;
          resolve();
        });
      } catch {
        setTimeout(resolve, ms);
      }
    });
  }

  function callMain(reqEvent, replyEvent, payload) {
    return new Promise((resolve) => {
      const id = 'r_' + Math.random().toString(36).slice(2) + '_' + Date.now();
      const timer = setTimeout(() => {
        document.removeEventListener(replyEvent, onReply);
        resolve({ ok: false, error: `main bridge timeout (${reqEvent})` });
      }, 15000);
      function onReply(ev) {
        let data = {};
        try {
          data = JSON.parse(ev.detail || '{}');
        } catch {}
        if (data.id !== id) return;
        clearTimeout(timer);
        document.removeEventListener(replyEvent, onReply);
        resolve(data);
      }
      document.addEventListener(replyEvent, onReply);
      document.dispatchEvent(new CustomEvent(reqEvent, { detail: JSON.stringify({ id, ...payload }) }));
    });
  }

  function isVisible(el) {
    if (!el || !el.isConnected) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  function detectEmail() {
    const candidates = document.querySelectorAll('[aria-label*="@"], [title*="@"]');
    for (const el of candidates) {
      const text = (el.getAttribute('aria-label') || el.getAttribute('title') || '').trim();
      const m = text.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/);
      if (m) return m[0].toLowerCase();
    }
    return '';
  }

  function findModePickerButton() {
    const byPrefix = [...document.querySelectorAll('button')].find((b) => {
      if (!isVisible(b)) return false;
      const aria = (b.getAttribute('aria-label') || '').toLowerCase();
      return aria.includes('mode picker') || aria.includes('模式选择') || aria.includes('模式選');
    });
    if (byPrefix) return byPrefix;
    const byTestId = document.querySelector(
      'button[data-test-id="bard-mode-menu-button"], [data-test-id="bard-mode-menu-button"] button'
    );
    return byTestId && isVisible(byTestId) ? byTestId : null;
  }

  function detectModel() {
    const btn = findModePickerButton();
    if (!btn) return null;
    const aria = (btn.getAttribute('aria-label') || '').trim();
    const enPrefix = 'Open mode picker, currently ';
    if (aria.startsWith(enPrefix)) {
      const val = aria.slice(enPrefix.length).trim();
      if (val) return val;
    }
    const zhMatch = aria.match(/当前模式为[“"「]?([^”"」]+)[”"」]?/);
    if (zhMatch && zhMatch[1].trim()) return zhMatch[1].trim();
    const txt = (btn.innerText || '').replace(/\s+/g, ' ').trim();
    return txt || aria || null;
  }

  function normalizeTarget(value) {
    return typeof value === 'string' ? value.trim() : '';
  }

  function thinkingNeedlesFor(level) {
    const clean = normalizeTarget(level);
    if (!clean) return [];
    const low = clean.toLowerCase();
    for (const synonyms of Object.values(THINKING_LEVEL_SYNONYMS)) {
      if (synonyms.includes(low)) return synonyms;
    }
    return [low];
  }

  function matchesThinkingText(text, targetThinking) {
    const needles = thinkingNeedlesFor(targetThinking);
    if (!needles.length) return true;
    if (!text) return false;
    const trimmed = text.trim();
    const low = trimmed.toLowerCase();
    for (const needle of needles) {
      if (needle === '高') {
        if (
          trimmed === '高' ||
          /(?:^|\s|已选择|已选|selected)高(?:\s|$|格外|特别|深入|全面|彻底)/i.test(trimmed) ||
          trimmed.includes('高')
        ) {
          return true;
        }
      } else if (low.includes(needle)) {
        return true;
      }
    }
    return false;
  }

  function matchesModelTarget(label, targetModel, targetThinking) {
    const wantModel = normalizeTarget(targetModel);
    const wantThinking = normalizeTarget(targetThinking);
    if (!wantModel && !wantThinking) return true;
    if (!label) return false;
    const low = label.toLowerCase();
    if (wantModel && !low.includes(wantModel.toLowerCase())) return false;
    if (wantThinking && !matchesThinkingText(label, wantThinking)) return false;
    return true;
  }

  function findDeselectSearchButton() {
    return (
      [...document.querySelectorAll('button')].find((b) => {
        if (!isVisible(b)) return false;
        const aria = (b.getAttribute('aria-label') || '').toLowerCase();
        const txt = (b.innerText || '').toLowerCase();
        const combined = aria + ' ' + txt;
        return (
          combined.includes('deselect search google') ||
          ((aria.includes('取消选择') || aria.includes('取消選取') || aria.includes('移除') || aria.includes('deselect')) &&
            combined.includes('google'))
        );
      }) || null
    );
  }

  function isGenerating() {
    const stopBtn = [...document.querySelectorAll(STOP_SELECTOR)].find(isVisible);
    return !!stopBtn || netState.active > 0;
  }

  function hasComposer() {
    const ed = document.querySelector(EDITOR_SELECTOR);
    return !!(ed && isVisible(ed));
  }

  function hasSend() {
    const btn = document.querySelector(SEND_SELECTOR);
    return !!(btn && isVisible(btn) && !btn.disabled && btn.getAttribute('aria-disabled') !== 'true');
  }

  function flushHiddenRaf() {
    if (document.hidden) {
      document.dispatchEvent(new CustomEvent('gwb:flush-raf'));
    }
  }

  function setRafPump(on) {
    document.dispatchEvent(new CustomEvent('gwb:raf-pump', { detail: Boolean(on) }));
  }

  // Relay MAIN-world hidden rAF requests through the unthrottled Service Worker.
  document.addEventListener('gwb:raf-needed', () => {
    try {
      chrome.runtime.sendMessage({ type: 'sleep', ms: 32 }, () => {
        void chrome.runtime.lastError;
        document.dispatchEvent(new CustomEvent('gwb:flush-raf'));
      });
    } catch {
      setTimeout(() => document.dispatchEvent(new CustomEvent('gwb:flush-raf')), 32);
    }
  });

  function getStatus(params = {}) {
    const model = detectModel();
    const targetModel = normalizeTarget(params.model);
    const targetThinking = normalizeTarget(params.thinking_level);
    return {
      ok: true,
      url: location.href,
      email: detectEmail(),
      model,
      model_ok: matchesModelTarget(model, targetModel, targetThinking),
      search_google: !!findDeselectSearchButton(),
      generating: isGenerating(),
      net_active: netState.active,
      has_composer: hasComposer(),
      has_send: hasSend(),
    };
  }

  function findVisibleByRoleAndText(roles, needles) {
    const selector = roles.map((r) => `[role="${r}"], ${r}`).join(', ');
    const els = [...document.querySelectorAll(selector)].filter(isVisible);
    const lowNeedles = needles.map((n) => n.toLowerCase());
    return (
      els.find((el) => {
        const text = ((el.getAttribute('aria-label') || '') + ' ' + (el.innerText || '')).toLowerCase();
        return lowNeedles.some((n) => text.includes(n));
      }) || null
    );
  }

  async function pressEscape() {
    for (let i = 0; i < 2; i++) {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', code: 'Escape', keyCode: 27, bubbles: true }));
      await sleep(250);
    }
  }

  async function selectModelAndThinking(targetModel, targetThinking) {
    const wantModel = normalizeTarget(targetModel);
    const wantThinking = normalizeTarget(targetThinking);
    if (!wantModel && !wantThinking) return;

    const btn = findModePickerButton();
    if (!btn) return;
    btn.click();
    await sleep(600);

    if (wantModel && !matchesModelTarget(detectModel(), wantModel, '')) {
      const modelItem = findVisibleByRoleAndText(['menuitemradio', 'menuitem', 'button'], [wantModel]);
      if (modelItem) {
        modelItem.click();
        await sleep(700);
        // Re-open picker if selecting the model closed the menu and thinking level is still needed.
        if (wantThinking && !findVisibleByRoleAndText(['menuitem', 'menuitemradio'], THINKING_MENU_NEEDLES)) {
          const btn2 = findModePickerButton();
          if (btn2) {
            btn2.click();
            await sleep(600);
          }
        }
      }
    }

    if (wantThinking) {
      const thinkingItem = findVisibleByRoleAndText(['menuitem', 'menuitemradio'], THINKING_MENU_NEEDLES);
      if (thinkingItem) {
        thinkingItem.click();
        await sleep(700);
        const radios = [...document.querySelectorAll('[role="menuitemradio"], [role="menuitem"], menuitemradio, menuitem')].filter(isVisible);
        const targetItem =
          radios.find((el) => {
            const text = ((el.getAttribute('aria-label') || '') + ' ' + (el.innerText || '')).trim();
            return matchesThinkingText(text, wantThinking);
          }) || null;
        if (targetItem) {
          targetItem.click();
          await sleep(700);
        }
      }
    }
    await pressEscape();
  }

  async function setSearchGoogle(enabled) {
    if (enabled === null || enabled === undefined) return;
    const deselectBtn = findDeselectSearchButton();
    if (!enabled) {
      if (deselectBtn) {
        deselectBtn.click();
        await sleep(500);
      }
      return;
    }
    if (deselectBtn) return;
    const toolsBtn =
      document.querySelector('button[data-test-id="uploader-images-files-button-advanced"]') ||
      [...document.querySelectorAll('button')].find((b) => {
        if (!isVisible(b)) return false;
        const aria = (b.getAttribute('aria-label') || '').toLowerCase();
        return aria.includes('upload & tools') || aria === 'tools' || aria.includes('上传和工具') || aria.includes('工具');
      });
    if (!toolsBtn) return;
    toolsBtn.click();
    await sleep(600);
    const searchItem = findVisibleByRoleAndText(
      ['menuitemcheckbox', 'menuitem', 'button'],
      ['search google', 'google 搜索', 'google 搜尋', '搜索 google', '搜尋 google']
    );
    if (searchItem) {
      const checked = searchItem.getAttribute('aria-checked');
      if (checked !== 'true') {
        searchItem.click();
        await sleep(600);
      }
    }
    await pressEscape();
  }

  function formatExpectedTarget(targetModel, targetThinking) {
    return [normalizeTarget(targetModel), normalizeTarget(targetThinking)].filter(Boolean).join(' + ');
  }

  async function ensureReady({ new_chat = true, model = '', thinking_level = '', search_google = null } = {}) {
    const statusParams = { model, thinking_level };
    if (!hasComposer()) {
      return { ...getStatus(statusParams), ok: false, error: 'Gemini composer not found; is the session logged in?' };
    }
    if (new_chat) {
      const newChatEl = [...document.querySelectorAll('a, button')].find((el) => {
        if (!isVisible(el)) return false;
        const txt = ((el.getAttribute('aria-label') || '') + ' ' + (el.innerText || '')).trim().toLowerCase();
        return txt === 'new chat' || txt.startsWith('new chat') || txt.includes('发起新对话') || txt === '新对话' || txt === '新對話';
      });
      if (newChatEl) {
        newChatEl.click();
        await sleep(1000);
        for (let i = 0; i < 10 && !hasComposer(); i++) await sleep(400);
      }
    }
    const wantModel = normalizeTarget(model);
    const wantThinking = normalizeTarget(thinking_level);
    if ((wantModel || wantThinking) && !matchesModelTarget(detectModel(), wantModel, wantThinking)) {
      await selectModelAndThinking(wantModel, wantThinking);
    }
    const label = detectModel();
    if (!matchesModelTarget(label, wantModel, wantThinking)) {
      const expected = formatExpectedTarget(wantModel, wantThinking);
      return {
        ...getStatus(statusParams),
        ok: false,
        error: `model is ${JSON.stringify(label)}, does not match requested ${JSON.stringify(expected)}`,
      };
    }
    if (search_google === true || search_google === false) {
      await setSearchGoogle(search_google);
    }
    return { ...getStatus(statusParams), ok: true, ready: true };
  }

  // ---- Clean DOM answer extraction -----------------------------------------
  const SKIP_TAGS = new Set([
    'SCRIPT',
    'STYLE',
    'BUTTON',
    'MAT-ICON',
    'SVG',
    'MODEL-THOUGHTS',
    'SOURCE-FOOTNOTE',
    'SOURCES-CAROUSEL-INLINE',
  ]);
  const SKIP_CLASSES = [
    'code-block-decoration',
    'header-bar',
    'hide-from-message-actions',
    'buttons',
    'cdk-visually-hidden',
    'visually-hidden',
    'citation',
    'sources',
    'table-footer',
  ];

  function extractCleanText(rootEl) {
    const parts = [];
    const BLOCK_TAGS = new Set(['P', 'DIV', 'LI', 'TR', 'H1', 'H2', 'H3', 'H4', 'BR', 'BLOCKQUOTE']);

    function walk(node, inJsonView, seenPre) {
      if (!node) return;
      if (node.nodeType === Node.TEXT_NODE) {
        if (!inJsonView) parts.push(node.nodeValue || '');
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return;
      const tag = node.tagName;
      if (SKIP_TAGS.has(tag)) return;
      const cls = node.classList;
      if (cls && SKIP_CLASSES.some((c) => cls.contains(c))) return;

      if (tag === 'JSON-YAML-TREE-VIEW') {
        const localSeen = new Set();
        for (const child of node.childNodes) walk(child, true, localSeen);
        return;
      }
      if (tag === 'PRE') {
        const code = (node.textContent || node.innerText || '').trim();
        if (code && (!inJsonView || !seenPre.has(code))) {
          if (inJsonView) seenPre.add(code);
          parts.push(`\n\`\`\`\n${code}\n\`\`\`\n`);
        }
        return;
      }
      if (!inJsonView && BLOCK_TAGS.has(tag)) parts.push('\n');
      for (const child of node.childNodes) walk(child, inJsonView, seenPre);
      if (!inJsonView && (tag === 'TD' || tag === 'TH')) parts.push(' | ');
    }

    walk(rootEl, false, new Set());
    const lines = parts.join('').split('\n').map((l) => l.replace(/\s+$/g, ''));
    const out = [];
    let blank = 0;
    for (const l of lines) {
      if (!l.trim()) {
        blank += 1;
        if (blank <= 1) out.push('');
      } else {
        blank = 0;
        out.push(l);
      }
    }
    return out.join('\n').trim();
  }

  function collectAnswer() {
    const turns = [...document.querySelectorAll('user-query, model-response')];
    if (!turns.length) return '';
    const last = turns[turns.length - 1];
    if (last.tagName !== 'MODEL-RESPONSE') return '';
    const contents = last.querySelectorAll('message-content');
    const target = contents.length ? contents[contents.length - 1] : last;
    return extractCleanText(target);
  }

  function detectAlertError() {
    const alerts = [...document.querySelectorAll('[role="alert"], snack-bar-container, .mat-mdc-snack-bar-label')].filter(isVisible);
    return alerts.map((a) => (a.innerText || '').trim()).filter(Boolean).join(' | ');
  }

  async function askQuestion(params) {
    setRafPump(true);
    try {
      return await _askQuestionInner(params);
    } finally {
      setRafPump(false);
    }
  }

  async function _askQuestionInner({
    question,
    new_chat = true,
    timeout_ms = 900000,
    model = '',
    thinking_level = '',
    search_google = null,
  }) {
    const statusParams = { model, thinking_level };
    const ensured = await ensureReady({ new_chat, model, thinking_level, search_google });
    if (!ensured.ok) return ensured;

    const composeRes = await callMain('gwb:compose', 'gwb:compose-reply', { text: question });
    if (!composeRes.ok) {
      return { ...getStatus(statusParams), ok: false, error: `compose failed: ${composeRes.error || 'unknown'}` };
    }
    // Wait for Angular to enable the Send button (flushing rAF if tab is occluded/hidden).
    for (let i = 0; i < 16; i++) {
      flushHiddenRaf();
      if (hasSend()) break;
      await sleep(300);
    }

    const wantModel = normalizeTarget(model);
    const wantThinking = normalizeTarget(thinking_level);
    const modelBeforeSend = detectModel();
    if (!matchesModelTarget(modelBeforeSend, wantModel, wantThinking)) {
      const expected = formatExpectedTarget(wantModel, wantThinking);
      return {
        ...getStatus(statusParams),
        ok: false,
        error: `refusing to send: model became ${JSON.stringify(modelBeforeSend)}, does not match requested ${JSON.stringify(expected)}`,
      };
    }

    const beforeTurns = document.querySelectorAll('user-query, model-response').length;
    let submitRes = { ok: false, error: 'not attempted' };
    for (let attempt = 0; attempt < 3; attempt++) {
      flushHiddenRaf();
      submitRes = await callMain('gwb:submit', 'gwb:submit-reply', {});
      await sleep(1500);
      flushHiddenRaf();
      const edText = (document.querySelector(EDITOR_SELECTOR)?.innerText || '').trim();
      const turnsNow = document.querySelectorAll('user-query, model-response').length;
      if (isGenerating() || turnsNow > beforeTurns || !edText) break;
    }
    if (!submitRes.ok) {
      return { ...getStatus(statusParams), ok: false, error: `submit failed: ${submitRes.error || 'unknown'}` };
    }

    const sentAt = Date.now();
    const deadline = sentAt + timeout_ms;
    let sawGenerate = false;
    let quietSince = 0;

    while (Date.now() < deadline) {
      await sleep(1200);
      flushHiddenRaf();
      const gen = isGenerating();
      if (gen) {
        sawGenerate = true;
        quietSince = 0;
        continue;
      }
      const turnsNow = document.querySelectorAll('user-query, model-response').length;
      const ans = turnsNow > beforeTurns ? collectAnswer() : '';
      if (!sawGenerate) {
        if (ans) {
          sawGenerate = true;
          quietSince = Date.now();
          continue;
        }
        if (Date.now() - sentAt >= 180000) {
          return { ...getStatus(statusParams), ok: false, error: 'timed out: generation never started within 180s of sending' };
        }
        continue;
      }
      if (!quietSince) {
        quietSince = Date.now();
        continue;
      }
      if (Date.now() - quietSince < 3000) continue;

      const finalAns = collectAnswer();
      const alertErr = detectAlertError();
      if (finalAns) {
        if (finalAns.length < 120 && FALLBACK_ERROR_RE.test(finalAns)) {
          return {
            ...getStatus(statusParams),
            ok: false,
            error: `Something went wrong: ${finalAns}`,
            answer: finalAns,
            alert: alertErr,
          };
        }
        return {
          ...getStatus(statusParams),
          ok: true,
          answer: finalAns,
          compose_method: composeRes.method,
          submit_method: submitRes.method,
        };
      }
      if (alertErr) {
        return { ...getStatus(statusParams), ok: false, error: `Something went wrong: ${alertErr}` };
      }
      if (Date.now() - quietSince >= 15000) {
        return {
          ...getStatus(statusParams),
          ok: false,
          error: 'generation stopped but assistant extraction is empty; inspect --dom for UI changes, do not resend',
        };
      }
    }

    const partial = collectAnswer();
    return {
      ...getStatus(statusParams),
      ok: false,
      compose_res: composeRes,
      submit_res: submitRes,
      doc_hidden: document.hidden,
      error: `timed out waiting for Gemini response after ${Math.round(timeout_ms / 1000)}s; generating=${isGenerating()}. partial=${partial.slice(0, 300)}`,
    };
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    (async () => {
      try {
        switch (msg?.cmd) {
          case 'status':
            sendResponse(getStatus(msg.params || {}));
            return;
          case 'ensure':
            sendResponse(await ensureReady(msg.params || {}));
            return;
          case 'ask':
            sendResponse(await askQuestion(msg.params || {}));
            return;
          case 'answer':
            sendResponse({ ...getStatus(msg.params || {}), answer: collectAnswer() });
            return;
          case 'inspect': {
            const main = document.querySelector('main');
            const text = (document.body?.innerText || '').slice(0, 20000);
            sendResponse({
              ok: true,
              url: location.href,
              email: detectEmail(),
              main_html: msg.params?.dom && main ? main.outerHTML : '',
              nodes: [{ role: 'StaticText', name: text }],
            });
            return;
          }
          default:
            sendResponse({ ok: false, error: `unknown content cmd: ${msg?.cmd}` });
        }
      } catch (err) {
        sendResponse({ ok: false, error: String(err && err.stack ? err.stack : err) });
      }
    })();
    return true; // keep channel open for async response
  });
})();
