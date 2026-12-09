"""Tests for `drex-hermes install` (cli.py). Stdlib only; no Hermes needed."""

import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

PLUGIN = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("drex_cli", PLUGIN / "cli.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


def run(home, *flags, which=None):
    """Run the CLI; returns (rc, stdout, stderr, subprocess.run mock)."""
    out, err = io.StringIO(), io.StringIO()
    argv = ["install", *flags] + (["--hermes-home", str(home)] if home is not None else [])
    with mock.patch.object(cli.shutil, "which", return_value=which), \
         mock.patch.object(cli.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as sp, \
         mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
        rc = cli.main(argv)
    return rc, out.getvalue(), err.getvalue(), sp


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.dest = self.home / "plugins" / "drex-decide"

    def tearDown(self):
        self.tmp.cleanup()

    def test_copies_plugin_files(self):
        rc, out, err, sp = run(self.home, "--no-enable")
        self.assertEqual(rc, 0, err)
        self.assertEqual(cli._tree(self.dest), cli._tree(PLUGIN))
        for rel in ("__init__.py", "plugin.yaml", "skills/drex-decide/SKILL.md"):
            self.assertTrue((self.dest / rel).is_file(), rel)
        self.assertFalse((self.dest / "cli.py").exists())
        sp.assert_not_called()

    def test_prints_enable_command_when_hermes_not_on_path(self):
        rc, out, err, sp = run(self.home, which=None)
        self.assertEqual(rc, 0)
        self.assertIn(f"HERMES_HOME={self.home} hermes plugins enable drex-decide", out)
        sp.assert_not_called()

    def test_runs_enable_when_hermes_on_path(self):
        rc, out, err, sp = run(self.home, which="/usr/local/bin/hermes")
        self.assertEqual(rc, 0)
        argv = sp.call_args.args[0]
        self.assertEqual(argv, ["/usr/local/bin/hermes", "plugins", "enable", "drex-decide"])
        self.assertEqual(sp.call_args.kwargs["env"]["HERMES_HOME"], str(self.home))

    def test_enable_failure_is_reported(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli.shutil, "which", return_value="/bin/hermes"), \
             mock.patch.object(cli.subprocess, "run", return_value=SimpleNamespace(returncode=3)), \
             mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            rc = cli.main(["install", "--hermes-home", str(self.home)])
        self.assertEqual(rc, 3)
        self.assertIn("plugins enable drex-decide", err.getvalue())

    def test_second_run_is_a_no_op(self):
        run(self.home, "--no-enable")
        rc, out, err, _ = run(self.home, "--no-enable")
        self.assertEqual(rc, 0)
        self.assertIn("already up to date", out)

    def test_refuses_to_overwrite_different_dir(self):
        self.dest.mkdir(parents=True)
        (self.dest / "__init__.py").write_text("# mine\n")
        (self.dest / "notes.txt").write_text("keep me")
        rc, out, err, _ = run(self.home, "--no-enable")
        self.assertEqual(rc, 1)
        self.assertIn("--force", err)
        self.assertEqual((self.dest / "__init__.py").read_text(), "# mine\n")
        self.assertTrue((self.dest / "notes.txt").exists())

    def test_force_replaces(self):
        self.dest.mkdir(parents=True)
        (self.dest / "__init__.py").write_text("# mine\n")
        rc, out, err, _ = run(self.home, "--no-enable", "--force")
        self.assertEqual(rc, 0, err)
        self.assertEqual(cli._tree(self.dest), cli._tree(PLUGIN))

    def test_wrong_home_missing_dir(self):
        missing = self.home / "nope"
        rc, out, err, _ = run(missing, "--no-enable")
        self.assertEqual(rc, 1)
        self.assertIn("not a Hermes home", err)
        self.assertFalse(missing.exists())

    def test_wrong_home_is_a_file(self):
        f = self.home / "file"
        f.write_text("x")
        rc, out, err, _ = run(f, "--no-enable")
        self.assertEqual(rc, 1)

    def test_dest_is_a_file_is_refused(self):
        (self.home / "plugins").mkdir()
        self.dest.write_text("x")
        rc, out, err, _ = run(self.home, "--no-enable", "--force")
        self.assertEqual(rc, 1)
        self.assertEqual(self.dest.read_text(), "x")

    def test_env_hermes_home_is_used_without_flag(self):
        with mock.patch.dict(os.environ, {"HERMES_HOME": str(self.home)}):
            rc, out, err, _ = run(None, "--no-enable")
        self.assertEqual(rc, 0, err)
        self.assertTrue(self.dest.is_dir())

    def test_key_value_is_never_printed(self):
        with mock.patch.dict(os.environ, {"DREX_API_KEY": "sekret-value-123"}):
            rc, out, err, _ = run(self.home, "--no-enable")
        self.assertNotIn("sekret-value-123", out + err)
        self.assertIn("DREX_API_KEY", out)
        self.assertFalse((self.home / ".env").exists(), "the command never writes the key or .env")
        self.assertFalse((self.home / "config.yaml").exists(), "the command never edits config.yaml")

    def test_installed_copy_imports_and_registers(self):
        run(self.home, "--no-enable")
        spec2 = importlib.util.spec_from_file_location("drex_copy", self.dest / "__init__.py")
        mod = importlib.util.module_from_spec(spec2)
        spec2.loader.exec_module(mod)
        seen = []

        class Ctx:
            def register_tool(self, **kw):
                seen.append(kw["name"])

            def register_skill(self, name, path, description=""):
                seen.append(("skill", Path(path).exists()))

        mod.register(Ctx())
        self.assertEqual(seen, ["drex_decide", ("skill", True)])


if __name__ == "__main__":
    unittest.main()
