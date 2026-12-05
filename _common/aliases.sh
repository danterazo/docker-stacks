#!/bin/bash

# return silently when /etc/profile sources Bash-only snippets from dash
[ -n "${BASH_VERSION-}" ] || return 0 2>/dev/null

# docker-compose-v2 syntax
alias dcp="docker compose pull"
alias dcd="docker compose down"
alias dcu="docker compose up -d"
alias dcr="docker compose restart"
alias dcl="docker compose logs -f"
alias logs="docker compose logs -f"

# list commands
alias dimg="docker image ls"
alias dnet="docker network ls"
alias dvol="docker volume ls"

# compose with project name inferred from folder
alias dcuu="docker compose up -d --remove-orphans"
alias dcpb="docker compose build --pull"

source "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/docker-aliases.sh"

# system state
bootstrap() {
	cd /docker || return 1
	if [[ ${EUID} -eq 0 ]]; then
		runuser -u dante -- git pull --ff-only || return 1
	else
		git pull --ff-only || return 1
	fi
	bash -O extglob /docker/bootstrap.sh
}
