"""Extract trigger-function bodies from the Django migration *source text*.

Used only by tests/tooling to cross-check the manifest's function-body hashes
against the migrations without importing Django. The last textual definition
(migration files sorted by name) wins, mirroring CREATE OR REPLACE semantics.
SQL inside REVERSE_*/BACKWARD_* constants (executed only when un-applying) is ignored.
"""
import hashlib
import re
from pathlib import Path

MIGRATIONS = Path(__file__).resolve().parents[2] / "catalog" / "migrations"
_DEF = re.compile(
    r"CREATE OR REPLACE FUNCTION\s+(?:public\.)?(?P<name>[a-z_0-9]+)\s*\(\s*\)"
    r"(?P<head>.*?)\$(?P<tag>[A-Za-z_]*)\$(?P<body>.*?)\$(?P=tag)\$",
    re.S,
)


# SQL held in REVERSE_*/BACKWARD_* string constants only runs when a migration is un-applied.
_REVERSE_BLOCK = re.compile(r'^(?:[A-Z_]*(?:REVERSE|BACKWARD|ROLLBACK)[A-Z_]*)\s*=\s*r?"""(.*?)"""', re.S | re.M)


def forward_text(path):
    return _REVERSE_BLOCK.sub("", path.read_text(encoding="utf-8"))


def last_definition(function_name):
    found = None
    for path in sorted(MIGRATIONS.glob("[0-9][0-9][0-9][0-9]_*.py")):
        text = forward_text(path)
        for m in _DEF.finditer(text):
            if m.group("name") == function_name:
                found = (path.name, m.group("head"), m.group("body"))
    return found


def body_sha256(function_name):
    found = last_definition(function_name)
    if found is None:
        raise LookupError(function_name)
    return hashlib.sha256(found[2].encode("utf-8")).hexdigest()
