# Asterisk telephony image for natAsterisk (PJSIP + ARI + parking + queues).
# Tracks current LTS line; prefer 24.x when the base image publishes it.
FROM andrius/asterisk:latest

USER root

RUN mkdir -p /etc/asterisk /var/lib/asterisk/sounds/national/moh \
    /var/spool/asterisk/voicemail /var/log/asterisk

COPY conf/ /etc/asterisk/

# Health / CLI helpers
HEALTHCHECK --interval=10s --timeout=5s --retries=12 --start-period=20s \
  CMD asterisk -rx "core show version" || exit 1

EXPOSE 5060/udp 5060/tcp 8088 8089 10000-10100/udp

CMD ["asterisk", "-f", "-vvv"]
