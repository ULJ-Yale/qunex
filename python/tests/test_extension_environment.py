#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
An extension that is in more than one extensions folder is used from one.

`env/qunex_environment.sh` registered every copy it found, so a developer's copy
and the installed one were both on the paths, and what the developer's copy no
longer had was still found in the other. The copy used is the one in the last
folder searched, in the shell and in python alike. The extension part of the
script is run on its own here, as the rest of it needs an installation.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

import qx_extension_paths
import qx_registry
import qx_utilities.general.extensions as ge

REPO = Path(__file__).resolve().parents[2]
SYSTEM_PATH = "/usr/bin:/bin"
REPORTED = (
    "QUNEXEXTENSIONSFOLDERS", "QUNEXEXTENSIONS", "QXEXTENSIONSPY", "PATH", "MATLABPATH",
    "QXEEGPATH", "QXEEGLIB", "QXEEGBIN",
)


def _extension(root, name="qx_eeg", folders=("bin", "python", "matlab")):
    for folder in folders:
        (root / name / folder).mkdir(parents=True)
    return root / name


def _entries(value):
    return [entry for entry in value.split(":") if entry]


@pytest.fixture
def tree(tmp_path):
    """An installed copy with a `lib`, and a developer's copy without one."""
    installed = _extension(
        tmp_path / "tools" / "qx_extensions", folders=("bin", "python", "matlab", "lib")
    )
    developed = _extension(tmp_path / "dev")
    return tmp_path, installed, developed


@pytest.fixture
def source(tmp_path):
    """Run the extension part of the environment script, between optional shell lines."""
    text = (REPO / "env" / "qunex_environment.sh").read_text(encoding="utf-8")
    section = re.search(
        r"^extensions_notice_printed=FALSE$.*?^export PATH MATLABPATH QUNEXEXTENSIONS QXEXTENSIONSPY$",
        text, re.M | re.S,
    ).group(0)
    script = tmp_path / "extensions.sh"
    script.write_text(section + "\n", encoding="utf-8")

    def _source(named="", before="", **env):
        report = "\n".join(f'echo "@{name}=${{{name}}}"' for name in REPORTED)
        done = subprocess.run(
            ["bash", "-c", f"{before}\nsource {script}\n{report}"],
            env={
                "PATH": SYSTEM_PATH,
                "QUNEXPATH": str(tmp_path / "qunex"),
                "TOOLS": str(tmp_path / "tools"),
                "QUNEXEXTENSIONSFOLDERS": str(named),
                **env,
            },
            capture_output=True, text=True, check=True,
        )
        values = dict(re.findall(r"^@(\w+)=(.*)$", done.stdout, re.M))
        return values, done.stdout, done.stderr

    return _source


@pytest.fixture
def python_env(monkeypatch, tmp_path):
    """The same folders for python, and an environment restored afterwards."""
    monkeypatch.setattr(os, "environ", os.environ.copy())
    for name in ("QUNEXEXTENSIONFOLDERS", "MATLABPATH", "QXEEGPATH", "QXEEGLIB", "QXEEGBIN"):
        os.environ.pop(name, None)
    os.environ.update(
        QUNEXPATH=str(tmp_path / "qunex"),
        TOOLS=str(tmp_path / "tools"),
        QUNEXEXTENSIONSFOLDERS=str(tmp_path / "dev"),
        PATH=SYSTEM_PATH,
    )
    qx_registry._warned.clear()
    yield os.environ
    qx_registry._warned.clear()


# ==============================================================================
#                                                          the environment script


def test_a_named_copy_replaces_the_installed_one(tree, source):
    _, installed, developed = tree

    values, out, err = source(developed.parent)

    assert values["QXEEGPATH"] == str(developed)
    assert _entries(values["QUNEXEXTENSIONS"]) == [str(developed)]
    assert _entries(values["QXEXTENSIONSPY"]) == [str(developed / "python")]
    assert _entries(values["MATLABPATH"]) == [str(developed / "matlab")]
    assert values["PATH"] == f"{developed / 'bin'}:{SYSTEM_PATH}"
    # the copy in use has no lib, and the installed copy's is not offered for it
    assert values["QXEEGLIB"] == ""
    assert out.count("Registering extension qx_eeg") == 1
    assert err.count("WARNING") == 1
    assert f"using '{developed}', ignoring '{installed}'" in err


def test_extensions_in_one_folder_each_are_all_registered(tree, source):
    tmp_path, installed, _ = tree
    other = _extension(tmp_path / "other", "qx_other")

    values, _, err = source(other.parent)

    assert _entries(values["QUNEXEXTENSIONS"]) == [str(installed), str(other)]
    assert values["QXEEGLIB"] == str(installed / "lib")
    assert err == ""


def test_the_last_of_three_copies_is_used(tree, source):
    tmp_path, installed, developed = tree
    last = _extension(tmp_path / "last")

    values, _, err = source(f"{developed.parent}:{last.parent}")

    assert _entries(values["QUNEXEXTENSIONS"]) == [str(last)]
    assert f"using '{last}', ignoring '{installed}'" in err
    assert f"using '{last}', ignoring '{developed}'" in err


def test_a_folder_named_again_is_not_a_second_copy(tree, source):
    """Under a link, with a trailing slash, or in both spellings of the variable."""
    tmp_path, installed, _ = tree
    link = tmp_path / "link"
    link.symlink_to(installed.parent)

    values, _, err = source(f"{installed.parent}/:{link}", QUNEXEXTENSIONFOLDERS=str(link))

    assert _entries(values["QUNEXEXTENSIONS"]) == [str(installed)]
    assert "more than one" not in err


def test_a_link_to_the_installed_copy_is_not_a_second_copy(tree, source):
    tmp_path, installed, _ = tree
    linked = tmp_path / "linked" / "qx_eeg"
    linked.parent.mkdir()
    linked.symlink_to(installed)

    values, _, err = source(linked.parent)

    assert _entries(values["QUNEXEXTENSIONS"]) == [str(linked)]
    assert err == ""


def test_sourcing_again_takes_the_replaced_copy_off_the_paths(tree, source):
    """The folder is often named in a shell that has the environment already."""
    tmp_path, installed, developed = tree
    (installed / "matlab" / "extra").mkdir()
    (installed / "matlab" / "matlabpaths").write_text("extra\n", encoding="utf-8")
    before = (
        f"source {tmp_path / 'extensions.sh'} > /dev/null\n"
        f"export QUNEXEXTENSIONSFOLDERS={developed.parent}"
    )

    values, _, _ = source(before=before, MATLABPATH="/keep/matlab")

    assert str(installed) not in " ".join(values.values())
    assert _entries(values["MATLABPATH"]) == [str(developed / "matlab"), "/keep/matlab"]
    assert values["PATH"] == f"{developed / 'bin'}:{SYSTEM_PATH}"


def test_the_named_folders_are_left_as_python_reads_them(tree, source):
    """Exported with spaces in place of the colons, two folders were read as one."""
    tmp_path, _, developed = tree
    other = _extension(tmp_path / "other", "qx_other")
    named = f"{developed.parent}:{other.parent}"

    values, _, _ = source(named)

    assert values["QUNEXEXTENSIONSFOLDERS"] == named


def test_the_shell_and_python_use_the_same_copies(tree, source, python_env):
    tmp_path, _, developed = tree
    last = _extension(tmp_path / "last")
    _extension(tmp_path / "last", "qx_other")
    named = f"{developed.parent}:{last.parent}"
    python_env["QUNEXEXTENSIONSFOLDERS"] = named

    values, _, _ = source(named)

    assert sorted(_entries(values["QUNEXEXTENSIONS"])) == [
        str(folder) for folder in qx_extension_paths.extension_folders()
    ]


# ==============================================================================
#                          python, with the folder named after the script was run


def test_the_process_drops_what_the_script_set_for_a_replaced_copy(tree, python_env):
    _, installed, developed = tree
    venv = installed / ".venv" / "bin"
    python_env.update(
        PATH=f"{installed / 'bin'}:{venv}:{SYSTEM_PATH}",
        MATLABPATH=f"{installed / 'matlab' / 'extra'}:{installed / 'matlab'}:/keep/matlab",
        QXEEGPATH=str(installed),
        QXEEGLIB=str(installed / "lib"),
    )

    ge.register_extension_paths()

    # only what the script adds is dropped, not an environment activated there
    assert python_env["PATH"] == f"{developed / 'bin'}:{venv}:{SYSTEM_PATH}"
    assert python_env["MATLABPATH"] == "/keep/matlab"
    assert python_env["QXEEGPATH"] == str(developed)
    assert "QXEEGLIB" not in python_env


def test_a_link_to_the_copy_in_use_is_not_replaced(tree, python_env):
    tmp_path, installed, _ = tree
    linked = tmp_path / "linked" / "qx_eeg"
    linked.parent.mkdir()
    linked.symlink_to(installed)
    python_env["QUNEXEXTENSIONSFOLDERS"] = str(linked.parent)

    assert qx_extension_paths.overridden_extension_folders() == []


def test_the_registry_of_a_replaced_copy_is_not_read(tree, python_env, capsys):
    """Its commands would be imported from the other copy's code."""
    _, installed, developed = tree
    (installed / "qx_commands.yaml").write_text("commands: []\n", encoding="utf-8")

    assert qx_registry.discover_extension_registries() == []

    captured = capsys.readouterr()
    assert "qunex build_qx_extensions --extensions=eeg" in captured.err
    assert captured.out == ""

    registry = developed / "qx_commands.yaml"
    registry.write_text("commands: []\n", encoding="utf-8")
    qx_registry._warned.clear()

    assert qx_registry.discover_extension_registries() == [("extension:eeg", registry)]
    assert capsys.readouterr().err == ""
