# Backend Service

A metrics collector for a Linux desktop. It polls the machine — audio, bluetooth, battery,
VPN, OBS, package updates, geolocation, Claude usage — and publishes each reading to its own
Redis stream, so that a status bar can render live system state without doing any of the
work that would stall it.

Nothing here knows what a colour is. The streams carry measurements and no presentation,
which is what lets a consumer apply its own theme and lets this service be replaced without
touching one.

## Getting Started

```bash
git clone https://github.com/yths/yths.backend-service.git
cd yths.backend-service
```

Then follow [docs/install.md](docs/install.md): one `yay -S` line, a copied systemd unit, and
`systemctl --user enable --now backend`. It publishes to a local Redis on database 1 by
default.

To see what it is publishing, `python helper/inspect_redis.py`.

## What It Needs

- **Redis or Valkey.** Without it the service exits at startup rather than collecting
  readings nobody can read.
- **An [IPinfo](https://ipinfo.io/) token**, for the geolocation job — which also provides
  the sunrise and sunset times a consumer needs to switch itself between light and dark.
  Everything else works without configuration; each job reports its own missing credential
  rather than failing.

## Who Reads It

Anything that can run `XREVRANGE <stream> + - COUNT 1` and decode a JSON field. The reference
consumer is the qtile bar in
[yths.dot-files](https://github.com/yths/yths.dot-files), which is where the stream contract
came from, but nothing here is written for it in particular.

## Documentation

- [docs/architecture.md](docs/architecture.md) — how a reading gets from the machine to a bar, and where the boundaries are
- [docs/install.md](docs/install.md) — installation, configuration, credentials, the pacman hook
- [docs/notes.md](docs/notes.md) — the stream schemas, and the reasoning behind the parts that are not obvious
- [docs/dependencies.md](docs/dependencies.md) — generated: every import mapped to the Arch package providing it
- [docs/tips.md](docs/tips.md) — recipes for inspecting streams and debugging a job
- [docs/issues.md](docs/issues.md) — open and closed work
- [docs/style.md](docs/style.md) — how these documents are written

Changing anything here: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT, see [LICENSE.md](LICENSE.md).
