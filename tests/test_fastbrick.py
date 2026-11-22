#!/usr/bin/env python3
"""Regression tests for fastbrick_mac.py.

No real device and no real payload are needed: a harmless fixture image is
registered in KNOWN_IMAGES and tests/fake_fastboot.py emulates the device's
bootloader over TCP (crown, checkers and cronos). Run with:
python3 -m unittest discover -s tests -v
"""
import contextlib
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import fastbrick_mac as app  # noqa: E402

FAKE = os.path.join(ROOT, "tests", "fake_fastboot.py")


class FakeDeviceTest(unittest.TestCase):
    """End-to-end runs against the emulated bootloader."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.mkdir(os.path.join(self.tmp.name, "bin"))
        self.payload = b"test fixture - not the real fastbrick.img" * 2
        with open(os.path.join(self.tmp.name, "bin", "fastbrick.img"), "wb") as f:
            f.write(self.payload)
        self.digest = hashlib.sha256(self.payload).hexdigest()
        app.KNOWN_IMAGES[self.digest] = "test fixture"
        self.proc = None

    def tearDown(self):
        if self.proc is not None and self.proc.stdout is not None:
            self.proc.stdout.close()
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        app.KNOWN_IMAGES.pop(self.digest, None)
        self.tmp.cleanup()

    @staticmethod
    def _free_port():
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def _run(self, mode, extra=(), product=None, lk=None):
        port = self._free_port()
        log = os.path.join(self.tmp.name, mode + ".json")
        # Small max-download-size so the fixture counts as oversized; preflight
        # refuses payloads that are not larger than this.
        cmd = [sys.executable, FAKE, str(port), log, mode, "0x10"]
        if product:
            cmd.append("127.0.0.1")  # bind-host (5th arg) must be set first
            cmd.append(product)
            if lk:
                cmd.append(lk)
        self.proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        original = sys.argv
        sys.argv = ["fastbrick_mac.py", "--amonet", self.tmp.name,
                    "--tcp", "127.0.0.1:%d" % port, "--yes", "-v"] + list(extra)
        try:
            with contextlib.redirect_stdout(io.StringIO()) as output:
                app.main()
        finally:
            sys.argv = original
        for _ in range(50):
            if os.path.exists(log):
                break
            time.sleep(0.1)
        with open(log) as f:
            return json.load(f), output.getvalue()

    def test_dry_run_sends_nothing(self):
        events, printed = self._run("crown", extra=("--dry-run",))
        commands = [e["cmd"] for e in events if "cmd" in e]
        self.assertFalse([c for c in commands if c.startswith("download:")])
        self.assertNotIn("flash:brick", commands)
        self.assertIn("Dry run complete", printed)

    def test_hang_mode(self):
        """Silence after the oversized download is reported as triggered."""
        events, printed = self._run("hang")
        commands = [e["cmd"] for e in events if "cmd" in e]
        self.assertEqual(commands[:6], [
            "getvar:product", "getvar:unlock_status", "getvar:lk_build_desc",
            "getvar:max-download-size", "getvar:slot-count", "getvar:slot-suffixes",
        ])
        self.assertIn("download:%08x" % len(self.payload), commands)
        download = next(e for e in events if "size" in e)
        self.assertEqual(download["size"], len(self.payload))
        self.assertEqual(download["sha256"], self.digest)
        self.assertIn("Exploit most likely successful", printed)

    def test_crown_mode(self):
        """FAIL on flash:brick is expected; the device drop is the trigger."""
        events, printed = self._run("crown")
        commands = [e["cmd"] for e in events if "cmd" in e]
        self.assertIn("flash:brick", commands)
        self.assertEqual(commands.count("download:%08x" % len(self.payload)), 1)
        self.assertTrue(any(e.get("event", "").startswith("device dropped") for e in events))
        self.assertIn("Exploit most likely successful", printed)
        self.assertNotIn("retrying in 2s", printed)

    def test_checkers_mode(self):
        """checkers (Echo Show 5 gen 1) runs the same sequence end to end."""
        events, printed = self._run("crown", product="CHECKERS")
        commands = [e["cmd"] for e in events if "cmd" in e]
        self.assertIn("Product: CHECKERS", printed)
        self.assertIn("Device: Echo Show 5 1st gen (2019)", printed)
        self.assertIn("flash:brick", commands)
        self.assertEqual(commands.count("download:%08x" % len(self.payload)), 1)
        self.assertIn("Exploit most likely successful", printed)

    def test_checkers_2024_lk_uses_mapped_image(self):
        """A checkers unit with the July 2024 LK build gets its own payload."""
        self.dated = b"checkers 2024-07-09 fixture - not the real image" * 2
        with open(os.path.join(self.tmp.name, "bin", "fastbrick-20240709.img"), "wb") as f:
            f.write(self.dated)
        dated_digest = hashlib.sha256(self.dated).hexdigest()
        app.KNOWN_IMAGES[dated_digest] = "test fixture (2024 lk)"
        try:
            events, printed = self._run(
                "crown", product="CHECKERS", lk="44072a3-20240709_170103")
            download = next(e for e in events if "size" in e)
            self.assertEqual(download["sha256"], dated_digest)
            self.assertIn("Payload: ", printed)
            self.assertIn("fastbrick-20240709.img", printed)
        finally:
            app.KNOWN_IMAGES.pop(dated_digest, None)

    def test_cronos_mode(self):
        """cronos (Echo Show 5 gen 2) runs the same sequence end to end."""
        events, printed = self._run("crown", product="CRONOS")
        commands = [e["cmd"] for e in events if "cmd" in e]
        self.assertIn("Product: CRONOS", printed)
        self.assertIn("Device: Echo Show 5 2nd gen (2021)", printed)
        self.assertIn("flash:brick", commands)
        self.assertIn("Exploit most likely successful", printed)


class PreflightTest(unittest.TestCase):
    """Read-only checks refuse to send anything unsafe."""

    class Stub:
        def __init__(self, variables):
            self.variables = variables

        def getvar(self, name):
            return self.variables.get(name)

    @staticmethod
    def _vars(**overrides):
        values = {
            "product": "CROWN",
            "unlock_status": "false",
            "lk_build_desc": "c4de3f1-20190928_003805",
            "max-download-size": "0x10",
        }
        values.update(overrides)
        return values

    def _check(self, variables):
        with contextlib.redirect_stdout(io.StringIO()):
            return app.preflight(self.Stub(variables))

    def test_valid_preflight(self):
        product, lk, max_dl = self._check(self._vars())
        self.assertEqual(product, "CROWN")
        self.assertEqual(lk, "c4de3f1-20190928_003805")
        self.assertEqual(max_dl, 0x10)

    def test_all_supported_products_pass(self):
        for product in app.DEVICES:
            result = self._check(self._vars(product=product))
            self.assertEqual(result[0], product)
            self.assertEqual(result[2], 0x10)

    def test_wrong_device(self):
        with self.assertRaises(SystemExit):
            self._check(self._vars(product="CRUMPET"))  # Echo Dot 3rd gen, unsupported

    def test_already_unlocked(self):
        with self.assertRaises(SystemExit):
            self._check(self._vars(unlock_status="true"))

    def test_patched_firmware(self):
        with self.assertRaises(SystemExit):
            self._check(self._vars(lk_build_desc="x-20261101_123456"))


class ImageTest(unittest.TestCase):
    """Payload selection (checkers' two-image IMAGE_MAP) and size/hash checks."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.mkdir(os.path.join(self.tmp.name, "bin"))
        self.payload = b"test fixture - not the real fastbrick.img" * 2
        self.digest = hashlib.sha256(self.payload).hexdigest()
        with open(os.path.join(self.tmp.name, "bin", "fastbrick.img"), "wb") as f:
            f.write(self.payload)
        app.KNOWN_IMAGES[self.digest] = "test fixture"

    def tearDown(self):
        app.KNOWN_IMAGES.pop(self.digest, None)
        self.tmp.cleanup()

    def _verify(self, **kwargs):
        args = {"image": self.payload, "digest": self.digest,
                "max_dl": 0x10, "path": os.path.join(self.tmp.name, "bin", "fastbrick.img")}
        args.update(kwargs)
        with contextlib.redirect_stdout(io.StringIO()):
            app.verify_payload(**args)

    def test_default_image_for_crown_and_cronos(self):
        for product in ("CROWN", "CRONOS"):
            path = app.select_image(self.tmp.name, product, "whatever-lk-build")
            self.assertEqual(os.path.basename(path), "fastbrick.img")

    def test_checkers_old_lk_uses_default_image(self):
        path = app.select_image(self.tmp.name, "CHECKERS", "4c6677c-20190328_014231")
        self.assertEqual(os.path.basename(path), "fastbrick.img")

    def test_checkers_2024_lk_uses_mapped_image(self):
        dated = b"checkers 2024-07-09 fixture - not the real image" * 2
        dated_path = os.path.join(self.tmp.name, "bin", "fastbrick-20240709.img")
        with open(dated_path, "wb") as f:
            f.write(dated)
        path = app.select_image(self.tmp.name, "CHECKERS", "44072a3-20240709_170103")
        self.assertEqual(path, dated_path)

    def test_checkers_2024_lk_missing_mapped_image_refuses(self):
        """Upstream errors out rather than falling back to the wrong payload."""
        with self.assertRaises(SystemExit):
            app.select_image(self.tmp.name, "CHECKERS", "44072a3-20240709_170103")

    def test_payload_not_oversized(self):
        with self.assertRaises(SystemExit):
            self._verify(max_dl=0x1000)

    def test_unknown_payload_hash(self):
        with self.assertRaises(SystemExit):
            self._verify(digest="not-registered")

    def test_known_payload_passes(self):
        self._verify()


if __name__ == "__main__":
    unittest.main()
