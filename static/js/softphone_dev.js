(() => {
  const log = (m) => { document.getElementById('log').textContent += m + '\n'; };
  let ua = null;
  let session = null;

  document.getElementById('btn-reg').onclick = () => {
    const ext = document.getElementById('ext').value;
    const pass = document.getElementById('pass').value;
    const wss = document.getElementById('wss').value;
    const socket = new JsSIP.WebSocketInterface(wss);
    ua = new JsSIP.UA({
      sockets: [socket],
      uri: `sip:${ext}@localhost`,
      password: pass,
      register: true,
      session_timers: false,
    });
    ua.on('registered', () => log('REGISTERED ' + ext));
    ua.on('registrationFailed', (e) => log('FAIL ' + e.cause));
    ua.on('newRTCSession', (e) => {
      session = e.session;
      session.on('peerconnection', () => {
        session.connection.addEventListener('track', (ev) => {
          document.getElementById('remoteAudio').srcObject = ev.streams[0];
        });
      });
    });
    ua.start();
    log('starting UA…');
  };

  document.getElementById('btn-call').onclick = () => {
    if (!ua) return log('register first');
    session = ua.call('sip:600@localhost', { mediaConstraints: { audio: true, video: false } });
    log('calling 600 echo');
  };
  document.getElementById('btn-hangup').onclick = () => { session?.terminate(); log('hangup'); };
})();
