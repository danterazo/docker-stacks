#!/bin/bash

# return silently when /etc/profile sources Bash-only snippets from dash
[ -n "${BASH_VERSION-}" ] || return 0 2>/dev/null

# run fastfetch if available
fastfetch --pipe false

# newline
echo
