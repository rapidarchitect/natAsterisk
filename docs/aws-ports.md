# AWS listen-port parity (15060)

NationalPBX AWS demos expose SIP on host UDP **15060** (not 5060) to avoid clashing with other agents and to match security-group habits.

## Compose mapping

`docker-compose.yml` publishes `${ASTERISK_SIP_PORT:-15060}:5060/udp`.

Inside the container, PJSIP still binds **5060**. Carriers and remote phones dial the host EIP:`15060`.

## Checklist

1. Open SG UDP 15060 (and RTP 10000–10100) for carrier / agent CIDRs only.
2. Set `external_media_address` / `external_signaling_address` in `pjsip.conf` transport to the EIP.
3. TURN `external-ip` in `docker/coturn/turnserver.conf` must be the public or LAN IP reachable by browsers.
4. Softphone WSS: terminate TLS at a reverse proxy or expose `8089` carefully; prefer same-host proxy to `wss://natpbx.example/ws`.

## Related

See user store workflow `nationalpbx-aws-deploy.md` for temporary SG open/close during cloud-agent deploys of the sibling Rust stack — reuse the same discipline for natAsterisk hosts.
