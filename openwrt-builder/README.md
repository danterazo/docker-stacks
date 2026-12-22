# OpenWrt Builder

This stack runs the official OpenWrt Attended Sysupgrade Server in CT 101.
ASU's worker requires Podman's API because it starts each ImageBuilder build in
an isolated disposable container. The stack itself runs through rootful Podman
Compose; the LXC remains unprivileged and the Podman service socket is not
exposed outside the guest.

The public ASU endpoint is `openwrt.build.samskeyti.net`. Keep the public
upstream `sysupgrade.openwrt.org` as the configured fallback in clients. A
client-side rebuilder URL is a checksum comparison service, not an automatic
queue fallback.

Normal `dupull` helper commands detect this stack's Podman runtime. Rootful
compose operations run through the exact `/usr/local/bin/podman-dpull <stack>`
sudo helper, which rejects paths outside `/docker/<stack>`.

Persistent data is stored in `public/`, `redis-data/`, and `cache-data/`. These
paths stay ignored and do not enter Git.
