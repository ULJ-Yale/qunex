#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
``fsl_whim_metrics.py``

The FSL WHIM metrics command: fits the fibres of a template to a session.
"""

import glob
import os
import os.path

import qx_utilities.processing.whim_utils as wu
from qx_utilities.general.log import SessionLog


def _find_template(log, options: dict) -> tuple:
    """The template and its mask, checked to be whole and on one grid."""
    if not options["whim_template"]:
        wu.stop(
            log,
            "whim_template is not given! Build one with fsl_whim_template. The one WHIM "
            "provides fits only data in the OMM-1 space, which HCP MMORF data is not.",
        )
    template = os.path.abspath(options["whim_template"])
    if options["run"] != "run" and not os.path.exists(template):
        log.warning(f"{template} not found, fsl_whim_template would write it.")
        return template, os.path.abspath(options["whim_mask"] or os.path.join(template, wu.TEMPLATE_MASK))

    missing = [e for e in wu.TEMPLATE_FILES if not os.path.exists(os.path.join(template, e))]
    if missing:
        wu.stop(log, f"{template} is not a WHIM template, it has no {', '.join(missing)}!")

    fibres = os.path.join(template, "n_fibres.nii.gz")
    mask = os.path.join(template, wu.TEMPLATE_MASK)
    if options["whim_mask"]:
        mask = os.path.abspath(options["whim_mask"])
    elif not os.path.exists(mask):
        mask = fibres

    log.detail(f"template: {template}")
    wu.check_mask(log, mask)
    if not wu.same_grid(mask, fibres):
        wu.stop(log, f"the mask {mask} is not on the grid of the template {template}!")
    return template, mask


def _metrics(sinfo: dict, options: dict, overwrite: bool, log) -> str:
    # whim has bas_diso too, but starts it from a signal of thousands on data it
    # has scaled to 1, and then fails in the message about the fit that diverged
    model = wu.check_model(log, options, "bas_dperp", ("bas", "bas_dperp"))
    if model == "bas_dperp":
        # its BallStick_PerpendicularDiffusivity does not multiply d_per by the
        # b-value. To be removed once FSL corrects it
        log.warning(
            "WHIM has an error in the bas_dperp model: d_per, d_a and s_0 are off, and a "
            "difference in the diffusivity across a fibre shows up in its f as well!"
        )
    template, mask = _find_template(log, options)
    files = wu.session_files(sinfo["id"], options)
    if not wu.check_session_files(log, options, files):
        raise wu.NotReady

    if model == "bas_dperp" and os.path.exists(files["bvals"]) and wu.count_shells(files["bvals"]) < 2:
        log.warning(
            "the data has a single shell, which can not tell the diffusivities from the "
            "signal fractions, consider --whim_model=bas!"
        )

    outdir = os.path.join(
        wu.images_folder(sinfo["id"], options), "diffusion", options["whim_name"]
    )
    finished = os.path.join(outdir, wu.LAST_METRIC)
    record = {
        "model": model,
        "template": wu.checksum([os.path.join(template, e) for e in wu.TEMPLATE_FILES]),
        "mask": wu.checksum([mask]),
    }
    if overwrite:
        # all of them, as another model has other metrics
        names = ("*_native.nii.gz", "*_std.nii.gz", wu.RECORD)
        wu.remove(log, options, sorted(p for e in names for p in glob.glob(os.path.join(outdir, e))))
    elif os.path.exists(finished):
        wu.check_record(log, outdir, record)
        wu.warn_if_older(log, finished, list(files.values()))
        log.step(f"the metrics are already there: {outdir}")
        return "already completed"

    if options["run"] == "run":
        os.makedirs(outdir, exist_ok=True)
    warp = os.path.join(outdir, "diff2std.nii.gz")
    wu.resample_warp(log, options, sinfo["id"], mask, files["xfm"], warp)

    command = ["whim", "metrics", "--template", template, "--mask", mask, "--output", outdir]
    command += ["--data", files["data"], "--bvals", files["bvals"], "--bvecs", files["bvecs"]]
    command += ["--xfm", warp, "--model", model, "--ncores", str(options["whim_ncores"])]
    wu.external(log, options, "whim metrics", command, finished)

    if options["run"] != "run":
        return wu.ready(log, options, "FSL WHIM metrics")

    # the mask by its path too, as fsl_whim_glm goes on with it
    wu.write_record(outdir, {**record, "mask_file": mask, "template_folder": template})
    log.step(f"the metrics are in {outdir}")
    return "completed"


def fsl_whim_metrics(sinfo, options, overwrite=False, thread=0):
    """
    ``fsl_whim_metrics [studyfolder=<path to study folder>] [sessionsfolder=<studyfolder>/sessions] [... processing options]``

    Fit the fibres of an FSL WHIM template to each session and get the metrics
    of each fibre.

    ..  qx_command:
        type: processing.session

    Parameters:
        --batchfile (str, default ''):
            The batch.txt file with all the sessions information.

        --sessions (str, default ''):
            A list of sessions to process.

        --studyfolder (str):
            The path to the study folder. The sessions are in its `sessions`
            folder, unless --sessionsfolder names another one.

        --sessionsfolder (str, default '<studyfolder>/sessions'):
            The path to the folder with the sessions. Set it only when the
            sessions are not in the `sessions` folder of the study. With
            neither --studyfolder nor --sessionsfolder given, the current
            folder is used.

        --parsessions (int, default 1):
            How many sessions to run in parallel.

        --overwrite (str, default 'no'):
            Whether to overwrite existing data (yes) or not (no).

        --logfolder (str, default ''):
            The path to the folder where logs are to be stored,
            if other than default.

        --img_suffix (str, default ''):
            Specifies a suffix for 'images' folder to enable support for
            multiple parallel workflows.

        --whim_template (str):
            The folder with the template, required. Build it with
            fsl_whim_template, which writes it to the template folder of its
            output folder. It has to be in the space the sessions are registered
            to.

        --whim_mask (str, default detailed below):
            The voxels to fit, those of 1 or more. It has to be on the grid of
            the template. Defaults to template_mask.nii.gz of the template, or
            to all of the template when it has none.

        --whim_model (str, default 'bas_dperp'):
            The model to fit:

            - 'bas' ... ball and sticks, with a single diffusivity and none
              across the fibres
            - 'bas_dperp' ... separate diffusivities outside of the fibres,
              along them, and across each one. It needs data with two or more
              shells. See the note on its values below.

        --whim_name (str, default 'whim'):
            The name of the folder to write to, in images/diffusion of the
            session. Set it to keep the results of several templates or models.

        --whim_ncores (int, default 1):
            How many CPU cores to use for a session.

        --whim_xfm (str, default 'mmorf/xfms/acpc_dc2mmorf.nii.gz'):
            The warp from the diffusion data to the space of the template, as a
            path in the images folder of a session. Set it for data that was not
            registered with HCP MMORF.

    Output files:
        The results are in images/diffusion/<whim_name> of each session. Each
        metric is in the space of the diffusion data (<metric>_native.nii.gz)
        and of the template (<metric>_std.nii.gz), with the fibres numbered as
        in the template:

        - f_<n> ... signal fraction of a fibre
        - d_per_<n> ... diffusivity across a fibre ('bas_dperp' only)
        - dyads_<n>, phi_<n>, theta_<n> ... direction of a fibre
        - d_a ... diffusivity along the fibres
        - d_iso ... diffusivity outside of the fibres
        - d ... the single diffusivity of 'bas'
        - s_0 ... signal without diffusion weighting
        - LogLikelihood, AIC, BIC ... how well the model fits.

        A fibre that the template does not have in a voxel is nan there.

    Notes:
        Preparing the data:
            The sessions have to be processed with hcp_diffusion and registered
            with hcp_pre_mmorf and hcp_mmorf. Map the results with::

                qunex map_hcp_data --mappings="diffusion,mmorf_xfms" ...

        Values of the bas_dperp model:
            WHIM does not multiply the diffusivity across a fibre by the
            b-value, so in its current version the values of this model are off.
            In simulated data with d_per of 0.2, d_a of 1.7 and f of 0.6 it
            gives 0.46, 2.3 and 0.52. Higher d_per also lowers f: it gives 0.39
            when only d_per is raised to 0.4. Do not read the values as
            physical units, and take a difference in f as one in f or d_per.
            The bas model has no d_per, so there too f takes up a difference in
            it.

    Examples:
        ::

            qunex fsl_whim_metrics \\
                --studyfolder="/data/my_study" \\
                --batchfile="processing/batch.txt" \\
                --whim_template="analysis/whim_template/template" \\
                --whim_ncores=8 \\
                --parsessions=4
    """
    name = "FSL WHIM metrics"
    log = SessionLog(sinfo, options, name, mode=False)
    report, failed = wu.run_command(
        log,
        sinfo,
        options,
        "fsl_whim_metrics",
        name,
        lambda log: _metrics(sinfo, options, overwrite, log),
    )
    return log.finish(report, failed)
