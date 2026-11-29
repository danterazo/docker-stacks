#!/bin/sh

set -eu

asset_dir=${1:?asset directory is required}
old='p=async e=>{a(!0),await Promise.all(e.map((e=>f({file:e,suppressStateChange:!0})))),a(!1)}'
new='p=async e=>{a(!0);for(const t of e)await f({file:t,suppressStateChange:!0});a(!1)}'

set -- "$asset_dir"/main.*.js
if [ "$#" -ne 1 ] || [ ! -f "$1" ]; then
	echo "expected exactly one slskd frontend bundle in $asset_dir" >&2
	exit 1
fi

bundle=$1
tmp="${bundle}.serial"

trap 'rm -f "$tmp"' EXIT HUP INT TERM

# serialize retry all while failing the build if the upstream frontend changes
awk -v old="$old" -v new="$new" '
/^\/\/# sourceMappingURL=/ {
	next
}
{
	match_at = index($0, old)
	if (match_at) {
		matches += 1
		if (matches > 1) {
			exit 2
		}
		$0 = substr($0, 1, match_at - 1) new substr($0, match_at + length(old))
	}
	print
}
END {
	if (matches != 1) {
		exit 3
	}
}
' "$bundle" > "$tmp"

mv "$tmp" "$bundle"
trap - EXIT
rm -f "${bundle}.map"

grep -Fq "$new" "$bundle"
if grep -Fq "$old" "$bundle"; then
	exit 1
fi
