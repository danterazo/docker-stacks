#!/bin/bash

if (return 0 2>/dev/null); then
	return 1
fi

helpers_dir=${1:-$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../_common}
checks=0

for expansion in on off; do
	(
		if [[ $expansion == on ]]; then
			shopt -s expand_aliases
		else
			shopt -u expand_aliases
		fi
		alias_setting=$(shopt -p expand_aliases)
		source "$helpers_dir/functions.sh" || exit 1
		[[ $(type -t upgrade) == function ]] || exit 1
		[[ $(shopt -p expand_aliases) == "$alias_setting" ]] || exit 1

		record() {
			calls+=("$*")
			[[ $* != "$failure" ]]
		}
		sudo() { record "sudo $*"; }
		dpull() { record dpull; }
		bootstrap() { record bootstrap; }

		for helper in dbpull dupull dubpull durpull durbpull; do
			expected=()
			case "$helper" in
			dupull | dubpull | durpull | durbpull)
				expected+=("sudo apt-get update" "sudo apt-get dist-upgrade -y" "sudo apt-get clean" "sudo apt-get autoremove -y --purge")
				;;
			esac
			case "$helper" in
			dbpull | dubpull | durbpull) expected+=(bootstrap) ;;
			esac
			expected+=(dpull)
			case "$helper" in
			durpull | durbpull) expected+=("sudo reboot") ;;
			esac

			for failure in '' "${expected[@]}"; do
				calls=()
				expected_calls=()
				for step in "${expected[@]}"; do
					expected_calls+=("$step")
					[[ $step != "$failure" ]] || break
				done
				status=0
				"$helper" || status=$?
				if [[ "${calls[*]}" != "${expected_calls[*]}" ]] ||
					[[ -z $failure && $status != 0 ]] ||
					[[ -n $failure && $status == 0 ]]; then
					printf 'FAIL: %s, aliases %s, failure %s, status %s\n' "$helper" "$expansion" "${failure:-none}" "$status" >&2
					printf 'actual: %s\nexpected: %s\n' "${calls[*]}" "${expected_calls[*]}" >&2
					exit 1
				fi
				checks=$((checks + 1))
			done
		done
		printf 'PASS: %s mocked helper checks, aliases %s\n' "$checks" "$expansion"
	) || exit 1
done

runtime_test_dir=$(mktemp -d /tmp/ai/container-runtime.XXXXXX) || exit 1
trap 'rm -rf "$runtime_test_dir"' EXIT
cat >"$runtime_test_dir/docker" <<'SH'
#!/bin/sh
if [ "$1" = compose ] && [ "$2" = version ]; then
	exit 0
fi
if [ "$1" = ps ] && [ "${MOCK_DOCKER_ACTIVE:-no}" = yes ]; then
	printf 'docker-compose-container\n'
	exit 0
fi
[ "${MOCK_DOCKER_READY:-no}" = yes ]
SH
cat >"$runtime_test_dir/podman" <<'SH'
#!/bin/sh
if [ "$1" = info ]; then
	case ${MOCK_PODMAN_STATE:-unavailable} in
		rootful) printf 'false\n' ;;
		rootless) printf 'true\n' ;;
		rootful-sudo)
			[ "${MOCK_SUDO:-no}" = yes ] || exit 1
			printf 'false\n'
			;;
		*) exit 1 ;;
	esac
elif [ "$1" = ps ] && [ "${MOCK_PODMAN_ACTIVE:-no}" = yes ]; then
	printf 'podman-compose-container\n'
fi
SH
cat >"$runtime_test_dir/podman-compose" <<'SH'
#!/bin/sh
exit 0
SH
cat >"$runtime_test_dir/sudo" <<'SH'
#!/bin/sh
[ "$1" = -n ] && shift
MOCK_SUDO=yes "$@"
SH
chmod 0700 "$runtime_test_dir/docker" "$runtime_test_dir/podman" "$runtime_test_dir/podman-compose" "$runtime_test_dir/sudo"

for runtime_case in docker podman-rootful podman-rootful-sudo podman-rootless mixed unavailable; do
	(
		PATH="$runtime_test_dir:/usr/bin:/bin"
		export PATH
		unset MOCK_DOCKER_READY MOCK_PODMAN_STATE MOCK_PODMAN_ACTIVE MOCK_DOCKER_ACTIVE
		case $runtime_case in
			docker)
			MOCK_DOCKER_READY=yes
			MOCK_PODMAN_STATE=rootful
			expected=docker
			;;
			podman-rootful)
			MOCK_PODMAN_STATE=rootful
			MOCK_PODMAN_ACTIVE=yes
			expected=podman
			((EUID == 0)) || expected=podman-rootful
			;;
			podman-rootful-sudo)
			MOCK_PODMAN_STATE=rootful-sudo
			MOCK_PODMAN_ACTIVE=yes
			expected=''
			((EUID == 0)) || expected=podman-rootful
			;;
			podman-rootless)
			MOCK_PODMAN_STATE=rootless
			expected=podman
			;;
			mixed)
			MOCK_DOCKER_READY=yes
			MOCK_DOCKER_ACTIVE=yes
			MOCK_PODMAN_STATE=rootful
			MOCK_PODMAN_ACTIVE=yes
			expected=''
			;;
			unavailable)
			expected=''
			;;
		esac
		export MOCK_DOCKER_READY MOCK_PODMAN_STATE MOCK_PODMAN_ACTIVE MOCK_DOCKER_ACTIVE
		source "$helpers_dir/functions.sh" || exit 1
		actual=$(compose_command 2>/dev/null) || actual=''
		if [[ $actual != "$expected" ]]; then
			printf 'FAIL: runtime selection %s returned %s, expected %s\n' "$runtime_case" "$actual" "${expected:-unavailable}" >&2
			exit 1
		fi
	) || exit 1
	checks=$((checks + 1))
done
printf 'PASS: %s mocked helper and runtime checks\n' "$checks"
