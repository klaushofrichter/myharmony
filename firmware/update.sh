#!/usr/bin/env bash
# Updates an IR device over Wi-Fi: update.sh t-embed|atoms3-lite http://<address>
set -euo pipefail
[ $# = 2 ] || { echo "usage: update.sh t-embed|atoms3-lite http://<address>" >&2; exit 2; }
here="$(cd "$(dirname "$0")" && pwd)"
url="${2%/}/update"
token_file="${MYHARMONY_IR_TOKEN_FILE:-$HOME/.config/myharmony/ir-token}"
[ -r "$token_file" ] || { echo "cannot read $token_file" >&2; exit 1; }

send() {  # the token comes from a pipe: it is in no argument list and no file
  curl --silent --show-error -H @<(printf 'Authorization: Bearer %s\n' "$(cat "$token_file")") \
    -H "Content-Type: application/octet-stream" "$@" "$url"
}

# An empty request first: a refusal in the middle of an upload would only say "reset".
case "$(send --max-time 10 --output /dev/null --write-out '%{http_code}' --data '' || true)" in
  400) ;;  # right token, nothing to install
  401) echo "The device refused the token in $token_file." >&2; exit 1 ;;
  *) echo "No IR device answers at $2." >&2; exit 1 ;;
esac
"$here/build.sh" "$1"
echo "Sending ..."
send --fail-with-body --max-time 120 --data-binary "@$here/build/$1/myharmony.ino.bin"
echo
echo "The device restarts. If it can't join the Wi-Fi within a minute, it goes back to the old version."
