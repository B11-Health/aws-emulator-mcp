#!/usr/bin/env bash
set -euo pipefail
# No system installs. Exact version only. Fresh private keyring; verify pin before extraction.
[[ $# == 2 && $1 =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo 'Usage: fetch_verified.sh VERSION NEW_OUTPUT_DIR' >&2; exit 2; }
version=$1; dest=$2; [[ ! -e $dest ]] || { echo 'Refusing existing output directory' >&2; exit 2; }; mkdir -p "$dest"; dest=$(realpath "$dest"); chmod 700 "$dest"; mkdir -m 700 "$dest/keyring"
case $(uname -m) in x86_64) arch=amd64;; aarch64) arch=arm64;; *) exit 2;; esac
url="https://downloads.aws.com/aws-emulator/packages/aws-emulator/LTS/aws-emulator_${version}-1_${arch}.deb"
fpr=98BCF336A3BE53B734E967C52E5BF49BD940F624
for item in package signature key; do case $item in package) src=$url; out=engine.deb;; signature) src=$url.sig; out=engine.deb.sig;; key) src=https://downloads.aws.com/keys/gpg/current.asc; out=publisher.asc;; esac; curl --proto '=https' --proto-redir '=https' -fLsS --max-time 240 --connect-timeout 15 "$src" -o "$dest/$out"; done
# Some container environments cannot launch gpg-agent; the public key can still be imported.
gpg --homedir "$dest/keyring" --batch --no-autostart --import "$dest/publisher.asc" 2>"$dest/import.log" || true
gpg --homedir "$dest/keyring" --batch --no-autostart --with-colons --fingerprint | grep -F "fpr:::::::::$fpr:"
gpg --homedir "$dest/keyring" --batch --no-autostart --status-fd 1 --verify "$dest/engine.deb.sig" "$dest/engine.deb" > "$dest/signature.txt"
grep -q "^\[GNUPG:\] VALIDSIG $fpr " "$dest/signature.txt"
[[ $(dpkg-deb -f "$dest/engine.deb" Version) == "$version-1" ]]
sha256sum "$dest/engine.deb" > "$dest/package-sha256.txt"
dpkg-deb -x "$dest/engine.deb" "$dest/unpacked"
bin=$(find "$dest/unpacked" -type f -name aws-emulator -print -quit); [[ -n $bin ]]; sha256sum "$bin" > "$dest/binary-sha256.txt"
"$bin" -v > "$dest/version.txt"; grep -qx "Version: $version" "$dest/version.txt"; printf '%s\n' "$bin" > "$dest/binary.path"; cat "$dest/version.txt"
