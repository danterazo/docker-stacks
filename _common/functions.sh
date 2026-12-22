#!/bin/bash

# return silently when /etc/profile sources Bash-only snippets from dash
[ -n "${BASH_VERSION-}" ] || return 0 2>/dev/null

# source common aliases
source "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/utility-aliases.sh" || return 1

# select the available Compose implementation
compose_command() {
	if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
		printf '%s\n' docker
	elif command -v podman-compose >/dev/null 2>&1; then
		printf '%s\n' podman
	else
		echo 'ERROR: Docker Compose or podman-compose is required.' >&2
		return 1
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
	git config --global --replace-all safe.directory /docker || true

	# pull latest changes from Git
	cd "$root_dir" || return 1
	branch=$(git branch --show-current) || return 1
	if [ "$branch" != "main" ]; then
		echo "ERROR: Docker updates require the main branch."
		return 1
	fi
	git fetch origin main || return 1
	if ! git merge-base --is-ancestor HEAD FETCH_HEAD; then
		echo "ERROR: Local Docker repository is ahead of or diverged from origin/main."
		return 1
	fi
	git merge --ff-only FETCH_HEAD || return 1

	# iterate over each app directory and run Docker Compose commands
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
				active_services=$(${runtime} ps --filter "label=com.docker.compose.project=$project" --format '{{.ID}}') || return 1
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
		elif ((EUID == 0)); then
			"${compose_cmd[@]}" pull || return 1
			"${compose_cmd[@]}" build --pull --no-cache || return 1
			"${compose_cmd[@]}" up --build -d --remove-orphans || return 1
		elif command -v podman-dpull >/dev/null 2>&1; then
			local stack_name=${app_dir%/}
			stack_name=${stack_name##*/}
			sudo -n /usr/local/bin/podman-dpull "$stack_name" || return 1
			continue
		else
			echo 'Rootful Podman helper is not installed; run bootstrap on this guest.' >&2
			return 1
		fi
		if [ "$runtime" = docker ]; then
			"${compose_cmd[@]}" build --pull --no-cache || return 1
			"${compose_cmd[@]}" up --build -d --remove-orphans || return 1
		fi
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
