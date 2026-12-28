# Backend Service

Backend Service lets status bars and dashboards on a Linux desktop show the state of the
machine and a few accounts without each of them polling for it: one small daemon samples
everything and publishes it as Redis streams.

[Install](docs/install.md) · [Stream reference](docs/notes.md#redis-stream-schemas)

![The stream viewer: one row per stream with its size, its age and its newest measurement](docs/preview/streams.svg)

## Quick start

Requires: Arch Linux. On another distribution, follow
[the steps by hand](docs/install.md).

```bash
git clone https://github.com/yths/yths.backend-service.git ~/repositories/yths.backend-service
cd ~/repositories/yths.backend-service && ./install.sh
redis-cli -n 1 XREVRANGE power_supply + - COUNT 1
```

You should now see one entry with the present state of your batteries and the grid as JSON.
Next: [read a stream from your own client](docs/tips.md#read-a-stream-from-your-own-client).

`./install.sh --dry-run` prints what the installer would do and stops. It asks for an IPinfo
access token, which only the `location` stream needs; press Enter to go without.

## What you get

- **One source for every client**: a client reads a Redis stream, in any language, and never
  calls `pactl`, D-Bus or a web API itself.
- **Data without a look**: the streams hold plain JSON and no presentation, so each client
  draws them in its own style.
- **It keeps running when something is missing**: a program or an account you do not have
  leaves its stream at a default or says why there is nothing, and the others go on.
- **Stalls are visible**: the `health` stream says when each job last succeeded.

## Is it for you?

Use it if you:

- build your own status bar or dashboard, such as a qtile bar
- want the past of a measurement as well as its present value

Look elsewhere if you:

- want a finished bar: this draws nothing
- monitor servers: it samples one desktop, for its user

## Docs and help

- [Installation and configuration](docs/install.md)
- [Stream schemas and design](docs/notes.md)
- [Recipes for clients and debugging](docs/tips.md)
- [Ask a question or report a bug](../../issues)
- [Contribute](CONTRIBUTING.md)
- [Licence](LICENSE.md)
