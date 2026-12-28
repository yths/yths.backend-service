# Dev image: one image for the human and the agent.
# Every version is pinned by an ARG below. To upgrade, change the default and rebuild.

# Debian bookworm-slim, pinned by manifest digest.
ARG BASE_DIGEST=sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
# Debian package archive as of this UTC timestamp (snapshot.debian.org), so apt
# installs the same package versions on every rebuild.
ARG DEBIAN_SNAPSHOT=20261221T000000Z
# just, the task runner, with the checksums of its tarballs from
# https://github.com/casey/just/releases/download/<version>/SHA256SUMS.
ARG JUST_VERSION=1.60.0
ARG JUST_SHA256_AMD64=c8f0c3c43a4ad4061857a491dce23427f2828f24cff2ebb6dd8d8024ba79a131
ARG JUST_SHA256_ARM64=0f87f3faa0b6de4316e75e599543d9011476299702015191ad085870466125ca
# Private Node.js runtime for agent CLIs, with the checksums of its tarballs
# from https://nodejs.org/dist/v<version>/SHASUMS256.txt.
ARG AGENT_NODE_VERSION=26.15.1
ARG AGENT_NODE_SHA256_AMD64=1866b4e5a0116e006cdffd40c32980429760613406df18fa5e8900efd0a662cd
ARG AGENT_NODE_SHA256_ARM64=445cbe20f8dd106dabd470c81bcb0f7758684dac81dc2b68dffcb8af6de927b5
ARG CLAUDE_CODE_VERSION=2.1.358
# GitHub CLI, with the checksums of its tarballs from
# https://github.com/cli/cli/releases/download/v<version>/gh_<version>_checksums.txt.
ARG GH_CLI_VERSION=2.108.0
ARG GH_CLI_SHA256_AMD64=09e70fd99387e52be0194131aafbac111d3404970ccc0a936f77654bba5f691e
ARG GH_CLI_SHA256_ARM64=46bb1b078dc84ce817b6a14dc1eeb3e1d7c7e6c16f61a84b73ed8a2f4466df02
# The project's Python, from the answer in .copier-answers.yml.
ARG PROJECT_PYTHON_VERSION=3.14.11
ARG UV_VERSION=0.14.0

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM debian:bookworm-slim@${BASE_DIGEST}

ARG DEBIAN_SNAPSHOT
RUN sed -i \
        -e "s|http://deb.debian.org/debian-security|http://snapshot.debian.org/archive/debian-security/${DEBIAN_SNAPSHOT}|" \
        -e "s|http://deb.debian.org/debian\$|http://snapshot.debian.org/archive/debian/${DEBIAN_SNAPSHOT}|" \
        /etc/apt/sources.list.d/debian.sources \
    && echo 'Acquire::Check-Valid-Until "false";' > /etc/apt/apt.conf.d/99snapshot \
    && echo 'Acquire::Retries "5";' >> /etc/apt/apt.conf.d/99snapshot

# Shared tools. No sudo: the dev user cannot become root.
# libatomic1 is a runtime library of the official Node.js binaries.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bash \
        ca-certificates \
        curl \
        git \
        jq \
        less \
        libatomic1 \
        ripgrep \
        tini \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 1000 dev \
    && useradd --uid 1000 --gid 1000 --create-home --shell /bin/bash dev \
    && mkdir -p /workspace \
    && chown dev:dev /workspace

# The layers are ordered from rarely to often changed, so that a new version of
# an agent CLI does not install the toolchain again.

# uv at a pinned version, and the project's Python: a finished build that uv
# downloads and compares with the SHA-256 it carries for it. A version that this
# uv does not know stops the build. After this step uv never downloads one.
# The links make it the system's Python in every shell. The standard library is
# compiled here, because dev cannot write to it: otherwise every start of Python
# would compile what it imports again.
COPY --from=uv /uv /uvx /usr/local/bin/
ARG PROJECT_PYTHON_VERSION
RUN export UV_PYTHON_INSTALL_DIR=/usr/local/python \
    && uv python install --no-bin --compile-bytecode "$PROJECT_PYTHON_VERSION" \
    && python="$(readlink -f "$(uv python find --managed-python "$PROJECT_PYTHON_VERSION")")" \
    && ln -s "$(dirname "$(dirname "$python")")" /usr/local/python/current \
    && for name in python python3 "$(basename "$python")"; do \
        ln -s "/usr/local/python/current/bin/$name" "/usr/local/bin/$name"; \
    done \
    && rm -rf /root/.cache
ENV UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy

# just at a pinned version, a single static binary.
ARG JUST_VERSION
ARG JUST_SHA256_AMD64
ARG JUST_SHA256_ARM64
RUN arch="$(dpkg --print-architecture)" \
    && case "$arch" in \
        amd64) just_arch=x86_64; sha="$JUST_SHA256_AMD64" ;; \
        arm64) just_arch=aarch64; sha="$JUST_SHA256_ARM64" ;; \
        *) echo "unsupported architecture: $arch" >&2; exit 1 ;; \
    esac \
    && curl -fsSL -o /tmp/just.tar.gz \
        "https://github.com/casey/just/releases/download/${JUST_VERSION}/just-${JUST_VERSION}-${just_arch}-unknown-linux-musl.tar.gz" \
    && echo "${sha}  /tmp/just.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/just.tar.gz -C /usr/local/bin --no-same-owner just \
    && rm /tmp/just.tar.gz

# GitHub CLI at a pinned version, a single static binary. Git uses it as the
# credential helper for https://github.com (see compose.yaml). The login
# directory exists in the image and belongs to dev, so the volume mounted
# over it is writable.
ARG GH_CLI_VERSION
ARG GH_CLI_SHA256_AMD64
ARG GH_CLI_SHA256_ARM64
RUN arch="$(dpkg --print-architecture)" \
    && case "$arch" in \
        amd64) sha="$GH_CLI_SHA256_AMD64" ;; \
        arm64) sha="$GH_CLI_SHA256_ARM64" ;; \
        *) echo "unsupported architecture: $arch" >&2; exit 1 ;; \
    esac \
    && curl -fsSL -o /tmp/gh.tar.gz \
        "https://github.com/cli/cli/releases/download/v${GH_CLI_VERSION}/gh_${GH_CLI_VERSION}_linux_${arch}.tar.gz" \
    && echo "${sha}  /tmp/gh.tar.gz" | sha256sum -c - \
    && tar -xzf /tmp/gh.tar.gz -C /tmp \
    && install -m 0755 "/tmp/gh_${GH_CLI_VERSION}_linux_${arch}/bin/gh" /usr/local/bin/gh \
    && rm -rf /tmp/gh.tar.gz "/tmp/gh_${GH_CLI_VERSION}_linux_${arch}" \
    && install -d -o dev -g dev /home/dev/.config /home/dev/.config/gh

# Agent CLIs live under /opt/agent-tools with their own Node.js, so the
# project's Node.js version can differ or be absent. It is not on PATH.
ARG AGENT_NODE_VERSION
ARG AGENT_NODE_SHA256_AMD64
ARG AGENT_NODE_SHA256_ARM64
RUN arch="$(dpkg --print-architecture)" \
    && case "$arch" in \
        amd64) node_arch=x64; sha="$AGENT_NODE_SHA256_AMD64" ;; \
        arm64) node_arch=arm64; sha="$AGENT_NODE_SHA256_ARM64" ;; \
        *) echo "unsupported architecture: $arch" >&2; exit 1 ;; \
    esac \
    && curl -fsSL -o /tmp/node.tar.gz \
        "https://nodejs.org/dist/v${AGENT_NODE_VERSION}/node-v${AGENT_NODE_VERSION}-linux-${node_arch}.tar.gz" \
    && echo "${sha}  /tmp/node.tar.gz" | sha256sum -c - \
    && mkdir -p /opt/agent-tools \
    && tar -xzf /tmp/node.tar.gz -C /opt/agent-tools --strip-components=1 \
    && rm /tmp/node.tar.gz

# Claude Code at a pinned version. The login directory exists in the image and
# belongs to dev, so the volume mounted over it is writable.
ARG CLAUDE_CODE_VERSION
RUN PATH="/opt/agent-tools/bin:$PATH" npm install -g --prefix /opt/agent-tools --no-audit --no-fund \
        "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
    && ln -s /opt/agent-tools/bin/claude /usr/local/bin/claude \
    && install -d -o dev -g dev /home/dev/.claude \
    && rm -rf /root/.npm

# webfetch <url>: the agent's way to read a web page, through the fetch
# service (see compose.yaml).
COPY --chmod=0755 scripts/webfetch.sh /usr/local/bin/webfetch

# project-setup: installs the locked dependencies, and creates the project in
# a new repository. It is in the image, not run from the workspace, because a
# sandbox workspace holds the files of an earlier commit.
COPY --chmod=0755 scripts/project-setup.sh /usr/local/bin/project-setup

WORKDIR /workspace
USER dev

# Fail the build if the installed version is not the pinned one.
RUN just --version | grep -Fx "just ${JUST_VERSION}"

# Fail the build if the installed version is not the pinned one.
RUN CLAUDE_CONFIG_DIR=/tmp/claude-version-check DISABLE_AUTOUPDATER=1 claude --version \
        | grep -F "${CLAUDE_CODE_VERSION}" \
    && rm -rf /tmp/claude-version-check

# Fail the build if the installed version is not the pinned one.
RUN GH_CONFIG_DIR=/tmp/gh-version-check GH_NO_UPDATE_NOTIFIER=1 gh --version \
        | grep -F "gh version ${GH_CLI_VERSION} " \
    && rm -rf /tmp/gh-version-check
