#!/usr/bin/env bash
# Exact newer published Builder artifact. No arbitrary server or mutable selector.
set -Eeuo pipefail
[[ $# == 4 ]] || exit 2
build=$1 version=$2 sha=$3 output=$4
[[ "$build" =~ ^[0-9]{1,9}$ && "$build" != 0 && "$version" =~ ^0\.2\.[0-9]{1,4}$ && "$sha" =~ ^[0-9a-f]{64}$ ]] || {
    echo "Require numeric Builder build, new 0.2.x version and exact SHA256." >&2; exit 2; }
(( 10#${version##*.} > 2 )) || { echo "The old published 0.2.2 is a distinct regression baseline." >&2; exit 2; }
[[ "$sha" != 5ba9073710e17eae3d5ea9daa4aa9bbe7389b60175f17d7efcc004a8b8f293c6 && "$sha" != "$(printf '0%.0s' {1..64})" ]] || exit 2
id=BTCPayServer.Plugins.Triangles
curl -fsSL --retry 3 --max-filesize 268435456 -o "$output" "https://btcpaypluginbuilder.blob.core.windows.net/artifacts/cryptographic-triangles/$build/$id.btcpay"
printf '%s  %s\n' "$sha" "$output" | sha256sum -c -
python3 - "$output" "$(dirname "$0")/../scripts/verify-builder.py" <<'PY'
import runpy, stat, sys, zipfile
from pathlib import Path
path = Path(sys.argv[1])
verifier = runpy.run_path(sys.argv[2])
required, sqlite = verifier["required"], verifier["sqlite"]
if path.stat().st_size > 256 * 1024**2:
    raise ValueError("Oversize archive")
with zipfile.ZipFile(path) as z:
    entries = z.infolist()
    names = {e.filename for e in entries}
    if len(entries) != len(names) or not required <= names or any(not sqlite.fullmatch(n) for n in names - required):
        raise ValueError("Published archive does not match reviewed plugin allowlist")
    if any(e.is_dir() or stat.S_IFMT(e.external_attr >> 16) not in (0, stat.S_IFREG) or not e.file_size for e in entries) or sum(e.file_size for e in entries) > 256 * 1024**2:
        raise ValueError("Invalid archive entry sizes")
    if z.testzip() is not None:
        raise ValueError("Corrupt archive")
PY
