(() => {
  const csrf = document.cookie.split('; ').find(c => c.startsWith('csrf_token='))?.split('=')[1];
  const headers = () => ({
    'Accept': 'application/json',
    'Content-Type': 'application/json',
    ...(csrf ? { 'X-CSRF-Token': decodeURIComponent(csrf) } : {}),
  });

  async function api(path, opts = {}) {
    const res = await fetch(path, { credentials: 'same-origin', headers: headers(), ...opts });
    if (res.status === 401) { location.href = '/hud/login'; return null; }
    return res.json();
  }

  function paintCard(card) {
    const el = document.createElement('div');
    el.className = 'card';
    if (!card.online) el.classList.add('offline');
    else if (['lunch','break','away','outbound'].includes(card.presence) || (card.presence && !['idle','in_call','on_hold','offline'].includes(card.presence))) el.classList.add('pumpkin');
    else if (card.call_direction === 'inbound') el.classList.add('inbound');
    else if (card.call_direction === 'outbound') el.classList.add('outbound');
    else if (card.call_direction === 'internal') el.classList.add('internal');
    el.textContent = `${card.extension} ${card.display_name}`;
    el.title = `${card.presence} / ${card.status}`;
    return el;
  }

  async function poll() {
    const me = await api('/api/hud/me');
    if (!me || me.status !== 'ok') return;
    const self = me.data;
    document.getElementById('status-bar').textContent =
      `${self.display_name} · ${self.presence} · ${self.status}` + (self.break_since ? ` · break ${Math.floor(Date.now()/1000 - self.break_since)}s` : '');

    if (self.presence === 'offline') {
      await api('/api/hud/presence', { method: 'POST', body: JSON.stringify({ status: 'idle' }) });
    }

    const ext = await api('/api/hud/extensions');
    const roster = document.getElementById('roster');
    roster.innerHTML = '';
    (ext?.data || []).forEach(c => roster.appendChild(paintCard(c)));

    const parking = await api('/api/hud/parking');
    document.getElementById('parking-body').innerHTML = (parking?.data || [])
      .map(r => `<div>L${r.line} ${r.caller_number} ${r.parked_secs}s <button data-take-park="${r.orbit}">Take</button></div>`).join('') || '<em>Empty</em>';

    const holds = await api('/api/hud/holds');
    document.getElementById('holds-body').innerHTML = (holds?.data || [])
      .map(r => `<div>${r.caller_number} ${r.held_secs}s <button data-take-hold="${r.hold_id}">Answer</button></div>`).join('') || '<em>Empty</em>';

    const queues = await api('/api/hud/queues');
    document.getElementById('queues-body').innerHTML = (queues?.data || [])
      .map(r => `<div>${r.queue_id} ${r.state} ${r.wait_secs}s <button data-take-queue="${r.session_id}">Take</button></div>`).join('') || '<em>Empty</em>';

    const msgs = await api('/api/hud/messages?limit=20');
    const blasts = (msgs?.data || []).filter(m => m.kind === 'blast').slice(-3);
    document.getElementById('blast-strip').innerHTML = blasts.map(b => `<div>${b.from}: ${b.body}</div>`).join('');
    document.getElementById('chat-log').innerHTML = (msgs?.data || [])
      .filter(m => m.kind === 'direct').slice(-5)
      .map(m => `<div><strong>${m.from}</strong>: ${m.body}</div>`).join('');
  }

  document.getElementById('btn-softphone')?.addEventListener('click', () => {
    window.open('/hud/softphone', 'national-hud-softphone', 'width=400,height=820');
  });
  document.getElementById('btn-logout')?.addEventListener('click', () => { location.href = '/hud/logout'; });
  document.getElementById('presence-select')?.addEventListener('change', async (e) => {
    let note = null;
    if (e.target.value === 'custom') note = prompt('Custom (≤8)') || 'custom';
    await api('/api/hud/presence', { method: 'POST', body: JSON.stringify({ status: e.target.value, note }) });
    poll();
  });
  document.getElementById('chat-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const to = document.getElementById('chat-to').value;
    const body = document.getElementById('chat-body').value;
    await api('/api/hud/messages', { method: 'POST', body: JSON.stringify({ to, body }) });
    document.getElementById('chat-body').value = '';
    poll();
  });
  document.body.addEventListener('click', async (e) => {
    const t = e.target;
    if (t.dataset.takeHold) {
      await api('/api/hud/call/hold/answer', { method: 'POST', body: JSON.stringify({ hold_id: t.dataset.takeHold }) });
      poll();
    }
    if (t.dataset.takePark) {
      await api('/api/hud/call/take', { method: 'POST', body: JSON.stringify({ source: 'park', id: t.dataset.takePark }) });
      poll();
    }
    if (t.dataset.takeQueue) {
      await api('/api/hud/call/take', { method: 'POST', body: JSON.stringify({ source: 'queue', id: t.dataset.takeQueue }) });
      poll();
    }
  });

  poll();
  setInterval(poll, 4000);
})();
