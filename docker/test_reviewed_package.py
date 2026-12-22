"""Exercise the reviewed Builder downloader with synthetic ZIPs and no network."""
import hashlib
import os
from pathlib import Path
import runpy
import stat
import subprocess
from tempfile import TemporaryDirectory
import unittest
import warnings
import zipfile

ROOT = Path(__file__).resolve().parent.parent
REQUIRED = runpy.run_path(str(ROOT / "scripts/verify-builder.py"))["required"]
SCRIPT = ROOT / "docker/download-reviewed-builder-package.sh"
OLD_SHA = "5ba9073710e17eae3d5ea9daa4aa9bbe7389b60175f17d7efcc004a8b8f293c6"


class ReviewedPackageTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.archive = self.root / "source.btcpay"
        self.output = self.root / "result.btcpay"
        self.marker = self.root / "curl-called"
        stub = self.root / "curl"
        stub.write_text(
            "#!/bin/sh\nset -eu\n"
            '[ "$#" = 8 ] && [ "$6" = -o ]\n'
            '[ "$8" = "https://btcpaypluginbuilder.blob.core.windows.net/artifacts/cryptographic-triangles/3/BTCPayServer.Plugins.Triangles.btcpay" ]\n'
            'touch "$CURL_MARKER"\ncp -- "$FIXTURE_ARCHIVE" "$7"\n'
        )
        stub.chmod(0o700)
        self.env = {
            **os.environ,
            "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
            "FIXTURE_ARCHIVE": str(self.archive),
            "CURL_MARKER": str(self.marker),
        }

    def package(self, omit=None, extra=None, empty=None):
        with zipfile.ZipFile(self.archive, "w") as archive:
            for name in sorted(REQUIRED):
                if name != omit:
                    archive.writestr(name, b"" if name == empty else b"synthetic")
            if extra is not None:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)  # duplicate test only
                    archive.writestr(extra, b"synthetic")
        return hashlib.sha256(self.archive.read_bytes()).hexdigest()

    def invoke(self, sha, build="3", version="0.2.3"):
        self.marker.unlink(missing_ok=True)
        return subprocess.run(
            ["bash", str(SCRIPT), build, version, sha, str(self.output)],
            env=self.env, capture_output=True, timeout=15, check=False,
        )

    def test_exact_archive_and_safe_rid(self):
        sha = self.package(extra="runtimes/linux-musl-arm64/native/libe_sqlite3.so")
        result = self.invoke(sha)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.output.read_bytes(), self.archive.read_bytes())

    def test_invalid_selector_fails_before_download(self):
        sha = self.package()
        for build, version, digest in (
            ("0", "0.2.3", sha), ("../3", "0.2.3", sha), ("3", "0.2.2", sha),
            ("3", "0.2.3", OLD_SHA), ("3", "0.2.3", "0" * 64),
            ("3", "0.2.3", "bad"), ("3", "0.2.3x", sha),
        ):
            with self.subTest(build=build, version=version, digest=digest[:8]):
                self.assertNotEqual(self.invoke(digest, build, version).returncode, 0)
                self.assertFalse(self.marker.exists())

    def test_wrong_hash(self):
        self.package()
        self.assertNotEqual(self.invoke("a" * 64).returncode, 0)
        self.assertTrue(self.marker.exists())

    def test_missing_and_empty_entries(self):
        self.assertNotEqual(self.invoke(self.package(omit="Triangles.InvoicePolicy.dll")).returncode, 0)
        self.assertNotEqual(self.invoke(self.package(empty="Triangles.InvoicePolicy.dll")).returncode, 0)

    def test_rid_traversal_and_unexpected_entries(self):
        for entry in (
            "../escape.dll", "runtimes/../native/libe_sqlite3.so",
            "runtimes/./native/libe_sqlite3.so", "runtimes/..\\..\\evil/native/libe_sqlite3.so",
            "BTCPayServer.dll",
        ):
            with self.subTest(entry=entry):
                self.assertNotEqual(self.invoke(self.package(extra=entry)).returncode, 0)

    def test_duplicate(self):
        self.assertNotEqual(self.invoke(self.package(extra="Triangles.InvoicePolicy.dll")).returncode, 0)

    def test_nonregular_entry(self):
        for kind in (stat.S_IFLNK, stat.S_IFIFO):
            entry = zipfile.ZipInfo("runtimes/linux-arm64/native/libe_sqlite3.so")
            entry.create_system = 3
            entry.external_attr = (kind | 0o644) << 16
            with self.subTest(kind=kind):
                self.assertNotEqual(self.invoke(self.package(extra=entry)).returncode, 0)


if __name__ == "__main__":
    unittest.main()
