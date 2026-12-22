# OpenWrt Builder

This stack runs the official OpenWrt Attended Sysupgrade Server in CT 101.
ASU's worker requires Podman's API because it starts each ImageBuilder build in
an isolated disposable container. Slirp4netns cannot create its mount sandbox
inside this unprivileged Proxmox LXC, so the stack runs through rootful Podman
inside the still-unprivileged guest. The Podman socket is not exposed outside
the guest.

The public ASU endpoint is `openwrt.build.samskeyti.net`. Keep the public
upstream `sysupgrade.openwrt.org` as the configured fallback in clients. A
client-side rebuilder URL is a checksum comparison service, not an automatic
queue fallback.

The host-local `openwrt-builder.service` unit manages this rootful stack. Restart
the unit to pull updated images and recreate the stack; Git checkout operations
remain owned by `dante`.

Persistent data is stored in `public/`, `redis-data/`, and `cache-data/`. These
paths stay ignored and do not enter Git.
