#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
``fsl_whim_template.py``

The FSL WHIM template command: a group template of the fibres in each voxel,
which fsl_whim_metrics fits to the sessions.
"""

import glob
import os
import os.path

import nibabel as nib
import numpy as np

import qx_utilities.processing.whim_utils as wu


def _white_matter_mask(log, options: dict, folder: str, keep: bool) -> str:
    """
    A 2 mm white matter mask in the space of HCP's MMORF templates.

    The WHIM template is limited to white matter, which FAST finds on the T1w
    template, as in the WHIM paper.
    """
    pipelines = os.environ.get("HCPPIPEDIR", "")
    t1 = os.path.join(pipelines, "global", "templates", "MMORF_T1_0.7mm_brain.nii.gz")
    if not os.path.exists(t1):
        wu.stop(log, f"{t1} not found, set HCPPIPEDIR or name a mask with --whim_mask!")

    def path(name):
        return os.path.join(folder, name + ".nii.gz")

    steps = [
        (
            "FAST, to find the white matter of the MMORF template",
            ["fast", "-t", "1", "-n", "3", "-o", os.path.join(folder, "T1"), t1],
            "T1_pve_2",
        ),
        (
            "flirt, to make a 2 mm grid",
            ["flirt", "-in", t1, "-ref", t1, "-applyisoxfm", "2", "-out", path("T1_2mm")],
            "T1_2mm",
        ),
        (
            "applywarp, to bring the white matter to the 2 mm grid",
            ["applywarp", "--usesqform", f"--in={path('T1_pve_2')}", f"--ref={path('T1_2mm')}"]
            + ["--super", "--superlevel=a", f"--out={path('white_matter_2mm')}"],
            "white_matter_2mm",
        ),
        (
            "fslmaths, to make the white matter mask",
            ["fslmaths", path("white_matter_2mm"), "-thr", "0.5", "-bin", path("mask")],
            "mask",
        ),
    ]
    for name, command, result in steps:
        wu.external(log, options, name, command, path(result), keep=keep)
    return path("mask")


def _file_tree(sessions: list, options: dict, warps: str) -> str:
    """The description of the data WHIM reads, in the format of file-tree."""
    files = wu.session_files("{subject}", options)
    lines = [f"subject = {', '.join(e['id'] for e in sessions)}", ""]
    for key, name in [("data", "dmri"), ("bvals", "bvals"), ("bvecs", "bvecs")]:
        lines += [os.path.dirname(files[key]), f"    {os.path.basename(files[key])} ({name})"]
    lines += [warps, "    {subject}.nii.gz (diff2std)"]
    return "\n".join(lines) + "\n"


def _template(sessions: list, options: dict, overwrite: bool, log) -> str:
    model = wu.check_model(log, options, "bas", ("bas", "bas_diso"))
    if len(sessions) < 2:
        wu.stop(log, "a template needs at least two sessions!")
    if options["whim_iterations"] < 1:
        wu.stop(log, "whim_iterations has to be 1 or more!")

    outdir = wu.output_folder(options, "whim_template")
    folders = {e: os.path.join(outdir, e) for e in ("mask", "warps", "em", "template")}
    finished = os.path.join(folders["template"], wu.TEMPLATE_MASK)
    log.step(f"building a template from {len(sessions)} sessions in {outdir}")

    files = {e["id"]: wu.session_files(e["id"], options) for e in sessions}
    ready = [wu.check_session_files(log, options, e) for e in files.values()]
    if not all(ready):
        raise wu.NotReady

    mask = options["whim_mask"]
    if mask:
        mask = os.path.abspath(mask)
        wu.check_mask(log, mask)

    # an EM that was stopped goes on from where it was, so it has to be the same
    record = {
        "sessions": list(files),
        "model": model,
        "iterations": options["whim_iterations"],
        "mask": wu.checksum([mask]) if mask else "white matter of the MMORF template",
    }
    if not overwrite:
        wu.check_record(log, outdir, record)
        if os.path.exists(finished):
            wu.warn_if_older(log, finished, [p for e in files.values() for p in e.values()])
            log.step(f"the template is already there: {folders['template']}")
            return "already completed"

    if options["run"] == "run":
        for folder in folders.values():
            os.makedirs(folder, exist_ok=True)
    if overwrite:
        # WHIM keeps each image of an earlier run it finds. em holds nothing else
        earlier = glob.glob(os.path.join(folders["em"], "iteration_*", "**", "*.nii.gz"), recursive=True)
        if earlier:
            log.step(f"removing the {len(earlier)} images of an earlier run in {folders['em']}")
        if options["run"] == "run":
            for path in earlier:
                os.remove(path)
        wu.remove(log, options, [finished])
    if options["run"] == "run":
        wu.write_record(outdir, record)

    mask = mask or _white_matter_mask(log, options, folders["mask"], keep=not overwrite)
    for session, paths in files.items():
        target = os.path.join(folders["warps"], f"{session}.nii.gz")
        wu.resample_warp(log, options, session, mask, paths["xfm"], target, keep=not overwrite)

    _run_em(log, options, sessions, outdir, folders, mask, model)

    if options["run"] != "run":
        return wu.ready(log, options, "FSL WHIM template")

    # written last, so it also tells that the template is complete
    image = nib.load(mask)
    voxels = nib.Nifti1Image(wu.read_mask(mask).astype(np.uint8), image.affine)
    nib.save(voxels, finished)
    _report_fibres(log, folders["template"], finished)
    return "completed"


def _run_em(log, options: dict, sessions: list, outdir: str, folders: dict, mask: str, model: str) -> None:
    """Fit 1, 2 and 3 fibres to the group and take the best in each voxel."""
    tree = os.path.join(outdir, "data.tree")
    if options["run"] == "run":
        with open(tree, "w", encoding="utf-8") as target:
            target.write(_file_tree(sessions, options, folders["warps"]))

    iterations = options["whim_iterations"]
    models = []
    for fibres in (1, 2, 3):
        result = os.path.join(
            folders["em"], f"iteration_{iterations}", "group", f"{model}{fibres}"
        )
        models.append(result)
        command = ["whim", "EM", "--file-tree", tree, "--mask", mask, "--model", model]
        command += ["--nf", str(fibres), "--iters", str(iterations), "--output", folders["em"]]
        # where there is a cluster WHIM would else submit the jobs and return
        command += ["--pipeline_method", "local", "--ncores", str(options["whim_ncores"])]
        wu.external(
            log,
            options,
            f"whim EM with {fibres} fibre(s)",
            command,
            os.path.join(result, "BIC.nii.gz"),
            # it writes a drawing of its pipeline into the current folder
            folder=outdir,
            keep=True,
        )

    wu.external(
        log,
        options,
        "whim select, to choose the number of fibres",
        ["whim", "select", "--modeldirs", *models, "--mask", mask]
        + ["--criterion", "BIC", "--output", folders["template"]],
        os.path.join(folders["template"], "n_fibres.nii.gz"),
    )


def _report_fibres(log, template: str, mask: str) -> None:
    count = np.squeeze(nib.load(os.path.join(template, "n_fibres.nii.gz")).get_fdata())
    count = count[wu.read_mask(mask)]
    log.step(f"the template is in {template}")
    for fibres in (1, 2, 3):
        log.detail(f"voxels with {fibres} fibre(s): {int(np.sum(count == fibres))}")


def fsl_whim_template(sessions, options, overwrite=False, thread=0):
    """
    ``fsl_whim_template [studyfolder=<path to study folder>] [sessionsfolder=<studyfolder>/sessions] [... processing options]``

    Build a group template for FSL WHIM: how many fibres cross in each voxel of
    white matter and where they point.

    ..  qx_command:
        type: processing.study

    Description:
        The template is what makes fibre 1, 2 or 3 the same tract in every
        session, so fsl_whim_metrics requires one. The command fits 1, 2 and 3
        fibres to all the given sessions together (whim EM) and takes the number
        that fits best in each voxel (whim select).

        Use it once per study, on all of its sessions or on a balanced
        selection of 20 or more of them. The template has to be in the space the
        sessions are registered to. The one that the authors of WHIM provide is
        in the OMM-1 space, which is about 4 mm off the space of HCP MMORF, so it
        does not fit data registered with hcp_mmorf.

    Parameters:
        --batchfile (str, default ''):
            The batch.txt file with all the sessions information.

        --sessions (str, default ''):
            A list of sessions to build the template from.

        --studyfolder (str):
            The path to the study folder. The sessions are in its `sessions`
            folder, unless --sessionsfolder names another one.

        --sessionsfolder (str, default '<studyfolder>/sessions'):
            The path to the folder with the sessions. Set it only when the
            sessions are not in the `sessions` folder of the study. With
            neither --studyfolder nor --sessionsfolder given, the current
            folder is used.

        --overwrite (str, default 'no'):
            Whether to overwrite existing data (yes) or not (no). Without it a
            run that was stopped goes on from where it was.

        --logfolder (str, default ''):
            The path to the folder where logs are to be stored,
            if other than default.

        --img_suffix (str, default ''):
            Specifies a suffix for 'images' folder to enable support for
            multiple parallel workflows.

        --whim_outdir (str, default '<studyfolder>/analysis/whim_template'):
            The folder to write to.

        --whim_mask (str, default ''):
            The voxels to fit, those of 1 or more. The mask also sets the space
            and the resolution of the template. When not given, the command
            makes a 2 mm white matter mask in the space of HCP MMORF, by running
            FAST on the T1w template of HCP Pipelines. It takes about 10
            minutes.

        --whim_model (str, default 'bas'):
            The model to fit: 'bas' (ball and sticks) or 'bas_diso' (ball and
            sticks that have diffusivities of their own). Only the number of
            fibres and their directions are used later.

        --whim_iterations (int, default 5):
            How many times to go between the sessions and the group.

        --whim_ncores (int, default 1):
            How many CPU cores to use.

        --whim_xfm (str, default 'mmorf/xfms/acpc_dc2mmorf.nii.gz'):
            The warp from the diffusion data to the space of the template, as a
            path in the images folder of a session. Set it for data that was not
            registered with HCP MMORF, along with --whim_mask.

    Output files:
        The results are in the output folder:

        - template, the template to give to fsl_whim_metrics:

          - n_fibres.nii.gz, the number of fibres in each voxel
          - dyads_<n>_mean.nii.gz and dyads_<n>_var.nii.gz, the direction of
            each fibre and how much it varies between the sessions
          - template_mask.nii.gz, the mask that was used

        - em, the results of every iteration, for each session and the group
        - warps, the warps of the sessions on the grid of the template
        - mask, the steps of the default mask.

        The em folder can be removed once the template is there.

    Notes:
        Preparing the data:
            The sessions have to be processed with hcp_diffusion and registered
            with hcp_pre_mmorf and hcp_mmorf. Map the results with::

                qunex map_hcp_data --mappings="diffusion,mmorf_xfms" ...

        Processing time:
            This is a long computation. One CPU core fits about 50 voxels per
            second, and a 2 mm white matter mask has 63,000 voxels, which are
            fitted for each session, for 1, 2 and 3 fibres, and in each
            iteration. For 20 sessions that is in the order of 130 hours on one
            core, so set --whim_ncores to as many cores as there are.

    Examples:
        ::

            qunex fsl_whim_template \\
                --studyfolder="/data/my_study" \\
                --batchfile="processing/batch.txt" \\
                --whim_ncores=32

        Build it from a selection of sessions, at the resolution of a mask::

            qunex fsl_whim_template \\
                --studyfolder="/data/my_study" \\
                --batchfile="processing/batch.txt" \\
                --sessions="S01,S02,S03,S04" \\
                --whim_mask="/data/my_study/masks/white_matter_1.5mm.nii.gz" \\
                --whim_outdir="analysis/whim_template_1.5mm" \\
                --whim_ncores=32
    """
    name = "FSL WHIM template"
    log = wu.study_log(name, options)
    report, failed = wu.run_command(
        log,
        sessions[0],
        options,
        "fsl_whim_template",
        name,
        lambda log: _template(sessions, options, overwrite, log),
        unit="Study",
    )
    return log.result(("Study", report, failed))
