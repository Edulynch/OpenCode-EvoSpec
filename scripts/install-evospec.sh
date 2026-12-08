#!/bin/sh
set -eu
umask 077
export LC_ALL=C
unset ZIPINFO ZIPINFOOPT UNZIP UNZIPOPT

fail() { printf 'EvoSpec install: %s\n' "$*" >&2; exit 1; }
fetch() {
    curl -q --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-time 300 "$@"
}
stable='^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'

[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || fail 'Supported platform: Linux x86_64.'
[ "$#" -le 1 ] || fail 'Usage: sh install-evospec.sh [vX.Y.Z]'
for tool in curl jq unzip sha256sum; do
    command -v "$tool" >/dev/null 2>&1 || fail "Required system tool not found: $tool"
done
route=latest
if [ "$#" -eq 1 ]; then
    printf '%s' "$1" | grep -Eq "$stable" && [ "$(printf '%s' "$1" | wc -l)" -eq 0 ] ||
        fail 'Expected a stable version of the form vX.Y.Z.'
    route=tags/$1
fi

repo=Edulynch/OpenCode-EvoSpec
release=$(fetch --header 'Accept: application/vnd.github+json' "https://api.github.com/repos/$repo/releases/$route") ||
    fail 'Unable to read release metadata.'
tag=$(printf '%s' "$release" | jq -ers --arg stable "$stable" '
    select(length == 1) | .[0]
    | select(.draft == false and .prerelease == false and (.assets | type == "array"))
    | .tag_name | strings | select(test($stable) and (contains("\n") | not))
') || fail 'Expected one published stable EvoSpec release.'
[ "$#" -eq 0 ] || [ "$tag" = "$1" ] || fail 'Release tag does not match the requested version.'

zip_name=evospec-${tag#v}-linux-x86_64.zip
windows_zip=evospec-${tag#v}-windows-x86_64.zip
base=https://github.com/$repo/releases/download/$tag
for name in "$zip_name" "$windows_zip" install-evospec.ps1 install-evospec.sh SHA256SUMS; do
    printf '%s' "$release" | jq -e --arg name "$name" --arg url "$base/$name" '
        .assets | select(length == 5) | [.[] | select(.name == $name)]
        | length == 1 and .[0].state == "uploaded" and .[0].browser_download_url == $url
    ' >/dev/null || fail "Missing, ambiguous or unexpected release asset: $name"
done

is_owned_directory() {
    [ ! -L "$1" ] && [ -d "$1" ] &&
        [ "$(stat -c '%u' -- "$1")" = "$(id -u)" ] &&
        permissions=$(stat -c '%a' -- "$1") &&
        [ $((0$permissions & 022)) -eq 0 ]
}
home=$(cd -P "${HOME:?HOME must name your home directory}" && pwd -P) || exit 1
[ "$home" = "$HOME" ] && [ "$home" != / ] || fail 'Expected an absolute, unlinked home directory.'
is_owned_directory "$home" || fail "Unsafe install directory: $home"
versions=$home
for part in .local share evospec versions; do
    versions=$versions/$part
    if [ ! -e "$versions" ] && [ ! -L "$versions" ]; then
        mkdir -- "$versions" || [ -d "$versions" ]
    fi
    is_owned_directory "$versions" || fail "Unsafe install directory: $versions"
done
bin=$home/.local/bin
[ -e "$bin" ] || [ -L "$bin" ] || mkdir -- "$bin"
is_owned_directory "$bin" || fail "Unsafe command directory: $bin"
link=$bin/evospec
product=${versions%/versions}
reference=$product/current
public_target=$reference/evospec
lock=$product/.install-lock
mkdir -- "$lock" || fail 'Another installation is active or its lock is occupied.'
stage=
activation=
trap 'if [ -n "$stage" ]; then rm -rf -- "$stage"; fi; if [ -n "$activation" ]; then rm -rf -- "$activation"; fi; rmdir -- "$lock"' 0
trap 'exit 1' HUP INT TERM

check_runtime() {
    bundle=$1
    is_owned_directory "$bundle" && is_owned_directory "$bundle/_internal" ||
        fail "Unsafe native runtime directory: $bundle"
    marker=$bundle/_internal/.project-version
    [ -f "$marker" ] && [ ! -L "$marker" ] && printf '%s' "$2" | cmp -s - "$marker" ||
        fail 'Native archive version disagrees with release tag.'
    for name in evospec evospec-agent evospec-agent-protocol; do
        [ ! -L "$bundle/$name" ] && [ -f "$bundle/$name" ] && [ -x "$bundle/$name" ] ||
            fail "Missing or unsafe executable: $name"
    done
}

current_command=$(command -v evospec || :)
[ -z "$current_command" ] || [ "$current_command" = "$link" ] ||
    fail 'This shell already resolves another evospec command.'
previous=
registered=
if [ -L "$link" ]; then
    [ "$(readlink -- "$link")" = "$public_target" ] ||
        fail 'Refusing to replace a foreign evospec command.'
    registered=yes
elif [ -e "$link" ]; then
    fail 'Refusing to replace a foreign evospec command.'
fi
if [ -L "$reference" ]; then
    [ "$(stat -c '%u' -- "$reference")" = "$(id -u)" ] || fail 'Unowned active runtime reference.'
    previous=$(readlink -- "$reference")
    current=${previous#"$versions"/}
    current=${current%/evospec}
    if [ "$previous" != "$versions/$current/evospec" ] ||
       ! printf '%s' "$current" | grep -Eq "$stable" ||
       [ "$(printf '%s' "$current" | wc -l)" -ne 0 ]; then
        fail 'Unsafe active runtime reference.'
    fi
    is_owned_directory "$versions/$current" || fail 'Unsafe active version directory.'
    check_runtime "$versions/$current/evospec" "$current"
    if [ "$tag" = "$current" ] && [ -n "$registered" ]; then
        printf 'EvoSpec %s is already current.\n' "$tag"
        exit 0
    fi
    [ "$(printf '%s\n' "$tag" "$current" | sort -V | tail -n 1)" = "$tag" ] ||
        fail "Refusing to downgrade from $current to $tag."
elif [ -e "$reference" ] || [ -n "$registered" ]; then
    fail 'Unsafe or missing active runtime reference.'
fi
destination=$versions/$tag
if [ -e "$destination" ] || [ -L "$destination" ]; then
    is_owned_directory "$destination" || fail "Refusing to overwrite existing destination: $destination"
fi
stage=$(mktemp -d "$versions/.stage-XXXXXXXX")

fetch --output "$stage/SHA256SUMS" "$base/SHA256SUMS"
digest=$(awk -v name="$zip_name" -v other="$windows_zip" '
    { sub(/\r$/, "") }
    length($1) != 64 || $1 !~ /^[0-9a-fA-F]+$/ || substr($0, 65) !~ /^  [A-Za-z0-9._-]+$/ { bad = 1 }
    { if (seen[$2]++) bad = 1 }
    $2 == name { digest = tolower($1) }
    END {
        if (bad || NR != 4 || !seen[name] || !seen[other] ||
            !seen["install-evospec.sh"] || !seen["install-evospec.ps1"]) exit 1
        print digest
    }
' "$stage/SHA256SUMS") || fail "Malformed, missing or ambiguous SHA256SUMS record: $zip_name"
zip=$stage/$zip_name
fetch --output "$zip" "$base/$zip_name"
(cd "$stage" && printf '%s  %s\n' "$digest" "$zip_name" | sha256sum --check --status) || fail 'SHA-256 mismatch.'

# Native release ZIPs contain only regular files, with implicit directories.
unzip -Z -sT --h-t "$zip" > "$stage/members" || fail 'Unable to list native archive.'
awk '
    ($1 != "-rw-r--r--" && $1 != "-rwxr-xr-x") || $3 != "unx" ||
        $5 !~ /^[bt]-$/ || NF != 8 { bad = 1; next }
    {
        name = $8
        print name
        if (name ~ /^evospec\/evospec(-agent(-protocol)?)?$/) {
            if ($1 != "-rwxr-xr-x") bad = 1
            launchers++
        } else if (name !~ /^evospec\/_internal\//) bad = 1
        if (files[name]++) bad = 1
        n = split(name, parts, "/")
        prefix = ""
        for (i = 1; i <= n; i++) {
            part = parts[i]
            if (part !~ /^[A-Za-z0-9._-]+$/ || part ~ /\.$/ ||
                tolower(part) ~ /^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)/) bad = 1
            if (i > 1) { parents[tolower(prefix)] = 1; prefix = prefix "/" }
            prefix = prefix part
            key = tolower(prefix)
            if (key in spelling && spelling[key] != prefix) bad = 1
            spelling[key] = prefix
        }
    }
    END {
        for (name in files) if (tolower(name) in parents) bad = 1
        if (bad || launchers != 3 || !files["evospec/_internal/LICENSE"] ||
            !files["evospec/_internal/.project-version"] || !files["evospec/_internal/install-evospec.sh"] ||
            !files["evospec/_internal/install-evospec.ps1"]) exit 1
    }
' "$stage/members" > "$stage/validated" || fail 'Unsafe, incomplete or conflicting native archive layout.'
unzip -Z -1 "$zip" > "$stage/paths" && cmp -s "$stage/paths" "$stage/validated" ||
    fail 'Unsafe or ambiguous native archive paths.'
(umask 022; unzip -qn "$zip" -d "$stage/payload") || fail 'Unable to extract native archive safely.'
check_runtime "$stage/payload/evospec" "$tag"
installer=$bundle/_internal/install-evospec.sh
record=$bundle/_internal/.installer-sha256
[ ! -e "$record" ] && [ ! -L "$record" ] || fail 'Unexpected installer checksum in the native archive.'
installer_digest=$(sha256sum -- "$installer")
printf '%s' "${installer_digest%% *}" > "$record"
executable=$destination/evospec/evospec
reported=$(cd "$bundle" && ./evospec --version) && [ "$reported" = "${tag#v}" ] ||
    fail 'Native archive executable did not report the selected version.'

is_owned_directory "$bin" || fail "Unsafe command directory: $bin"
if [ -n "$registered" ]; then
    [ -L "$link" ] && [ "$(readlink -- "$link")" = "$public_target" ] ||
        fail 'Active command changed during installation.'
elif [ -e "$link" ] || [ -L "$link" ]; then
    fail 'The stable command is already occupied.'
fi
if [ -e "$destination" ] || [ -L "$destination" ]; then
    is_owned_directory "$destination" || fail "Refusing to overwrite existing destination: $destination"
    unsafe=$(find "$destination" \( ! -uid "$(id -u)" -o -perm /7022 -o \
        \( ! -type d -a ! -type f \) -o \( -type f -links +1 \) \) -print -quit)
    [ -z "$unsafe" ] && diff -qr --no-dereference -- "$stage/payload" "$destination" >/dev/null ||
        fail "Existing destination does not match the verified candidate: $destination"
    check_runtime "$destination/evospec" "$tag"
else
    mv -nT -- "$stage/payload" "$destination"
    [ ! -d "$stage/payload" ] || fail "Refusing to overwrite existing destination: $destination"
fi
if [ -n "$previous" ]; then
    [ -L "$reference" ] && [ "$(readlink -- "$reference")" = "$previous" ] ||
        fail 'Active runtime reference changed during installation.'
    activation=$(mktemp -d "$product/.evospec-activate-XXXXXXXX")
    ln -sT -- "$destination/evospec" "$activation/current"
    mv -fT -- "$activation/current" "$reference" || fail 'Could not atomically switch the active runtime.'
else
    ln -sT -- "$destination/evospec" "$reference" || fail 'The active runtime reference is occupied.'
fi
if [ -z "$registered" ]; then
    ln -sT -- "$public_target" "$link" || fail 'The stable command is already occupied.'
fi
printf 'Installed EvoSpec %s in %s/evospec\n' "$tag" "$destination"
printf 'Registered command: %s\n' "$link"
if [ "$(command -v evospec || :)" = "$link" ]; then
    printf '%s\n' 'Run evospec --version in this shell.'
else
    printf '%s\n' 'Open a new login shell with ~/.local/bin on PATH and run evospec --version.'
fi
printf 'Full-path fallback: "%s"\n' "$executable"
