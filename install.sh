#!/bin/sh
# Installs or upgrades Nocturne:
#   curl -fsSL https://raw.githubusercontent.com/MBrassey/nocturne/main/install.sh | sh
set -eu

fail() { printf '%s\n' "$@" >&2; exit 1; }

# A computer may have no curl. Python is needed in any case, and can do it, too
get() {
	if command -v curl >/dev/null 2>&1; then curl -fsSL "$1" -o "$2"; else
		python3 -c 'import sys, urllib.request as u; open(sys.argv[2], "wb").write(u.urlopen(sys.argv[1], timeout=60).read())' "$1" "$2" 2>/dev/null
	fi || fail "The download did not work. Check the internet connection and the free disk space," "then run the same command again."
}

# Everything is in here, so that a script that was cut off while downloading does nothing.
main() {
	repo=MBrassey/nocturne
	home=${NOCTURNE_HOME:-$HOME/.local/share/nocturne}
	bin=$HOME/.local/bin
	base=${NOCTURNE_BASE:-https://github.com/$repo/releases/latest/download}

	case $(uname -s 2>/dev/null) in MINGW* | MSYS* | CYGWIN*)
		fail "Nocturne is installed with a computer that has Linux. That is needed once. Nothing was done here." \
			"After that any computer will do: it copies music onto the player as onto a USB stick, and new versions of Nocturne, too." ;;
	esac
	[ -z "${SUDO_USER:-}${PKEXEC_UID:-}" ] || fail "Please run this without sudo. It asks for your password when it needs it."
	missing=
	for p in python3 tar gzip; do
		command -v "$p" >/dev/null 2>&1 || missing="$missing $p"
	done
	[ -z "$missing" ] || fail "Missing on this computer:$missing" \
		"Install it (for example: sudo apt-get install$missing), then run the same command again."
	python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' || fail "Python 3.8 or newer is needed." \
		"On a Mac, type  xcode-select --install  to get it. Then run the same command again."

	tmp=$(mktemp -d)
	trap 'rm -rf "$tmp"' EXIT
	trap 'exit 130' HUP INT TERM
	get "$base/SHA256SUMS" "$tmp/SHA256SUMS"
	file=$(awk '$2 ~ /^nocturne-[0-9.]+\.tar\.gz$/ {print $2; exit}' "$tmp/SHA256SUMS")
	[ -n "$file" ] || fail "No release was found. Try again later."
	version=${file#nocturne-}; version=${version%.tar.gz}
	echo "Downloading Nocturne $version..."
	get "$base/$file" "$tmp/$file"
	sum=$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$tmp/$file")
	[ "$sum" = "$(awk -v f="$file" '$2 == f {print $1}' "$tmp/SHA256SUMS")" ] ||
		fail "The download is damaged. Run the same command again."
	tar -xzf "$tmp/$file" -C "$tmp" || fail "The download could not be unpacked. Check the free disk space, then run the same command again."
	NOCTURNE_HOME=$home python3 "$tmp/nocturne-$version/tools/nocturne.py" --unpack "$tmp/$file" "$version"

	mkdir -p "$bin"
	quoted=$(printf '%s' "$home" | sed "s/'/'\\\\''/g")
	printf "#!/bin/sh\nNOCTURNE_HOME='%s'; export NOCTURNE_HOME\nexec python3 \"\$NOCTURNE_HOME/current/tools/nocturne.py\" \"\$@\"\n" \
		"$quoted" > "$bin/nocturne.new"
	chmod +x "$bin/nocturne.new"
	mv -f "$bin/nocturne.new" "$bin/nocturne"

	"$bin/nocturne" setup # its last line says what comes next
}

main
