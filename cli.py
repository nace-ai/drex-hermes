"""drex-hermes: copy the drex_decide plugin into a Hermes home so Hermes loads it as a directory plugin.

Standard library only. Usage: drex-hermes install [--hermes-home PATH] [--force] [--no-enable]
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN_NAME = "drex-decide"
PLUGIN_FILES = ("__init__.py", "plugin.yaml", "skills")
SOURCE = Path(__file__).resolve().parent


def _tree(root):
    """Relative path to bytes for every plugin file under root (caches ignored)."""
    out = {}
    for name in PLUGIN_FILES:
        base = Path(root) / name
        if base.is_file():
            out[name] = base.read_bytes()
        elif base.is_dir():
            for p in sorted(base.rglob("*")):
                if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
                    out[str(p.relative_to(root))] = p.read_bytes()
    return out


def _hermes_home(arg):
    return Path(arg or os.environ.get("HERMES_HOME") or Path.home() / ".hermes").expanduser()


def install(args, out=lambda m: print(m, flush=True), err=None):
    err = err or (lambda m: print(m, file=sys.stderr, flush=True))
    home = _hermes_home(args.hermes_home)
    if not home.is_dir():
        err(f"{home} is not a Hermes home (no such directory). Run Hermes once first, or pass --hermes-home PATH.")
        return 1
    source = _tree(SOURCE)
    missing = [n for n in PLUGIN_FILES if not any(k == n or k.startswith(n + "/") for k in source)]
    if missing:
        err(f"The package is incomplete, missing: {', '.join(missing)}")
        return 1
    dest = home / "plugins" / PLUGIN_NAME
    if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
        err(f"{dest} exists and is not a plain directory; remove it by hand and run again.")
        return 1
    if dest.is_dir():
        if _tree(dest) == source:
            out(f"{dest} is already up to date.")
        elif not args.force:
            err(f"{dest} already exists and differs from this version. Run again with --force to replace it.")
            return 1
        else:
            shutil.rmtree(dest)
    if not dest.exists():
        for rel in source:
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source[rel])
        out(f"Installed the {PLUGIN_NAME} plugin to {dest}")

    prefix = f"HERMES_HOME={home} " if args.hermes_home or os.environ.get("HERMES_HOME") else ""
    command = f"{prefix}hermes plugins enable {PLUGIN_NAME}"
    hermes = shutil.which("hermes")
    if hermes and not args.no_enable:
        env = dict(os.environ, HERMES_HOME=str(home))
        out(f"Running: {command}")
        rc = subprocess.run([hermes, "plugins", "enable", PLUGIN_NAME], env=env).returncode
        if rc != 0:
            err(f"Hermes could not enable the plugin (exit {rc}). Run it yourself: {command}")
            return rc
    else:
        out(f"Enable it with: {command}")
    out("")
    out("Set your Drex key (get one at https://console.nace.ai). Either export it in your shell:")
    out("  export DREX_API_KEY=<your key>")
    out(f"or add the line DREX_API_KEY=<your key> to {home / '.env'}. Restart Hermes afterwards.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="drex-hermes", description="Install the drex_decide plugin into Hermes.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("install", help=f"copy the plugin to <hermes home>/plugins/{PLUGIN_NAME} and enable it")
    p.add_argument("--hermes-home", metavar="PATH", help="Hermes home directory (default: $HERMES_HOME or ~/.hermes)")
    p.add_argument("--force", action="store_true", help="replace an existing, different plugin directory")
    p.add_argument("--no-enable", action="store_true", help="only copy the files; print the enable command")
    args = parser.parse_args(argv)
    return install(args)


if __name__ == "__main__":
    sys.exit(main())
