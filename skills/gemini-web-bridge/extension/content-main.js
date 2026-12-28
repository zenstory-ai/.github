// Runs in MAIN world on https://gemini.google.com/* at document_start.
// Provides:
// 1) Passive fetch/XHR network sensor for StreamGenerate requests (read-only).
// 2) Focus-free Quill 2 composer text writer (works cleanly for large prompts even in background tabs).
// 3) Send action trigger (button click + Angular __ngContext__ fallback).
(() => {
  'use strict';
  if (window.__gwbMainV1) return;
  window.__gwbMainV1 = true;

  const EDITOR_SELECTOR =
    '.ql-editor[contenteditable="true"], rich-textarea [role="textbox"][contenteditable="true"], [aria-label*="Enter a prompt for Gemini" i][contenteditable="true"]';
  const SEND_SELECTOR =
    'button[aria-label="Send message"], button[aria-label="Send"], button[aria-label="发送消息"], button[aria-label="发送"], button[aria-label="傳送訊息"], button.send-button:not(.stop)';
  const STREAM_RE = /StreamGenerate|BardFrontendService/i;

  // ---- 0. Hidden-tab rAF auto-pump (never alters visible tabs or globals) --
  const nativeRaf = window.requestAnimationFrame.bind(window);
  const nativeCaf = window.cancelAnimationFrame.bind(window);
  const pendingRaf = new Map();
  let rafPumpActive = false;
  let rafTickRequested = false;

  function requestHiddenTick() {
    if (!rafPumpActive || !document.hidden || rafTickRequested || !pendingRaf.size) return;
    rafTickRequested = true;
    document.dispatchEvent(new Event('gwb:raf-needed'));
  }

  window.requestAnimationFrame = function (cb) {
    if (!document.hidden || !rafPumpActive || typeof cb !== 'function') return nativeRaf(cb);
    const id = nativeRaf((t) => {
      if (pendingRaf.delete(id)) cb.call(window, t);
    });
    pendingRaf.set(id, cb);
    requestHiddenTick();
    return id;
  };
  window.cancelAnimationFrame = function (id) {
    pendingRaf.delete(id);
    return nativeCaf(id);
  };
  function flushHiddenRaf() {
    rafTickRequested = false;
    if (!pendingRaf.size) return;
    const now = performance.now();
    for (const [id, cb] of [...pendingRaf]) {
      if (!pendingRaf.delete(id)) continue;
      nativeCaf(id);
      try {
        cb.call(window, now);
      } catch {}
    }
    if (pendingRaf.size && rafPumpActive && document.hidden) {
      requestHiddenTick();
    }
  }
  document.addEventListener('gwb:flush-raf', flushHiddenRaf);
  document.addEventListener('gwb:raf-pump', (ev) => {
    rafPumpActive = Boolean(ev.detail);
    if (rafPumpActive && document.hidden && pendingRaf.size) requestHiddenTick();
  });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) flushHiddenRaf();
  });

  // ---- 1. Passive StreamGenerate network sensor ----------------------------
  const netState = { active: 0, lastStatus: 0, lastStartAt: 0, lastEndAt: 0 };

  function emitNet() {
    document.dispatchEvent(new CustomEvent('gwb:net', { detail: JSON.stringify(netState) }));
  }

  function isStreamUrl(input) {
    try {
      const url = typeof input === 'string' ? input : (input && input.url) || '';
      return STREAM_RE.test(url);
    } catch {
      return false;
    }
  }

  const origFetch = window.fetch;
  if (typeof origFetch === 'function') {
    window.fetch = function (...args) {
      if (!isStreamUrl(args[0])) return origFetch.apply(this, args);
      netState.active += 1;
      netState.lastStartAt = Date.now();
      emitNet();
      return origFetch.apply(this, args).then(
        async (resp) => {
          netState.lastStatus = resp.status || 0;
          try {
            const clone = resp.clone();
            if (clone.body && clone.body.getReader) {
              const reader = clone.body.getReader();
              (async () => {
                try {
                  while (true) {
                    const { done } = await reader.read();
                    if (done) break;
                  }
                } catch {
                  // stream closed
                } finally {
                  netState.active = Math.max(0, netState.active - 1);
                  netState.lastEndAt = Date.now();
                  emitNet();
                }
              })();
            } else {
              netState.active = Math.max(0, netState.active - 1);
              netState.lastEndAt = Date.now();
              emitNet();
            }
          } catch {
            netState.active = Math.max(0, netState.active - 1);
            netState.lastEndAt = Date.now();
            emitNet();
          }
          return resp;
        },
        (err) => {
          netState.active = Math.max(0, netState.active - 1);
          netState.lastStatus = -1;
          netState.lastEndAt = Date.now();
          emitNet();
          throw err;
        }
      );
    };
  }

  const origXhrOpen = XMLHttpRequest.prototype.open;
  const origXhrSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) {
    this.__gwbStream = isStreamUrl(url);
    return origXhrOpen.call(this, method, url, ...rest);
  };
  XMLHttpRequest.prototype.send = function (...args) {
    if (this.__gwbStream) {
      netState.active += 1;
      netState.lastStartAt = Date.now();
      emitNet();
      const finish = () => {
        netState.active = Math.max(0, netState.active - 1);
        netState.lastStatus = this.status || 0;
        netState.lastEndAt = Date.now();
        emitNet();
      };
      this.addEventListener('loadend', finish, { once: true });
    }
    return origXhrSend.apply(this, args);
  };

  // ---- 2. Quill 2 discovery & composer writer ------------------------------
  function isQuillApi(obj) {
    return (
      obj &&
      typeof obj === 'object' &&
      (typeof obj.setText === 'function' || (typeof obj.deleteText === 'function' && typeof obj.insertText === 'function'))
    );
  }

  function findQuillInNgContext(editor) {
    const roots = [editor, editor.parentElement, editor.closest('rich-textarea'), editor.closest('.ql-container')];
    const seen = new WeakSet();
    for (const node of roots) {
      if (!node) continue;
      const ctx = node.__ngContext__;
      const lView = Array.isArray(ctx) ? ctx : ctx && Array.isArray(ctx.lView) ? ctx.lView : null;
      if (!lView) continue;
      const limit = Math.min(lView.length, 64);
      for (let i = 0; i < limit; i++) {
        const slot = lView[i];
        if (!slot || typeof slot !== 'object' || seen.has(slot)) continue;
        seen.add(slot);
        if (isQuillApi(slot)) return slot;
        for (const k of ['quill', 'editor', '_quill', 'quillInstance']) {
          try {
            if (isQuillApi(slot[k])) return slot[k];
          } catch {}
        }
      }
    }
    return null;
  }

  function discoverQuill2(editor) {
    if (!editor) return null;
    try {
      const Q = window.Quill;
      if (Q && typeof Q.find === 'function') {
        for (const n of [editor, editor.closest('.ql-container'), editor.parentElement]) {
          if (!n) continue;
          const found = Q.find(n, true) || Q.find(n);
          if (isQuillApi(found)) return found;
        }
      }
    } catch {}
    try {
      const scroll = editor.__blot?.blot?.scroll || editor.firstElementChild?.__blot?.blot?.scroll;
      if (scroll) {
        for (const cand of [scroll.quill, scroll.emitter?.quill, scroll.domNode?.__quill, scroll]) {
          if (isQuillApi(cand)) return cand;
        }
      }
    } catch {}
    const ng = findQuillInNgContext(editor);
    if (ng) return ng;
    for (const n of [editor, editor.parentElement, editor.closest('.ql-container'), editor.closest('rich-textarea')]) {
      if (n && isQuillApi(n.__quill)) return n.__quill;
    }
    return null;
  }

  function setComposerText(text) {
    const editor = document.querySelector(EDITOR_SELECTOR);
    if (!editor) return { ok: false, error: 'editor not found' };
    const quill = discoverQuill2(editor);
    if (quill) {
      if (typeof quill.setText === 'function') {
        quill.setText(text, 'user');
      } else {
        const len = typeof quill.getLength === 'function' ? Number(quill.getLength()) || 0 : 0;
        if (len > 1) quill.deleteText(0, len - 1, 'user');
        if (text) quill.insertText(0, text, 'user');
      }
      editor.classList.toggle('ql-blank', !text.trim());
      try {
        editor.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true, inputType: 'insertText', data: text }));
      } catch {
        editor.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
      }
      editor.dispatchEvent(new Event('change', { bubbles: true }));
      return { ok: true, method: 'quill', len: (editor.innerText || '').length };
    }
    // Fallback: DOM selection + execCommand('insertText') or paragraph replacement.
    try {
      editor.focus();
      const sel = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(editor);
      sel.removeAllRanges();
      sel.addRange(range);
      if (document.execCommand('insertText', false, text)) {
        editor.classList.toggle('ql-blank', !text.trim());
        editor.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
        return { ok: true, method: 'execCommand', len: (editor.innerText || '').length };
      }
    } catch {}
    // Last fallback: build <p> lines directly.
    editor.innerHTML = '';
    for (const line of text.split('\n')) {
      const p = document.createElement('p');
      if (line) p.textContent = line;
      else p.appendChild(document.createElement('br'));
      editor.appendChild(p);
    }
    editor.classList.toggle('ql-blank', !text.trim());
    editor.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
    editor.dispatchEvent(new Event('change', { bubbles: true }));
    return { ok: true, method: 'dom-paragraphs', len: (editor.innerText || '').length };
  }

  // ---- 3. Submit helper ----------------------------------------------------
  function invokeAngularSend(editor, sendBtn) {
    const roots = [sendBtn, sendBtn?.parentElement, editor?.closest('rich-textarea'), editor?.closest('input-area-v2'), editor?.parentElement];
    const methods = ['sendMessage', 'submitPrompt', 'onSendClick', 'onSubmit', 'handleSend', 'sendPrompt'];
    const seen = new WeakSet();
    for (const node of roots) {
      if (!node) continue;
      const ctx = node.__ngContext__;
      const lView = Array.isArray(ctx) ? ctx : ctx && Array.isArray(ctx.lView) ? ctx.lView : null;
      if (!lView) continue;
      for (let i = 0; i < Math.min(lView.length, 64); i++) {
        const slot = lView[i];
        if (!slot || typeof slot !== 'object' || seen.has(slot)) continue;
        seen.add(slot);
        for (const m of methods) {
          try {
            if (typeof slot[m] === 'function') {
              slot[m]();
              return 'ng:' + m;
            }
          } catch {}
        }
      }
    }
    return '';
  }

  function inspectNgMethods(editor, sendBtn) {
    const out = [];
    const roots = [sendBtn, sendBtn?.parentElement, sendBtn?.closest('input-area-v2'), editor?.closest('rich-textarea')];
    const seen = new WeakSet();
    for (const node of roots) {
      if (!node) continue;
      const ctx = node.__ngContext__;
      const lView = Array.isArray(ctx) ? ctx : ctx && Array.isArray(ctx.lView) ? ctx.lView : null;
      if (!lView) continue;
      for (let i = 0; i < Math.min(lView.length, 48); i++) {
        const slot = lView[i];
        if (!slot || typeof slot !== 'object' || seen.has(slot)) continue;
        seen.add(slot);
        const proto = Object.getPrototypeOf(slot);
        if (!proto || proto === Object.prototype) continue;
        const fns = Object.getOwnPropertyNames(proto).filter((k) => typeof slot[k] === 'function' && /send|submit|click|enter/i.test(k));
        if (fns.length) out.push(`${proto.constructor?.name || 'Obj'}:${fns.join(',')}`);
      }
    }
    return out.slice(0, 8);
  }

  function submitComposer() {
    flushHiddenRaf();
    const editor = document.querySelector(EDITOR_SELECTOR);
    const sendBtn = document.querySelector(SEND_SELECTOR);
    const beforeQueries = document.querySelectorAll('user-query').length;
    const beforeLen = (editor?.innerText || '').trim().length;
    const didTrigger = () =>
      document.querySelectorAll('user-query').length > beforeQueries ||
      (beforeLen > 0 && (editor?.innerText || '').trim().length === 0) ||
      netState.active > 0;

    let method = '';
    if (sendBtn && !sendBtn.disabled && sendBtn.getAttribute('aria-disabled') !== 'true') {
      sendBtn.click();
      flushHiddenRaf();
      method = 'button-click';
      if (didTrigger()) return { ok: true, method, verified: true, hidden: document.hidden };
    }
    const ng = invokeAngularSend(editor, sendBtn);
    if (ng) {
      flushHiddenRaf();
      method = method ? `${method}+${ng}` : ng;
      if (didTrigger()) return { ok: true, method, verified: true, hidden: document.hidden };
    }
    if (editor) {
      editor.focus();
      editor.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true })
      );
      flushHiddenRaf();
      method = method ? `${method}+enter` : 'enter';
      if (didTrigger()) return { ok: true, method, verified: true, hidden: document.hidden };
    }
    const ngHints = inspectNgMethods(editor, sendBtn);
    return method
      ? { ok: true, method, verified: false, hidden: document.hidden, ngHints }
      : { ok: false, error: 'send button not found or aria-disabled', hidden: document.hidden, found: !!sendBtn, ngHints };
  }

  // ---- Bridge listeners (ISOLATED <-> MAIN) --------------------------------
  document.addEventListener('gwb:compose', (ev) => {
    let req = {};
    try {
      req = JSON.parse(ev.detail || '{}');
    } catch {}
    const res = setComposerText(String(req.text || ''));
    document.dispatchEvent(new CustomEvent('gwb:compose-reply', { detail: JSON.stringify({ id: req.id, ...res }) }));
  });

  document.addEventListener('gwb:submit', (ev) => {
    let req = {};
    try {
      req = JSON.parse(ev.detail || '{}');
    } catch {}
    const res = submitComposer();
    document.dispatchEvent(new CustomEvent('gwb:submit-reply', { detail: JSON.stringify({ id: req.id, ...res }) }));
  });

  document.addEventListener('gwb:net-query', (ev) => {
    let req = {};
    try {
      req = JSON.parse(ev.detail || '{}');
    } catch {}
    document.dispatchEvent(new CustomEvent('gwb:net-reply', { detail: JSON.stringify({ id: req.id, ...netState }) }));
  });
})();
