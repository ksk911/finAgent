/**
 * Arth — Shared Chat Widget
 *
 * Dependencies (must be loaded before this script):
 *   - common.js  → $(), safeJson, checkSession, showUser, trackEvent
 *   - marked.js  → marked.parse()
 *
 * Required DOM IDs:
 *   #chat-widget, #chat-box, #chat-input, #chat-form,
 *   #chat-resizer, #chat-sidebar-wrapper, #chat-toggle-wrapper
 *
 * Config (set before loading this script):
 *   window.ARTH_CHAT_CONFIG = {
 *     thinkingText: 'Analyzing...',  // shown while waiting
 *     isDemo: false,                 // blocks chat
 *     onDone: null,                  // callback(query, responseText) after stream ends
 *   }
 */

(function () {
  'use strict';

  const CFG = window.ARTH_CHAT_CONFIG || {};
  const THINKING_TEXT = CFG.thinkingText || 'Thinking';

  // --- Markdown helper ---
  function md(src) {
    var safe = src || '';
    return marked.parse(safe)
      .replace(/<ul>/g, '<ul class="list-disc pl-5 my-2">')
      .replace(/<ol>/g, '<ol class="list-decimal pl-5 my-2">');
  }

  function esc(s) {
    if (!s) return '';
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  // Expose globally (some pages use these inline)
  window._chatMd = md;
  window._chatEsc = esc;

  // --- Toggle Chat ---
  function toggleChat() {
    const widget = $('chat-widget');
    const resizer = $('chat-resizer');
    const wrapper = $('chat-sidebar-wrapper');
    const toggleWrapper = $('chat-toggle-wrapper');
    if (!widget) return;
    const isClosed = widget.classList.contains('chat-closed');

    if (isClosed) {
      widget.classList.remove('chat-closed');
      if (window.innerWidth >= 768 && resizer) {
        resizer.classList.remove('hidden');
        const sw = localStorage.getItem('chatSidebarWidth') || '450px';
        widget.style.width = sw;
        if (wrapper) wrapper.style.width = 'auto';
      }
      if (toggleWrapper) toggleWrapper.classList.add('opacity-0', 'pointer-events-none', 'scale-75');
      document.body.style.overflow = window.innerWidth < 640 ? 'hidden' : 'auto';
      setTimeout(() => { const inp = $('chat-input'); if (inp) inp.focus(); }, 300);
      // Sync: load active conversation on first open so UI matches backend state
      if (!window._activeConversationId) _loadActiveConversation();
    } else {
      widget.classList.add('chat-closed');
      if (window.innerWidth >= 768 && resizer) {
        resizer.classList.add('hidden');
        widget.style.width = '0px';
        if (wrapper) wrapper.style.width = '0px';
      }
      if (toggleWrapper) toggleWrapper.classList.remove('opacity-0', 'pointer-events-none', 'scale-75');
      document.body.style.overflow = 'auto';
    }
  }
  window.toggleChat = toggleChat;

  // --- Load active conversation (syncs UI with backend state) ---
  async function _loadActiveConversation() {
    try {
      const res = await fetch('/chat/history');
      if (!res.ok) return;
      const data = await res.json();
      if (data.conversation_id) {
        window._activeConversationId = data.conversation_id;
      }
      // If there are messages, render them so the user sees prior context
      const box = $('chat-box');
      if (data.messages && data.messages.length > 0 && box) {
        box.innerHTML = '';
        data.messages.filter(m => m.content !== '__init__').forEach(m => {
          if (m.role === 'user') { addMsg(m.content, 'user'); return; }
          if (m.role === 'tool') return;
          addMsg(m.content, 'agent');
        });
        box.scrollTop = box.scrollHeight;
      }
    } catch (e) { /* non-critical */ }
  }

  // --- Fullscreen ---
  let _chatFullscreen = false;
  function toggleChatFullscreen() {
    const widget = $('chat-widget');
    const wrapper = $('chat-sidebar-wrapper');
    const main = document.querySelector('main');
    const resizer = $('chat-resizer');
    const btn = $('chat-fullscreen-btn');
    if (!widget) return;
    _chatFullscreen = !_chatFullscreen;
    if (_chatFullscreen) {
      if (main) main.classList.add('hidden');
      if (resizer) resizer.classList.add('hidden');
      if (wrapper) wrapper.style.width = '100%';
      widget.style.width = '100%';
      widget.classList.add('md:max-w-none');
      if (btn) { btn.title = 'Shrink Chat'; btn.innerHTML = '<svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 9L4 4m0 0v4m0-4h4m7 11l5 5m0 0v-4m0 4h-4M9 15l-5 5m0 0h4m-4 0v-4m11-7l5-5m0 0h-4m4 0v4"/></svg>'; }
    } else {
      if (main) main.classList.remove('hidden');
      if (resizer) resizer.classList.remove('hidden');
      const sw = localStorage.getItem('chatSidebarWidth') || '450px';
      widget.style.width = sw;
      if (wrapper) wrapper.style.width = 'auto';
      widget.classList.remove('md:max-w-none');
      if (btn) { btn.title = 'Expand Chat'; btn.innerHTML = '<svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 8V4m0 0h4M4 4l5 5m11-1V4m0 0h-4m4 0l-5 5M4 16v4m0 0h4m-4 0l5-5m11 5v-4m0 4h-4m4 0l-5-5"/></svg>'; }
    }
  }
  window.toggleChatFullscreen = toggleChatFullscreen;

  // --- Resizer ---
  (function initResizer() {
    const resizer = $('chat-resizer');
    if (!resizer) return;
    let startX, startWidth;
    resizer.addEventListener('mousedown', (e) => {
      startX = e.clientX;
      startWidth = parseInt($('chat-widget').style.width || '450');
      document.addEventListener('mousemove', onDrag);
      document.addEventListener('mouseup', stopDrag);
      document.body.style.cursor = 'col-resize';
      document.body.style.userSelect = 'none';
    });
    function onDrag(e) {
      const w = Math.max(320, Math.min(800, startWidth - (e.clientX - startX)));
      $('chat-widget').style.width = w + 'px';
      localStorage.setItem('chatSidebarWidth', w + 'px');
    }
    function stopDrag() {
      document.removeEventListener('mousemove', onDrag);
      document.removeEventListener('mouseup', stopDrag);
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
    }
  })();

  // --- Add Message ---
  function addMsg(text, sender) {
    const sa = $('suggestions-area'); if (sa) sa.remove();
    const box = $('chat-box'); if (!box) return null;
    const div = document.createElement('div');
    div.className = sender === 'user' ? 'flex justify-end mb-4' : 'flex justify-start mb-4';
    div.dataset.chatRole = sender;
    if (sender === 'user') div.dataset.chatMd = text;
    const content = sender === 'user'
      ? '<div class="bg-gray-900 text-white rounded-2xl rounded-tr-none px-4 py-3 text-sm shadow-md max-w-[85%] chat-msg font-medium"></div>'
      : '<div class="bg-white border rounded-2xl rounded-tl-none px-4 py-3 text-sm shadow-sm max-w-[85%] chat-msg prose prose-sm prose-emerald"></div>';
    div.innerHTML = content;
    const msgEl = div.querySelector('.chat-msg');
    if (sender === 'user') msgEl.textContent = text;
    else { msgEl.innerHTML = md(text); if (text) div.dataset.chatMd = text; }
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
    return msgEl;
  }
  window.addMsg = addMsg;

  // --- Send Chat (programmatic) ---
  function sendChat(q) {
    const inp = $('chat-input');
    if (inp) inp.value = q;
    const form = $('chat-form');
    if (form) form.dispatchEvent(new Event('submit'));
  }
  window.sendChat = sendChat;

  // --- Open chat and send ---
  function openAndChat(q) {
    if (typeof trackEvent === 'function') trackEvent('insight_click', { question: (q || '').slice(0, 50) });
    const widget = $('chat-widget');
    if (widget && widget.classList.contains('chat-closed')) toggleChat();
    sendChat(q);
  }
  window.openAndChat = openAndChat;

  // --- New Conversation ---
  async function newConversation() {
    try {
      const res = await fetch('/conversations', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}) });
      if (!res.ok) return;
      const data = await res.json();
      window._activeConversationId = data.id;
      const box = $('chat-box');
      if (box) {
        box.innerHTML = '<div id="suggestions-area" class="py-6 space-y-8"><div class="text-center px-4"><p class="text-base font-extrabold text-gray-800 mb-2">👋 New conversation started.</p><p class="text-xs text-gray-500">Ask me anything.</p></div></div>';
      }
      const inp = $('chat-input');
      if (inp) { inp.value = ''; inp.focus(); }
    } catch (e) { console.error('New conversation error:', e); }
  }
  window.newConversation = newConversation;

  // --- New Conversation + Send ---
  async function newConversationAndChat(q) {
    try {
      const res = await fetch('/conversations', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}) });
      if (!res.ok) { openAndChat(q); return; } // fallback to current conversation
      const data = await res.json();
      window._activeConversationId = data.id;
      const box = $('chat-box');
      if (box) box.innerHTML = '';
    } catch (e) { /* fallback to existing conversation */ }
    openAndChat(q);
  }
  window.newConversationAndChat = newConversationAndChat;

  // --- History Panel ---
  async function toggleHistoryPanel() {
    const panel = $('history-panel');
    if (!panel) return;
    if (panel.classList.contains('hidden')) {
      panel.classList.remove('hidden');
      await loadHistoryList();
    } else {
      panel.classList.add('hidden');
    }
  }
  window.toggleHistoryPanel = toggleHistoryPanel;

  async function loadHistoryList() {
    const list = $('history-list');
    if (!list) return;
    list.innerHTML = '<p class="text-xs text-gray-400 text-center py-4">Loading...</p>';
    try {
      const res = await fetch('/conversations');
      if (!res.ok) { list.innerHTML = '<p class="text-xs text-red-400 text-center py-4">Failed to load</p>'; return; }
      const data = await res.json();
      if (!data.conversations || data.conversations.length === 0) {
        list.innerHTML = '<p class="text-xs text-gray-400 text-center py-4">No conversations yet</p>';
        return;
      }
      list.innerHTML = '';
      data.conversations.forEach(c => {
        const isActive = c.id === window._activeConversationId;
        const date = c.last_message_at ? new Date(c.last_message_at).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : 'New';
        const el = document.createElement('button');
        el.className = `w-full text-left p-3 rounded-xl transition-all ${isActive ? 'bg-emerald-50 border border-emerald-200' : 'hover:bg-gray-50 border border-transparent'}`;
        el.innerHTML = `<p class="text-sm font-medium text-gray-800 truncate">${esc(c.title || 'Conversation')}</p><p class="text-[10px] text-gray-400 mt-0.5">${date}</p>`;
        el.onclick = () => switchConversation(c.id);
        list.appendChild(el);
      });
    } catch (e) { list.innerHTML = '<p class="text-xs text-red-400 text-center py-4">Error</p>'; }
  }

  async function switchConversation(conversationId) {
    window._activeConversationId = conversationId;
    const panel = $('history-panel');
    if (panel) panel.classList.add('hidden');
    const box = $('chat-box');
    if (!box) return;
    box.innerHTML = '';
    // Re-add history panel node if it exists
    if (panel) box.appendChild(panel);
    try {
      const res = await fetch(`/chat/history/${conversationId}`);
      if (!res.ok) { addMsg('Failed to load conversation.', 'agent'); return; }
      const data = await res.json();
      if (!data.messages || data.messages.length === 0) {
        const sa = document.createElement('div'); sa.id = 'suggestions-area'; sa.className = 'py-6 space-y-8';
        sa.innerHTML = '<div class="text-center px-4"><p class="text-base font-extrabold text-gray-800 mb-2">👋 Continue this conversation.</p><p class="text-xs text-gray-500">Ask me anything.</p></div>';
        box.appendChild(sa);
        return;
      }
      data.messages.filter(m => m.content !== '__init__').forEach(m => {
        if (m.role === 'user') { addMsg(m.content, 'user'); return; }
        if (m.role === 'tool') return;
        addMsg(m.content, 'agent');
      });
      box.scrollTop = box.scrollHeight;
    } catch (e) { console.error('Switch conversation error:', e); }
  }
  window.switchConversation = switchConversation;

  // --- Chat Form: Enter key + Submit handler ---
  function initChatForm() {
    const input = $('chat-input');
    const form = $('chat-form');
    if (!input || !form) return;

    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.dispatchEvent(new Event('submit')); }
    });

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const q = input.value.trim();
      if (!q) return;

      // Demo mode check
      if (CFG.isDemo || window.isDemo) {
        addMsg(q, 'user');
        addMsg('Please **Sign In** to chat with AI. Demo mode is view-only.', 'agent');
        input.value = '';
        return;
      }

      input.value = '';
      input.style.height = 'auto';
      addMsg(q, 'user');
      if (typeof trackEvent === 'function') trackEvent('chat_message', { query_length: q.length });

      // Build agent message shell
      const msgWrap = document.createElement('div'); msgWrap.className = 'flex gap-2 items-start';
      const icon = document.createElement('span'); icon.className = 'text-lg mt-0.5'; icon.textContent = '🤖';
      const msgBody = document.createElement('div'); msgBody.className = 'flex-1 min-w-0 flex flex-col gap-1';
      const statusEl = document.createElement('div'); statusEl.className = 'action-status hidden mb-1';
      const chatEl = document.createElement('div'); chatEl.className = 'chat-text max-w-none prose prose-sm prose-emerald';
      msgBody.append(statusEl, chatEl);
      msgWrap.append(icon, msgBody);
      const msgEl = addMsg('', 'agent');
      msgEl.innerHTML = '';
      msgEl.appendChild(msgWrap);
      chatEl.innerHTML = `<span class="thinking-dots font-bold text-gray-400">⏳ ${esc(THINKING_TEXT)}<span>.</span><span>.</span><span>.</span></span>`;

      try {
        const fd = new FormData();
        fd.append('query', q);
        if (window._activeConversationId) fd.append('conversation_id', window._activeConversationId);
        // Per-surface agent: the Tax tab sets window._chatAgent = 'arth-tax'.
        if (window._chatAgent) fd.append('agent', window._chatAgent);
        const res = await fetch('/chat/stream', { method: 'POST', body: fd });
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let _sseBuf = [];
        let _thinkingSteps = [];
        let _currentTextEl = chatEl;
        let _currentTextContent = '';
        let _allTextContent = '';
        let _firstText = true;
        let _lineBuf = '';

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          _lineBuf += decoder.decode(value, { stream: true });
          const rawLines = _lineBuf.split('\n');
          _lineBuf = rawLines.pop();

          for (let i = 0; i < rawLines.length; i++) {
            const line = rawLines[i];
            if (!line.trim()) {
              if (_sseBuf.length === 0) continue;
              const d = _sseBuf.join('\n');
              _sseBuf = [];

              // --- [DONE] ---
              if (d === '[DONE]') {
                if (_currentTextEl && _currentTextContent) {
                  _currentTextEl.classList.remove('whitespace-pre-wrap');
                  _currentTextEl.innerHTML = md(_currentTextContent.replace(/\[OPTIONS:.*?\]/g, ''));
                }
                statusEl.classList.add('hidden');
                // Finalize running tool statuses
                msgBody.querySelectorAll('.tool-status-item.running').forEach(el => {
                  el.classList.remove('running');
                  const si = el.querySelector('.status-icon');
                  if (si) si.innerHTML = '<span class="text-emerald-400">✓</span>';
                  el.querySelectorAll('.thinking-dots').forEach(d => d.classList.remove('thinking-dots'));
                });
                // Store markdown for copy
                const parentDiv = msgEl.closest('[data-chat-role]') || msgEl.parentElement;
                if (parentDiv) parentDiv.dataset.chatMd = _allTextContent;
                // Dev mode eval button
                if (window._devMode && typeof openEvalModal === 'function') {
                  const fbBtn = document.createElement('button');
                  fbBtn.className = 'eval-feedback-btn mt-3 px-3 py-1.5 text-[11px] font-semibold text-orange-600 bg-orange-50 border border-orange-200 rounded-full hover:bg-orange-100 hover:border-orange-300 flex items-center gap-1.5 transition-colors shadow-sm';
                  fbBtn.innerHTML = '📝 <span>Evaluate</span>';
                  fbBtn.onclick = () => openEvalModal(q, _allTextContent, msgBody);
                  msgBody.appendChild(fbBtn);
                }
                // Callback
                if (CFG.onDone) CFG.onDone(q, _allTextContent);
                break;
              }

              // --- Special events ---
              if (d === '[ONBOARDING_COMPLETE]') {
                if (typeof switchTab === 'function' && window.innerWidth > 640) setTimeout(() => switchTab('goals'), 3000);
                continue;
              }

              if (d.startsWith('[STATUS] ')) {
                statusEl.innerHTML = `<span class="thinking-dots font-bold text-emerald-600">⏳ ${esc(d.slice(9))}<span>.</span><span>.</span><span>.</span></span>`;
                statusEl.classList.remove('hidden');
                continue;
              }

              if (d.startsWith('[ACTION_STATUS] ')) {
                const stepText = d.slice(16).replace(/\.{3}$/, '');
                if (stepText && !_thinkingSteps.includes(stepText)) {
                  _thinkingSteps.push(stepText);
                  // Finalize running steps
                  msgBody.querySelectorAll('.tool-status-item.running').forEach(el => {
                    el.classList.remove('running');
                    const si = el.querySelector('.status-icon');
                    if (si) si.innerHTML = '<span class="text-emerald-400">✓</span>';
                    el.querySelectorAll('.thinking-dots').forEach(d => d.classList.remove('thinking-dots'));
                  });
                  // Finalize current text segment
                  if (_currentTextEl && _currentTextContent) {
                    _currentTextEl.classList.remove('whitespace-pre-wrap');
                    _currentTextEl.innerHTML = md(_currentTextContent.replace(/\[OPTIONS:.*?\]/g, ''));
                  }
                  if (_firstText) { _firstText = false; chatEl.remove(); _currentTextEl = null; _currentTextContent = ''; }
                  const toolEl = document.createElement('div');
                  toolEl.className = 'tool-status-item running flex items-center gap-1.5 text-[11px] text-gray-500 py-0.5';
                  toolEl.innerHTML = `<span class="status-icon"><span class="thinking-dots text-blue-400">⚙️</span></span><span class="thinking-dots">${esc(stepText)}</span>`;
                  msgBody.appendChild(toolEl);
                  _currentTextEl = null;
                  _currentTextContent = '';
                }
                $('chat-box').scrollTop = $('chat-box').scrollHeight;
                continue;
              }

              if (d.startsWith('[ACTION:')) {
                const m = d.match(/^\[ACTION:(\w+)\]\s*(.+)$/s);
                if (m) {
                  msgBody.querySelectorAll('.tool-status-item.running').forEach(el => {
                    el.classList.remove('running');
                    const si = el.querySelector('.status-icon');
                    if (si) si.innerHTML = '<span class="text-emerald-400">✓</span>';
                    el.querySelectorAll('.thinking-dots').forEach(d => d.classList.remove('thinking-dots'));
                  });
                  if (_currentTextEl && _currentTextContent) {
                    _currentTextEl.classList.remove('whitespace-pre-wrap');
                    _currentTextEl.innerHTML = md(_currentTextContent.replace(/\[OPTIONS:.*?\]/g, ''));
                  }
                  if (_firstText) { _firstText = false; chatEl.remove(); _currentTextEl = null; _currentTextContent = ''; }
                  const actionContainer = document.createElement('div');
                  actionContainer.className = 'action-result-item my-1';
                  msgBody.appendChild(actionContainer);
                  if (typeof renderActionComponent === 'function') {
                    try { renderActionComponent(m[1], JSON.parse(m[2]), actionContainer); } catch (ae) { console.error('Action render error:', ae); }
                  }
                  _currentTextEl = null;
                  _currentTextContent = '';
                }
                $('chat-box').scrollTop = $('chat-box').scrollHeight;
                continue;
              }

              if (d.startsWith('[OPTIONS] ')) {
                try {
                  const opts = JSON.parse(d.slice(10));
                  const chipWrap = document.createElement('div');
                  chipWrap.className = 'flex flex-wrap gap-2 mt-3';
                  opts.forEach(o => {
                    const btn = document.createElement('button');
                    btn.className = 'text-xs font-semibold px-3 py-1.5 rounded-full border border-emerald-300 text-emerald-700 bg-emerald-50 hover:bg-emerald-100 transition-colors';
                    btn.textContent = o;
                    btn.onclick = () => { chipWrap.remove(); sendChat(o); };
                    chipWrap.appendChild(btn);
                  });
                  msgBody.appendChild(chipWrap);
                } catch (oe) {}
                continue;
              }

              // --- Plain text chunk ---
              if (_firstText) { _firstText = false; chatEl.innerHTML = ''; _currentTextEl = chatEl; _currentTextContent = ''; }
              if (!_currentTextEl) {
                _currentTextEl = document.createElement('div');
                _currentTextEl.className = 'chat-text max-w-none prose prose-sm prose-emerald whitespace-pre-wrap';
                msgBody.appendChild(_currentTextEl);
                _currentTextContent = '';
              }
              _currentTextContent += d;
              _allTextContent += d;
              _currentTextEl.textContent = _currentTextContent;
              $('chat-box').scrollTop = $('chat-box').scrollHeight;
              continue;
            }
            // SSE data line
            if (line.startsWith('data: ')) { _sseBuf.push(line.slice(6)); }
            else if (line.startsWith('data:')) { _sseBuf.push(line.slice(5)); }
          }
        }
      } catch (err) {
        chatEl.innerHTML = '<span class="text-red-500 font-bold uppercase text-[9px]">⚠️ Error. Try again.</span>';
        console.error('Chat stream error:', err);
      }
    });
  }

  // --- Init on DOM ready ---
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initChatForm);
  } else {
    initChatForm();
  }

})();
