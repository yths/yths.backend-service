# Backend Service

A small daemon that samples the state of a Linux desktop — audio, Bluetooth batteries,
power supply and TLP, VPN, OBS broadcasting, outstanding package updates, geolocation with
sunrise and sunset, Claude plan usage, the value of a Scalable Capital portfolio, and the
measurements of a Withings account — and publishes each as a Redis stream. It holds no presentation logic: status bars and dashboards
read whichever streams they want and draw them in their own style. The qtile bar in
[yths.dot-files](https://github.com/yths/yths.dot-files) is its main client.

![The stream viewer: one row per stream with its size, its age and its newest measurement](docs/preview/streams.svg)

Every stream, as the bundled viewer `redis_debug.py` lists them — here over staged values.
What a client draws from them is pictured in
[yths.dot-files](https://github.com/yths/yths.dot-files#readme), whose bar reads most of them.

## Install

```bash
git clone https://github.com/yths/yths.backend-service.git ~/repositories/yths.backend-service
cd ~/repositories/yths.backend-service && ./install.sh
```

That is the whole install on Arch Linux: packages, the valkey server, credentials, the
systemd user unit and the pacman hook. `./install.sh --dry-run` prints what it would do and
stops; `--help` lists the rest. Re-run it after a `git pull` to apply an update.
[docs/install.md](docs/install.md) has the same steps by hand, for other distributions.

## Dependencies

- An [IPinfo](https://ipinfo.io/) access token, without which the `location` stream stays
  empty — and with it the sunrise and sunset times clients switch light and dark themes on.
  The installer asks for it.
- Everything else the streams read is optional and degrades to an empty or default value:
  PipeWire or PulseAudio, BlueZ, TLP, NordVPN, OBS, the Scalable CLI. [setup.toml](setup.toml)
  lists which stream each one feeds.

## Documentation

- [docs/install.md](docs/install.md) — the installation one step at a time, and configuration
- [docs/notes.md](docs/notes.md) — the stream schemas and how the service is put together
- [docs/tips.md](docs/tips.md) — recipes for inspecting streams and debugging jobs
- [docs/issues.md](docs/issues.md) — open work
- [docs/style.md](docs/style.md) — how these documents are written

Changing anything here: [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT, see [LICENSE.md](LICENSE.md).
