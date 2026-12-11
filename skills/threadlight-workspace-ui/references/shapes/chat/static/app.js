// Chat workspace front end: talks only to the same-origin proxy (/api/chat).
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var sessionId = '';
  var busy = false;

  function newSession() {
    sessionId = (window.crypto && crypto.randomUUID) ? crypto.randomUUID().replace(/-/g, '')
      : String(Date.now()) + Math.random().toString(16).slice(2);
  }

  function escapeHtml(text) {
    return text.replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // Small, safe formatting: escaped text, **bold**, `code`, line breaks.
  function render(text) {
    return escapeHtml(text)
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\n/g, '<br>');
  }

  function add(kind, html) {
    var empty = $('empty');
    if (empty) { empty.remove(); }
    var node = document.createElement('div');
    node.className = 'msg ' + kind;
    node.innerHTML = html;
    $('transcript').appendChild(node);
    $('transcript').scrollTop = $('transcript').scrollHeight;
    return node;
  }

  function ask(message) {
    if (busy || !message.trim()) { return; }
    busy = true;
    $('send').disabled = true;
    add('user', render(message));
    var pending = add('agent pending', 'Working on it…');
    fetch('api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: message, session_id: sessionId })
    }).then(function (response) {
      return response.json().then(function (body) { return { ok: response.ok, body: body }; });
    }).then(function (result) {
      pending.remove();
      if (!result.ok) {
        add('error', escapeHtml(result.body.detail || 'The agent could not answer.'));
        return;
      }
      sessionId = result.body.session_id || sessionId;
      add('agent', render(result.body.answer || '(no answer)') +
        '<span class="meta">' + (result.body.latency_ms / 1000).toFixed(1) + ' s</span>');
    }).catch(function () {
      pending.remove();
      add('error', 'The workspace could not reach its backend.');
    }).then(function () {
      busy = false;
      $('send').disabled = false;
      $('message').focus();
    });
  }

  function loadConfig() {
    fetch('static/config.json').then(function (r) { return r.ok ? r.json() : {}; }).then(function (config) {
      if (config.title) { $('agent-title').textContent = config.title; document.title = config.title; }
      if (config.badge) { $('mode-badge').textContent = config.badge; }
      if (config.description) { $('agent-description').textContent = config.description; }
      (config.starters || []).forEach(function (text) {
        var item = document.createElement('li');
        var button = document.createElement('button');
        button.type = 'button';
        button.textContent = text;
        button.addEventListener('click', function () { ask(text); });
        item.appendChild(button);
        $('starters').appendChild(item);
      });
    }).catch(function () { /* defaults stay */ });
  }

  $('composer').addEventListener('submit', function (event) {
    event.preventDefault();
    var message = $('message').value;
    $('message').value = '';
    ask(message);
  });
  $('message').addEventListener('keydown', function (event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      $('composer').requestSubmit();
    }
  });
  $('message').addEventListener('input', function () {
    this.style.height = 'auto';
    this.style.height = Math.min(this.scrollHeight, 160) + 'px';
  });
  $('new-chat').addEventListener('click', function () {
    newSession();
    $('transcript').innerHTML = '<p class="empty" id="empty">New conversation. Ask a question.</p>';
    $('message').focus();
  });

  newSession();
  loadConfig();
}());
