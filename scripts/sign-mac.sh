#!/bin/sh
# Signs the Mac app with a certificate made on this computer, so macOS keeps its permissions after an update.
# The certificate lives in its own keychain outside the repository. It is for this computer only, not for distribution.
set -e
APP="$1"; DIR="$HOME/.cy3er-signing"; KC="$DIR/signing.keychain-db"; NAME="CY3ER CAT Local"
if [ ! -f "$KC" ]; then
  mkdir -p "$DIR"; chmod 700 "$DIR"; umask 077
  /usr/bin/openssl rand -hex 24 > "$DIR/password"; PASS=$(cat "$DIR/password")
  printf '[req]\ndistinguished_name=d\nx509_extensions=e\nprompt=no\n[d]\nCN=%s\n[e]\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=critical,codeSigning\nbasicConstraints=critical,CA:false\n' "$NAME" > "$DIR/c.cnf"
  /usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -config "$DIR/c.cnf" -keyout "$DIR/k.pem" -out "$DIR/c.pem" 2>/dev/null
  /usr/bin/openssl pkcs12 -export -inkey "$DIR/k.pem" -in "$DIR/c.pem" -name "$NAME" -out "$DIR/c.p12" -passout "pass:$PASS"
  security create-keychain -p "$PASS" "$KC"
  security set-keychain-settings "$KC"
  security unlock-keychain -p "$PASS" "$KC"
  security import "$DIR/c.p12" -k "$KC" -P "$PASS" -T /usr/bin/codesign >/dev/null
  security set-key-partition-list -S apple-tool:,apple: -s -k "$PASS" "$KC" >/dev/null 2>&1
  rm -f "$DIR/k.pem" "$DIR/c.p12" "$DIR/c.cnf"
fi
security unlock-keychain -p "$(cat "$DIR/password")" "$KC"
# codesign only looks in listed keychains; put the list back afterwards.
OLD=$(security list-keychains -d user | sed 's/^ *//' | tr '\n' ' ')
eval "security list-keychains -d user -s $OLD \"$KC\""
trap 'eval "security list-keychains -d user -s $OLD"' EXIT
ID=$(security find-identity -p codesigning "$KC" | awk '/CY3ER CAT Local/{print $2; exit}')
codesign --force --deep --keychain "$KC" -s "$ID" "$APP/Contents/Resources/backend/cy3er-backend"
codesign --force --deep --keychain "$KC" -s "$ID" --entitlements "$(dirname "$0")/../desktop/src-tauri/Entitlements.plist" "$APP"
codesign --verify --deep --strict "$APP"
