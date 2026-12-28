# Egress proxy: the only path from the dev container to the internet.
# Keep BASE_DIGEST and DEBIAN_SNAPSHOT equal to the values in ../Dockerfile.

ARG BASE_DIGEST=sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
ARG DEBIAN_SNAPSHOT=20261221T000000Z

FROM debian:bookworm-slim@${BASE_DIGEST}

ARG DEBIAN_SNAPSHOT
RUN sed -i \
        -e "s|http://deb.debian.org/debian-security|http://snapshot.debian.org/archive/debian-security/${DEBIAN_SNAPSHOT}|" \
        -e "s|http://deb.debian.org/debian\$|http://snapshot.debian.org/archive/debian/${DEBIAN_SNAPSHOT}|" \
        /etc/apt/sources.list.d/debian.sources \
    && echo 'Acquire::Check-Valid-Until "false";' > /etc/apt/apt.conf.d/99snapshot \
    && echo 'Acquire::Retries "5";' >> /etc/apt/apt.conf.d/99snapshot

RUN apt-get update \
    && apt-get install -y --no-install-recommends squid \
    && rm -rf /var/lib/apt/lists/*

# The allowlist is fixed at build time: one hostname per line, comments removed.
COPY allowlist.d/ /tmp/allowlist.d/
RUN cat /tmp/allowlist.d/*.txt \
        | sed -e 's/#.*//' -e 's/[[:space:]]//g' \
        | grep -v '^$' \
        | sort -u > /etc/squid/allowlist.txt \
    && test -s /etc/squid/allowlist.txt \
    && rm -rf /tmp/allowlist.d

COPY squid.conf /etc/squid/squid.conf
# start.sh fills in the fetch port's address at start (see squid.conf), so the
# configuration is checked here with a stand-in address.
COPY start.sh /etc/squid/start.sh
RUN sed 's|@FETCH_ADDRESS@|127.0.0.1|' /etc/squid/squid.conf > /tmp/squid-check.conf \
    && squid -k parse -f /tmp/squid-check.conf \
    && rm /tmp/squid-check.conf

USER proxy
EXPOSE 3128
ENTRYPOINT ["sh", "/etc/squid/start.sh"]
