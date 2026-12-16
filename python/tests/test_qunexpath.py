#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Which QuNex clone is used, `QUNEXREPO`, and where it is, `QUNEXPATH`.

`QUNEXREPO` names a folder in `TOOLS`, or is an absolute path to a clone that is
elsewhere. Only the environment script reads it: a path joined from `TOOLS` and
`QUNEXREPO` anywhere else is wrong for an absolute one.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BASH = shutil.which("bash")
REPO = Path(__file__).resolve().parents[2]

needs_bash = pytest.mark.skipif(
    BASH is None or sys.platform == "win32", reason="needs bash"
)


@needs_bash
@pytest.mark.parametrize(
    "repo, expected",
    [
        (None, "{root}/tools/qunex"),
        ("qunexdev", "{root}/tools/qunexdev"),
        ("qunexfeatures/branch", "{root}/tools/qunexfeatures/branch"),
        ("{root}/volume/branch", "{root}/volume/branch"),
    ],
)
def test_the_environment_script_finds_the_clone(tmp_path, repo, expected):
    """The part of the script that does so, as the rest needs an installation."""
    text = (REPO / "env" / "qunex_environment.sh").read_text(encoding="utf-8")
    section = re.search(
        r"^if \[ -z \$\{QUNEXREPO\} \]; then$.*?^export QUNEXPATH QUNEXREPO QuNexVer$",
        text, re.M | re.S,
    ).group(0)
    expected = Path(expected.format(root=tmp_path))
    expected.mkdir(parents=True)
    (expected / "VERSION.md").write_text("1.2.3\n", encoding="utf-8")
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "TOOLS": str(tmp_path / "tools")}
    if repo:
        env["QUNEXREPO"] = repo.format(root=tmp_path)

    done = subprocess.run(
        [BASH, "-c", section + '\necho "$QUNEXPATH $QuNexVer"'],
        env=env, capture_output=True, text=True, check=True,
    )

    assert done.stdout == f"{expected} 1.2.3\n"
    assert done.stderr == ""


@needs_bash
def test_the_front_end_runs_from_a_clone_outside_tools(tmp_path):
    clone = tmp_path / "volume" / "branch"
    clone.mkdir(parents=True)
    (clone / "VERSION.md").write_text("1.2.3\n", encoding="utf-8")

    done = subprocess.run(
        [BASH, str(REPO / "bin" / "qunex.sh"), "--version"],
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": str(tmp_path),
            "TOOLS": str(tmp_path / "tools"),
            "QUNEXREPO": str(clone),
            "QUNEXPATH": str(clone),
        },
        capture_output=True, text=True, check=True,
    )

    assert "Suite Version: 1.2.3" in done.stdout
    assert done.stderr == ""


def test_only_the_environment_script_joins_tools_and_the_repository():
    joined = re.compile(r"\$\{?TOOLS\}?/+\$\{?QUNEXREPO\b")
    # bash.py is written by the documentation build and not committed
    sources = [
        path
        for folder in ("bin", "bash", "env", "matlab", "python/qx_utilities")
        for path in (REPO / folder).rglob("*")
        if path.is_file()
        and path.name != "bash.py"
        and (path.suffix in (".sh", ".py", ".m", ".yaml") or path.name in ("gmri", "qunex_container"))
    ]

    found = {
        str(path.relative_to(REPO))
        for path in sources
        if joined.search(path.read_text(encoding="utf-8", errors="replace"))
    }

    assert found == {"env/qunex_environment.sh"}
