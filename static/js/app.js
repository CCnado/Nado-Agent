(() => {
  const appEl = document.getElementById('app');
  const chatList = document.getElementById('chatList');
  const emptyHistory = document.getElementById('emptyHistory');
  const messagesEl = document.getElementById('messages');
  const welcomeEl = document.getElementById('welcome');
  const chatTitleEl = document.getElementById('chatTitle');
  const deleteChatBtn = document.getElementById('deleteChatBtn');
  const composerForm = document.getElementById('composerForm');
  const messageInput = document.getElementById('messageInput');
  const sendBtn = document.getElementById('sendBtn');
  const newChatBtn = document.getElementById('newChatBtn');
  const searchInput = document.getElementById('searchInput');
  const themeToggle = document.getElementById('themeToggle');
  const themeToggleLabel = document.getElementById('themeToggleLabel');
  const openSidebarBtn = document.getElementById('openSidebarBtn');
  const collapseSidebarBtn = document.getElementById('collapseSidebarBtn');
  const sidebarScrim = document.getElementById('sidebarScrim');

  let chats = [];
  let activeChatId = null;
  let isSending = false;

  // ---------- Theme ----------
  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    themeToggleLabel.textContent = theme === 'dark' ? 'Light mode' : 'Dark mode';
    localStorage.setItem('nado-theme', theme);
  }

  function initTheme() {
    const saved = localStorage.getItem('nado-theme');
    if (saved) {
      applyTheme(saved);
    } else {
      const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
      applyTheme(prefersDark ? 'dark' : 'light');
    }
  }

  themeToggle.addEventListener('click', () => {
    const current = document.documentElement.getAttribute('data-theme');
    applyTheme(current === 'dark' ? 'light' : 'dark');
  });

  // ---------- Mobile sidebar ----------
  function openSidebar() { appEl.classList.add('sidebar-open'); }
  function closeSidebar() { appEl.classList.remove('sidebar-open'); }
  openSidebarBtn.addEventListener('click', openSidebar);
  collapseSidebarBtn.addEventListener('click', closeSidebar);
  sidebarScrim.addEventListener('click', closeSidebar);

  // ---------- Helpers ----------
  function timeAgo(isoString) {
    const date = new Date(isoString);
    const diffMs = Date.now() - date.getTime();
    const diffMin = Math.floor(diffMs / 60000);
    if (diffMin < 1) return 'Just now';
    if (diffMin < 60) return `${diffMin}m ago`;
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return `${diffHr}h ago`;
    const diffDay = Math.floor(diffHr / 24);
    if (diffDay < 7) return `${diffDay}d ago`;
    return date.toLocaleDateString();
  }

  function formatClock(isoString) {
    return new Date(isoString).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  }

  function escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
  }

  async function api(url, options = {}) {
    const res = await fetch(url, {
      headers: { 'Content-Type': 'application/json' },
      ...options,
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(body.error || `Request failed (${res.status})`);
    }
    if (res.status === 204) return null;
    return res.json();
  }

  // ---------- Sidebar rendering ----------
  function renderChatList() {
    const query = searchInput.value.trim().toLowerCase();
    const filtered = chats.filter(c => c.title.toLowerCase().includes(query));

    chatList.querySelectorAll('.chat-item').forEach(el => el.remove());
    emptyHistory.hidden = chats.length > 0;

    filtered.forEach((chat, idx) => {
      const item = document.createElement('div');
      item.className = 'chat-item' + (chat.id === activeChatId ? ' active' : '');
      item.dataset.id = chat.id;
      item.style.animationDelay = `${Math.min(idx, 8) * 0.03}s`;
      item.innerHTML = `
        <div class="chat-item-icon">
          <svg viewBox="0 0 24 24"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
        </div>
        <div class="chat-item-body">
          <div class="chat-item-title">${escapeHtml(chat.title)}</div>
          <div class="chat-item-meta">${timeAgo(chat.updated_at)}</div>
        </div>
        <div class="chat-item-actions">
          <button class="rename" title="Rename" aria-label="Rename chat">
            <svg viewBox="0 0 24 24"><path d="M12 20h9M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </button>
          <button class="delete" title="Delete" aria-label="Delete chat">
            <svg viewBox="0 0 24 24"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </button>
        </div>
      `;

      item.addEventListener('click', (e) => {
        if (e.target.closest('.chat-item-actions')) return;
        selectChat(chat.id);
        closeSidebar();
      });

      item.querySelector('.delete').addEventListener('click', (e) => {
        e.stopPropagation();
        handleDeleteChat(chat.id);
      });

      item.querySelector('.rename').addEventListener('click', (e) => {
        e.stopPropagation();
        startRename(item, chat);
      });

      chatList.appendChild(item);
    });
  }

  function startRename(item, chat) {
    const titleEl = item.querySelector('.chat-item-title');
    const original = chat.title;
    titleEl.innerHTML = `<input type="text" value="${escapeHtml(original)}" maxlength="60" />`;
    const input = titleEl.querySelector('input');
    input.focus();
    input.select();

    const commit = async () => {
      const value = input.value.trim();
      if (value && value !== original) {
        try {
          const updated = await api(`/api/chats/${chat.id}`, {
            method: 'PATCH',
            body: JSON.stringify({ title: value }),
          });
          chat.title = updated.title;
          if (chat.id === activeChatId) chatTitleEl.textContent = updated.title;
        } catch (err) {
          console.error(err);
        }
      }
      renderChatList();
    };

    input.addEventListener('blur', commit);
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); input.blur(); }
      if (e.key === 'Escape') { e.preventDefault(); renderChatList(); }
    });
  }

  async function handleDeleteChat(chatId) {
    const wasActive = chatId === activeChatId;
    try {
      await api(`/api/chats/${chatId}`, { method: 'DELETE' });
      chats = chats.filter(c => c.id !== chatId);
      renderChatList();
      if (wasActive) {
        activeChatId = null;
        showWelcome();
      }
    } catch (err) {
      console.error(err);
    }
  }

  // ---------- Chat view ----------
  function showWelcome() {
    messagesEl.innerHTML = '';
    messagesEl.appendChild(welcomeEl);
    welcomeEl.hidden = false;
    chatTitleEl.textContent = 'Nado Chat';
    deleteChatBtn.hidden = true;
    renderChatList();
  }

  function renderMessageBubble(message) {
    const group = document.createElement('div');
    group.className = `message-group ${message.role}`;
    const isUser = message.role === 'user';
    group.innerHTML = `
      <div class="avatar">${isUser ? 'You' : 'N'}</div>
      <div class="bubble-col">
        <div class="bubble"></div>
        <div class="msg-time">${formatClock(message.timestamp)}</div>
      </div>
    `;
    group.querySelector('.bubble').textContent = message.content;
    return group;
  }

  function renderMessages(messages) {
    messagesEl.innerHTML = '';
    if (!messages.length) {
      messagesEl.appendChild(welcomeEl);
      welcomeEl.hidden = false;
      return;
    }
    messages.forEach(msg => messagesEl.appendChild(renderMessageBubble(msg)));
    scrollToBottom();
  }

  function scrollToBottom() {
    requestAnimationFrame(() => {
      messagesEl.scrollTop = messagesEl.scrollHeight;
    });
  }

  function showTypingIndicator() {
    const row = document.createElement('div');
    row.className = 'message-group assistant typing-row';
    row.id = 'typingRow';
    row.innerHTML = `
      <div class="avatar">N</div>
      <div class="bubble-col">
        <div class="typing-dots"><span></span><span></span><span></span></div>
      </div>
    `;
    messagesEl.appendChild(row);
    scrollToBottom();
  }

  function removeTypingIndicator() {
    const row = document.getElementById('typingRow');
    if (row) row.remove();
  }

  async function selectChat(chatId) {
    activeChatId = chatId;
    renderChatList();
    deleteChatBtn.hidden = false;
    try {
      const chat = await api(`/api/chats/${chatId}`);
      chatTitleEl.textContent = chat.title;
      renderMessages(chat.messages);
    } catch (err) {
      console.error(err);
    }
  }

  async function loadChats() {
    chats = await api('/api/chats');
    renderChatList();
  }

  // ---------- New chat ----------
  async function createNewChat() {
    activeChatId = null;
    showWelcome();
    closeSidebar();
    messageInput.focus();
  }

  newChatBtn.addEventListener('click', createNewChat);

  deleteChatBtn.addEventListener('click', () => {
    if (activeChatId) handleDeleteChat(activeChatId);
  });

  searchInput.addEventListener('input', renderChatList);

  // ---------- Composer ----------
  function autoResize() {
    messageInput.style.height = 'auto';
    messageInput.style.height = Math.min(messageInput.scrollHeight, 200) + 'px';
  }

  function updateSendState() {
    sendBtn.disabled = !messageInput.value.trim() || isSending;
  }

  messageInput.addEventListener('input', () => {
    autoResize();
    updateSendState();
  });

  messageInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      composerForm.requestSubmit();
    }
  });

  document.querySelectorAll('.suggestion-chip').forEach(chip => {
    chip.addEventListener('click', () => {
      messageInput.value = chip.dataset.prompt;
      autoResize();
      updateSendState();
      composerForm.requestSubmit();
    });
  });

  composerForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const content = messageInput.value.trim();
    if (!content || isSending) return;

    isSending = true;
    messageInput.value = '';
    autoResize();
    updateSendState();

    try {
      let chatId = activeChatId;
      if (!chatId) {
        const chat = await api('/api/chats', { method: 'POST', body: JSON.stringify({}) });
        chats.unshift(chat);
        activeChatId = chat.id;
        chatId = chat.id;
        welcomeEl.hidden = true;
        messagesEl.innerHTML = '';
        deleteChatBtn.hidden = false;
      }

      const userMsg = { role: 'user', content, timestamp: new Date().toISOString() };
      messagesEl.appendChild(renderMessageBubble(userMsg));
      scrollToBottom();
      showTypingIndicator();

      const result = await api(`/api/chats/${chatId}/messages`, {
        method: 'POST',
        body: JSON.stringify({ content }),
      });

      removeTypingIndicator();
      messagesEl.appendChild(renderMessageBubble(result.assistant_message));
      scrollToBottom();

      chatTitleEl.textContent = result.title;
      const chatRef = chats.find(c => c.id === chatId);
      if (chatRef) {
        chatRef.title = result.title;
        chatRef.updated_at = new Date().toISOString();
        chats = [chatRef, ...chats.filter(c => c.id !== chatId)];
      }
      renderChatList();
    } catch (err) {
      console.error(err);
      removeTypingIndicator();
    } finally {
      isSending = false;
      updateSendState();
      messageInput.focus();
    }
  });

  // ---------- Init ----------
  initTheme();
  loadChats().then(() => {
    showWelcome();
  });
})();
