#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
The FSL WHIM commands: fsl_whim_template, fsl_whim_metrics and fsl_whim_glm.

No external tool is run. ``run`` replaces the call QuNex makes with one that
keeps the command line and writes the files the tool would, so what is tested
is what QuNex decides: which commands it runs, what it refuses, what it takes
as finished, what an overwrite removes and what a dry run says.
"""

import json
import os
import shlex
import subprocess

import nibabel as nib
import numpy as np
import pytest

import qx_utilities.processing.core as pc
import qx_utilities.processing.whim_utils as wu
from qx_utilities.processing.fsl_whim_glm import fsl_whim_glm
from qx_utilities.processing.fsl_whim_metrics import fsl_whim_metrics
from qx_utilities.processing.fsl_whim_template import fsl_whim_template

from .utils import default_options

SHAPE = (4, 4, 4)
AFFINE = np.diag([-2.0, 2, 2, 1])
TWO_SHELLS = "0 5 995 1000 1005 1995 2000\n"
GROUPS = ["control", "control", "control", "patient", "patient", "patient"]


def _image(path, data=1.0, affine=AFFINE, shape=SHAPE):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    nib.save(nib.Nifti1Image(np.broadcast_to(np.float32(data), shape).copy(), affine), path)


def _files(root):
    """Every file under `root`, with its size and mtime."""
    found = {}
    for dirpath, _, names in os.walk(root):
        for name in names:
            stat = os.stat(os.path.join(dirpath, name))
            found[os.path.relpath(os.path.join(dirpath, name), root)] = (stat.st_size, stat.st_mtime_ns)
    return found


def _argument(command, flag):
    return command[command.index(flag) + 1]


def _write_outputs(command):
    """The files a tool writes, the metrics differing between the sessions."""
    tool = command[:2] if command[0] == "whim" else command[:1]
    if tool == ["convertwarp"]:
        _image(command[-1].split("=")[1])
    elif tool == ["whim", "EM"]:
        folder = os.path.join(
            _argument(command, "--output"), "iteration_" + _argument(command, "--iters"), "group",
            _argument(command, "--model") + _argument(command, "--nf"),
        )
        _image(os.path.join(folder, "BIC.nii.gz"))
    elif tool == ["whim", "select"]:
        for name in wu.TEMPLATE_FILES:
            _image(os.path.join(_argument(command, "--output"), name))
    elif tool == ["whim", "metrics"]:
        folder = _argument(command, "--output")
        noise = np.random.default_rng(sum(folder.encode())).normal(size=SHAPE)
        for name in ("f_1", "f_2", "s_0", "dyads_1", "BIC"):
            data = noise.copy()
            data[0] = np.nan if name == "f_2" else 1
            _image(os.path.join(folder, f"{name}_std.nii.gz"), data)
            _image(os.path.join(folder, f"{name}_native.nii.gz"), data)
    elif tool == ["whim", "glm"]:
        for name in ("f_1", "f_2", "s_0", "BIC"):
            for kind in ("cope", "zscore"):
                _image(os.path.join(_argument(command, "--output"), f"{name}_{kind}.nii.gz"))
    else:
        _image([e for e in command if e.endswith(".nii.gz")][-1].split("=")[-1])
        if command[0] == "fast":
            _image(_argument(command, "-o") + "_pve_2.nii.gz")


@pytest.fixture
def study(tmp_path, monkeypatch):
    """Six sessions with mapped data, a template, and `run` to call a command."""

    class Study:
        root = tmp_path
        calls = []
        sessions = [
            {"id": f"S{i + 1}", "group": group, "age": str(20 + i * i)} for i, group in enumerate(GROUPS)
        ]
        template = str(tmp_path / "template")

        def images(self, session="S1"):
            return tmp_path / "sessions" / session / "images"

        def run(self, command, test=False, overwrite=False, sessions=None, **options):
            """Run a command, and return its log and the command lines it ran."""
            self.calls.clear()
            options = default_options(
                studyfolder=str(tmp_path), comlogs=str(tmp_path / "comlogs"),
                run="test" if test else "run", **options,
            )
            sessions = sessions or self.sessions
            if command is fsl_whim_metrics:
                # a copy for each, as general.process makes
                logs = [command(e, dict(options), overwrite) for e in sessions]
                log = next((e for e in logs if e.status[2]), logs[0])
            else:
                log = command(sessions, options, overwrite)
            return log, list(self.calls)

    def external(checkfile, run, description, overwrite=False, task=None, shell=True, _log=None):
        if overwrite or not os.path.exists(checkfile):
            command = shlex.split(run.split(" && ")[-1])
            Study.calls.append(command)
            _write_outputs(command)
        return None, "done", 0 if os.path.exists(checkfile) else 1

    monkeypatch.setattr(pc, "run_external_for_file", external)

    for session in Study.sessions:
        images = tmp_path / "sessions" / session["id"] / "images"
        _image(str(images / "diffusion" / "data.nii.gz"))
        (images / "diffusion" / "bvals").write_text(TWO_SHELLS)
        (images / "diffusion" / "bvecs").write_text("")
        _image(str(images / "mmorf" / "xfms" / "acpc_dc2mmorf.nii.gz"))
    for name in [*wu.TEMPLATE_FILES, wu.TEMPLATE_MASK]:
        _image(os.path.join(Study.template, name))

    # the T1w template the default mask is made from
    _image(str(tmp_path / "pipelines/global/templates/MMORF_T1_0.7mm_brain.nii.gz"))
    monkeypatch.setenv("HCPPIPEDIR", str(tmp_path / "pipelines"))
    # a run that knows its study is in it, and takes relative paths from there
    monkeypatch.chdir(tmp_path)
    return Study()


@pytest.fixture
def fitted(study):
    """The study after fsl_whim_metrics."""
    log, _ = study.run(fsl_whim_metrics, whim_template=study.template)
    assert log.status[2] == 0, log.text
    return study


# ---------------------------------------------------------------------------
# fsl_whim_template


def test_template_fits_one_to_three_fibres_and_selects(study):
    log, calls = study.run(fsl_whim_template, whim_ncores=8)

    out = study.root / "analysis" / "whim_template"
    assert log.status == ("Study", "FSL WHIM template completed", 0), log.text
    assert [e[0] for e in calls] == ["fast", "flirt", "applywarp", "fslmaths"] + ["convertwarp"] * 6 + ["whim"] * 4
    em = [e for e in calls if e[1] == "EM"]
    assert [_argument(e, "--nf") for e in em] == ["1", "2", "3"]
    for call in em:
        assert _argument(call, "--model") == "bas"
        assert _argument(call, "--iters") == "5"
        assert _argument(call, "--ncores") == "8"
        # WHIM would else submit the jobs on a cluster, and return before they ran
        assert _argument(call, "--pipeline_method") == "local"
    select = calls[-1]
    models = select[select.index("--modeldirs") + 1:select.index("--mask")]
    assert [os.path.relpath(e, out) for e in models] == [f"em/iteration_5/group/bas{i}" for i in (1, 2, 3)]
    assert nib.load(out / "template" / "template_mask.nii.gz").get_fdata().sum() == 64


def test_template_describes_the_selected_sessions_only(study):
    study.run(fsl_whim_template, sessions=study.sessions[1:3])

    tree = (study.root / "analysis/whim_template/data.tree").read_text().splitlines()
    assert tree[0] == "subject = S2, S3"
    assert str(study.root / "sessions/{subject}/images/diffusion") in tree
    assert "    data.nii.gz (dmri)" in tree
    assert "    {subject}.nii.gz (diff2std)" in tree


def test_template_takes_a_mask_and_a_warp_of_the_user(study):
    mask = str(study.root / "mask.nii.gz")
    _image(mask)
    for session in study.sessions:
        _image(str(study.images(session["id"]) / "xfms" / "mine.nii.gz"))

    log, calls = study.run(fsl_whim_template, whim_mask=mask, whim_xfm="xfms/mine.nii.gz", whim_outdir="out")

    assert log.status[2] == 0, log.text
    assert calls[0][:3] == ["convertwarp", f"--ref={mask}", f"--warp1={study.images()}/xfms/mine.nii.gz"]


def test_template_fits_the_voxels_of_a_mask_that_are_one(study):
    """As WHIM does, so a mask of probabilities does not go further than it says."""
    mask = str(study.root / "mask.nii.gz")
    soft = np.full(SHAPE, 0.6)
    _image(mask, soft)
    log, calls = study.run(fsl_whim_template, whim_mask=mask)
    assert (calls, log.status[2]) == ([], 1)
    assert "has no voxel of 1 or more" in log.text

    soft[:1] = 1
    _image(mask, soft)
    study.run(fsl_whim_template, whim_mask=mask)
    used = nib.load(study.root / "analysis/whim_template/template/template_mask.nii.gz")
    assert used.get_fdata().sum() == 16


def test_template_is_not_built_twice(study):
    study.run(fsl_whim_template)

    log, calls = study.run(fsl_whim_template)

    assert calls == []
    assert log.status[1:] == ("FSL WHIM template already completed", 0)


def test_template_that_was_stopped_goes_on(study):
    study.run(fsl_whim_template)
    out = study.root / "analysis/whim_template"
    (out / "template/template_mask.nii.gz").unlink()
    (out / "em/iteration_5/group/bas3/BIC.nii.gz").unlink()

    _, calls = study.run(fsl_whim_template)

    assert [e[:2] for e in calls] == [["whim", "EM"], ["whim", "select"]]


@pytest.mark.parametrize("change", [{"whim_model": "bas_diso"}, {"whim_iterations": 2}, {"sessions": slice(3)}])
def test_template_with_other_settings_does_not_pass_for_the_earlier_one(study, change):
    study.run(fsl_whim_template)
    if "sessions" in change:
        change = {"sessions": study.sessions[change["sessions"]]}

    log, calls = study.run(fsl_whim_template, **change)
    assert calls == []
    assert log.status[2] == 1
    assert "were made with a different" in log.text

    log, calls = study.run(fsl_whim_template, overwrite=True, **change)
    assert log.status[2] == 0, log.text
    assert [e[:2] for e in calls][-4:] == [["whim", "EM"]] * 3 + [["whim", "select"]]


@pytest.mark.parametrize(
    "options, expected",
    [
        # WHIM offers it here, and crashes on it
        ({"whim_model": "bas_dperp"}, "whim_model is bas_dperp"),
        ({"whim_iterations": 0}, "whim_iterations has to be 1 or more"),
        ({"whim_mask": "/no/mask.nii.gz"}, "/no/mask.nii.gz does not exist"),
    ],
)
def test_template_refuses(study, options, expected):
    log, calls = study.run(fsl_whim_template, **options)

    assert calls == []
    assert log.status[2] == 1
    assert expected in log.text


def test_template_needs_two_sessions(study):
    log, calls = study.run(fsl_whim_template, sessions=study.sessions[:1])

    assert (calls, log.status[2]) == ([], 1)


# ---------------------------------------------------------------------------
# fsl_whim_metrics


def test_metrics_resamples_the_warp_and_fits(study):
    log, calls = study.run(fsl_whim_metrics, sessions=study.sessions[:1], whim_template=study.template)

    out = str(study.images() / "diffusion" / "whim")
    assert log.status == ("S1", "FSL WHIM metrics completed", 0), log.text
    warp, fit = calls
    # WHIM takes the rotation of a fibre by the voxel of the mask
    assert f"--ref={study.template}/template_mask.nii.gz" in warp
    assert f"--warp1={study.images()}/mmorf/xfms/acpc_dc2mmorf.nii.gz" in warp
    assert fit[:2] == ["whim", "metrics"]
    assert _argument(fit, "--xfm") == warp[-1].split("=")[1]
    assert _argument(fit, "--mask") == f"{study.template}/template_mask.nii.gz"
    assert _argument(fit, "--output") == out
    assert _argument(fit, "--model") == "bas_dperp"


def test_metrics_of_a_template_without_a_mask_use_all_of_it(study):
    os.remove(os.path.join(study.template, wu.TEMPLATE_MASK))

    _, calls = study.run(fsl_whim_metrics, sessions=study.sessions[:1], whim_template=study.template)

    assert _argument(calls[1], "--mask") == f"{study.template}/n_fibres.nii.gz"


def test_metrics_need_a_template(study):
    log, calls = study.run(fsl_whim_metrics, sessions=study.sessions[:1])
    assert (calls, log.status[2]) == ([], 1)
    assert "whim_template is not given" in log.text

    os.remove(os.path.join(study.template, "dyads_2_var.nii.gz"))
    log, calls = study.run(fsl_whim_metrics, sessions=study.sessions[:1], whim_template=study.template)
    assert (calls, log.status[2]) == ([], 1)
    assert "it has no dyads_2_var.nii.gz" in log.text


@pytest.mark.parametrize("change", [{"shape": (5, 4, 4)}, {"affine": np.diag([-1.0, 1, 1, 1])}])
def test_metrics_need_the_mask_on_the_grid_of_the_template(study, change):
    mask = str(study.root / "mask.nii.gz")
    _image(mask, **change)

    log, calls = study.run(
        fsl_whim_metrics, sessions=study.sessions[:1], whim_template=study.template, whim_mask=mask
    )

    assert (calls, log.status[2]) == ([], 1)
    assert "is not on the grid of the template" in log.text


def test_metrics_name_the_mapping_that_is_missing(study):
    os.remove(study.images() / "mmorf" / "xfms" / "acpc_dc2mmorf.nii.gz")

    log, calls = study.run(fsl_whim_metrics, sessions=study.sessions[:1], whim_template=study.template)

    assert (calls, log.status[2]) == ([], 1)
    assert 'run map_hcp_data --mappings="diffusion,mmorf_xfms" first!' in log.text


@pytest.mark.parametrize("bvals, warned", [("0 995 1000 1005\n", True), (TWO_SHELLS, False)])
def test_metrics_warn_about_a_single_shell(study, bvals, warned):
    (study.images() / "diffusion" / "bvals").write_text(bvals)

    log, _ = study.run(fsl_whim_metrics, sessions=study.sessions[:1], whim_template=study.template)

    assert ("has a single shell" in log.text) is warned


def test_metrics_of_another_template_do_not_pass_for_the_earlier_ones(fitted):
    one = fitted.sessions[:1]
    assert fitted.run(fsl_whim_metrics, sessions=one, whim_template=fitted.template)[1] == []

    _image(os.path.join(fitted.template, "dyads_1_mean.nii.gz"), 0.5)
    log, calls = fitted.run(fsl_whim_metrics, sessions=one, whim_template=fitted.template)

    assert (calls, log.status[2]) == ([], 1)
    assert "were made with a different template" in log.text


def test_metrics_overwrite_removes_those_the_new_model_does_not_have(fitted):
    folder = fitted.images() / "diffusion" / "whim"
    _image(str(folder / "d_per_1_std.nii.gz"))
    (folder / "notes.txt").write_text("mine")

    log, _ = fitted.run(
        fsl_whim_metrics, overwrite=True, sessions=fitted.sessions[:1],
        whim_template=fitted.template, whim_model="bas",
    )

    assert log.status[2] == 0, log.text
    assert not (folder / "d_per_1_std.nii.gz").exists()
    assert (folder / "f_1_std.nii.gz").exists()
    assert (folder / "notes.txt").exists()
    assert json.loads((folder / wu.RECORD).read_text())["model"] == "bas"


def test_metrics_do_not_offer_the_model_that_fails(study):
    """`whim metrics --model bas_diso` fails on any data."""
    log, calls = study.run(
        fsl_whim_metrics, sessions=study.sessions[:1], whim_template=study.template, whim_model="bas_diso"
    )

    assert (calls, log.status[2]) == ([], 1)


# ---------------------------------------------------------------------------
# fsl_whim_glm


def _data(study, metric):
    return np.array([
        nib.load(study.images(e["id"]) / "diffusion/whim" / f"{metric}_std.nii.gz").get_fdata()
        for e in study.sessions
    ])


def test_glm_compares_the_groups(fitted):
    log, calls = fitted.run(fsl_whim_glm, whim_contrasts="control>patient")

    out = fitted.root / "analysis" / "whim"
    assert log.status == ("Study", "FSL WHIM GLM completed", 0), log.text
    (glm,) = calls
    folders = [str(fitted.images(e["id"]) / "diffusion/whim") for e in fitted.sessions]
    assert glm[glm.index("--subjectdirs") + 1:glm.index("--mask")] == folders
    assert _argument(glm, "--mask") == f"{fitted.template}/template_mask.nii.gz"

    data = _data(fitted, "f_1")
    a, b = data[:3], data[3:]
    effect = a.mean(axis=0) - b.mean(axis=0)
    error = np.sqrt((a.var(axis=0, ddof=1) + b.var(axis=0, ddof=1)) / 3)
    with np.errstate(invalid="ignore"):
        expected = effect / error
    cope, t = (nib.load(out / f"f_1_{e}.nii.gz") for e in ("cope", "tstat"))
    assert np.allclose(t.affine, AFFINE)
    assert np.allclose(np.squeeze(t.get_fdata())[1:], expected[1:], atol=1e-3)
    assert np.allclose(np.squeeze(cope.get_fdata())[1:], effect[1:], atol=1e-5)


def test_glm_prepares_palm(fitted):
    log, _ = fitted.run(fsl_whim_glm, whim_covariates="age")

    palm = fitted.root / "analysis/whim/palm"
    image, mask = nib.load(palm / "f_2.nii.gz"), nib.load(palm / "f_2_mask.nii.gz")
    assert image.shape == SHAPE + (6,)
    assert mask.shape == SHAPE
    # a fibre that some session does not have is left out
    assert mask.get_fdata()[0].sum() == 0 and mask.get_fdata()[1:].sum() == 48
    assert np.isfinite(image.get_fdata()).all()
    assert np.allclose(np.moveaxis(image.get_fdata(), -1, 0)[:, 1:], _data(fitted, "f_2")[:, 1:])
    assert np.loadtxt(palm / "design_d.csv", delimiter=",").shape == (6, 3)
    assert np.loadtxt(palm / "design_t.csv", delimiter=",").tolist() == [[1, -1, 0], [-1, 1, 0]]
    # run_palm removes the images its root is the start of, the input must not be one
    root = log.text.split("--root=")[1].split()[0]
    assert not str(palm / "f_1.nii.gz").startswith(root)


def test_glm_leaves_out_what_is_not_a_metric(fitted):
    fitted.run(fsl_whim_glm)

    out = fitted.root / "analysis/whim"
    assert sorted(e.name for e in out.glob("*_tstat.nii.gz")) == ["f_1_tstat.nii.gz", "f_2_tstat.nii.gz"]


def test_glm_takes_the_folder_of_a_list_file(fitted):
    moved = []
    for session in fitted.sessions:
        folder = fitted.root / "elsewhere" / session["id"]
        folder.parent.mkdir(exist_ok=True)
        (fitted.images(session["id"]) / "diffusion/whim").rename(folder)
        moved.append({"id": session["id"], "group": [session["group"]], "folder": [str(folder)]})

    log, calls = fitted.run(fsl_whim_glm, sessions=moved)

    assert log.status[2] == 0, log.text
    assert str(fitted.root / "elsewhere/S1") in calls[0]
    rows = (fitted.root / "analysis/whim/sessions.txt").read_text().splitlines()
    assert rows[0] == f"S1\t{fitted.root}/elsewhere/S1"


def test_glm_takes_a_design_of_the_user(fitted):
    (fitted.root / "d.csv").write_text("1,0\n1,0\n1,0\n0,1\n0,1\n0,1\n")
    (fitted.root / "c.csv").write_text("1,-1\n")
    own = {"whim_design": str(fitted.root / "d.csv"), "whim_contrast_file": str(fitted.root / "c.csv")}

    assert fitted.run(fsl_whim_glm, **own)[0].status[2] == 0

    for wrong in ({"whim_design": own["whim_design"]}, {**own, "whim_covariates": "age"}):
        log, calls = fitted.run(fsl_whim_glm, whim_outdir="other", **wrong)
        assert (calls, log.status[2]) == ([], 1)


def test_glm_stops_on_sessions_that_do_not_go_together(fitted):
    fitted.run(
        fsl_whim_metrics, overwrite=True, sessions=fitted.sessions[:1],
        whim_template=fitted.template, whim_model="bas",
    )

    log, calls = fitted.run(fsl_whim_glm)

    assert (calls, log.status[2]) == ([], 1)
    assert "fitted with a different model: S1 and S2, S3, S4, S5, S6!" in log.text


def test_glm_names_the_sessions_without_metrics(fitted):
    os.remove(fitted.images("S2") / "diffusion/whim" / wu.LAST_METRIC)

    log, calls = fitted.run(fsl_whim_glm)

    assert (calls, log.status[2]) == ([], 1)
    assert f"{fitted.images('S2')}/diffusion/whim has no WHIM metrics, run fsl_whim_metrics first!" in log.text


def test_glm_with_another_design_does_not_pass_for_the_earlier_one(fitted):
    fitted.run(fsl_whim_glm)
    assert fitted.run(fsl_whim_glm)[1] == []

    log, calls = fitted.run(fsl_whim_glm, whim_covariates="age")

    assert (calls, log.status[2]) == ([], 1)
    assert "were made with a different design, contrasts!" in log.text


def test_glm_overwrite_keeps_the_results_of_palm(fitted):
    fitted.run(fsl_whim_glm)
    palm = fitted.root / "analysis/whim/palm"
    _image(str(palm / "results" / "f_1_reg_tstat_c1.nii.gz"))
    _image(str(fitted.root / "analysis/whim/whim/d_per_1_cope.nii.gz"))
    _image(str(fitted.root / "analysis/whim/d_per_1_tstat.nii.gz"))

    log, _ = fitted.run(fsl_whim_glm, overwrite=True, whim_covariates="age")

    assert log.status[2] == 0, log.text
    assert (palm / "results" / "f_1_reg_tstat_c1.nii.gz").exists()
    assert not (fitted.root / "analysis/whim/d_per_1_tstat.nii.gz").exists()


# ---------------------------------------------------------------------------
# dry runs


@pytest.fixture
def no_external(monkeypatch):
    def fatal(*args, **kwargs):
        raise AssertionError("a dry run executed an external command")

    monkeypatch.setattr(pc, "run_external_for_file", fatal)
    for name in ("run", "call", "Popen", "check_call", "check_output"):
        monkeypatch.setattr(subprocess, name, fatal)


@pytest.mark.parametrize("overwrite", [False, True])
@pytest.mark.parametrize(
    "command, tools",
    [
        (fsl_whim_template, ["fast ", "convertwarp ", "whim EM ", "whim select "]),
        (fsl_whim_metrics, ["convertwarp ", "whim metrics "]),
        (fsl_whim_glm, ["whim glm "]),
    ],
)
def test_dry_run_names_the_tools_and_changes_nothing(fitted, no_external, command, tools, overwrite):
    options = {"whim_template": fitted.template}
    if command is fsl_whim_metrics:
        options["whim_name"] = "whim" if overwrite else "new"
    before = _files(fitted.root)

    log, _ = fitted.run(command, test=True, overwrite=overwrite, **options)

    assert log.status[2] == 0, log.text
    assert log.status[1].endswith("can be run")
    for tool in tools:
        assert f"test, not run: {tool}" in log.text or f"&& {tool}" in log.text
    assert _files(fitted.root) == before
    if command is fsl_whim_metrics and overwrite:
        assert f"test, not removed: {fitted.images()}/diffusion/whim/{wu.LAST_METRIC}" in log.text


def test_dry_run_of_the_whole_chain_before_any_of_it_has_run(study, no_external):
    """So that a recipe can be tested: each step reports what it waits for."""
    for session in study.sessions:
        for name in ("diffusion/data.nii.gz", "mmorf/xfms/acpc_dc2mmorf.nii.gz"):
            os.remove(study.images(session["id"]) / name)
    before = _files(study.root)

    for command, expected in [
        (fsl_whim_template, "would map it."),
        (fsl_whim_metrics, "fsl_whim_template would write it."),
        (fsl_whim_glm, "fsl_whim_metrics would write them."),
    ]:
        log, _ = study.run(command, test=True, whim_template="analysis/whim_template/template")
        assert log.status[2] == 0, log.text
        assert expected in log.text
        assert "test, not run: " in log.text

    assert _files(study.root) == before
