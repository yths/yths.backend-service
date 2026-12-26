#!/usr/bin/env python3
"""Map every third-party Python import in this repository to the Arch package providing it.

Which files import what is derivable from the code, so it is derived here rather than
maintained by hand. What is *not* derivable is the Arch package name: ``import gi`` comes
from ``python-gobject``, and nothing in the source says so. That mapping is the one
hand-maintained table below.

The third source that has to stay in step is `docs/install.md`, whose ``yay -S`` line is what
someone actually runs on a new machine. A dependency added to the code but not to that line
installs fine here and fails there, so `helper/gendocs.py` compares them and refuses to
generate while they disagree.
"""

import ast
import collections
import pathlib
import re
import subprocess
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

#: Development tooling rather than something a machine needs to run the service. `ruff` and
#: `pytest` are named in CONTRIBUTING.md, beside the gate that runs them.
EXCLUDED_DIRECTORIES = ("tests/",)

#: The only thing here the code cannot tell us: which Arch package provides an import, and
#: anything a reader needs to know before installing it.
ARCH_PACKAGES: dict[str, tuple[str, str]] = {
    "gi": ("python-gobject", "the BlueZ object manager, over the system D-Bus"),
    "obsws_python": ("python-obsws", "the OBS WebSocket client"),
    "redis": ("python-redis", "the client; `valkey` provides the server"),
    "requests": ("python-requests", "the two HTTP endpoints, geolocation and Claude usage"),
    "rich": ("python-rich", "the debug TUI's tables; the service itself renders nothing"),
    "schedule": ("python-schedule", "the cadences `monitor.py` runs the jobs on"),
}

#: Packages that live in the AUR rather than the main repositories, so `yay -S` is required
#: rather than merely convenient. Kept as data so the marker lands outside the code span.
AUR_PACKAGES = frozenset({"python-obsws"})

#: Not an import, so nothing above can find it: the server the whole service publishes into.
#: Listed so the install line is checked against something for it too.
SYSTEM_PACKAGES = ("valkey",)

INSTALL_DOC = REPO_ROOT / "docs" / "install.md"

#: The `yay -S` line in docs/install.md, from which the installed set is read.
INSTALL_COMMAND = re.compile(r"^yay -S (.+)$", re.MULTILINE)

#: Above this many files, the column names directories instead of every path.
MAX_LISTED_FILES = 3


def tracked_modules() -> list[pathlib.Path]:
    """Every hand-written Python file in the repository."""
    listing = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "*.py"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()
    return [
        REPO_ROOT / name for name in listing if not name.startswith(EXCLUDED_DIRECTORIES)
    ]


def first_party_names() -> set[str]:
    """Module names this repository defines, which are never dependencies."""
    return {path.stem for path in REPO_ROOT.rglob("*.py")} | {"jobs", "shared", "helper"}


def third_party_imports() -> dict[str, list[str]]:
    """Map each third-party import to the repo-rooted paths that import it."""
    local, users = first_party_names(), collections.defaultdict(set)
    for path in tracked_modules():
        try:
            tree = ast.parse(path.read_text())
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
            else:
                continue
            for name in names:
                if name not in sys.stdlib_module_names and name not in local:
                    users[name].add(str(path.relative_to(REPO_ROOT)))
    return {module: sorted(paths) for module, paths in sorted(users.items())}


def describe_users(paths: list[str]) -> str:
    """The 'used by' cell: every file when there are few, otherwise the directories."""
    if len(paths) <= MAX_LISTED_FILES:
        return ", ".join(f"`{path}`" for path in paths)
    by_directory = collections.defaultdict(list)
    for path in paths:
        by_directory[str(pathlib.PurePosixPath(path).parent) + "/"].append(path)
    return ", ".join(
        f"`{files[0]}`" if len(files) == 1 else f"`{directory}` ({len(files)} files)"
        for directory, files in sorted(by_directory.items())
    )


def installed_packages() -> set[str]:
    """Every package the `yay -S` lines in docs/install.md tell a reader to install."""
    if not INSTALL_DOC.is_file():
        return set()
    return {
        name
        for line in INSTALL_COMMAND.findall(INSTALL_DOC.read_text())
        for name in line.split()
        if not name.startswith("-")
    }


def mismatches(imports: dict[str, list[str]]) -> list[str]:
    """Every way the imports, the recorded packages and the install instructions disagree."""
    installed = installed_packages()
    return sorted(
        [
            f"{name}: imported, but no Arch package recorded"
            for name in imports
            if name not in ARCH_PACKAGES
        ]
        + [
            f"{name}: Arch package recorded, but nothing imports it"
            for name in ARCH_PACKAGES
            if name not in imports
        ]
        + [
            f"{package}: provides {name}, but docs/install.md never installs it"
            for name, (package, _) in ARCH_PACKAGES.items()
            if name in imports and package not in installed
        ]
        + [
            f"{package}: required, but docs/install.md never installs it"
            for package in SYSTEM_PACKAGES
            if package not in installed
        ]
    )


def generate_markdown() -> str:
    """Return the markdown body for the DEPENDENCIES block in `docs/dependencies.md`."""
    lines = ["| Import | Arch package | Used by | For |", "|---|---|---|---|"]
    for module, paths in third_party_imports().items():
        package, note = ARCH_PACKAGES.get(module, ("unrecorded", ""))
        marked = f"`{package}`" + (" **(AUR)**" if package in AUR_PACKAGES else "")
        lines.append(f"| `{module}` | {marked} | {describe_users(paths)} | {note} |")
    return "\n".join(lines)


def main() -> int:
    problems = mismatches(third_party_imports())
    if problems:
        print("The imports, the recorded packages and docs/install.md disagree:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        print("Record it in ARCH_PACKAGES, and add it to the yay -S line.", file=sys.stderr)
        return 1
    print(generate_markdown())
    return 0


if __name__ == "__main__":
    sys.exit(main())
