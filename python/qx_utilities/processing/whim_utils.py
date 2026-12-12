#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
``whim_utils.py``

What the FSL WHIM commands (fsl_whim_template, fsl_whim_metrics, fsl_whim_glm)
share: the one run and dry run flow, so the --test contract is kept in a single
place, the files a session needs, and the checks WHIM itself does not make.
"""

import hashlib
import json
import os
import os.path
import shlex
from datetime import datetime
from typing import Callable, Optional

import nibabel as nib
import numpy as np

import qx_utilities.general.exceptions as ge
import qx_utilities.processing.core as pc
from qx_utilities.general.log import ReportLog

# what a session needs, relative to its images folder
DIFFUSION = {
    "data": "diffusion/data.nii.gz",
    "bvals": "diffusion/bvals",
    "bvecs": "diffusion/bvecs",
}
MMORF_XFM = "mmorf/xfms/acpc_dc2mmorf.nii.gz"
MAP_HINT = 'map_hcp_data --mappings="diffusion,mmorf_xfms"'

# the last file `whim metrics` writes
LAST_METRIC = "BIC_std.nii.gz"

# what a command ran with, kept beside its results
RECORD = "qunex_whim.json"

# the files of a template `whim metrics` reads
TEMPLATE_FILES = ["n_fibres.nii.gz"] + [
    f"dyads_{i}_{e}.nii.gz" for i in (1, 2, 3) for e in ("mean", "var")
]
TEMPLATE_MASK = "template_mask.nii.gz"


class NotReady(Exception):
    """The command can not run. Every reason is already in the log."""


def study_log(name: str, options: dict) -> ReportLog:
    """The log of a study level command, with its opening lines."""
    log = ReportLog()
    log.rule()
    log.info(f"{name}: \n[started on {datetime.now().strftime('%A, %d. %B %Y %H:%M:%S')}]")
    log.action("Running", f"{name} ...", options["run"], level="info")
    return log


def ready(log, options: dict, name: str) -> str:
    """The end of a dry run."""
    log.step(f"{name} can be run")
    return "can be run"


def run_command(log, sinfo: dict, options: dict, command: str, name: str, body: Callable, unit: str = None) -> tuple:
    """
    Run the body of a command and turn what it raises into a report.

    Parameters:
        log: the command's log.
        sinfo: the session, or the first one of a study level command.
        options: the command's options.
        command: the QuNex command.
        name: the name in the summary.
        body: `body(log)` does the work and returns the end of the summary,
            as in "completed".
        unit: what the comlog is named after, by default the session.

    Returns:
        `(report, failed)`.
    """
    report, failed = f"{name} failed", 1
    try:
        pc.do_options_check(options, sinfo, command)
        with pc.combined_comlog(log, options, command, thread=unit or sinfo["id"]):
            report, failed = f"{name} {body(log)}", 0
    except NotReady:
        report = f"{name} cannot be run"
    except ge.CommandFailed as e:
        log.command_failed(e, name)
    except (pc.ExternalFailed, pc.NoSourceFolder) as errormessage:
        log.raw(str(errormessage))
    except Exception:
        log.unknown_error()
    return report, failed


def stop(log, *problems: str) -> None:
    """Report the problems and stop the command."""
    for problem in problems:
        log.error(problem)
    raise NotReady


def external(log, options: dict, name: str, command: list, result: str, *, folder: str = None, keep: bool = False) -> None:
    """
    Run an external command, or under --test report it.

    Parameters:
        log: the command's log.
        options: the command's options.
        name: what is being run, for the log.
        command: the command and its arguments.
        result: the file the command has to create.
        folder: the folder to run in, for a tool that writes into the current one.
        keep: whether to leave a result that is already there.
    """
    call = shlex.join(command)
    if folder:
        call = f"cd {shlex.quote(folder)} && {call}"

    if options["run"] != "run":
        log.step(name)
        log.detail(f"test, not run: {call}")
        return

    _, _, failed = pc.run_external_for_file(
        result, call, f"Running {name}", overwrite=not keep, task=name, shell=True, _log=log
    )
    if failed:
        raise pc.ExternalFailed(f"\nERROR: {name} did not create {result}!\n")


def remove(log, options: dict, paths: list) -> None:
    """Remove files of an earlier run, or under --test say which would go."""
    for path in paths:
        if not os.path.lexists(path):
            continue
        if options["run"] == "run":
            log.step(f"removing preexisting {path}")
            os.remove(path)
        else:
            log.detail(f"test, not removed: {path}")


def output_folder(options: dict, default: str) -> str:
    """The folder --whim_outdir names, else one in the study's analysis folder."""
    return os.path.abspath(
        options["whim_outdir"] or os.path.join(options["studyfolder"], "analysis", default)
    )


def images_folder(session: str, options: dict) -> str:
    return os.path.join(options["sessionsfolder"], session, "images" + options["img_suffix"])


def session_files(session: str, options: dict) -> dict:
    """The diffusion data and the warp of a session."""
    images = images_folder(session, options)
    files = {key: os.path.join(images, path) for key, path in DIFFUSION.items()}
    files["xfm"] = os.path.join(images, options["whim_xfm"] or MMORF_XFM)
    return files


def check_session_files(log, options: dict, files: dict) -> bool:
    """
    Report the files of a session that are missing.

    A dry run of map_hcp_data wrote nothing, so a dry run here reports them and
    carries on to name its tools.
    """
    missing = [e for e in files.values() if not os.path.exists(e)]
    for path in missing:
        if options["run"] == "run":
            log.error(f"{path} not found, run {MAP_HINT} first!")
        else:
            log.warning(f"{path} not found, {MAP_HINT} would map it.")
    return not missing or options["run"] != "run"


def check_model(log, options: dict, default: str, allowed: tuple) -> str:
    model = options["whim_model"] or default
    if model not in allowed:
        stop(log, f"whim_model is {model}, it has to be one of: {', '.join(allowed)}!")
    return model


def grid(path: str) -> tuple:
    """The shape and the affine of an image."""
    image = nib.load(path)
    return image.shape[:3], image.affine


def same_grid(one: str, other: str) -> bool:
    (shape1, affine1), (shape2, affine2) = grid(one), grid(other)
    return shape1 == shape2 and np.allclose(affine1, affine2, atol=1e-3)


def read_mask(path: str) -> np.ndarray:
    """The voxels of a mask. WHIM takes those of 1 or more, so this does too."""
    data = np.nan_to_num(np.asarray(nib.load(path).dataobj, dtype=np.float32))
    return (data[..., 0] if data.ndim == 4 else data) >= 1


def check_mask(log, path: str) -> int:
    """Stop on a mask that is missing or that WHIM would find empty."""
    if not os.path.exists(path):
        stop(log, f"the mask {path} does not exist!")
    voxels = int(read_mask(path).sum())
    if not voxels:
        stop(log, f"the mask {path} has no voxel of 1 or more!")
    log.detail(f"mask: {path}, {voxels} voxels")
    return voxels


def resample_warp(log, options: dict, session: str, mask: str, warp: str, target: str, *, keep: bool = False) -> None:
    """
    Write the warp of a session on the grid of the mask.

    WHIM indexes the warp's gradients with the voxels of the mask, so on
    another grid it rotates the fibres by those of some other place.
    """
    external(
        log,
        options,
        f"convertwarp, to bring the warp of {session} to the grid of the mask",
        ["convertwarp", f"--ref={mask}", f"--warp1={warp}", "--relout", f"--out={target}"],
        target,
        keep=keep,
    )


def count_shells(bvals: str) -> int:
    """How many shells there are, b0 images not counted."""
    values = np.sort(np.loadtxt(bvals).ravel())
    values = values[values > 100]
    return int(len(values) > 0) + int(np.sum(np.diff(values) > 200))


def checksum(paths: list) -> Optional[str]:
    """
    One checksum for the content of the files, whatever folder they are in.

    None when one is missing, which only a dry run gets to.
    """
    if not all(os.path.exists(e) for e in paths):
        return None
    digest = hashlib.md5(usedforsecurity=False)
    for path in paths:
        with open(path, "rb") as source:
            digest.update(source.read())
    return digest.hexdigest()


def read_record(folder: str) -> Optional[dict]:
    """What the results in the folder were made with, None when it is not known."""
    path = os.path.join(folder, RECORD)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as source:
        return json.load(source)


def write_record(folder: str, record: dict) -> None:
    with open(os.path.join(folder, RECORD), "w", encoding="utf-8") as target:
        json.dump(record, target, indent=2)
        target.write("\n")


def check_record(log, folder: str, record: dict) -> None:
    """
    Stop when the folder holds results that were made with other settings.

    Without this a rerun with another template, mask or set of sessions would
    find the results there and report them as its own.
    """
    previous = read_record(folder)
    changed = [e for e in record if previous is not None and previous.get(e) != record[e]]
    if changed:
        stop(
            log,
            f"{folder} holds results that were made with a different {', '.join(changed)}! "
            "Use --overwrite=yes to replace them, or write the new ones elsewhere.",
        )


def warn_if_older(log, result: str, sources: list) -> None:
    """Say so when a finished result is older than what it was made from."""
    made = os.path.getmtime(result)
    newer = [e for e in sources if os.path.exists(e) and os.path.getmtime(e) > made]
    if newer:
        log.warning(
            f"{newer[0]} has changed since the results were made, use --overwrite=yes to redo them!"
        )
