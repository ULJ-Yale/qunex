#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
The mapping configuration of map_hcp_data: that the shipped one is sound, what
a user's own one can do and what is refused, and how the mappings are chosen
and carried out.
"""

import os

import pytest

import qx_utilities.general.exceptions as ge
from qx_utilities.hcp import hcp_mapping as hm
from qx_utilities.hcp.map_hcp_data import map_hcp_data
from .utils import build_hcp_session, default_options

DEFAULTS = ["structural", "segmentation", "surface", "functional"]
MMORF = ["mmorf_xfms", "mmorf_structural", "mmorf_diffusion", "mmorf_surface"]


def _config(path, text):
    path.write_text(text)
    return str(path)


def _problems(tmp_path, files="", mapping="", top=""):
    """What reading a configuration with one mapping called `mine` complains about."""
    files = files or "      - {source: a, target: b}\n"
    text = f"{top}mappings:\n  mine:\n{mapping}    files:\n{files}"
    with pytest.raises(ge.CommandFailed) as raised:
        hm.read_config(_config(tmp_path / "config.yaml", text))
    return "\n".join(raised.value.report)


@pytest.fixture
def session(tmp_path):
    """A session with diffusion and MMORF data, and a run of map_hcp_data on it."""
    sinfo, sessionsfolder = build_hcp_session(str(tmp_path))
    hcp = os.path.join(sinfo["hcp"], sinfo["id"])
    for path in [
        "MNINonLinear/xfms/acpc_dc2standard.nii.gz",
        "MMORFNonLinear/xfms/acpc_dc2standard.nii.gz",
        "MMORFNonLinear/xfms/standard2acpc_dc.nii.gz",
        "MMORFNonLinear/Diffusion/data_FA.nii.gz",
        "MMORFNonLinear/Diffusion/data_tensor.nii.gz",
    ]:
        os.makedirs(os.path.dirname(os.path.join(hcp, path)), exist_ok=True)
        with open(os.path.join(hcp, path), "w") as f:
            f.write(path)

    def run(overwrite=False, **overrides):
        overrides.setdefault("run", "run")
        options = default_options(
            sessionsfolder=sessionsfolder,
            comlogs=str(tmp_path / "comlogs"),
            logtag="",
            command_ran="map_hcp_data",
            **overrides,
        )
        return map_hcp_data(sinfo, options, overwrite=overwrite)

    run.images = os.path.join(sessionsfolder, sinfo["id"], "images")
    run.hcp = hcp
    return run


def _mapped(images):
    """The files in the images folder, relative to it."""
    return sorted(
        os.path.relpath(os.path.join(folder, f), images)
        for folder, _, files in os.walk(images)
        for f in files
    )


# ------------------------------------------------------- the shipped one


def test_the_shipped_configuration_maps_by_default_what_was_always_mapped():
    mappings = hm.load_mappings()

    selected, everything = hm.select_mappings(mappings)

    assert [e.name for e in selected] == DEFAULTS
    assert not everything
    assert list(mappings) == DEFAULTS + ["diffusion"] + MMORF
    # every mapping can be carried out along with all the others
    assert hm.select_mappings(mappings, "all") == (list(mappings.values()), True)


def test_the_help_names_every_shipped_mapping():
    for name in hm.load_mappings():
        assert f"- '{name}'" in map_hcp_data.__doc__, name
    for key in (hm.MAPPING_KEYS | hm.FILE_KEYS) - {"default", "per"}:
        assert f"- '{key}'" in map_hcp_data.__doc__ or f"'{key}'" in map_hcp_data.__doc__, key
    for field in hm.SESSION_FIELDS + hm.BOLD_FIELDS:
        assert "{%s}" % field in map_hcp_data.__doc__, field


# ------------------------------------------------------ choosing mappings


def test_mappings_are_chosen_by_name_once_each():
    selected, everything = hm.select_mappings(hm.load_mappings(), "mmorf_xfms, diffusion,diffusion")

    assert [e.name for e in selected] == ["mmorf_xfms", "diffusion"]
    assert not everything


def test_an_unknown_mapping_is_named_along_with_the_ones_there_are():
    with pytest.raises(ge.CommandFailed) as raised:
        hm.select_mappings(hm.load_mappings(), "diffusion,difusion")

    report = "\n".join(raised.value.report)
    assert "no mapping named: difusion!" in report
    assert "mmorf_xfms" in report


def test_two_mappings_can_not_write_the_same_file(tmp_path):
    config = _config(
        tmp_path / "config.yaml",
        "mappings:\n  t1:\n    files:\n      - {source: a, target: structural//T1.nii.gz}\n",
    )
    mappings = hm.load_mappings(config)

    # only a problem when both are asked for
    hm.select_mappings(mappings, "t1")
    with pytest.raises(ge.CommandFailed) as raised:
        hm.select_mappings(mappings, "structural,t1")
    assert "structural and t1 both map to structural/T1.nii.gz" in "\n".join(raised.value.report)


# ------------------------------------------------- a configuration of one's own


def test_own_mappings_are_added_and_one_of_the_same_name_replaces(tmp_path):
    config = _config(
        tmp_path / "config.yaml",
        "mappings:\n"
        "  structural:\n    files:\n      - {source: other.nii.gz, target: structural/T1.nii.gz}\n"
        "  mine:\n    default: true\n    files:\n      - {source: a, target: b}\n",
    )

    mappings = hm.load_mappings(config)

    assert set(hm.load_mappings()) < set(mappings)
    assert mappings["structural"].files[0].sources == ("other.nii.gz",)
    # the replacement is not marked as default, and the new one is
    assert [e.name for e in hm.select_mappings(mappings)[0]] == [
        "segmentation", "surface", "functional", "mine",
    ]


@pytest.mark.parametrize(
    "files, said",
    [
        ("      - {source: a}\n", "target has to be a path"),
        ("      - {target: b}\n", "source has to be a path"),
        ("      - {source: [], target: b}\n", "source is empty"),
        ("      - just a name\n", "has to have a source and a target"),
        ("      - {source: a, target: /abs/b}\n", "inside the images folder: /abs/b"),
        ("      - {source: a, target: ../../b}\n", "inside the images folder: ../../b"),
        ("      - {source: a, target: 'b*'}\n", "can not be a pattern"),
        ("      - {source: 'a/*', target: b}\n", "has to be a folder"),
        ("      - {source: 'a/*', target: b/, action: movement}\n", "takes one file"),
        ("      - {source: 'a{oops}', target: b}\n", "unknown placeholder {oops}"),
        ("      - {source: 'a{bold}', target: b}\n", "needs `per: bold`"),
        ("      - {source: a, target: b, action: rm}\n", "unknown action `rm`"),
        ("      - {source: a, target: b, action: resample_to_bold}\n", "reference has to be a path"),
        ("      - {source: a, target: b, reference: c}\n", "only used by resample_to_bold"),
        ("      - {source: a, target: b, required: maybe}\n", "required has to be true or false"),
        ("      - {source: a, target: b, requird: no}\n", "unknown key `requird`"),
    ],
)
def test_a_file_that_can_not_be_mapped_is_refused(tmp_path, files, said):
    problems = _problems(tmp_path, files=files)

    assert said in problems
    assert "mine, file 1" in problems


@pytest.mark.parametrize(
    "mapping, top, said",
    [
        ("    per: session\n", "", "per can only be `bold`"),
        ("    default: perhaps\n", "", "default has to be true or false"),
        ("    defualt: true\n", "", "unknown key `defualt`"),
        ("", "mapings: 1\n", "unknown key `mapings`"),
    ],
)
def test_a_mapping_that_can_not_be_used_is_refused(tmp_path, mapping, top, said):
    assert said in _problems(tmp_path, mapping=mapping, top=top)


def test_all_the_problems_are_reported_together(tmp_path):
    problems = _problems(
        tmp_path, files="      - {source: 'a{x}', target: /b}\n      - {source: c}\n"
    )

    for said in ["{x}", "/b", "mine, file 2: target"]:
        assert said in problems


@pytest.mark.parametrize("text", ["", "- a\n", "mappings:\n", "mappings: [a]\n", "a: {\n"])
def test_a_file_that_is_no_configuration_is_refused(tmp_path, text):
    with pytest.raises(ge.CommandFailed):
        hm.read_config(_config(tmp_path / "config.yaml", text))


def test_a_configuration_that_is_not_there_fails_the_command(session):
    log = session(mapping_config="/no/such/file.yaml", mappings="diffusion")

    assert log.status[2] == 1
    assert "/no/such/file.yaml" in log.text
    assert _mapped(session.images) == []


def test_nothing_is_mapped_when_the_configuration_has_a_problem(session, tmp_path):
    config = _config(tmp_path / "c.yaml", "mappings:\n  mine:\n    files:\n      - {source: a}\n")

    log = session(mapping_config=config, mappings="diffusion")

    assert log.status[2] == 1
    assert _mapped(session.images) == []


# ---------------------------------------------------- carrying them out


def test_the_diffusion_and_mmorf_mappings(session):
    log = session(mappings="diffusion,mmorf_xfms,mmorf_diffusion")

    assert log.status[2] == 0, log.text
    assert _mapped(session.images) == [
        "diffusion/bvals",
        "diffusion/bvecs",
        "diffusion/data.nii.gz",
        "diffusion/nodif_brain_mask.nii.gz",
        "mmorf/diffusion/data_FA.nii.gz",
        "mmorf/diffusion/data_tensor.nii.gz",
        "mmorf/xfms/acpc_dc2mmorf.nii.gz",
        "mmorf/xfms/mmorf2acpc_dc.nii.gz",
    ]
    assert os.path.samefile(
        os.path.join(session.images, "mmorf/xfms/acpc_dc2mmorf.nii.gz"),
        os.path.join(session.hcp, "MMORFNonLinear/xfms/acpc_dc2standard.nii.gz"),
    )
    # the optional file is said to be missing, and is no error
    assert "grad_dev.nii.gz" in log.text
    assert "ERROR" not in log.text


def test_a_dry_run_maps_nothing_and_makes_no_folder(session):
    log = session(mappings="diffusion,mmorf_xfms", run="test")

    assert log.status[1:] == ("diffusion: would be mapped 4; mmorf_xfms: would be mapped 2", 0)
    assert _mapped(session.images) == []
    assert not os.path.exists(os.path.join(session.images, "diffusion"))
    assert not os.path.exists(os.path.join(session.images, "mmorf"))


def test_a_named_mapping_without_data_fails_and_all_skips_it(session):
    named = session(mappings="mmorf_structural")
    assert named.status[1:] == ("mmorf_structural: failed 1", 1)

    # nothing but the diffusion and some of the MMORF data is there
    log = session(mappings="all")
    assert log.status[2] == 0, log.text
    assert "mmorf_structural: no data" in log.status[1]
    assert "diffusion: mapped 4" in log.status[1]


def test_a_partly_missing_mapping_is_an_error_for_all_as_well(session):
    os.remove(os.path.join(session.hcp, "T1w/Diffusion/bvals"))

    log = session(mappings="all")

    assert log.status[2] == 1
    assert "source file does not exist [%s" % os.path.join(session.hcp, "T1w/Diffusion/bvals") in log.text


def test_files_already_mapped_are_kept_unless_overwritten(session):
    session(mappings="mmorf_xfms")
    warp = os.path.join(session.images, "mmorf/xfms/acpc_dc2mmorf.nii.gz")
    os.remove(warp)
    with open(warp, "w") as f:
        f.write("mine")

    assert session(mappings="mmorf_xfms").status[1] == "mmorf_xfms: present 2"
    with open(warp) as f:
        assert f.read() == "mine"

    assert session(mappings="mmorf_xfms", overwrite=True).status[1] == "mmorf_xfms: mapped 2"
    with open(warp) as f:
        assert f.read() == "MMORFNonLinear/xfms/acpc_dc2standard.nii.gz"


def test_the_configuration_in_the_help_works(session, tmp_path):
    """The example of the help and the wiki, for a mapping QuNex does not ship."""
    config = _config(
        tmp_path / "config.yaml",
        "mappings:\n  mni_xfms:\n    files:\n"
        "      - source: MNINonLinear/xfms/acpc_dc2standard.nii.gz\n"
        "        target: xfms/acpc_dc2standard.nii.gz\n",
    )

    log = session(mapping_config=config, mappings="mni_xfms")

    assert log.status[1:] == ("mni_xfms: mapped 1", 0), log.text
    assert _mapped(session.images) == ["xfms/acpc_dc2standard.nii.gz"]


def test_a_rewritten_file_never_changes_the_hcp_one(session, tmp_path):
    """A spec file mapped as a plain link before would be written through."""
    surface = os.path.join(session.hcp, "MNINonLinear", "fsaverage_LR32k")
    os.makedirs(surface)
    source = os.path.join(surface, "sess-01.32k_fs_LR.wb.spec")
    with open(source, "w") as f:
        f.write("sess-01.L.surf.gii")
    target = os.path.join(session.images, "segmentation/hcp/fsaverage_LR32k/32k_fs_LR.wb.spec")
    os.makedirs(os.path.dirname(target))
    os.link(source, target)

    log = session(mappings="surface", overwrite=True)

    assert log.status[2] == 0, log.text
    with open(source) as f:
        assert f.read() == "sess-01.L.surf.gii"
    with open(target) as f:
        assert f.read().strip() == "L.surf.gii"


def test_a_missing_default_file_fails_the_command(session):
    """A missing T1w image was reported as copied, and the command passed."""
    log = session(mappings="structural")

    assert log.status[1:] == ("structural: failed 1", 1)


def test_session_ids_are_never_read_as_patterns(tmp_path):
    entry = hm.MappedFile(sources=("in/{session}.*",), target="out/", strip_prefix=True)
    folder = tmp_path / "study[1]"
    (folder / "in").mkdir(parents=True)
    (folder / "in" / "S[1]x.L.gii").write_text("")
    (folder / "in" / "S1x.L.gii").write_text("")

    found, fallback = hm.find_sources(entry, str(folder), {"session": "S[1]x"})

    assert found == [str(folder / "in" / "S[1]x.L.gii")]
    assert not fallback
    assert hm.target_path(entry, found[0], "/images", {}) == "/images/out/L.gii"
