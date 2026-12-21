"""Check a disposable worker's output without extracting the archive."""
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

plugin = "BTCPayServer.Plugins.Triangles"
required = {
    'BTCPayServer.Plugins.Triangles.dll',
    'BTCPayServer.Plugins.Triangles.deps.json',
    'Triangles.InvoicePolicy.dll',
    'Microsoft.Data.Sqlite.dll',
    'SQLitePCLRaw.batteries_v2.dll',
    'SQLitePCLRaw.core.dll',
    'SQLitePCLRaw.provider.e_sqlite3.dll',
    'runtimes/linux-x64/native/libe_sqlite3.so',
}
sqlite = re.compile(r'runtimes/[a-z0-9]+(?:[.-][a-z0-9]+)*/native/(lib)?e_sqlite3\.(dll|so|dylib)')


def verify(root):
    for project in ("BTCPayServer.Common", "BTCPayServer"):
        libraries = json.loads((root / f"{project}.json").read_bytes())["libraries"]
        versions = [key.split("/", 1)[1] for key in libraries
                    if key.startswith("Microsoft.AspNetCore.Mvc.NewtonsoftJson/")]
        if versions != ["10.0.16"]:
            raise ValueError(f"{project}: unexpected MVC version {versions}")

    stage = root / "publish"
    out = root / "out"
    for directory in (stage, out):
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("Missing or linked worker directory")
        for path in directory.rglob("*"):
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ValueError("Unexpected worker file type")

    files = {p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file()}
    extra = {p for p in files - required if not sqlite.fullmatch(p)}
    if extra or required - files:
        raise ValueError(f"Missing {sorted(required - files)}, unexpected {sorted(extra)}")
    if any((stage / name).stat().st_size == 0 for name in files):
        raise ValueError("Empty publish file")

    archive = out / f"{plugin}.btcpay"
    manifest = out / f"{plugin}.btcpay.json"
    if set(out.iterdir()) != {archive, manifest}:
        raise ValueError("Expected one TRI archive and its manifest")
    if not 0 < archive.stat().st_size <= 256 * 1024**2 or not 0 < manifest.stat().st_size <= 1024**2:
        raise ValueError("Invalid worker output size")
    metadata = json.loads(manifest.read_bytes())
    if (metadata["Identifier"], metadata["Version"]) != (plugin, "0.2.3"):
        raise ValueError("Unexpected TRI identity or version")
    if not any(d["Identifier"] == "BTCPayServer" and d["Condition"] == ">=2.5.0"
               for d in metadata["Dependencies"]):
        raise ValueError("Missing host dependency")

    with zipfile.ZipFile(archive) as package:
        names = package.namelist()
        if len(names) != len(files) or set(names) != files:
            raise ValueError("Archive entries differ from published files")
        for entry in package.infolist():
            path = stage / entry.filename
            if entry.file_size != path.stat().st_size or package.read(entry) != path.read_bytes():
                raise ValueError(f"Archive mismatch: {entry.filename}")
    print(f"Verified {len(files)} files in local worker output")
    for path in (archive, manifest):
        print(hashlib.sha256(path.read_bytes()).hexdigest(), path.name)


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
