#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
``dwi_probtrackx_dense_gpu``, run with stub tools, through the
``run_matrix<N>.sh`` and ``post_proc_matrix<N>.sh`` scripts it calls.

The tracking runs on the GPU and the post-processing on the CPU, so the two
can be run as separate jobs: ``--postprocess=no`` only tracks, and
``--postprocess=only`` only post-processes what an earlier run tracked. A run
with the default ``--postprocess=yes`` does both, and after a failed
post-processing does not track again. ``probtrackx2_gpu``, ``wb_command`` and
``gzip`` are stubs that record their calls; the ``gzip`` stub writes a sparse
file large enough for the size check of the dense connectome.
"""

import pytest

from tests.test_bash_scripts import REPO, reported, run_script, write_stub

DENSE = REPO / "bash" / "qx_utilities" / "diffusion_tractography_dense"


@pytest.fixture
def study(tmp_path):
    """A study with one session, and the stub tools the scripts call."""
    study = tmp_path / "study"
    (study / "sessions" / "S1" / "hcp" / "S1" / "MNINonLinear" / "Results").mkdir(parents=True)
    calls = tmp_path / "calls.txt"
    stubs = tmp_path / "stubs"
    # a failing probtrackx leaves a partial matrix behind, as one that is
    # stopped while it writes it does
    write_stub(
        stubs,
        "probtrackx2_gpu",
        f'echo probtrackx >> "{calls}"\n'
        'for a in "$@"; do case "$a" in\n'
        '  --dir=*) dir="${a#--dir=}" ;; --omatrix1) n=1 ;; --omatrix3) n=3 ;;\n'
        "esac; done\n"
        'echo "1 1 1" > "$dir/fdt_matrix$n.dot"\n'
        f'[ -f "{tmp_path}/fail_probtrackx" ] && exit 1\n'
        'echo 100 > "$dir/waytotal"',
    )
    write_stub(
        stubs,
        "wb_command",
        f'echo "wb_command $1" >> "{calls}"\n'
        f'[ -f "{tmp_path}/fail_wb" ] && exit 1\n'
        'for a in "$@"; do case "$a" in *.nii) [ -e "$a" ] || echo cifti > "$a" ;; esac; done',
    )
    write_stub(
        stubs,
        "gzip",
        'case " $* " in *" -d "*)\n'
        '  for a in "$@"; do case "$a" in *.gz) mv "$a" "${a%.gz}" ;; esac; done; exit 0 ;;\n'
        "esac\n"
        'for a in "$@"; do case "$a" in --*) ;; *)\n'
        '  [ -f "$a" ] || { echo "gzip: $a: No such file" >&2; exit 1; }\n'
        '  truncate -s 100000001 "$a.gz" && rm "$a" ;;\n'
        "esac; done",
    )
    return study, calls


def tractography(study):
    return study / "sessions" / "S1" / "hcp" / "S1" / "MNINonLinear" / "Results" / "Tractography"


def run_probtrackx(tmp_path, study, calls, *args, matrix="3"):
    """Run the command for one matrix, and the tools it called."""
    if calls.exists():
        calls.unlink()
    result = run_script(
        tmp_path,
        "dwi_probtrackx_dense_gpu",
        [f"--studyfolder={study}", "--sessions=S1", f"--omatrix{matrix}=yes", *args],
        FSLBINDIR=str(tmp_path / "stubs"),
        WORKBENCHDIR=str(tmp_path / "stubs"),
        FSLDIR=str(tmp_path / "fsl"),
        HCPPIPEDIR_dMRITractFull=str(DENSE),
        QUNEXLIBRARYETC=str(tmp_path / "etc"),
    )
    called = calls.read_text().split("\n") if calls.exists() else []
    return result, {line.split()[0] for line in called if line}


@pytest.mark.parametrize("matrix", ["1", "3"])
def test_probtrackx_tracks_and_post_processes(study, tmp_path, matrix):
    study, calls = study

    result, called = run_probtrackx(tmp_path, study, calls, matrix=matrix)

    assert result.returncode == 0, result.stdout + result.stderr
    assert called == {"probtrackx", "wb_command"}
    assert (tractography(study) / f"Conn{matrix}.dconn.nii.gz").is_file()
    assert "Post-processing: yes" in reported(result)


@pytest.mark.parametrize("matrix", ["1", "3"])
def test_probtrackx_tracks_and_post_processes_in_separate_runs(study, tmp_path, matrix):
    study, calls = study
    folder = tractography(study)

    result, called = run_probtrackx(tmp_path, study, calls, "--postprocess=no", matrix=matrix)
    assert result.returncode == 0, result.stdout + result.stderr
    assert called == {"probtrackx"}
    assert (folder / f"Mat{matrix}_tracking.done").is_file()
    assert not (folder / f"Conn{matrix}.dconn.nii.gz").exists()

    # a tracked matrix is not tracked again
    result, called = run_probtrackx(tmp_path, study, calls, "--postprocess=no", matrix=matrix)
    assert result.returncode == 0, result.stdout + result.stderr
    assert called == set()

    result, called = run_probtrackx(tmp_path, study, calls, "--postprocess=only", matrix=matrix)
    assert result.returncode == 0, result.stdout + result.stderr
    assert called == {"wb_command"}
    assert (folder / f"Conn{matrix}.dconn.nii.gz").is_file()


def test_probtrackx_post_processes_only_a_tracked_matrix(study, tmp_path):
    study, calls = study

    result, called = run_probtrackx(tmp_path, study, calls, "--postprocess=only")
    assert result.returncode == 1, result.stdout
    assert called == set()
    assert "has not been tracked for S1" in result.stdout

    # a tracking that failed leaves a matrix, but does not mark it as tracked
    (tmp_path / "fail_probtrackx").touch()
    result, called = run_probtrackx(tmp_path, study, calls, "--postprocess=no")
    assert result.returncode == 1, result.stdout
    assert (tractography(study) / "fdt_matrix3.dot").is_file()

    result, called = run_probtrackx(tmp_path, study, calls, "--postprocess=only")
    assert result.returncode == 1, result.stdout
    assert called == set()


def test_probtrackx_redoes_a_failed_post_processing_without_tracking(study, tmp_path):
    study, calls = study

    (tmp_path / "fail_wb").touch()
    result, called = run_probtrackx(tmp_path, study, calls)
    assert result.returncode == 1, result.stdout
    assert called == {"probtrackx", "wb_command"}
    # the post-processing stops at the step that failed, before it compresses
    # the matrix it did not convert
    assert calls.read_text().count("wb_command") == 1
    assert (tractography(study) / "fdt_matrix3.dot").is_file()

    (tmp_path / "fail_wb").unlink()
    result, called = run_probtrackx(tmp_path, study, calls)
    assert result.returncode == 0, result.stdout + result.stderr
    assert called == {"wb_command"}
    assert (tractography(study) / "Conn3.dconn.nii.gz").is_file()


def test_probtrackx_overwrite_keeps_the_tracking_only_for_post_processing(study, tmp_path):
    study, calls = study
    folder = tractography(study)
    result, _ = run_probtrackx(tmp_path, study, calls)
    assert result.returncode == 0, result.stdout + result.stderr
    # the post-processing compresses the matrix it converted
    assert (folder / "fdt_matrix3.dot.gz").is_file()
    assert not (folder / "fdt_matrix3.dot").exists()

    result, called = run_probtrackx(
        tmp_path, study, calls, "--postprocess=only", "--overwrite=yes"
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert called == {"wb_command"}
    assert (folder / "Conn3.dconn.nii.gz").is_file()

    result, called = run_probtrackx(tmp_path, study, calls, "--overwrite=yes")
    assert result.returncode == 0, result.stdout + result.stderr
    assert called == {"probtrackx", "wb_command"}


def test_probtrackx_refuses_an_unknown_postprocess_value(study, tmp_path):
    study, calls = study

    result, called = run_probtrackx(tmp_path, study, calls, "--postprocess=later")

    assert result.returncode == 1
    assert "--postprocess has to be yes, no or only" in result.stdout
    assert called == set()
