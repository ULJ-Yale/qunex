#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
``fsl_whim_glm.py``

The FSL WHIM GLM command: compares the metrics of fsl_whim_metrics between
sessions, fibre by fibre. The statistics are in whim_design.py.
"""

import glob
import os
import os.path
import shlex

import nibabel as nib
import numpy as np

import qx_utilities.processing.whim_design as wd
import qx_utilities.processing.whim_utils as wu

# what whim glm writes that is not a fixel metric: how well the model fits and
# the signal without diffusion weighting, which is in the units of the scanner
NOT_METRICS = ("LogLikelihood", "AIC", "BIC", "s_0")


def _metric_folders(sessions: list, options: dict) -> dict:
    """The folder with the metrics of each session: the one a list file states."""
    default = os.path.join("diffusion", options["whim_name"])
    return {
        e["id"]: wd.field(e, "folder")
        or os.path.join(wu.images_folder(e["id"], options), default)
        for e in sessions
    }


def _find_metrics(log, options: dict, folders: dict) -> str:
    """Check the metrics of all the sessions and return the mask they share."""
    missing = [
        e for e in folders.values() if not os.path.exists(os.path.join(e, wu.LAST_METRIC))
    ]
    if missing and options["run"] != "run":
        for path in missing:
            log.warning(f"{path} has no WHIM metrics, fsl_whim_metrics would write them.")
        return os.path.abspath(options["whim_mask"] or wu.TEMPLATE_MASK)
    if missing:
        wu.stop(log, *[f"{e} has no WHIM metrics, run fsl_whim_metrics first!" for e in missing])

    records = {e: wu.read_record(folder) or {} for e, folder in folders.items()}
    for key in ("template", "model", "mask"):
        found = {}
        for session, record in records.items():
            found.setdefault(record.get(key), []).append(session)
        if len(found) > 1:
            groups = " and ".join(", ".join(e) for e in found.values())
            wu.stop(log, f"the sessions were fitted with a different {key}: {groups}!")

    mask = options["whim_mask"] or records[next(iter(records))].get("mask_file")
    if not mask:
        wu.stop(log, "the mask the metrics were made with is not known, name it with --whim_mask!")
    mask = os.path.abspath(mask)
    if not os.path.exists(mask):
        wu.stop(log, f"the mask {mask} does not exist, name it with --whim_mask!")
    wu.check_mask(log, mask)
    other = [
        e for e in folders.values() if not wu.same_grid(mask, os.path.join(e, wu.LAST_METRIC))
    ]
    if other:
        wu.stop(log, *[f"the metrics in {e} are not on the grid of the mask {mask}!" for e in other])
    return mask


def _design(log, sessions: list, options: dict) -> wd.Design:
    """The design the options ask for."""
    own = [options["whim_design"], options["whim_contrast_file"]]
    built = [options["whim_covariates"], options["whim_contrasts"]]
    if any(own) and not all(own):
        wu.stop(log, "whim_design and whim_contrast_file have to be given together!")
    if any(own) and any(built):
        wu.stop(log, "whim_covariates and whim_contrasts do not apply to a whim_design of your own!")
    for path in own:
        if path and not os.path.exists(path):
            wu.stop(log, f"{path} does not exist!")

    try:
        if all(own):
            return wd.read_design(*own, len(sessions))
        return wd.build_design(sessions, *[wd.split_list(e) for e in built])
    except wd.DesignError as e:
        wu.stop(log, *[f"{problem}!" for problem in e.problems])


def _write_maps(log, outdir: str, folders: dict, design: wd.Design, mask: str) -> list:
    """Write the maps and the PALM input of each metric, and return the metrics."""
    voxels = wu.read_mask(mask)
    affine = nib.load(mask).affine

    def save(values, name, dtype=np.float32):
        image = np.zeros(voxels.shape + values.shape[:-1][::-1], dtype)
        image[voxels] = values.T
        nib.save(nib.Nifti1Image(image, affine), os.path.join(outdir, name))

    written = []
    for path in sorted(glob.glob(os.path.join(outdir, "whim", "*_cope.nii.gz"))):
        metric = os.path.basename(path).replace("_cope.nii.gz", "")
        if metric in NOT_METRICS:
            continue
        data = [
            np.squeeze(np.asarray(nib.load(os.path.join(e, f"{metric}_std.nii.gz")).dataobj))[voxels]
            for e in folders.values()
        ]
        data = np.array(data, dtype=np.float32)
        effect, t = wd.t_maps(data, design)
        tested = np.isfinite(t).all(axis=0)
        log.detail(f"{metric}: {int(tested.sum())} of {len(tested)} voxels have a value in all the sessions")
        if not tested.any():
            continue
        save(effect, f"{metric}_cope.nii.gz")
        save(t, f"{metric}_tstat.nii.gz")
        save(np.where(tested, data, 0), f"palm/{metric}.nii.gz")
        save(tested, f"palm/{metric}_mask.nii.gz", np.uint8)
        written.append(metric)
    return written


def _report_palm(log, options: dict, outdir: str, metrics: list) -> None:
    """How to get p values corrected for multiple comparisons."""
    palm = os.path.join(outdir, "palm")
    metric = "f_1" if "f_1" in metrics else metrics[0]
    command = [
        "run_palm",
        f"--studyfolder={options['studyfolder']}",
        f"--image={palm}/{metric}.nii.gz",
        f"--mask={palm}/{metric}_mask.nii.gz",
        f"--design=name:{palm}/design|d:d|t:t|f:none|eb:none",
        "--palm_args=n:5000|zstat|T",
        # not beside the image: run_palm removes the images that start with its root
        f"--root={palm}/results/{metric}",
    ]
    log.step("to get corrected p values, run PALM on a metric:")
    log.raw("\n\nqunex " + " \\\n    ".join(shlex.quote(e) for e in command) + "\n")
    log.step(f"it can be run on: {', '.join(metrics)}")


def _remove_glm(log, options: dict, outdir: str) -> None:
    """Remove what an earlier run wrote, and none of the PALM results."""
    files = glob.glob(os.path.join(outdir, "whim", "*.nii.gz"))
    for path in list(files):
        if path.endswith("_cope.nii.gz"):
            metric = os.path.basename(path).replace("_cope.nii.gz", "")
            files += [os.path.join(outdir, f"{metric}_{e}.nii.gz") for e in ("cope", "tstat")]
            files += [os.path.join(outdir, "palm", f"{metric}{e}.nii.gz") for e in ("", "_mask")]
    files += [os.path.join(outdir, "palm", f"design_{e}.csv") for e in "dt"]
    wu.remove(log, options, sorted(files))


def _glm(sessions: list, options: dict, overwrite: bool, log) -> str:
    folders = _metric_folders(sessions, options)
    outdir = wu.output_folder(options, "whim")
    log.step(f"comparing {len(sessions)} sessions, results in {outdir}")

    design = _design(log, sessions, options)
    log.step("the design:")
    for line in wd.describe(design, sessions):
        log.detail(line)

    mask = _find_metrics(log, options, folders)
    finished = os.path.join(outdir, "palm", "design_t.csv")
    record = {
        "sessions": folders,
        "design": design.matrix.tolist(),
        "contrasts": dict(zip(design.names, design.contrasts.tolist())),
        "mask": wu.checksum([mask]),
    }
    if overwrite:
        _remove_glm(log, options, outdir)
    else:
        wu.check_record(log, outdir, record)
        if os.path.exists(finished):
            wu.warn_if_older(log, finished, [os.path.join(e, wu.LAST_METRIC) for e in folders.values()])
            log.step(f"the results are already there: {outdir}")
            return "already completed"

    if options["run"] == "run":
        os.makedirs(os.path.join(outdir, "palm"), exist_ok=True)
        wu.write_record(outdir, record)
        wd.write_design(design, outdir)
        with open(os.path.join(outdir, "sessions.txt"), "w", encoding="utf-8") as target:
            target.writelines(f"{session}\t{folder}\n" for session, folder in folders.items())

    command = ["whim", "glm", "--subjectdirs", *folders.values(), "--mask", mask]
    command += ["--des", os.path.join(outdir, "design.mat"), "--con", os.path.join(outdir, "design.con")]
    command += ["--output", os.path.join(outdir, "whim")]
    wu.external(log, options, "whim glm", command, os.path.join(outdir, "whim", "BIC_zscore.nii.gz"))

    if options["run"] != "run":
        return wu.ready(log, options, "FSL WHIM GLM")

    log.step("making the effect and the t maps, with a volume for each contrast")
    metrics = _write_maps(log, outdir, folders, design, mask)
    if not metrics:
        wu.stop(log, "no voxel has a value in all the sessions!")
    log.step("use the _tstat maps and not whim/*_zscore, which are effects divided by their variance")

    np.savetxt(os.path.join(outdir, "palm", "design_d.csv"), design.matrix, "%.10g", ",")
    # written last, so it also tells that the results are complete
    np.savetxt(finished, design.contrasts, "%.10g", ",")
    _report_palm(log, options, outdir, metrics)
    return "completed"


def fsl_whim_glm(sessions, options, overwrite=False, thread=0):
    """
    ``fsl_whim_glm [studyfolder=<path to study folder>] [sessionsfolder=<studyfolder>/sessions] [... processing options]``

    Compare the metrics of fsl_whim_metrics between groups of sessions, or
    relate them to covariates, separately for each fibre.

    ..  qx_command:
        type: processing.study

    Description:
        The groups are taken from the `group` of each session, which is stated
        in the batch file or in a list file. The command makes the design, runs
        whim glm, and writes t maps and the files PALM needs to get corrected p
        values.

    Parameters:
        --batchfile (str, default ''):
            The sessions to compare: a list file made with create_list, or the
            batch.txt file with all the sessions information. Each session has
            to have a `group: <name>` line, unless all of them are one group
            that is related to covariates.

        --sessions (str, default ''):
            A list of sessions to compare.

        --filter (str, default ''):
            An optional parameter given as "key:value|key:value" string. Can be
            used for filtering session information to those that match all of
            the keys, e.g. "site:1".

        --studyfolder (str):
            The path to the study folder. The sessions are in its `sessions`
            folder, unless --sessionsfolder names another one.

        --sessionsfolder (str, default '<studyfolder>/sessions'):
            The path to the folder with the sessions. Set it only when the
            sessions are not in the `sessions` folder of the study. With
            neither --studyfolder nor --sessionsfolder given, the current
            folder is used.

        --overwrite (str, default 'no'):
            Whether to overwrite existing data (yes) or not (no). The results of
            PALM are kept.

        --logfolder (str, default ''):
            The path to the folder where logs are to be stored,
            if other than default.

        --img_suffix (str, default ''):
            Specifies a suffix for 'images' folder to enable support for
            multiple parallel workflows.

        --whim_outdir (str, default '<studyfolder>/analysis/whim'):
            The folder to write to. Set it to keep several comparisons.

        --whim_name (str, default 'whim'):
            The name of the folder with the metrics, in images/diffusion of a
            session. A `folder` that the list file states is used before it.

        --whim_mask (str, default ''):
            The voxels to compare, those of 1 or more. Defaults to the mask that
            the metrics were made with.

        --whim_covariates (str, default ''):
            A comma separated list of numeric fields of the sessions to add to
            the design, e.g. "age,iq". Each is demeaned over all the sessions.

        --whim_contrasts (str, default detailed below):
            A comma separated list of contrasts, each of them one of:

            - "a>b" ... a is larger than b, for groups or covariates
            - "a" ... the covariate a has a positive effect, or the mean of the
              group a is above 0
            - "-a" ... the covariate a has a negative effect, or the mean of the
              group a is below 0.

            Defaults to each pair of groups, both ways. With a single group, it
            defaults to each covariate, both ways.

        --whim_design (str, default ''):
            A design of your own, with a row per session in the order of the
            batch or list file. Either an FSL design.mat or a csv or text file
            with numbers only. It is used along with --whim_contrast_file.

        --whim_contrast_file (str, default ''):
            The contrasts of your own design, a row each. Either an FSL
            design.con or a csv or text file with numbers only.

    Output files:
        The results are in the output folder. Each metric of fsl_whim_metrics
        has two images, with a volume per contrast:

        - <metric>_cope.nii.gz ... the effect
        - <metric>_tstat.nii.gz ... its t value.

        A voxel without a value in some of the sessions is nan. Beside them are:

        - design.mat, design.con ... the design and the contrasts
        - sessions.txt ... the session and the folder of each row of the design
        - palm ... the input for run_palm: for each metric an image with a
          volume per session and a mask, design_d.csv and design_t.csv
        - whim ... the output of whim glm as it is.

        Do not use whim/<metric>_zscore.nii.gz. They are effects divided by
        their variance, not by their standard error, so they are not z values
        and most voxels without any effect can be over 3.

    Notes:
        Corrected p values:
            The t maps are not corrected for multiple comparisons. At the end
            the command prints a run_palm call that does it with permutations.
            PALM tests each metric of each fibre on its own. Its TFCE takes the
            neighbours in the image of one fibre, and does not follow a tract
            that is fibre 1 in one voxel and fibre 2 in the next, as the method
            in the WHIM paper does.

    Examples:
        Compare two groups, corrected for age::

            qunex create_list \\
                --studyfolder="/data/my_study" \\
                --batchfile="processing/batch.txt" \\
                --info="group,age" \\
                --results="diffusion/whim" \\
                --listfile="processing/lists/whim.list"

            qunex fsl_whim_glm \\
                --studyfolder="/data/my_study" \\
                --batchfile="processing/lists/whim.list" \\
                --whim_covariates="age" \\
                --whim_contrasts="patient>control,control>patient" \\
                --whim_outdir="analysis/whim_patients"

        Relate the metrics of the patients to age::

            qunex fsl_whim_glm \\
                --studyfolder="/data/my_study" \\
                --batchfile="processing/lists/whim.list" \\
                --filter="group:patient" \\
                --whim_covariates="age" \\
                --whim_outdir="analysis/whim_age"
    """
    name = "FSL WHIM GLM"
    log = wu.study_log(name, options)
    report, failed = wu.run_command(
        log,
        sessions[0],
        options,
        "fsl_whim_glm",
        name,
        lambda log: _glm(sessions, options, overwrite, log),
        unit="Study",
    )
    return log.result(("Study", report, failed))
