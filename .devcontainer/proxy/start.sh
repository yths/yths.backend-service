#!/bin/sh
# Starts Squid with the fetch service's port bound to this container's own
# address on the fetch-egress network, where it has the alias proxy-fetch.
# Only the fetch service shares that network, so the dev container cannot
# connect to the port. The address is known only once the container runs.
set -eu

address=
for _ in 1 2 3 4 5 6 7 8 9 10; do
  address=$(getent ahostsv4 proxy-fetch | awk '{ print $1; exit }') || address=
  [ -n "$address" ] && break
  sleep 1
done
case "$address" in
  '' | *[!0-9.]*)
    echo "start.sh: cannot find this proxy's address on fetch-egress (proxy-fetch)" >&2
    exit 1
    ;;
esac

# The image is read-only; /run is a tmpfs the proxy user can write to.
sed "s|@FETCH_ADDRESS@|$address|" /etc/squid/squid.conf > /run/squid.conf
echo "start.sh: fetch port on $address:3129"
exec squid -N -f /run/squid.conf
