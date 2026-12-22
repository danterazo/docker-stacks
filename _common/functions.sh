#!/bin/bash

# return silently when /etc/profile sources Bash-only snippets from dash
[ -n "${BASH_VERSION-}" ] || return 0 2>/dev/null

# source common aliases
source "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/utility-aliases.sh" || return 1

# select the available Compose implementation
compose_command() {
	local docker_cli=false docker_ready=false docker_ids='' podman_rootless=''
	local podman_ids=''
	local -a podman_command=(podman)
	command -v docker >/dev/null 2>&1 && docker_cli=true
	if command -v podman >/dev/null 2>&1 && command -v podman-compose >/dev/null 2>&1; then
		podman_rootless=$(podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null || true)
		if [[ -z $podman_rootless ]] && ((EUID != 0)) && command -v sudo >/dev/null 2>&1; then
			podman_rootless=$(sudo -n podman info --format '{{.Host.Security.Rootless}}' 2>/dev/null || true)
			[[ $podman_rootless != false ]] || podman_command=(sudo -n podman)
		fi
	fi
	if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && docker info --format '{{.ServerVersion}}' >/dev/null 2>&1; then
		docker_ready=true
		docker_ids=$(docker ps -aq --filter label=com.docker.compose.project | sort) || return 1
	fi
	if [[ $docker_ready == true ]]; then
		if [[ $podman_rootless == true || $podman_rootless == false ]]; then
			podman_ids=$("${podman_command[@]}" ps -aq --filter label=io.podman.compose.project | sort) || return 1
			if [[ -n $podman_ids && -n $docker_ids && $docker_ids != "$podman_ids" ]]; then
				echo 'ERROR: Docker and Podman have separate active Compose stacks.' >&2
				return 1
			elif [[ -n $podman_ids ]]; then
				printf '%s\n' podman
			else
				printf '%s\n' docker
			fi
		else
			printf '%s\n' docker
		fi
	elif [[ $podman_rootless == true ]]; then
		printf '%s\n' podman
	elif [[ $podman_rootless == false ]]; then
		podman_ids=$("${podman_command[@]}" ps -aq --filter label=io.podman.compose.project | sort) || return 1
		if [[ $docker_cli == false || -n $podman_ids ]]; then
			if ((EUID == 0)); then
				printf '%s\n' podman
			else
				printf '%s\n' podman-rootful
			fi
		else
			echo 'ERROR: Docker is unreachable and no rootful Podman Compose stack identifies the runtime.' >&2
			return 1
		fi
	else
		echo 'ERROR: a reachable Docker or Podman Compose runtime is required.' >&2
		return 1
	fi
}

git_command() {
	if [[ $runtime == podman || $runtime == podman-rootful ]] && [[ $EUID == 0 ]] && id dante >/dev/null 2>&1; then
		runuser -u dante -- env HOME=/home/dante git "$@"
	else
		git "$@"
	fi
}

# pull Git and container registry images, then rebuild and recreate stacks
dpull() {
	# local variables
	local root_dir="/docker"
	local branch
	local app_dir
	local active_services
	local runtime
	local -a compose_base
	runtime=$(compose_command) || return 1
	if [ "$runtime" = docker ]; then
		compose_base=(docker compose)
	elif [ "$runtime" = podman-rootful ]; then
		compose_base=(sudo -n podman-compose)
	else
		compose_base=(podman-compose)
	fi

	# check Git init status
	if [ ! -d "$root_dir/.git" ]; then
		echo "ERROR: .git directory missing from Docker configuration repository!"
		return 1
	fi

	# normalize Git account context; non-login/bootstrap shells may inherit root HOME or Git vars
	case $(id -un) in
		dante) export HOME=/home/dante ;;
		root) export HOME=/root ;;
	esac
	unset GIT_DIR GIT_WORK_TREE GIT_CONFIG_GLOBAL GIT_CONFIG_SYSTEM

	# ensure /docker is trusted by git regardless of ownership context
	if [[ $runtime == docker ]]; then
		git config --global --replace-all safe.directory /docker || true
	fi

	# pull latest changes from Git
	cd "$root_dir" || return 1
	branch=$(git_command -C "$root_dir" branch --show-current) || return 1
	if [ "$branch" != "main" ]; then
		echo "ERROR: container updates require the main branch."
		return 1
	fi
	git_command -C "$root_dir" fetch origin main || return 1
	if ! git_command -C "$root_dir" merge-base --is-ancestor HEAD FETCH_HEAD; then
		echo "ERROR: local /docker checkout is ahead of or diverged from origin/main."
		return 1
	fi
	git_command -C "$root_dir" merge --ff-only FETCH_HEAD || return 1

	# iterate over each app directory and run runtime-appropriate Compose commands
	for app_dir in "$root_dir"/*/; do
		[ -d "$app_dir" ] || continue
		[ -f "$app_dir/compose.yaml" ] || [ -f "$app_dir/compose.yml" ] || continue

		cd "$app_dir" || return 1

		local prebuild_hook="$app_dir/scripts/dpull-build"
		if [ -e "$prebuild_hook" ] || [ -L "$prebuild_hook" ]; then
			if [ -L "$prebuild_hook" ] || [ ! -f "$prebuild_hook" ] || [ ! -x "$prebuild_hook" ]; then
				echo "ERROR: stack build hook is not a regular executable: $prebuild_hook" >&2
				return 1
			fi
			echo "Running stack-local build hook: $prebuild_hook"
			"$prebuild_hook" || return 1
		fi

		local -a compose_cmd=("${compose_base[@]}")
		if [[ ${HOSTNAME%%.*} == radeon-vm && ${app_dir%/} == "$root_dir/llama-cpp" ]]; then
			# preserve the VM-specific settings and never start an inactive experiment
			local project=${app_dir%/}
			project=${project##*/}
			if [[ ${DPULL_VM_STACKS+x} ]]; then
				case " ${DPULL_VM_STACKS} " in
					*" $project "*) active_services=$project ;;
					*) continue ;;
				esac
			else
				if [[ $runtime == podman-rootful ]]; then
					active_services=$(sudo -n podman ps --filter "label=io.podman.compose.project=$project" --format '{{.ID}}') || return 1
				else
					if [[ $runtime == podman ]]; then
						active_services=$(podman ps --filter "label=io.podman.compose.project=$project" --format '{{.ID}}') || return 1
					else
						active_services=$(docker ps --filter "label=com.docker.compose.project=$project" --format '{{.ID}}') || return 1
					fi
				fi
			fi
			[ -n "$active_services" ] || continue
			[ -f .env.vm.local ] && [ -f compose.vm.yaml ] || { echo "ERROR: VM Compose settings missing in $app_dir" >&2; return 1; }
			compose_cmd=("${compose_base[@]}" --env-file .env.vm.local -f compose.vm.yaml)
		else
			active_services=$("${compose_cmd[@]}" config --services) || return 1
		fi
		[ -n "$active_services" ] || continue
		if [ "$runtime" = docker ]; then
			"${compose_cmd[@]}" pull --ignore-buildable || return 1
		else
			"${compose_cmd[@]}" pull || return 1
		fi
		if [ "$runtime" = docker ]; then
			"${compose_cmd[@]}" build --pull --no-cache || return 1
		else
			"${compose_cmd[@]}" build --pull=always --no-cache || return 1
		fi
		"${compose_cmd[@]}" up --build -d --remove-orphans || return 1
	done
}

# bootstrap, then pull Git again and Docker registry images via dpull
dbpull() {
	bootstrap && dpull
}

# upgrade packages, then pull Git and Docker registry images via dpull
dupull() {
	upgrade && dpull
}

# upgrade packages, bootstrap, then pull Git again and Docker registry images via dpull
dubpull() {
	upgrade && dbpull
}

# upgrade packages, pull Git and Docker registry images via dpull, then reboot
durpull() {
	dupull && sudo reboot
}

# upgrade packages, bootstrap, pull Git again and Docker registry images via dpull, then reboot
durbpull() {
	dubpull && sudo reboot
}
