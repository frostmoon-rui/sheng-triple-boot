"""Offline unit tests for the sheng desktop tools.

The desktop scripts import Gtk, dbus, and SDL at module level, so the tests
compile only the selected pure functions with ast/compile instead of
importing the scripts. All hardware, dbus, sysfs, and subprocess access is
mocked; nothing here needs a display, an SDL game controller, or root.
"""

import ast
import os
import py_compile
import re
import shutil
import subprocess
import tempfile
import types
import unittest
import unittest.mock
import wave
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"

TEXT_EXTENSIONS = {".py", ".sh", ".cfg", ".md", ".patch", ".java", ".xml", ".txt", ".json"}
EXTENSIONLESS_TEXT = {"SHA256SUMS", "init-v5"}


def load_functions(path, names, namespace=None):
    """Compile only the named top-level functions from one desktop script."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    scope = dict(namespace or {})
    wanted = set(names)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in wanted:
            module = ast.Module(body=[node], type_ignores=[])
            exec(compile(module, str(path), "exec"), scope)
            wanted.discard(node.name)
            if not wanted:
                break
    return scope


class SyntaxCompileTests(unittest.TestCase):
    """Every desktop script must parse and compile to bytecode."""

    KNOWN_SCRIPTS = {"sheng-steam-controls.py", "sheng-steam-splash.py", "sheng_peripherals.py"}

    def scripts(self):
        found = {p.name for p in DESKTOP.glob("*.py")}
        self.assertEqual(found, self.KNOWN_SCRIPTS, "desktop scripts changed; review this test")
        return [DESKTOP / name for name in sorted(self.KNOWN_SCRIPTS)]

    def test_every_desktop_script_parses_as_valid_python(self):
        for path in self.scripts():
            with self.subTest(script=path.name):
                ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    def test_every_desktop_script_compiles_to_bytecode(self):
        with tempfile.TemporaryDirectory() as temp:
            for path in self.scripts():
                with self.subTest(script=path.name):
                    py_compile.compile(
                        str(path), cfile=str(Path(temp) / (path.stem + ".pyc")), doraise=True)


class EscapedFieldsTests(unittest.TestCase):
    """escaped_fields splits nmcli-style colon fields with backslash escapes."""

    @classmethod
    def setUpClass(cls):
        scope = load_functions(DESKTOP / "sheng_peripherals.py", ["escaped_fields"])
        cls.escaped_fields = staticmethod(scope["escaped_fields"])

    def test_plain_colon_separated_fields(self):
        self.assertEqual(self.escaped_fields("a:b:c"), ["a", "b", "c"])

    def test_nmcli_style_wifi_row(self):
        self.assertEqual(
            self.escaped_fields("Lab WiFi:87:WPA2:*"), ["Lab WiFi", "87", "WPA2", "*"])

    def test_escaped_colon_stays_inside_field(self):
        self.assertEqual(self.escaped_fields("a\\:b:c"), ["a:b", "c"])

    def test_escaped_backslash_stays_inside_field(self):
        self.assertEqual(self.escaped_fields("a\\\\b:c"), ["a\\b", "c"])

    def test_trailing_backslash_is_swallowed(self):
        self.assertEqual(self.escaped_fields("tail\\"), ["tail"])

    def test_empty_input_yields_one_empty_field(self):
        self.assertEqual(self.escaped_fields(""), [""])

    def test_leading_and_consecutive_colons_make_empty_fields(self):
        self.assertEqual(self.escaped_fields(":x::"), ["", "x", "", ""])


class RunWrapperTests(unittest.TestCase):
    """run() wraps subprocess.run and turns nonzero exits into RuntimeError."""

    @classmethod
    def setUpClass(cls):
        scope = load_functions(
            DESKTOP / "sheng-steam-controls.py", ["run"], {"sp": subprocess})
        cls.run_command = staticmethod(scope["run"])

    @staticmethod
    def result(returncode, stdout, stderr):
        return types.SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    def test_returns_stdout_on_success(self):
        with unittest.mock.patch.object(subprocess, "run", return_value=self.result(0, "0.55\n", "")):
            self.assertEqual(
                self.run_command("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"), "0.55\n")

    def test_raises_runtime_error_with_stderr_on_failure(self):
        with unittest.mock.patch.object(subprocess, "run", return_value=self.result(1, "", "boom")):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                self.run_command("bluetoothctl", "power", "on", seconds=5)

    def test_falls_back_to_stdout_when_stderr_is_empty(self):
        with unittest.mock.patch.object(subprocess, "run", return_value=self.result(3, "out text", "")):
            with self.assertRaisesRegex(RuntimeError, "out text"):
                self.run_command("cam", "-c", "0")

    def test_error_message_is_truncated_to_700_characters(self):
        with unittest.mock.patch.object(subprocess, "run", return_value=self.result(1, "", "x" * 1000)):
            with self.assertRaises(RuntimeError) as caught:
                self.run_command("sudo", "systemctl", "reboot")
            self.assertEqual(len(str(caught.exception)), 700)


class CaptureTests(unittest.TestCase):
    """capture() demosaics packed RAW10 camera frames with safe bounds."""

    @classmethod
    def setUpClass(cls):
        scope = load_functions(
            DESKTOP / "sheng-steam-controls.py", ["capture"],
            {"tempfile": tempfile, "sp": subprocess, "Path": Path, "re": re},
        )
        cls.capture = staticmethod(scope["capture"])

    def run_capture(self, data, stdout, returncode=0, write_file=True):
        def fake_run(args, capture_output=True, text=True, timeout=10):
            destination = Path(
                next(arg.split("=", 1)[1] for arg in args if arg.startswith("--file="))
                .replace("#", "0"))
            if write_file:
                destination.write_bytes(data)
            return subprocess.CompletedProcess(args, returncode, stdout, "")

        with unittest.mock.patch.object(subprocess, "run", fake_run):
            return self.capture(0)

    def test_mono_r10_sensor(self):
        rgb, width, height = self.run_capture(bytes(range(10)), "cam 4x2-R10_CSI2P ok")
        self.assertEqual((width, height), (2, 1))
        self.assertEqual(rgb, bytes([0, 0, 0, 2, 2, 2]))

    def test_sbggr10_demosaic(self):
        rgb, _, _ = self.run_capture(bytes(range(10)), "cam 4x2-SBGGR10_CSI2P ok")
        self.assertEqual(rgb, bytes([6, 3, 0, 8, 5, 2]))

    def test_sgrbg10_demosaic(self):
        rgb, _, _ = self.run_capture(bytes(range(10)), "cam 4x2-SGRBG10_CSI2P ok")
        self.assertEqual(rgb, bytes([1, 3, 5, 3, 5, 7]))

    def test_srggb10_demosaic(self):
        rgb, _, _ = self.run_capture(bytes(range(10)), "cam 4x2-SRGGB10_CSI2P ok")
        self.assertEqual(rgb, bytes([0, 3, 6, 2, 5, 8]))

    def test_sgbrg10_demosaic(self):
        rgb, _, _ = self.run_capture(bytes(range(10)), "cam 4x2-SGBRG10_CSI2P ok")
        self.assertEqual(rgb, bytes([5, 3, 1, 7, 5, 3]))

    def test_wide_sensor_scales_the_decimation_step(self):
        rgb, width, height = self.run_capture(bytes(22500), "cam 3000x6-R10_CSI2P ok")
        self.assertEqual((width, height), (500, 1))
        self.assertEqual(len(rgb), 500 * 3)

    def test_nonzero_exit_raises(self):
        with self.assertRaises(RuntimeError):
            self.run_capture(bytes(range(10)), "cam 4x2-SBGGR10_CSI2P", returncode=1)

    def test_missing_frame_file_raises(self):
        with self.assertRaises(RuntimeError):
            self.run_capture(bytes(range(10)), "cam 4x2-SBGGR10_CSI2P", write_file=False)

    def test_missing_dimensions_in_output_raises(self):
        with self.assertRaises(RuntimeError):
            self.run_capture(bytes(range(10)), "cam: no frame info")

    def test_unsupported_frame_layout_raises_with_raw_message(self):
        with self.assertRaisesRegex(RuntimeError, "RAW"):
            self.run_capture(bytes(13), "cam 4x3-SBGGR10_CSI2P ok")


class RecordLevelTests(unittest.TestCase):
    """record_level() captures a short WAV and reports the loudest sample."""

    @classmethod
    def setUpClass(cls):
        scope = load_functions(
            DESKTOP / "sheng_peripherals.py", ["record_level"],
            {"tempfile": tempfile, "subprocess": subprocess, "Path": Path,
             "wave": wave, "array": array},
        )
        cls.record_level = staticmethod(scope["record_level"])

    class FakeRecorder:
        def __init__(self, samples=(), payload=None, timeout_once=False):
            self.samples = list(samples)
            self.payload = payload
            self.timeout_once = timeout_once
            self.run_calls = []
            self.popen_calls = []
            self.communicate_calls = 0
            self.terminated = False

        def run(self, args, **kwargs):
            self.run_calls.append(list(args))
            return subprocess.CompletedProcess(args, 0, "", "")

        def Popen(self, args, stdout=None, stderr=None):
            self.popen_calls.append(list(args))
            return self

        def communicate(self, timeout=None):
            self.communicate_calls += 1
            if self.timeout_once and self.communicate_calls == 1:
                raise subprocess.TimeoutExpired("pw-record", timeout)
            path = Path(self.popen_calls[-1][-1])
            if self.payload is not None:
                path.write_bytes(self.payload)
            else:
                with wave.open(str(path), "wb") as stream:
                    stream.setnchannels(1)
                    stream.setsampwidth(2)
                    stream.setframerate(48000)
                    stream.writeframes(array("h", self.samples).tobytes())
            return (None, b"")

        def terminate(self):
            self.terminated = True

    def record_with(self, fake):
        with unittest.mock.patch.object(subprocess, "run", fake.run), \
                unittest.mock.patch.object(subprocess, "Popen", fake.Popen):
            return self.record_level(), fake

    def test_reports_the_loudest_sample(self):
        peak, fake = self.record_with(self.FakeRecorder(samples=[100, -200, 50]))
        self.assertEqual(peak, 200)
        self.assertEqual(fake.run_calls[0], ["pactl", "set-source-mute", "@DEFAULT_SOURCE@", "0"])
        self.assertEqual(fake.popen_calls[0][:5], ["pw-record", "--rate", "48000", "--channels", "1"])

    def test_empty_recording_reports_zero(self):
        peak, _ = self.record_with(self.FakeRecorder(samples=[]))
        self.assertEqual(peak, 0)

    def test_timeout_terminates_and_still_reads_the_file(self):
        peak, fake = self.record_with(self.FakeRecorder(samples=[7], timeout_once=True))
        self.assertEqual(peak, 7)
        self.assertTrue(fake.terminated)

    def test_corrupted_recording_raises(self):
        with self.assertRaises(RuntimeError):
            self.record_with(self.FakeRecorder(payload=b"not a wave file"))


class ShowMicLevelTests(unittest.TestCase):
    """show_mic_level() formats the peak and picks the right verdict."""

    @classmethod
    def setUpClass(cls):
        scope = load_functions(DESKTOP / "sheng_peripherals.py", ["show_mic_level"])
        cls.show_mic_level = staticmethod(scope["show_mic_level"])

    def report(self, peak):
        calls = []

        class Stub:
            def info(self, message):
                calls.append(message)
                return message

        return self.show_mic_level(Stub(), peak), calls

    def test_peak_at_threshold_reports_low_signal(self):
        # Assertions pin the existing Chinese UI literals produced by the tool.
        message, calls = self.report(120)
        self.assertIn("0.4%", message)
        self.assertIn("声音很小或没有信号", message)
        self.assertEqual(len(calls), 1)

    def test_peak_above_threshold_reports_detected_sound(self):
        message, _ = self.report(121)
        self.assertIn("0.4%", message)
        self.assertIn("已检测到声音", message)

    def test_zero_peak_formats_zero_percent(self):
        message, _ = self.report(0)
        self.assertIn("0.0%", message)


class RepoPrivacyScanTests(unittest.TestCase):
    """No real secrets, usernames, QQ ids, or LAN addresses anywhere."""

    RULES = [
        (re.compile(r"(sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,})"), "token fingerprint"),
        (re.compile(r"(?i)(api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)\s*[:=]"), "key-like identifier"),
        (re.compile(r"(?i)password\s*[:=]\s*['\"][^'\"]{3,}['\"]"), "hardcoded password"),
        (re.compile(r"(?i)(?:^|[^A-Za-z])(?:user|username)\s*=\s*[a-z][a-z0-9_-]{2,}"), "concrete user assignment"),
        (re.compile(r"(?i)(?:qq|uin)\s*(?:number|id|no\.?)?\s*[:#=]?\s*\d{5,12}"), "QQ-style identifier"),
        (re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b|\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b|\b172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b"), "private LAN address"),
        (re.compile(r"(?:^|[^A-Za-z0-9])([A-Za-z]):[\\/]"), "Windows drive path"),
        (re.compile(r"/(?:home|Users)/[\w.-]+"), "home directory path"),
    ]

    @staticmethod
    def is_text(rel):
        extension = Path(rel).suffix.lower()
        if extension:
            return extension in TEXT_EXTENSIONS
        return Path(rel).name in EXTENSIONLESS_TEXT

    def walk(self, directory):
        for entry in sorted(directory.iterdir()):
            if entry.name == ".git":
                continue
            if entry.is_dir():
                yield from self.walk(entry)
            else:
                yield entry

    def test_no_tokens_usernames_qq_ids_or_lan_ips_anywhere(self):
        violations = []
        for path in self.walk(ROOT):
            rel = path.relative_to(ROOT).as_posix()
            # The detector list above necessarily contains its own literals.
            if rel == "tests/test_desktop_tools.py" or not self.is_text(rel):
                continue
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except UnicodeDecodeError:
                continue
            for lineno, line in enumerate(lines, 1):
                for pattern, label in self.RULES:
                    if pattern.search(line):
                        violations.append(f"{rel}:{lineno} {label}")
        self.assertEqual(violations, [], "privacy scan found violations")


class RepoLineEndingTests(unittest.TestCase):
    """New or modified text artifacts must stay pure LF."""

    def test_ci_workflow_and_gitignore_are_pure_lf(self):
        for rel in (".github/workflows/ci.yml", ".gitignore"):
            raw = (ROOT / rel).read_bytes()
            self.assertNotIn(b"\r", raw, f"{rel} contains CR bytes")


class MergeFirmwareScriptTests(unittest.TestCase):
    """merge-firmware.sh must stay syntactically valid bash."""

    def test_bash_syntax_check(self):
        if os.name == "nt" or shutil.which("bash") is None:
            self.skipTest("bash is not available on this platform")
        subprocess.run(["bash", "-n", str(ROOT / "merge-firmware.sh")], check=True)


if __name__ == "__main__":
    unittest.main()