"""Offline fixtures only. No actual BTCPay binaries or network required."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
import zipfile

module = runpy.run_path(str(Path(__file__).with_name("verify-builder.py")))
verify, plugin = module["verify"], module["plugin"]


class WorkerOutput(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.stage = self.root / "publish"
        out = self.root / "out"
        out.mkdir()
        self.archive = out / f"{plugin}.btcpay"
        self.manifest = out / f"{plugin}.btcpay.json"
        self.manifest.write_text(json.dumps({
            "Identifier": plugin, "Version": "0.2.2",
            "Dependencies": [{"Identifier": "BTCPayServer", "Condition": ">=2.5.0"}]
        }))
        for name in ("BTCPayServer", "BTCPayServer.Common"):
            (self.root / f"{name}.json").write_text(json.dumps({
                "libraries": {"Microsoft.AspNetCore.Mvc.NewtonsoftJson/10.0.16": {}}
            }))
        with zipfile.ZipFile(self.archive, "w") as package:
            for name in sorted(module["required"] | {"runtimes/win-x64/native/e_sqlite3.dll"}):
                path = self.stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"fixture")
                package.write(path, name)

    def test_valid(self):
        with redirect_stdout(io.StringIO()):
            verify(self.root)

    def test_missing_policy(self):
        (self.stage / "Triangles.InvoicePolicy.dll").unlink()
        self.assertRaises(ValueError, verify, self.root)

    def test_host_leak(self):
        (self.stage / "BTCPayServer.dll").write_bytes(b"host")
        self.assertRaises(ValueError, verify, self.root)

    def test_changed_bytes(self):
        (self.stage / "Triangles.InvoicePolicy.dll").write_bytes(b"changed")
        self.assertRaises(ValueError, verify, self.root)

    def test_extra_entry(self):
        with zipfile.ZipFile(self.archive, "a") as package:
            package.writestr("../unexpected", b"x")
        self.assertRaises(ValueError, verify, self.root)

    def test_wrong_version(self):
        self.manifest.write_text(self.manifest.read_text().replace("0.2.2", "0.2.0"))
        self.assertRaises(ValueError, verify, self.root)

    def test_missing_manifest(self):
        self.manifest.unlink()
        self.assertRaises(ValueError, verify, self.root)

    def test_wrong_common(self):
        (self.root / "BTCPayServer.Common.json").write_text('{"libraries":{}}')
        self.assertRaises(ValueError, verify, self.root)


if __name__ == "__main__":
    unittest.main()
