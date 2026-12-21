#!/usr/bin/env bash
# Build a test candidate, not a GitHub release.
set -euo pipefail

repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo"
expected_sdk="$(python3 -c 'import json; print(json.load(open("global.json"))["sdk"]["version"])')"
found_sdk="$(dotnet --version 2>/dev/null || true)"
if [[ "$found_sdk" != "$expected_sdk" ]]; then
    echo "Use .NET SDK $expected_sdk from global.json (found ${found_sdk:-dotnet missing})." >&2
    exit 2
fi
if [[ "$#" != 1 ]]; then
    echo "Usage: bash $0 NEW_OUTPUT_DIRECTORY (absolute path)" >&2
    exit 2
fi
output="$1"
if [[ "$output" != /* || -e "$output" ]]; then
    echo "Use a new, absolute output directory." >&2
    exit 2
fi

host=".upstream/btcpayserver"
btcpay="95bc38a49989f27b350713f3b170a581c71c7285"
daemon="dd4e10fc6dd3c60dd7f25d9ca3b0ef451b4b078c"
[[ "$(git -C "$host" rev-parse HEAD)" == "$btcpay" ]]
[[ -z "$(git status --porcelain --untracked-files=no)" ]] || {
    echo "Build from a clean committed TRI plugin checkout so candidate provenance is accurate." >&2
    exit 2
}
[[ -z "$(git -C "$host" status --porcelain --untracked-files=no)" ]]
plugin="BTCPayServer.Plugins.Triangles"
project="native/$plugin"
build="$project/bin/Release/net10.0"
packer="$host/BTCPayServer.PluginPacker"
stage="$(mktemp -d)"
trap 'rm -rf -- "$stage"' EXIT

# Keep this build serial, as in native-tests.yml.
dotnet build "$project/$plugin.csproj" -c Release -m:1 -p:CopyLocalLockFileAssemblies=true
dotnet build "$packer/BTCPayServer.PluginPacker.csproj" -c Release -m:1 -p:StaticWebAssetsEnabled=false

# Verify the actual restore graph, including the standalone Common project.
python3 - "$host" <<'PY'
import json
from pathlib import Path
import re
import sys

package = "Microsoft.AspNetCore.Mvc.NewtonsoftJson"
for project in ("BTCPayServer.Common", "BTCPayServer"):
    assets = Path(sys.argv[1]) / project / "obj" / "project.assets.json"
    libraries = json.loads(assets.read_text(encoding="utf-8"))["libraries"]
    versions = [key.split("/", 1)[1] for key in libraries
                if key.partition("/")[0].casefold() == package.casefold()]
    if len(versions) != 1 or not re.fullmatch(r"10\.0\.[0-9]+", versions[0]) or int(versions[0].split(".")[2]) < 16:
        raise SystemExit(f"{project}: expected patched {package} 10.0.16 or later in 10.0.x, got {versions}")
    print(f"{project}: verified {package} {versions[0]}")
PY

# Do not ship the host server, debug output or configuration files. Its plugin
# loader provides the host assemblies. Ship only TRI and its SQLite runtime.
files=(
    "$plugin.dll" "$plugin.deps.json"
    Triangles.InvoicePolicy.dll Microsoft.Data.Sqlite.dll
    SQLitePCLRaw.batteries_v2.dll SQLitePCLRaw.core.dll SQLitePCLRaw.provider.e_sqlite3.dll
)
for file in "${files[@]}"; do
    install -m 0644 "$build/$file" "$stage/$file"
done

shopt -s nullglob
native=( "$build"/runtimes/*/native/*e_sqlite3* )
if (( ${#native[@]} == 0 )); then
    echo "The build did not produce native SQLite runtime libraries." >&2
    exit 1
fi
for file in "${native[@]}"; do
    relative="${file#"$build/"}"
    install -D -m 0644 "$file" "$stage/$relative"
done

mkdir -- "$output"
dotnet "$packer/bin/Release/net10.0/BTCPayServer.PluginPacker.dll" "$stage" "$plugin" "$output"
package="$output/$plugin/0.2.3"
(
    cd "$package"
    sha256sum -c SHA256SUMS
)
python3 - "$package" "$stage" "$plugin" <<'PY'
import json
from pathlib import Path
import sys
import zipfile

output, stage = map(Path, sys.argv[1:3])
plugin = sys.argv[3]
metadata = json.loads((output / f"{plugin}.btcpay.json").read_text(encoding="utf-8"))
if (metadata.get("Identifier"), metadata.get("Version")) != (plugin, "0.2.3"):
    raise SystemExit(f"Unexpected plugin identity or version: {metadata!r}")
if not any(
    dependency.get("Identifier") == "BTCPayServer"
    and dependency.get("Condition") == ">=2.5.0"
    for dependency in metadata.get("Dependencies", [])
):
    raise SystemExit("Expected BTCPay Server dependency is missing.")
expected = {file.relative_to(stage).as_posix() for file in stage.rglob("*") if file.is_file()}
with zipfile.ZipFile(output / f"{plugin}.btcpay") as archive:
    files = [entry.filename for entry in archive.infolist() if not entry.is_dir()]
    if len(files) != len(expected) or set(files) != expected or archive.testzip() is not None:
        raise SystemExit("Archive contents do not match the clean staging directory.")
    for file in files:
        if archive.read(file) != (stage / file).read_bytes():
            raise SystemExit(f"Archive file differs from staged build: {file}")
PY
{
    printf 'TRI plugin commit: %s\n' "$(git rev-parse HEAD)"
    printf 'BTCPay Server 2.5.0 commit: %s\n' "$btcpay"
    printf 'Classic TRI daemon test source (not included): %s\n' "$daemon"
    printf '.NET SDK: %s\n' "$(dotnet --version)"
    printf 'CI packaging only; disposable install and upgrade testing still required.\n'
} > "$package/BUILD-INFO.txt"
