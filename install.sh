#!/bin/sh
# Installs or upgrades Nocturne:
#   curl -fsSL https://raw.githubusercontent.com/MBrassey/nocturne/main/install.sh | sh
set -eu
repo=MBrassey/nocturne
home=${NOCTURNE_HOME:-$HOME/.local/share/nocturne}
bin=$HOME/.local/bin

need() { command -v "$1" >/dev/null 2>&1 || { echo "Please install $1 first." >&2; exit 1; }; }
need python3; need curl; need tar

base=${NOCTURNE_BASE:-https://github.com/$repo/releases/latest/download}
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
curl -fsSL "$base/SHA256SUMS" -o "$tmp/SHA256SUMS"
file=$(awk '$2 ~ /^nocturne-[0-9.]+\.tar\.gz$/ {print $2; exit}' "$tmp/SHA256SUMS")
[ -n "$file" ] || { echo "No release found." >&2; exit 1; }
version=${file#nocturne-}; version=${version%.tar.gz}
echo "Downloading Nocturne $version..."
curl -fsSL "$base/$file" -o "$tmp/$file"
sum=$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$tmp/$file")
[ "$sum" = "$(awk -v f="$file" '$2 == f {print $1}' "$tmp/SHA256SUMS")" ] || { echo "The download is damaged. Try again." >&2; exit 1; }
tar -xzf "$tmp/$file" -C "$tmp"
NOCTURNE_HOME=$home python3 "$tmp/nocturne-$version/tools/nocturne.py" --unpack "$tmp/$file" "$version"

mkdir -p "$bin"
printf '#!/bin/sh\nexec python3 "%s/current/tools/nocturne.py" "$@"\n' "$home" > "$bin/nocturne"
chmod +x "$bin/nocturne"
python3 -c 'import ctypes.util,sys; sys.exit(not ctypes.util.find_library("usb-1.0"))' ||
	echo "One more thing: install libusb (Debian/Ubuntu: libusb-1.0-0, Fedora: libusb1, Arch: libusb, macOS: brew install libusb)."
"$bin/nocturne" setup || true
echo
echo "Done. Plug in the player and run:  nocturne start"
case ":$PATH:" in *":$bin:"*) ;; *) echo "(If that is not found, run:  $bin/nocturne start)";; esac
