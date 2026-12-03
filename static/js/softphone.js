(() => {
  const ext = document.body.dataset.extension;
  const status = document.getElementById('status');
  const csrf = document.cookie.split('; ').find(c => c.startsWith('csrf_token='))?.split('=')[1];
  const headers = () => ({
    'Accept': 'application/json',
    'Content-Type': 'application/json',
    ...(csrf ? { 'X-CSRF-Token': decodeURIComponent(csrf) } : {}),
  });

  let ua = null;
  let session = null;
  let confPhase = null;

  async function api(path, opts = {}) {
    const res = await fetch(path, { credentials: 'same-origin', headers: headers(), ...opts });
    return res.json();
  }

  async function boot() {
    const boot = await api('/api/hud/softphone/bootstrap');
    if (!boot || boot.status !== 'ok') {
      status.textContent = 'Bootstrap failed';
      return;
    }
    const d = boot.data;
    status.textContent = `Ready ${d.extension} → ${d.ws_url}`;
    const socket = new JsSIP.WebSocketInterface(d.ws_url);
    const configuration = {
      sockets: [socket],
      uri: `sip:${d.extension}@localhost`,
      password: d.sip_password,
      session_timers: false,
      register: true,
    };
    ua = new JsSIP.UA(configuration);
    ua.on('registered', () => { status.textContent = `Registered ${d.extension}`; });
    ua.on('registrationFailed', (e) => { status.textContent = `Reg failed: ${e.cause}`; });
    ua.on('newRTCSession', (e) => {
      session = e.session;
      if (e.originator === 'remote') {
        const from = session.remote_identity?.display_name || '';
        if (from === 'HUD-AUTO' || (session.request?.getHeader && session.request.getHeader('X-HUD-AUTO'))) {
          session.answer({ mediaConstraints: { audio: true, video: false } });
        }
        status.textContent = 'Incoming call';
      }
      session.on('peerconnection', () => {
        session.connection.addEventListener('track', (ev) => {
          document.getElementById('remoteAudio').srcObject = ev.streams[0];
        });
      });
    });
    ua.start();
  }

  document.getElementById('btn-call')?.addEventListener('click', () => {
    const num = document.getElementById('number').value || '600';
    session = ua.call(`sip:${num}@localhost`, { mediaConstraints: { audio: true, video: false } });
  });
  document.getElementById('btn-answer')?.addEventListener('click', () => session?.answer({ mediaConstraints: { audio: true, video: false } }));
  document.getElementById('btn-hangup')?.addEventListener('click', async () => {
    session?.terminate();
    await api('/api/hud/call/hangup', { method: 'POST', body: JSON.stringify({}) });
  });
  document.getElementById('btn-reject')?.addEventListener('click', () => session?.terminate());
  document.getElementById('btn-mute')?.addEventListener('click', () => {
    if (!session) return;
    const muted = session.isMuted().audio;
    if (muted) session.unmute({ audio: true }); else session.mute({ audio: true });
  });
  // Hold/Park MUST use HUD HTTP API — not local JsSIP hold
  document.getElementById('btn-hold')?.addEventListener('click', async () => {
    await api('/api/hud/dev/simulate-call', { method: 'POST', body: '{}' }).catch(() => {});
    const res = await api('/api/hud/call/hold', { method: 'POST', body: JSON.stringify({}) });
    status.textContent = res?.message || JSON.stringify(res);
    try { session?.terminate(); } catch (_) {}
  });
  document.getElementById('btn-park')?.addEventListener('click', async () => {
    await api('/api/hud/dev/simulate-call', { method: 'POST', body: '{}' }).catch(() => {});
    let res = await api('/api/hud/call/park', { method: 'POST', body: JSON.stringify({}) });
    if (res?.status === 'error') {
      res = await api('/api/hud/call/park', { method: 'POST', body: JSON.stringify({}) });
    }
    status.textContent = res?.message || JSON.stringify(res);
    try { session?.terminate(); } catch (_) {}
  });
  document.getElementById('btn-transfer')?.addEventListener('click', async () => {
    const target = document.getElementById('number').value;
    await api('/api/hud/call/transfer', { method: 'POST', body: JSON.stringify({ target }) });
  });
  document.getElementById('btn-conf')?.addEventListener('click', async () => {
    const target = document.getElementById('number').value;
    const res = await api('/api/hud/call/conference/consult', { method: 'POST', body: JSON.stringify({ target }) });
    confPhase = res?.data?.conf_phase;
    document.getElementById('btn-merge').disabled = false;
    document.getElementById('btn-cancel').disabled = false;
  });
  document.getElementById('btn-merge')?.addEventListener('click', async () => {
    await api('/api/hud/call/conference/merge', { method: 'POST', body: JSON.stringify({}) });
    confPhase = 'conferenced';
  });
  document.getElementById('btn-cancel')?.addEventListener('click', async () => {
    await api('/api/hud/call/conference/cancel', { method: 'POST', body: JSON.stringify({}) });
    confPhase = null;
    document.getElementById('btn-merge').disabled = true;
    document.getElementById('btn-cancel').disabled = true;
  });
  document.getElementById('btn-vm')?.addEventListener('click', () => {
    status.textContent = 'Open voicemail inbox via HUD poll (~8s)';
  });

  boot();
  // Softphone voicemail inbox poll ~8s (placeholder)
  setInterval(async () => { await api('/api/hud/voicemail'); }, 8000);
})();
