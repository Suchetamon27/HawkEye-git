"""Guard against a runtime import that is not declared in requirements.txt.

A missing declaration (PyJWT) passed every local run because the package happened to
be installed in the development environment, then broke CI's clean install. This test
walks the source and fails with the exact list of undeclared third-party imports.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"

# Import name -> distribution name(s) that provide it.
PROVIDERS = {
    "jwt": "pyjwt",
    "sklearn": "scikit-learn",
    "PIL": "pillow",
    "yaml": "pyyaml",
    "dateutil": "python-dateutil",
}
# Optional extras that are deliberately absent from the runtime requirements.
OPTIONAL = {"psycopg"}
# First-party module from ml/data (path-injected), not a PyPI distribution.
FIRST_PARTY = {"cleaning"}


def _declared() -> set[str]:
    names: set[str] = set()
    for line in REQUIREMENTS.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        name = re.split(r"[\[=<>!~ ]", line, maxsplit=1)[0]
        names.add(name.lower().replace("_", "-"))
    return names


def _imports() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found.setdefault(alias.name.split(".")[0], set()).add(str(path.relative_to(SRC)))
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    found.setdefault(node.module.split(".")[0], set()).add(str(path.relative_to(SRC)))
    return found


def test_every_third_party_import_is_declared_in_requirements():
    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    declared = _declared()
    undeclared: dict[str, list[str]] = {}
    for module, files in _imports().items():
        if module in stdlib or module in {"src", "tests"} or module in OPTIONAL or module in FIRST_PARTY:
            continue
        distribution = PROVIDERS.get(module, module).lower().replace("_", "-")
        if distribution not in declared:
            undeclared[module] = sorted(files)
    assert not undeclared, f"imported but not in requirements.txt: {undeclared}"


def test_jwt_crypto_extra_is_declared():
    """RS256 signing needs cryptography as well as PyJWT."""
    declared = _declared()
    assert "pyjwt" in declared
    text = REQUIREMENTS.read_text().lower()
    assert "pyjwt[crypto]" in text, "declare PyJWT[crypto] so cryptography is installed too"
