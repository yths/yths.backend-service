# Fetch service: reads web pages for the agent and returns their text. See
# fetch.py. Keep BASE_DIGEST and DEBIAN_SNAPSHOT equal to the values in
# ../Dockerfile and ../proxy/Dockerfile.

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

# Python from the same snapshot; the service uses its standard library only.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates python3 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --system --no-create-home --shell /usr/sbin/nologin fetch
COPY fetch/fetch.py /opt/fetch/fetch.py

USER fetch
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python3", "-I", "/opt/fetch/fetch.py"]
