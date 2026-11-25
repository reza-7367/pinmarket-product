"""PinMarket catalog_security Installer (F1, version-controlled, outside Django migrations).

Standard library only; talks to PostgreSQL exclusively through `psql`.
Commands (see README.md):

    python -m ops.catalog_security_installer install [--phase roles|objects|all]
    python -m ops.catalog_security_installer verify

Exit codes: 0 ok | 1 VERIFY FAILED (drift) | 2 precondition/package failure | 3 psql/other failure.
`verify` is read-only (SET TRANSACTION READ ONLY) and NEVER repairs anything.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "manifest.json"
EXIT_OK, EXIT_DRIFT, EXIT_PRECONDITION, EXIT_FAILURE = 0, 1, 2, 3


class InstallerError(Exception):
    def __init__(self, message, code=EXIT_PRECONDITION):
        super().__init__(message)
        self.code = code


def canonical_sha256(manifest):
    blob = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def load_package(manifest_path=MANIFEST):
    """Load the manifest and verify every packaged SQL file against its recorded SHA-256."""
    manifest_path = Path(manifest_path)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InstallerError(f"cannot read manifest {manifest_path}: {exc}")
    base = manifest_path.parent
    recorded = manifest.get("files", {})
    actual = sorted(str(p.relative_to(base)) for p in (base / "sql").glob("*.sql"))
    if sorted(recorded) != actual:
        raise InstallerError(f"packaged SQL files {actual} differ from the manifest list {sorted(recorded)}")
    for rel, digest in recorded.items():
        got = hashlib.sha256((base / rel).read_bytes()).hexdigest()
        if got != digest:
            raise InstallerError(f"checksum mismatch for {rel}: manifest {digest}, file {got}; refusing to run")
    return manifest, canonical_sha256(manifest), base


def load_previous(manifest, base):
    """The pinned previous-version manifest used to verify an installed state BEFORE an upgrade.

    Versions > 1 must ship `manifest_v<N-1>.json` next to the manifest, and the manifest must pin its canonical
    SHA-256 (`previous_manifest_sha256`); a missing or altered file is a package failure (fail closed)."""
    version = int(manifest.get("installer_version", 1))
    if version <= 1:
        return {}, "none"
    path = base / f"manifest_v{version - 1}.json"
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InstallerError(f"cannot read the previous-version manifest {path}: {exc}")
    sha = canonical_sha256(previous)
    if sha != manifest.get("previous_manifest_sha256"):
        raise InstallerError(f"previous-version manifest {path.name} does not match the checksum pinned by the manifest "
                             f"({sha} vs {manifest.get('previous_manifest_sha256')}); refusing to run")
    return previous, sha


def _run_psql(base, manifest, sha, files, read_only, dsn, psql):
    previous, prev_sha = load_previous(manifest, base)
    cmd = [psql, "-X", "-q", "-v", "ON_ERROR_STOP=1", "--single-transaction",
           "-v", "manifest=" + json.dumps(manifest, sort_keys=True, separators=(",", ":")),
           "-v", "manifest_sha=" + sha,
           "-v", "manifest_prev=" + json.dumps(previous, sort_keys=True, separators=(",", ":")),
           "-v", "manifest_prev_sha=" + prev_sha]
    if dsn:
        cmd += ["--dbname", dsn]
    if read_only:
        cmd += ["-c", "SET TRANSACTION READ ONLY"]
    for name in files:
        cmd += ["-f", str(base / "sql" / name)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, env=os.environ.copy())
    except FileNotFoundError:
        raise InstallerError(f"psql executable not found: {psql}", EXIT_FAILURE)
    text = proc.stderr
    if proc.returncode == 0:
        return proc
    if "VERIFY FAILED" in text:
        raise InstallerError(text.strip(), EXIT_DRIFT)
    if "PRECONDITION FAILED" in text:
        raise InstallerError(text.strip(), EXIT_PRECONDITION)
    raise InstallerError(text.strip() or f"psql exited with {proc.returncode}", EXIT_FAILURE)


def install(phase="all", dsn=None, psql="psql", manifest_path=MANIFEST):
    manifest, sha, base = load_package(manifest_path)
    if phase in ("roles", "all"):
        _run_psql(base, manifest, sha, ["010_roles.sql"], False, dsn, psql)
    if phase in ("objects", "all"):
        _run_psql(base, manifest, sha, ["020_objects.sql"], False, dsn, psql)
    return sha


def verify(dsn=None, psql="psql", manifest_path=MANIFEST):
    manifest, sha, base = load_package(manifest_path)
    proc = _run_psql(base, manifest, sha, ["900_verify.sql"], True, dsn, psql)
    return sha, proc


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m ops.catalog_security_installer")
    parser.add_argument("--dsn", help="libpq connection string or URI (default: libpq environment variables)")
    parser.add_argument("--psql", default="psql")
    parser.add_argument("--manifest", default=str(MANIFEST))
    sub = parser.add_subparsers(dest="command", required=True)
    p_install = sub.add_parser("install", help="roles + catalog_security objects (idempotent, fail-closed)")
    p_install.add_argument("--phase", choices=["roles", "objects", "all"], default="all")
    sub.add_parser("verify", help="read-only drift verification; never repairs")
    args = parser.parse_args(argv)
    try:
        if args.command == "install":
            sha = install(args.phase, args.dsn, args.psql, args.manifest)
            print(f"INSTALL OK phase={args.phase} manifest_sha256={sha}")
        else:
            sha, _ = verify(args.dsn, args.psql, args.manifest)
            print(f"VERIFY OK manifest_sha256={sha}")
    except InstallerError as exc:
        print(str(exc), file=sys.stderr)
        return exc.code
    return EXIT_OK
