#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2021 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

# Copyright (c) Grega Repovs and Jure Demsar.
# All rights reserved.

"""
``map_hcp_data.py``

Mapping of HCP pipeline results into the QuNex file structure.
"""

import glob
import os
import os.path
import pprint
import re
from datetime import datetime

import nibabel as nib

import qx_utilities.general.core as gc
import qx_utilities.general.exceptions as ge
import qx_utilities.processing.core as pc
import qx_utilities.general.log as gl
from qx_utilities.general.log import ReportLog
from qx_utilities.hcp import hcp_mapping as hm
from qx_utilities.hcp.hcp_utils import session_report_header


def _link_or_copy(_log, options, source, target, status, name):
    """
    Link or copy a file, or -- under ``--test`` -- report it and change nothing.

    A dry run still checks the source, so a missing one is reported as the
    real run reports it.
    """
    if options["run"] == "run":
        return gc.link_or_copy(source, target, status, name, _log=_log)

    if not os.path.exists(source):
        _log.error(f"{name} could not be copied, source file does not exist [{source}]!")
        return False
    _log.detail(f"test, not copied: {source} -> {target}")
    return status


def _remove(_log, options, path):
    """Delete a file if it is there, or -- under ``--test`` -- report it and keep it."""
    if not os.path.exists(path):
        return
    if options["run"] == "run":
        os.remove(path)
    else:
        _log.detail(f"test, not removed: {path}")


def _bold_resolution(results_folder, default, _log):
    """
    The voxel size of the BOLDs in `results_folder`: the resolution the fMRI
    pipelines ran at, which can have been stated for them alone. `default` when
    there is no BOLD to read it from, and the first BOLD's when they differ, as
    there is one segmentation for all of them.
    """
    resolutions = []
    for folder in sorted(glob.glob(os.path.join(results_folder, "*"))):
        image = os.path.join(folder, os.path.basename(folder) + ".nii.gz")
        if os.path.exists(image):
            try:
                resolutions.append("%g" % nib.load(image).header.get_zooms()[0])
            except nib.filebasedimages.ImageFileError:
                continue

    if not resolutions:
        return default

    if len(set(resolutions)) > 1:
        _log.warning(
            "The BOLDs have different resolutions (%s), the segmentation is resampled to %s mm."
            % (", ".join(sorted(set(resolutions))), resolutions[0])
        )
    return resolutions[0]


def _write_movement_data(source, target):
    """Write the HCP movement regressors in `source` as a QuNex movement file."""
    with open(source) as f:
        mdata = [line.strip().split() for line in f]
    with open(target, "w") as mfile:
        gl.print_qunex_header(file=mfile)
        print("#", file=mfile)
        print(
            "#frame     dx(mm)     dy(mm)     dz(mm)     X(deg)     Y(deg)     Z(deg)",
            file=mfile,
        )
        c = 0
        for mline in mdata:
            if len(mline) >= 6:
                c += 1
                mline = "%6d   %s" % (c, "   ".join(mline[0:6]))
                print(mline.replace(" -", "-"), file=mfile)


def _write_spec(source, target):
    """Write a Workbench spec file without the session prefix of the files it names."""
    prefix = os.path.basename(source).split(".")[0]
    with open(source, "r") as f:
        text = f.read()
    with open(target, "w") as f:
        print(text.replace(prefix + ".", ""), file=f)


def _resample_to_bold(run, entry, source, target, values):
    """Resample a segmentation to the voxel size of the session's BOLDs with flirt."""
    reference = os.path.join(run.hcp, hm.fill(entry.reference, values))
    if not os.path.exists(reference):
        run.log.error(f"{target} could not be generated, missing the reference {reference}!")
        return False

    options = run.options
    _remove(run.log, options, target)
    resolution = _bold_resolution(
        os.path.join(run.hcp, "MNINonLinear", "Results" + options["hcp_bold_variant"]),
        options["hcp_bold_res"],
        run.log,
    )
    command = f"flirt -interp nearestneighbour -ref {reference} -in {source} -out {target} -applyisoxfm {resolution}"
    description = f" ... resampling {os.path.basename(source)} to bold space ({os.path.basename(target)})"
    if options["run"] != "run":
        run.log.raw(f"\n\n{description}")
        run.log.detail(f"test, not run: {command}", depth=1)
        return True

    tag = options["logtag"] + "_" if options["logtag"] else ""
    _, _, failed = pc.run_external_for_file(
        target,
        command,
        description,
        overwrite=run.overwrite,
        remove=options["log"] == "remove",
        logfolder=options["comlogs"],
        logtags=f"{tag}{options['command_ran']}-flirt_{values['session']}",
        shell=True,
        _log=run.log,
    )
    return not failed


class _Run:
    """What mapping the files of one session needs to know."""

    def __init__(self, log, options, overwrite, hcp, images):
        self.log = log
        self.options = options
        self.overwrite = overwrite
        self.hcp = hcp
        self.images = images
        self.real = options["run"] == "run"


def _map_file(run, entry, source, target, values):
    """Map one file. Returns `present`, `mapped` or `failed`."""
    if os.path.exists(target) and not run.overwrite:
        return "present"
    try:
        return "mapped" if _do_action(run, entry, source, target, values) else "failed"
    except pc.ExternalFailed as errormessage:
        run.log.raw(str(errormessage))
    except Exception:
        # one file that can not be mapped is not to stop the others
        run.log.unknown_error()
    return "failed"


def _do_action(run, entry, source, target, values):
    """Do with a file what its entry says, or -- under ``--test`` -- say so."""
    name = os.path.relpath(target, run.images)
    if run.real:
        os.makedirs(os.path.dirname(target), exist_ok=True)

    if entry.action == "resample_to_bold":
        return _resample_to_bold(run, entry, source, target, values)

    if entry.action == "movement":
        write = _write_movement_data
    elif entry.strip_prefix and ".spec" in os.path.basename(target):
        write = _write_spec
    else:
        return _link_or_copy(run.log, run.options, source, target, True, name)

    if run.real:
        # a target that is a hard link holds the source as well: written
        # through, it would change the HCP file
        if os.path.lexists(target):
            os.remove(target)
        write(source, target)
        run.log.detail(f"{name} prepared")
    else:
        run.log.detail(f"test, not written: {source} -> {target}")
    return True


def _map_files(run, mapping, values, skip_absent=False, optional=()):
    """
    Map the files of one mapping, for one BOLD when it is mapped per BOLD.

    `optional` names the actions whose missing source is not an error here.
    Returns the number of files by outcome, or None when there was nothing to
    map and `skip_absent` says that this is fine.
    """
    found = [(e, *hm.find_sources(e, run.hcp, values)) for e in mapping.files]
    if not any(sources for _, sources, _ in found):
        missing = os.path.join(run.hcp, hm.fill(mapping.files[0].sources[0], values))
        if skip_absent:
            run.log.detail(f"skipped, the session has no data for it [{missing}]")
            return None
        if any(e.required for e in mapping.files):
            run.log.error(f"none of the files to map exist, e.g. {missing}!", depth=1)
            return {"present": 0, "mapped": 0, "failed": 1}

    counts = {"present": 0, "mapped": 0, "failed": 0}
    for entry, sources, fallback in found:
        if not sources:
            wanted = " or ".join(
                os.path.join(run.hcp, hm.fill(e, values)) for e in entry.sources
            )
            if entry.required and entry.action not in optional:
                run.log.error(f"source file does not exist [{wanted}]!", depth=1)
                counts["failed"] += 1
            else:
                run.log.detail(f"not mapped, there is no {wanted}")
            continue
        if fallback:
            run.log.warning(
                f"using {os.path.basename(sources[0])}, as there is no "
                + os.path.basename(hm.fill(entry.sources[0], values)),
                depth=1,
            )
        for source in sources:
            target = hm.target_path(entry, source, run.images, values)
            counts[_map_file(run, entry, source, target, values)] += 1

    if counts["present"]:
        run.log.detail(f"{counts['present']} already mapped")
    return counts


def _describe(run, counts):
    """The outcome of a mapping in words, e.g. ``mapped 3, present 1``."""
    names = dict(mapped="mapped" if run.real else "would be mapped")
    stated = [f"{names.get(k, k)} {n}" for k, n in counts.items() if n]
    return ", ".join(stated) or "nothing to map"


def _bolds_to_map(sinfo, options, log):
    """
    The BOLDs to map, as (name in QuNex, name in the HCP folder, additional),
    and the number of those that --bolds left out.
    """
    bolds, _, skipped = pc.use_or_skip_bold(sinfo, options, _log=log)
    userdefined = options["hcp_filename"] == "userdefined"
    selected = []
    for bold in bolds:
        if "filename" in bold and userdefined:
            hcp_name = bold["filename"]
        elif "bold" in bold:
            hcp_name = bold["bold"]
        else:
            hcp_name = f"{options['hcp_bold_prefix']}{bold['bold_number']}"
        number = re.search(r"\d+$", bold["name"]).group()
        selected.append((options["boldname"] + number, hcp_name, False))

    for name in (options["additional_bolds"] or "").split(","):
        if name.strip():
            selected.append((name.strip(), name.strip(), True))
    return selected, skipped


def _map_bolds(run, mapping, sinfo, values, skip_absent):
    """Map a mapping that is done once per BOLD. Returns its summary and failures."""
    bolds, skipped = _bolds_to_map(sinfo, run.options, run.log)
    done, failed = 0, 0
    for name, hcp_name, additional in bolds:
        run.log.step(f"{name} [{hcp_name}]")
        counts = _map_files(
            run,
            mapping,
            dict(values, bold=name, hcp_bold=hcp_name),
            skip_absent,
            # what is added by name, as a concatenated BOLD, has no movement file
            optional=("movement",) if additional else (),
        )
        if counts is None:
            continue
        if counts["failed"]:
            failed += 1
        else:
            done += 1
    return f"bolds ok {done}, failed {failed}, skipped {skipped}", failed


def _map_session(run, mappings, sinfo, values, skip_absent):
    """Map all the selected mappings. Returns the summary and the failures."""
    summary = []
    failed = 0
    for mapping in mappings:
        run.log.raw(f"\n\nMapping {mapping.name}: ...")
        if mapping.per_bold:
            report, errors = _map_bolds(run, mapping, sinfo, values, skip_absent)
        else:
            counts = _map_files(run, mapping, values, skip_absent)
            errors = counts["failed"] if counts else 0
            report = "no data" if counts is None else _describe(run, counts)
        failed += errors
        summary.append(f"{mapping.name}: {report}")
    return "; ".join(summary), failed


def map_hcp_data(sinfo, options, overwrite=False, thread=0):
    """
    ``map_hcp_data [studyfolder=<path to study folder>] [sessionsfolder=<studyfolder>/sessions] [... processing options]``

    Map the results of the HCP preprocessing to the QuNex folder structure.

    ..  qx_command:
        type: processing.session


    Description:
        This function maps the results of the HCP preprocessing into the QuNex
        folder structure. What is mapped is described in a configuration file,
        as a number of named mappings. These are the ones QuNex ships.

        Mapped by default:

        - 'structural'   ... the T1w image
        - 'segmentation' ... the aparc+aseg segmentation, also resampled to the
          resolution of the BOLD images
        - 'surface'      ... the 32k surface files (fsaverage_LR32k)
        - 'functional'   ... the volume and CIFTI BOLD images and their movement
          data.

        Mapped when --mappings names them:

        - 'diffusion'        ... the preprocessed diffusion data
        - 'mmorf_xfms'       ... the warps between the T1w (acpc_dc) and the
          MMORF space
        - 'mmorf_structural' ... the T1w and T2w images in MMORF space
        - 'mmorf_diffusion'  ... the tensor images in MMORF space
        - 'mmorf_surface'    ... the 32k surface files in MMORF space.

        See Notes for the files each of them maps and for how to add your own.

    Parameters:
        --batchfile (str, default ''):
            The batch.txt file with all the sessions information.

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
            Whether to overwrite existing data (yes) or not (no). Note that
            previous data is deleted before the run, so in the case of a failed
            command run, previous results are lost.

        --mappings (str, default detailed below):
            A comma separated list of the mappings to carry out, e.g.
            'diffusion,mmorf_xfms', or 'all' for every mapping in the
            configuration. If not specified, 'structural', 'segmentation',
            'surface' and 'functional' are mapped, along with the mappings of
            your own configuration that are marked as default. With 'all',
            a mapping the session has no data for is skipped; a mapping that is
            named or a default one is then reported as failed.

        --mapping_config (str, default ''):
            The path to a YAML file with mappings of your own. They are added
            to the ones QuNex ships, and one with the name of a shipped mapping
            replaces it. See Notes for the format.

        --hcp_suffix (str, default ''):
            Specifies a suffix to the session id if multiple variants are run,
            empty otherwise.

        --hcp_bold_variant (str, default ''):
            Optional variant of HCP BOLD preprocessing. If specified, the
            results will be copied/linked from `Results<hcp_bold_variant>`.

        --hcp_nifti_tail (str, default ''):
            The tail to use for the volume files to map from the HCP file
            structure.

        --hcp_cifti_tail (str, default '_Atlas'):
            The tail to use for the surface files to map from the HCP file
            structure.

        --bolds (str, default 'all'):
            Which bold images (as they are specified in the batch.txt file) to
            copy over. It can be a single type (e.g. 'task'), a pipe separated
            list (e.g. 'WM|Control|rest') or 'all' to copy all.

        --boldname (str, default 'bold'):
            The prefix for the fMRI files in the images folder.

        --img_suffix (str, default ''):
            Specifies a suffix for 'images' folder to enable support for
            multiple parallel workflows. Empty if not used.

        --qx_nifti_tail (str, default detailed below):
            The tail to use for the mapped volume files in the QuNex file
            structure. If not specified or if set to 'None', the value of
            hcp_nifti_tail will be used.

        --qx_cifti_tail (str, default detailed below):
            The tail to use for the mapped cifti files in the QuNex file
            structure. If not specified or if set to 'None', the value of
            hcp_cifti_tail will be used.

        --bold_variant (str, default ''):
            Optional variant for functional images. If specified, functional
            images will be mapped into `functional<bold_variant>` folder.

        --additional_bolds (str, default ''):
            A comma separated list of additional bolds to map. Use this
            parameter to map HCP results/derivatives that are not part of the
            session.txt file (for example concatenated rest denoised BOLDs
            after runnning hcp_msmall).

    Notes:
        The parameters can be specified in command call or session.txt file. If
        possible, the files are not copied but rather hard links are created to
        save space. If hard links cannot be created, the files are copied.

        Specific attention needs to be paid to the use of `hcp_nifti_tail`,
        `hcp_cifti_tail`, `hcp_suffix`, and `hcp_bold_variant` that relate to
        file location and naming within the HCP folder structure and
        `qx_nifti_tail`, `qx_cifti_tail`, `img_suffix`, and `bold_variant` that
        relate to file and folder naming within the QuNex folder structure.

        `hcp_suffix` parameter enables the use of a parallel HCP minimal
        processing stream. To enable the same separation in the QuNex folder
        structure, `img_suffix` parameter has to be set. In this case HCP data
        will be mapped to `<sessionsfolder>/<session id>/images<img_suffix>`
        folder instead of the default `<sessionsfolder>/<session id>/images`
        folder.

        Similarly, if separate variants of bold image processing were run, and
        the results were stored in `MNINonLinear/Results<hcp_bold_variant>`,
        the `hcp_bold_variant` parameter needs to be set to map the data from
        the correct location. `bold_variant` parameter on the other hand
        enables continued parallel processing of bold data in the QuNex folder
        structure by mapping bold data to `functional<bold_variant>` folder
        instead of the default `functional` folder.

        Based on HCP minimal preprocessing choices, both CIFTI and NIfTI volume
        files can be marked using different tails. E.g. CIFT files are marked
        with an `_Atlas` tail, NIfTI files are marked with `_hp2000_clean` tail
        after employing ICAFix procedure. When mapping the data, it is
        important that the correct files are mapped. The correct tails for
        NIfTI volume, and CIFTI files are specified using the `hcp_nifti_tail`
        and `hcp_cifti_tail` parameters. When the data is mapped into QuNex
        folder structure the tails to be used for NIfTI and CIFTI data are
        specified with `qx_nifti_tail` and `qx_cifti_tail` parameters,
        respectively. If the `qx_*_tail` parameters are not provided
        explicitly, the values specified in the `hcp_*_tail` parameters will be
        used.

        Mapped files:
            The files are mapped from the session's HCP folder,
            `<sessionsfolder>/<session id>/hcp/<session id><hcp_suffix>`, to its
            images folder, `<sessionsfolder>/<session id>/images<img_suffix>`:

            structural::

                MNINonLinear/T1w.nii.gz
                    -> structural/T1.nii.gz

            segmentation::

                MNINonLinear/aparc+aseg.nii.gz
                    -> segmentation/freesurfer/mri/aparc+aseg_t1.nii.gz
                    -> segmentation/freesurfer/mri/aparc+aseg_bold.nii.gz
                       (resampled to the resolution of the BOLD images)

            surface::

                MNINonLinear/fsaverage_LR32k/<session id>.*
                    -> segmentation/hcp/fsaverage_LR32k/*

            functional, for each BOLD::

                MNINonLinear/Results/BOLD_[N]/BOLD_[N][hcp_nifti_tail].nii.gz
                    -> functional/[boldname][N][qx_nifti_tail].nii.gz
                MNINonLinear/Results/BOLD_[N]/BOLD_[N][hcp_cifti_tail].dtseries.nii
                    -> functional/[boldname][N][qx_cifti_tail].dtseries.nii
                MNINonLinear/Results/BOLD_[N]/Movement_Regressors.txt
                    -> functional/movement/[boldname][N]_mov.dat

            diffusion::

                T1w/Diffusion/{data.nii.gz,bvals,bvecs,nodif_brain_mask.nii.gz}
                    -> diffusion/
                T1w/Diffusion/grad_dev.nii.gz, if it exists
                    -> diffusion/

            mmorf_xfms::

                MMORFNonLinear/xfms/acpc_dc2standard.nii.gz
                    -> mmorf/xfms/acpc_dc2mmorf.nii.gz
                MMORFNonLinear/xfms/standard2acpc_dc.nii.gz
                    -> mmorf/xfms/mmorf2acpc_dc.nii.gz

            mmorf_structural::

                MMORFNonLinear/T1w[_restore[_brain]].nii.gz
                    -> mmorf/structural/T1[_restore[_brain]].nii.gz
                MMORFNonLinear/T2w[_restore[_brain]].nii.gz
                    -> mmorf/structural/T2[_restore[_brain]].nii.gz

            mmorf_diffusion::

                MMORFNonLinear/Diffusion/data_*.nii.gz
                    -> mmorf/diffusion/

            mmorf_surface::

                MMORFNonLinear/fsaverage_LR32k/<session id>.*
                    -> mmorf/segmentation/hcp/fsaverage_LR32k/*

        Mapping configuration:
            The shipped configuration is
            `python/qx_utilities/templates/map_hcp_data.yaml`, which can serve
            as an example. A file given as --mapping_config has the same
            format::

                mappings:
                  mni_xfms:
                    files:
                      - source: MNINonLinear/xfms/acpc_dc2standard.nii.gz
                        target: xfms/acpc_dc2standard.nii.gz
                  cleaned_rest:
                    per: bold
                    files:
                      - source: MNINonLinear/Results/{hcp_bold}/{hcp_bold}_clean.nii.gz
                        target: functional/{bold}_clean.nii.gz
                        required: false

            A mapping has these keys:

            - 'files'   ... the list of files to map
            - 'default' ... true to map it when --mappings is not given
            - 'per'     ... 'bold' to map its files once for each BOLD.

            A file has these keys:

            - 'source'       ... the file in the session's HCP folder. It can be
              a pattern, e.g. `T1w/Diffusion/*.nii.gz`, or a list, of which the
              first one that exists is used
            - 'target'       ... where in the images folder to map it. When it
              ends with a `/`, it is a folder and the file keeps its name, which
              is how a pattern has to be mapped
            - 'required'     ... false if it is fine for the file to be missing
            - 'strip_prefix' ... true to remove the part of the file name up to
              the first dot, which in HCP surface files is the session id. It
              is removed within `.spec` files as well
            - 'action'       ... 'link' (the default), 'resample_to_bold', which
              resamples a segmentation to the resolution of the BOLD images and
              needs a 'reference' image, or 'movement', which converts HCP
              movement regressors to the QuNex format.

            Paths can hold {session}, {hcp_suffix}, {hcp_bold_variant},
            {bold_variant}, {hcp_nifti_tail}, {hcp_cifti_tail},
            {qx_nifti_tail}, {qx_cifti_tail} and {hcp_movement_tail}, which is
            the hcp_nifti_tail without `_Atlas`. With `per: bold`, {hcp_bold} is
            the name of the BOLD in the HCP folder and {bold} its name in QuNex.

            The configuration is checked before any file is mapped, and all the
            problems found in it are reported together.

    Examples:

        A basic mapping example::

            qunex map_hcp_data \\
                --studyfolder=. \\
                --batchfile=fcMRI/sessions_hcp.txt \\
                --overwrite=no \\
                --hcp_cifti_tail=_Atlas \\
                --bolds=all

        Also map concatenated bolds and rest bolds from hcp_msmall::

            qunex map_hcp_data \\
                --studyfolder=. \\
                --batchfile=fcMRI/sessions_hcp.txt \\
                --overwrite=no \\
                --hcp_cifti_tail=_Atlas \\
                --additional_bolds=fMRI_CONCAT_ALL

        Map the diffusion data and the MMORF warps only::

            qunex map_hcp_data \\
                --studyfolder="<path_to_study_folder>" \\
                --batchfile="<path_to_study_folder>/processing/batch.txt" \\
                --mappings="diffusion,mmorf_xfms"

        Add mappings of your own and carry out one of them::

            qunex map_hcp_data \\
                --studyfolder="<path_to_study_folder>" \\
                --batchfile="<path_to_study_folder>/processing/batch.txt" \\
                --mapping_config="processing/my_mappings.yaml" \\
                --mappings="mni_xfms"

        Run using absolute paths with scheduler::

            qunex map_hcp_data \\
                --studyfolder="<path_to_study_folder>" \\
                --batchfile="<path_to_study_folder>/processing/batch.txt" \\
                --parsessions="4" \\
                --hcp_cifti_tail="_Atlas" \\
                --overwrite="yes" \\
                --scheduler="SLURM,time=24:00:00,cpus-per-task=2,mem-per-cpu=1250,partition=day"
    """

    log = ReportLog()
    log.raw(session_report_header(sinfo))
    log.info("Mapping HCP data ... \n")
    failure = f"Mapping {sinfo['id']} failed, check your input parameters and study folder structure!"

    # the run's comlogs folder and the --comlog_folders destinations, resolved
    # into the list the comlog of the resampling is written to
    pc.do_options_check(options, sinfo, "map_hcp_data")

    try:
        mappings, everything = hm.select_mappings(
            hm.load_mappings(options["mapping_config"]), options["mappings"]
        )
    except ge.CommandFailed as e:
        log.command_failed(e)
        return log.result(failure, 1, sinfo["id"])

    session_path = os.path.join(options["sessionsfolder"], sinfo["id"])
    if not os.path.exists(session_path):
        log.error(f"session {sinfo['id']} does not exists at {session_path}!")
        return log.result(failure, 1, sinfo["id"])

    d = pc.get_session_folders(sinfo, options)
    if "hcp" not in d:
        log.error(f"something went wrong, mapping was unable to get the HCP folder for session {sinfo['id']}!")
        log.raw("\n\nsession information:\n")
        log.raw(pprint.pformat(sinfo))
        log.raw("\n\ndirectory structure:\n")
        log.raw(pprint.pformat(d))
        return log.result(
            f"Mapping {sinfo['id']} failed, check your input parameters and data!", 1, sinfo["id"]
        )
    if not os.path.exists(d["hcp"]):
        log.error(f"HCP folder for session {sinfo['id']} does not exists at {d['hcp']}!")
        return log.result(failure, 1, sinfo["id"])

    log.info(f"Source folder: {d['hcp']}")
    log.info(f"Target folder: {d['s_images']}")
    log.info(f"Mappings: {', '.join(e.name for e in mappings)}")
    if options["mapping_config"]:
        log.info(f"Mapping configuration: {options['mapping_config']}")

    run = _Run(log, options, overwrite, d["hcp"], d["s_images"])
    values = hm.session_values(sinfo["id"], options)
    summary, failed = _map_session(run, mappings, sinfo, values, everything)

    log.blank()
    log.info(f"{gl.action('HCP data mapping completed', options['run'])} on {datetime.now().strftime('%A, %d. %B %Y %H:%M:%S')}")
    log.rule(after=1)
    return log.result(summary, failed, sinfo["id"])
