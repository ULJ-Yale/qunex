#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Groups in list files: create_list copies them from the batch file, the reader
hands them on, and a filter selects by them.
"""

from pathlib import Path

import pytest

import qx_registry
import qx_utilities.general.batch_io as bio
import qx_utilities.general.exceptions as ge
from qx_utilities.general.utilities import create_list

from .utils import load_gmri

BATCH = """# a batch file
---
session: S01
subject: S01
group: control
age: 29
site: a:b

---
session: S02
subject: S02
group: patient
age: 34

---
session: S03
subject: S03
group: patient
"""


@pytest.fixture
def study(tmp_path):
    (tmp_path / "processing").mkdir()
    (tmp_path / "processing" / "batch.txt").write_text(BATCH)
    for session in ["S01", "S02", "S03"]:
        (tmp_path / "sessions" / session / "images" / "diffusion" / "whim").mkdir(parents=True)

    def run(**parameters):
        target = tmp_path / "processing" / "lists" / "study.list"
        create_list(
            studyfolder=str(tmp_path),
            batchfile=str(tmp_path / "processing" / "batch.txt"),
            listfile=str(target),
            overwrite="yes",
            **parameters,
        )
        return target

    run.root = tmp_path
    return run


def _body(path):
    return [e for e in path.read_text().splitlines() if e and not e.startswith("#")]


def test_the_fields_and_the_folder_are_written_for_each_session(study):
    target = study(sessions="S01,S02", info="group, age", results="diffusion/whim")

    sessions = study.root / "sessions"
    assert _body(target) == [
        "session id: S01",
        "    group:control",
        "    age:29",
        "    folder:%s" % (sessions / "S01" / "images" / "diffusion" / "whim"),
        "session id: S02",
        "    group:patient",
        "    age:34",
        "    folder:%s" % (sessions / "S02" / "images" / "diffusion" / "whim"),
    ]


def test_a_list_made_from_a_list_keeps_its_groups(study):
    first = study(info="group")
    second = study.root / "second.list"

    create_list(studyfolder=str(study.root), batchfile=str(first), listfile=str(second), info="group")

    assert _body(second) == _body(first)


def test_a_session_without_a_field_stops_the_list(study):
    with pytest.raises(ge.CommandFailed) as raised:
        study(info="group,age")

    assert "session S03 has no age" in raised.value.report
    assert not (study.root / "processing" / "lists" / "study.list").exists()


def test_a_value_the_list_can_not_hold_is_refused(study):
    with pytest.raises(ge.CommandFailed) as raised:
        study(sessions="S01", info="site")

    assert "session S01: site has a colon in it" in raised.value.report


@pytest.mark.parametrize("field", ["id", "session", "file", "profile", "roi", "a:b", "subject id"])
def test_a_field_another_reader_would_take_for_something_else_is_refused(study, field):
    """The MATLAB reader finds `file:` in `profile:`, and would read it as an image."""
    with pytest.raises(ge.CommandFailed) as raised:
        study(info="group," + field)

    assert "can not be added to a list file: %s" % field in "\n".join(raised.value.report)


def test_a_missing_folder_stops_the_list_unless_told_otherwise(study):
    with pytest.raises(ge.CommandFailed):
        study(results="diffusion/nothing")

    assert _body(study(results="diffusion/nothing", check="no"))[1].endswith("diffusion/nothing")


@pytest.mark.parametrize(
    "wanted, ids",
    [
        ("group:patient", ["S02", "S03"]),
        ("group:pat*", ["S02", "S03"]),
        ("group:control|group:patient", ["S01", "S02", "S03"]),
        ("group:patient&id:S03", ["S03"]),
        ("group:other", []),
    ],
)
def test_a_filter_selects_in_a_list_file_as_in_a_batch_file(study, wanted, ids):
    """The values of a list file are lists, which no filter ever matched."""
    listed, _ = bio.resolve(batchfile=str(study(info="group")), filter=wanted)
    batch, _ = bio.resolve(
        batchfile=str(study.root / "processing" / "batch.txt"), filter=wanted
    )

    assert [e["id"] for e in listed] == ids
    assert [e["id"] for e in batch] == ids
    assert [e["id"] for e in bio.SessionList(listed).filter_by_key("group", "patient")] == [
        e for e in ids if e != "S01"
    ]


def test_the_list_holds_all_the_sessions_when_made_from_the_command_line(study, monkeypatch):
    """gmri runs a command that declares `folder` or `sourcefolder` once per session."""
    # the registry is read once, so one that was read from another tree stays
    monkeypatch.setenv("QUNEXPATH", str(Path(__file__).resolve().parents[2]))
    monkeypatch.setattr(qx_registry, "_registry", None)
    target = study.root / "processing" / "lists" / "study.list"

    load_gmri().runCommand(
        "create_list",
        {
            "studyfolder": str(study.root),
            "batchfile": "processing/batch.txt",
            "info": "group",
            "results": "diffusion/whim",
            "listfile": "processing/lists/study.list",
        },
    )

    lines = _body(target)
    assert [e for e in lines if e.startswith("session")] == [f"session id: S0{i}" for i in (1, 2, 3)]
    assert len([e for e in lines if e.startswith("    folder:")]) == 3
