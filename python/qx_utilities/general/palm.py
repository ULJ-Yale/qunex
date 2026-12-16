#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2021 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
``palm.py``

This file holds code for running PALM second level analyses, CIFTI map masking
and concatenation. The specific commands implemented here are:

--run_palm
    For running PALM resampling
--mask_map
    For masking results
--join_maps
    For joining individual cifti maps into named concatenated maps

The functions are to be run using the gmri terminal command.
"""

# Created by Grega Repovs on 2016-08-30.
# Copyright (c) Grega Repovs. All rights reserved.

import os
import os.path
import subprocess
import gzip
import shutil
import glob
import re
import shlex
from functools import reduce

import qx_utilities.general.exceptions as ge
import qx_utilities.general.core as gc
import qx_utilities.general.img as gi
import qx_utilities.general.matlab as gm


def _palm_command(arguments):
    """
    The command that runs PALM with a list of arguments, in Octave or MATLAB.

    PALM is called as a function in the runtime the rest of QuNex uses, which
    `USEOCTAVE` sets, and not through its own launcher: that one picks the
    runtime by a setting inside the file.
    """
    palmdir, *arguments = [
        "'%s'" % e.replace("'", "''") for e in [os.environ["PALMDIR"], *arguments]
    ]
    call = "addpath(%s); try, palm(%s); catch ME, palm_error(ME); exit(1); end; exit(0)" % (
        palmdir,
        ", ".join(arguments),
    )

    runtime = shlex.split(gm.mcommand)
    if os.path.basename(runtime[0]) == "matlab":
        # as the launcher does: the parts of a cifti image run in parallel, one per core
        runtime.insert(1, "-singleCompThread")

    return runtime + [call]


def run_palm(
    image,
    design=None,
    palm_args=None,
    root=None,
    surface="no",
    mask=None,
    parelements=None,
    overwrite="no",
    cleanup="yes",
):
    """
    ``run_palm image=<image file(s)> [design=<design string>] [palm_args=<arguments string>] [root=<root name for the output>] [surface=no] [mask=<mask file>] [parelements=<number of elements to run in parallel>] [overwite=no] [cleanup=yes]``

    Run second level analysis using PALM permutation resampling.

    ..  qx_command:
        type: utility

    Warning:
        For the PALM processing to run successfully, the input image and the
        design files need to be prepared and match. Specifically, the input
        image file should hold first level results (e.g. GLM beta estimates or
        functional connectivity seed-maps) for all the subjects and conditions.
        For activation analyses a simple way to generate such a file is to use
        general_extract_glm_volumes Matlab function.

        Design files:
            When only a t-test against zero is run across all the volumes in the
            image, no design files are needed, in all other cases some or all
            of the design files need to be prepared:

            - design matrix file (d)
            - exchangibility blocks file (eb)
            - t-contrasts file (t)
            - f-contrast file (f).

            The files should be named using the following convention. All the
            files should start with the same root, the design name, followed by
            an underscore then a tail that specifies the content of the file
            and the '.csv' extension. The files are expected to be matrices in
            the comma separated values format.

    Parameters:
        --image (str):
            Input image file(s) on which PALM is to be run.

            One or multiple files can be specified as input. If multiple files
            are specified, they will be all passed to PALM. If they are cifti
            files and topography based multiple comparisons correction was
            selected, they will be split into separate structures and run in
            parallel. To specify multiple files, separate them with pipe ("|")
            character and take care to put the whole string with files in
            quotes. Also, if specifying multiple files, do take care, that they
            are of the same format (nifti, cifti) and do specify the relevant
            additional parameters (see below) that are relevant for multimodal
            testing.

            Example string for multiple files::

                image='rs_connectivity.dtseries.nii|task_activation.dtseries.nii'

        --design (str, default 'name:palm|d:d|t:t|f:f|eb:eb'):
            Design specification string.

            The design name and the specific tails (if the defaults are not
            used) are specified by a design string. Design string is a pipe
            separated list of key:value pairs that specify the following (with
            the defaults in the brackets):

            - 'name' ... the root name of the design files, defaults to 'palm'
            - 'd'    ... the design matrix file tail, defaults to ''d'
            - 't'    ... the t-contrasts file tail, defaults to 't'
            - 'f'    ... the f-contrasts file tail, defaults to 'f'
            - 'eb'   ... the exchange blocks file tail, defaults to 'eb'.

            If 'none' is given as value, that file is not to be specified and
            used.

            Do take into account that the design files are looked for from the
            location in which you are running the command from. If they are in
            a different location, then "name" has to specify the full path!

            Two examples of design strings and files::

                design='name:sustained|t:taov'

            In this case the following files would be expected:

            - sustained_d.csv     ... design matrix file
            - sustained_eb.csv    ... exchangebility blocks file
            - sustained_taov.csv  ... t-contrasts file
            - sustained_f.csv     ... f-contrasts file.

            ::

                design='name:designs/transient|t:faov|f:fmain'

            In this case the following files would be expected:

            - designs/transient_d.csv     ... design matrix file
            - designs/transient_eb.csv    ... exchangebility blocks file
            - designs/transient_taov.csv  ... t-contrasts file
            - designs/transient_fmain.csv ... f-contrasts file.

            NOTE

            The colon symbols used above to denote::

                default 'name:palm|d:d|t:t|f:f|eb:eb'

            are of the Unicode *modifier colon* variety (U+A789) and are
            not equivalent to the *usual colon* (U+003A) that should be used
            when running the command. Copying the above line containing modifier
            colons will result in an error - use normal colons with the command
            instead.

        --palm_args (str, default 'n:100|zstat'):
            Additional arguments to palm specified as a pipe-separated list of
            arguments and optional values.

            The format of the string is::

                '<arg 1>|<arg 2>|<arg 3>:<value 1>:<value 2>|<arg 4>:<value>'.

            The default arguments and values are: 'n:100|zstat', which specify
            that 100 permutations should be run and the statistics of interest
            expressed in z values. To exclude a default argument, specify
            '<arg>:remove', e.g.: 'zstat:remove' if the statistics are not to
            be converted to z values.

            For full list of possible arguments and values, please consult PALM
            user guide.

            **Some relevant arguments to consider:**

            --accel
                Methods to accelerate analysis. Possible values are:

                - 'noperm'  ... do not do any permutations (works with fdr
                  correction only)
                - 'tail'    ... estimates tail of the permuted distribution,
                  needs at least 100 resamples
                - 'negbin'  ... runs as many permutations an needed (works with
                  fdr correction only)
                - 'gamma'   ... computes the moment of permutation distribution
                  and fits a gamma function
                - 'lowrank' ... runs as many permutations as needed to complete
                  matrix (fdr, fwer only).

            --twotail
                Run two-tailed test for all the contrasts.
            --fonly
                Run only f-contrasts and not the individual t-contrasts.
            --fdr
                Compute a fdr correction for multiple comparisons.
            --T
                Enable TFCE inference.
            --C <z>
                Enable cluster inference for univariate tests with z cutoff.

            Note:

            The colon symbols used above to denote::

                default 'n:100|zstat'

            are of the Unicode *modifier colon* variety (U+A789) and are
            not equivalent to the *usual colon* (U+003A) that should be used
            when running the command. Copying the above line containing modifier
            colons will result in an error - use normal colons with the command
            instead.

            --T2DHEC <h>:<e>:<c>
                Sets H, E and C parameters for 2D part of analysis.

                Sometimes it is desired to specify TFCE parameters that differ from
                the default values. As the function allows combined surface/volume
                processing of cifti files, it is useful to be able to set them
                separately for 2D and 3D analysis. All three values need to be
                provided when the parameter is specified, for example::

                    palm_args='T2DHEC:2:0.5:26'

                Defaults to H=2, E=1, C=26.

            --T3DHEC <h>:<e>:<c>
                Sets H, E and C parameters for 3D part of analysis.

                Defaults to H=2, E=0.5 (C value is not listed in PALM
                documentation). All three values need to be provided when the
                parameter is specified, for example::

                    palm_args='T3DHEC:4:1:6'

        --surface (str, default 'no'):
            Should the command only analyze left and right surfaces from
            dtseries or dscalar files when T or C is requested.

        --mask (str, default None):
            Path to the mask file that will be used instead of the
            default mask files.

        --root (str, default detailed below):
            Optional root name for the result images, design name is
            used if the optional parameter is not specified.

        --parelements (int | str, default 'all'):
            Number of elements to run in parallel for grayordinate
            decomposition.

            If specified as None or 'all', all available elements
            (3 max for left surface, right surface and volume files) will be
            used. One element per CPU core is processed at a time.

        --overwrite (str, default 'no'):
            Whether to overwrite existing data (yes) or not (no).

            Note that previous data is deleted before the run, so in the case of
            a failed command run, previous results are lost.

        --cleanup (str, default 'yes'):
            Should the command clean all the temporary generated files
            or not before the command exits.

    Notes:
        TFCE specific additional arguments:
            Sometimes it is desired to specify TFCE parameters that differ from
            the default values. As the function allows combined surface/volume
            processing of cifti files, it is useful to be able to set them
            separately for 2D and 3D analysis. run_palm therefore provides two
            additional optional parameters that are separately expanded to TFCE
            2D and 3D settings: --T2DHEC and --T3DHEC.

            All three values need to be provided when the parameter is
            specified, for example::

                palm_args="T2DHEC:2:0.5:26|T3DHEC:4:1:6"

            If these two parameters are not specified, the default values
            specified by PALM are used, specifically, H=2, E=1, C=26 for 2D
            analysis and H=2, E=0.5 for 3D analysis (C value is not listed in
            PALM documentation).

            Example TFCE specific additional arguments:
            ::

                palm_args="n:500|accel:tail|T|fonly"

            In this case PALM would run 500 permutations and the p-values would
            be estimated by a help of the tail estimation acceleration method,
            TFCE inference would be used, and only f-contrasts would be
            computed.

        Use:
            Runs second level analysis using PALM permutation resampling. It
            provides a simplifed interface, especially when running the
            analyses on grayordinate, CIFTI images. In this case the
            .dtseries.nii file will be split up into left and right surface and
            volume files, PALM will be run on each of them independently and in
            parallel, and all the resulting images will be then stitched back
            together in a single .dscalar.nii image file.

            For volume images a standard MNI brain mask will be used. For CIFTI
            dtseries images, a standard atlas 32k midthickness will be used for
            surface data and the appropriate mask for volume data. In case of
            ptseries no mask or surface will be used. In the latter case no
            surface or volume based statistics (e.g. TFCE or clustering
            extent/mass) should be specified.

            For ptseries it might be necessary to specify transposedata in
            argument string for the data to be interpreted correctly.

            PALM is run in Octave or in MATLAB, whichever QuNex is set to use:
            in Octave if the USEOCTAVE environment variable is TRUE or the
            ~/.qunexuseoctave file exists when the QuNex environment is sourced,
            and in MATLAB otherwise. The setting inside PALM's own palm script
            is not used.

    Examples:
        ::

            qunex run_palm \\
                --design="name:sustained|t:taov" \\
                --palm_args="n:500|accel:tail|T|fonly" \\
                --root=sustained_aov
    """

    print("Running PALM\n============")
    print(" ---> checking environment")

    if "QUNEXPATH" not in os.environ:
        raise ge.CommandError(
            "run_palm",
            "QUNEXPATH environment variable not set.",
            "Can not find HCP Template files!",
        )
    atlas = os.path.join(os.environ["QUNEXPATH"], "qx_library", "data", "atlases")

    palmdir = os.environ.get("PALMDIR")
    if not palmdir or not os.path.isfile(os.path.join(palmdir, "palm.m")):
        raise ge.CommandError(
            "run_palm",
            "PALM not found.",
            "The PALMDIR environment variable has to name the folder with palm.m, it is set to: %s"
            % (palmdir),
        )

    # --- check for number of input files
    images = [e.strip() for e in image.split("|")]
    nimages = len(images)

    # --- parse design options
    print(" ---> parsing design options")

    doptions = {"name": "palm", "d": "d", "t": "t", "f": "f", "eb": "eb"}

    if design is not None:
        design = [e.split(":") for e in design.split("|")]
        for k, v in design:
            doptions[k.strip()] = v.strip()

    if root is None:
        root = doptions["name"]

    # --- check for preexisting files
    files = (
        glob.glob(root + "*.nii")
        + glob.glob(root + "*.nii.gz")
        + glob.glob(root + "*.gii")
    )
    # never remove what the command is given as input
    inputs = {os.path.realpath(e) for e in images + ([mask] if mask else [])}
    files = [file for file in files if os.path.realpath(file) not in inputs]
    if len(files) > 0:
        if overwrite == "yes":
            print(" ---> cleaning up preexisting image files")
            for file in files:
                print("     ... removing %s" % file)
                os.remove(file)
        else:
            raise ge.CommandFailed(
                "run_palm",
                "Preexisting image files",
                "There are preexisting image files with the specified root.",
                "Please inspect and remove them to prevent conflicts or specify 'overwrite=yes'!",
            )

    # --- parse argument options
    print(" ---> parsing arguments")

    arguments = {"n": ["100"], "zstat": None}

    if palm_args is not None:
        palm_args = [e.strip() for e in palm_args.split("|")]
        for a in palm_args:
            # each word is an argument of its own, and an empty one is none
            a = a.replace(":", " ").split()
            if not a:
                continue
            if len(a) == 1:
                arguments[a[0]] = None
            else:
                if a[1] == "remove":
                    arguments.pop(a[0], None)
                else:
                    arguments[a[0]] = a[1:]

    print(" ---> checking input")

    for image in images:
        if not os.path.exists(image):
            raise ge.CommandFailed(
                "run_palm",
                "Missing file",
                "The image file is missing: %s" % (image),
                "Please check your paths!",
            )

    rfolder = os.path.dirname(root)
    if (rfolder != "") and (not os.path.exists(rfolder)):
        print("    ... creating target folder [%s]" % (rfolder))
        os.makedirs(rfolder)

    # missing = []
    # for check in [image, design + '_d.csv', design + '_t.csv', design + '_eb.csv']:
    #     if not os.path.exists(check):
    #         missing.append(check)
    # if missing:
    #     print("WARNING: The following design files are missing and will be omitted: %s." % (", ".join(missing))
    #     return)

    if surface.lower() == "yes":
        surface = True
    elif surface.lower() == "no":
        surface = False
    else:
        raise ge.CommandError("run_palm", "Unknown surface option [%s]" % (surface))

    # --- setup and run
    toclean = []
    cnum = re.compile(r".*_c([0-9]+).gii")
    mnum = re.compile(r".*_m([0-9]+)_")

    extensions = {"nifti": ".nii.gz", "ptseries": ".ptseries.nii", "pscalar": ".pscalar.nii", "dtseries": ".dtseries.nii", "dscalar": ".dscalar.nii"}

    try:
        # --- prepare input files and arguments
        c = 0
        for image in images:
            c += 1
            troot = "%s_i%d" % (root, c)

            recombine = False

            for iformat, ext in extensions.items():
                if image.endswith(ext):
                    break
            else:
                iformat = None

            if iformat is None:
                raise ge.CommandFailed(
                    "run_palm",
                    "Unsuported file format",
                    "Unknown format of the input file [%s]!" % (image),
                    "Please check your data!",
                )
            elif iformat == "nifti":
                simage = troot + "_volume.nii"

                print(" ---> ungzipping %s" % (image))
                with gzip.open(image, "rb") as f_in, open(simage, "wb") as f_out:
                    shutil.copyfileobj(f_in, f_out)
                toclean.append(simage)
                iformat = "nifti"

            elif iformat in ["ptseries", "pscalar"] or iformat in ["dtseries", "dscalar"] and "T" not in arguments and "C" not in arguments:
                simage = troot + "_cifti" + ext
                print("-" * 40)
                gi.remove_qunex_metadata(image, simage)
                print("-" * 40)
                toclean.append(simage)

            else:
                recombine = True

                print(" ---> decomposing %s" % (image))
                if surface:
                    command = [
                        "wb_command",
                        "-cifti-separate",
                        image,
                        "COLUMN",
                        "-metric",
                        "CORTEX_LEFT",
                        troot + "_left.func.gii",
                        "-metric",
                        "CORTEX_RIGHT",
                        troot + "_right.func.gii",
                    ]
                else:
                    command = [
                        "wb_command",
                        "-cifti-separate",
                        image,
                        "COLUMN",
                        "-volume-all",
                        troot + "_volume.nii",  # , '-roi', 'cifti_volume_mask.nii'
                        "-metric",
                        "CORTEX_LEFT",
                        troot + "_left.func.gii",
                        "-metric",
                        "CORTEX_RIGHT",
                        troot + "_right.func.gii",
                    ]

                print(" ---> running:", " ".join(command))
                if subprocess.call(command):
                    print("ERROR: Command failed: %s" % (" ".join(command)))
                    raise ValueError("ERROR: Command failed: %s" % (" ".join(command)))
                if surface:
                    toclean += [
                        troot + e for e in ["_left.func.gii", "_right.func.gii"]
                    ]
                else:
                    toclean += [
                        troot + e
                        for e in ["_volume.nii", "_left.func.gii", "_right.func.gii"]
                    ]

        # --- compile PALM command
        print(" ---> compiling PALM commands")

        # --- put together design related arguments
        dargs = []

        for f in ["d", "t", "f", "eb"]:
            if doptions[f] != "none":
                tfile = "%s_%s.csv" % (doptions["name"], doptions[f])
                if os.path.exists(tfile):
                    dargs += ["-" + f, tfile]
                    print("     ... %s file set to %s" % (f, tfile))
                else:
                    print(
                        "     ... %s file not found and won't be used [%s]"
                        % (f, os.path.abspath(tfile))
                    )

        # --- prepare (custom) mask(s)
        # ---> set the default CIFTI maps
        mask_volume = os.path.join(atlas, "hcp", "masks", "volume.cifti.mask.nii")
        mask_left = os.path.join(
            atlas, "hcp", "masks", "surface.cifti.L.mask.32k_fs_LR.func.gii"
        )
        mask_right = os.path.join(
            atlas, "hcp", "masks", "surface.cifti.R.mask.32k_fs_LR.func.gii"
        )
        mask_cifti = None

        # ---> replace the default masks with custom masks if provided
        if mask is not None:
            # --- does mask exist
            if not os.path.exists(mask):
                raise ge.CommandFailed(
                    "run_palm",
                    "Mask not found",
                    "The specified mask file could not be found: %s" % (mask),
                    "Please check your paths!",
                )

            # --- check for match with images and decompose if needed
            if iformat == "nifti":
                if mask.endswith(".nii.gz"):
                    mask_volume = troot + "_volume_mask.nii"

                    print(" ---> ungzipping %s" % (mask))
                    with gzip.open(mask, "rb") as f_in, open(
                        mask_volume, "wb"
                    ) as f_out:
                        shutil.copyfileobj(f_in, f_out)
                    toclean.append(mask_volume)

                elif any(
                    [
                        mask.endswith(e)
                        for e in [
                            ".pscalar.nii",
                            ".ptseries.nii",
                            ".dtseries.nii",
                            ".dscalar.nii",
                        ]
                    ]
                ):
                    raise ge.CommandFailed(
                        "run_palm",
                        "Invalid mask image",
                        "A cifti mask file was provided for volume image input: %s"
                        % (mask),
                        "Please provide a valid mask!",
                    )

                elif mask.endswith(".nii"):
                    mask_volume = troot + "_volume_mask.nii"
                    shutil.copy(mask, mask_volume)
                    toclean.append(mask_volume)

                else:
                    raise ge.CommandFailed(
                        "run_palm",
                        "Invalid mask image",
                        "The specified mask is not a valid image file: %s" % (mask),
                        "Please provide a valid mask!",
                    )

            elif recombine:
                if mask.endswith(".dtseries.nii") or mask.endswith(".dscalar.nii"):

                    mask_left = troot + "_left_mask.func.gii"
                    mask_right = troot + "_right_mask.func.gii"
                    mask_volume = troot + "_volume_mask.nii"

                    print(" ---> decomposing mask %s" % (mask))
                    if surface:
                        command = [
                            "wb_command",
                            "-cifti-separate",
                            mask,
                            "COLUMN",
                            "-metric",
                            "CORTEX_LEFT",
                            mask_left,
                            "-metric",
                            "CORTEX_RIGHT",
                            mask_right,
                        ]
                    else:
                        command = [
                            "wb_command",
                            "-cifti-separate",
                            mask,
                            "COLUMN",
                            "-volume-all",
                            mask_volume,  # , '-roi', 'cifti_volume_mask.nii'
                            "-metric",
                            "CORTEX_LEFT",
                            mask_left,
                            "-metric",
                            "CORTEX_RIGHT",
                            mask_right,
                        ]

                    print(" ---> running:", " ".join(command))
                    if subprocess.call(command):
                        print("ERROR: Command failed: %s" % (" ".join(command)))
                        raise ValueError(
                            "ERROR: Command failed: %s" % (" ".join(command))
                        )
                    if surface:
                        toclean += [mask_left, mask_right]
                    else:
                        toclean += [mask_left, mask_right, mask_volume]

                else:
                    raise ge.CommandFailed(
                        "run_palm",
                        "Invalid mask image",
                        "The specified mask is not a valid image file for cifti input: %s"
                        % (mask),
                        "Please provide a valid mask!",
                    )

            elif iformat in ["dtseries", "dscalar", "pscalar", "ptseries"]:
                if mask.endswith(".ptseries.nii") or mask.endswith(".pscalar.nii") or mask.endswith(".dscalar.nii") or mask.endswith(".dtseries.nii"):
                    mask_cifti = troot + "_cifti_mask" + ext
                    # PALM fails to read a cifti file with a QuNex metadata block
                    gi.remove_qunex_metadata(mask, mask_cifti)
                    toclean.append(mask_cifti)
                else:
                    raise ge.CommandFailed(
                        "run_palm",
                        "Invalid mask image",
                        "The specified mask is not a valid image file for the specified cifti input: %s."
                        % (mask),
                    )

            else:
                raise ge.CommandFailed(
                    "run_palm",
                    "Mask not accepted",
                    "Masks are not accepted for the provided input [%s]." % (iformat),
                )

        # --- check for additional parameters
        # -- custom 2D TFCE settings
        if "T2DHEC" in arguments:
            t2hec = arguments.pop("T2DHEC")
            t2set = ["-tfce_H", t2hec[0], "-tfce_E", t2hec[1], "-tfce_C", t2hec[2]]
        else:
            t2set = ["-tfce2D"]

        # -- custom 3D TFCE settings
        if "T3DHEC" in arguments:
            t3hec = arguments.pop("T3DHEC")
            t3set = ["-tfce_H", t3hec[0], "-tfce_E", t3hec[1], "-tfce_C", t3hec[2]]
        else:
            t3set = []

        # --- put together statistics and other related arguments
        sargs = []
        for k, v in arguments.items():
            sargs += ["-" + k]
            if v is not None:
                sargs += v

        # --- run PALM
        if iformat == "nifti":
            print(" ---> running PALM for NIfTI input")
            infiles = set_in_files(root, "volume.nii", nimages)
            inargs = ["-m", mask_volume]
            command = infiles + inargs + dargs + sargs + ["-o", root + "_volume"]
            if "-T" in command:
                command += t3set
            if subprocess.call(_palm_command(command)):
                raise ge.CommandFailed(
                    "run_palm",
                    "PALM failed",
                    "The PALM command failed to run: palm %s" % (" ".join(command)),
                    "Please check your settings!",
                )

        elif not recombine:
            print(" ---> running PALM for ptseries CIFTI input")
            infiles = set_in_files(root, "cifti" + ext, nimages)
            if mask_cifti:
                inargs = ["-m", mask_cifti]
            else:
                inargs = []
            command = infiles + inargs + dargs + sargs + ["-o", root]
            if subprocess.call(_palm_command(command)):
                raise ge.CommandFailed(
                    "run_palm",
                    "PALM failed",
                    "The PALM command failed to run: palm %s" % (" ".join(command)),
                    "Please check your settings!",
                )

        else:
            print(" ---> setting up PALM for split CIFTI input")
            calls = []

            if not surface:
                print("     ... Volume")
                infiles = set_in_files(root, "volume.nii", nimages)
                inargs = ["-m", mask_volume]
                command = infiles + inargs + dargs + sargs + ["-o", root + "_volume"]
                if "-T" in command:
                    command += t3set
                calls.append(
                    {
                        "name": "PALM Volume",
                        "args": _palm_command(command),
                        "sout": root + "_volume.log",
                    }
                )

            print("     ... Left Surface")
            infiles = set_in_files(root, "left.func.gii", nimages)
            inargs = [
                "-m",
                mask_left,
                "-s",
                os.path.join(
                    atlas, "hcp", "Q1-Q6_R440.L.midthickness.32k_fs_LR.surf.gii"
                ),
            ]
            command = infiles + inargs + dargs + sargs + ["-o", root + "_L"]
            if "-T" in command:
                command += t2set
            calls.append(
                {
                    "name": "PALM Left Surface",
                    "args": _palm_command(command),
                    "sout": root + "_left_surface.log",
                }
            )

            print("     ... Right Surface")
            infiles = set_in_files(root, "right.func.gii", nimages)
            inargs = [
                "-m",
                mask_right,
                "-s",
                os.path.join(
                    atlas, "hcp", "Q1-Q6_R440.R.midthickness.32k_fs_LR.surf.gii"
                ),
            ]
            command = infiles + inargs + dargs + sargs + ["-o", root + "_R"]
            if "-T" in command:
                command += t2set
            calls.append(
                {
                    "name": "PALM Right Surface",
                    "args": _palm_command(command),
                    "sout": root + "_right_surface.log",
                }
            )

            print(" ---> running PALM for CIFTI input")

            completed = gc.run_external_parallel(calls, cores=parelements)

            errors = []
            for complete in completed:
                if complete["exit"]:
                    errors.append(complete)

            if errors:
                report = ["PALM failed", "The following PALM calls failed:"]
                for error in errors:
                    report.append("- %s [%s]" % (error["name"], error["log"]))
                report.append(
                    "Aborting further processing, please check files and logs!"
                )
                raise ge.CommandFailed("run_palm", *report)

        # --- process output
        if not recombine:
            pass
        else:
            print(" ---> reconstructing split results into CIFTI files")

            for pval in [
                "_fdrp",
                "_cfdrp",
                "_mfdrp",
                "_mcfdrp",
                "_fwep",
                "_uncp",
                "_mfwep",
                "_cfwep",
                "_mcfwep",
                "uncparap",
                "fdrparap",
                "",
            ]:
                for stat in [
                    "tstat",
                    "fstat",
                    "vstat",
                    "gstat",
                    "rstat",
                    "rsqstat",
                    "mv_tstat",
                    "mv_fstat",
                    "mv_vstat",
                    "mv_gstat",
                    "mv_rstat",
                    "mv_rsqstat",
                    "mv_tsqstat",
                    "mv_hotellingtsq",
                    "ztstat",
                    "zfstat",
                    "zvstat",
                    "zgstat",
                    "zrstat",
                    "zrsqstat",
                    "zmv_tstat",
                    "zmv_fstat",
                    "zmv_vstat",
                    "zmv_gstat",
                    "zmv_rstat",
                    "zmv_rsqstat",
                    "zmv_tsqstat",
                    "zmv_hotellingtsq",
                ]:
                    for volume_unit, surface_unit, unit_kind in [
                        ("vox", "dpv", "reg"),
                        ("tfce", "tfce", "tfce"),
                        ("clustere", "clustere", "clustere"),
                        ("clusterm", "clusterm", "clusterm"),
                    ]:
                        rvolumes = glob.glob(
                            "%s_volume_%s_%s%s*.nii" % (root, volume_unit, stat, pval)
                        )
                        rleftsurfaces = glob.glob(
                            "%s_L_%s_%s%s*.gii" % (root, surface_unit, stat, pval)
                        )
                        rrightsurfaces = glob.glob(
                            "%s_R_%s_%s%s*.gii" % (root, surface_unit, stat, pval)
                        )
                        # print("     ... testing for: ", "%s_volume_%s_%s%s*.nii" % (root, volumeUnit, stat, pval), "found:", len(rvolumes))

                        rvolumes.sort()
                        rleftsurfaces.sort()
                        rrightsurfaces.sort()

                        if surface:
                            if rleftsurfaces:
                                if len(rleftsurfaces) != len(rrightsurfaces):
                                    print(
                                        "     ... WARNING: Nonmatching number of resulting surface files, please check PALM log for errors!"
                                    )
                                    continue
                        else:
                            if rvolumes:
                                if len(rvolumes) != len(rleftsurfaces) or len(
                                    rvolumes
                                ) != len(rrightsurfaces):
                                    print(
                                        "     ... WARNING: Nonmatching number of resulting volume and surface files, please check PALM log for errors!"
                                    )
                                    continue

                        while rleftsurfaces:
                            if not surface:
                                rvolume = rvolumes.pop(0)
                            rleftsurface = rleftsurfaces.pop(0)
                            rrightsurface = rrightsurfaces.pop(0)

                            # --- get the contrast number
                            C = cnum.match(rleftsurface)
                            if C is None:
                                C = "0"
                            else:
                                C = C.group(1)

                            # --- get the modality number
                            M = mnum.match(rleftsurface)
                            if M is None:
                                M = ""
                            else:
                                M = "_M%s" % (M.group(1))

                            # --- compile target name
                            targetfile = "%s_%s_%s%s%s_C%s.dscalar.nii" % (
                                root,
                                unit_kind,
                                stat,
                                pval,
                                M,
                                C,
                            )
                            print(
                                "     ... creating",
                                targetfile,
                            )

                            # --- and func to gii
                            os.rename(
                                rleftsurface, rleftsurface.replace(".gii", ".func.gii")
                            )
                            os.rename(
                                rrightsurface,
                                rrightsurface.replace(".gii", ".func.gii"),
                            )
                            rleftsurface = rleftsurface.replace(".gii", ".func.gii")
                            rrightsurface = rrightsurface.replace(".gii", ".func.gii")

                            if surface:
                                command = [
                                    "wb_command",
                                    "-cifti-create-dense-scalar",
                                    targetfile,
                                    "-left-metric",
                                    rleftsurface,
                                    "-roi-left",
                                    os.path.join(
                                        atlas,
                                        "hcp",
                                        "standard_mesh_atlases",
                                        "L.atlasroi.32k_fs_LR.shape.gii",
                                    ),
                                    "-right-metric",
                                    rrightsurface,
                                    "-roi-right",
                                    os.path.join(
                                        atlas,
                                        "hcp",
                                        "standard_mesh_atlases",
                                        "R.atlasroi.32k_fs_LR.shape.gii",
                                    ),
                                ]
                            else:
                                command = [
                                    "wb_command",
                                    "-cifti-create-dense-scalar",
                                    targetfile,
                                    "-volume",
                                    rvolume,
                                    os.path.join(
                                        atlas,
                                        "hcp",
                                        "standard_mesh_atlases",
                                        "Atlas_ROIs.2.nii.gz",
                                    ),
                                    "-left-metric",
                                    rleftsurface,
                                    "-roi-left",
                                    os.path.join(
                                        atlas,
                                        "hcp",
                                        "standard_mesh_atlases",
                                        "L.atlasroi.32k_fs_LR.shape.gii",
                                    ),
                                    "-right-metric",
                                    rrightsurface,
                                    "-roi-right",
                                    os.path.join(
                                        atlas,
                                        "hcp",
                                        "standard_mesh_atlases",
                                        "R.atlasroi.32k_fs_LR.shape.gii",
                                    ),
                                ]
                            if subprocess.call(command):
                                raise ge.CommandFailed(
                                    "run_palm",
                                    "Create cifti failed",
                                    "wb_command creating cifti file failed",
                                    "The command ran: %s" % (" ".join(command)),
                                )

                            if os.path.exists(targetfile):
                                print("... done!")
                                if not surface:
                                    os.remove(rvolume)
                                os.remove(rleftsurface)
                                os.remove(rrightsurface)
                            else:
                                print("... ops! File was not created!")

    except Exception:
        if cleanup == "yes":
            for f in toclean:
                if os.path.exists(f):
                    os.remove(f)
        raise

    # ---- cleanup
    if cleanup == "yes":
        for f in toclean:
            if os.path.exists(f):
                os.remove(f)


def set_in_files(root, tail, nimages):
    out = []
    for n in range(nimages):
        out += ["-i", "%s_i%d_%s" % (root, n + 1, tail)]
    return out


def mask_map(image=None, masks=None, output=None, minv=None, maxv=None, join="OR"):
    """
    ``mask_map image=<image file> masks=<list of masks to use> [output=<output image name>] [minv=<list of thresholds>] [maxv=<list of thresholds>] [join=<OR or AND>]``

    Mask CIFTI images using provided masks and thresholds.

    ..  qx_command:
        type: utility

    Parameters:
        --image (str):
            The image file to be masked.

        --masks (str):
            A comma separated list of masks to be used.

        --output (str, default None):
            An optional image name for the resulting masked image, if none is
            provided the original image name will be used with tail "_masked"
            appended.

        --minv (str, default None):
            The minimum threshold value.

        --maxv (str, default None):
            The maximum threshold value.

        --join (str, default 'OR'):
            Whether multiple masks should be joined using logical OR or logical
            AND operator.

    Notes:
        If more than one mask is provided, the final mask used can be either the
        intersection of all the individual masks (logical AND) or a union of all
        the individual masks (logical OR).

        Thresholds

        At least minv or maxv needs to be specified.

        - If only minv is given, images will be masked with: ``mask >= minv``.
        - If only maxv is given, images will be masked with: ``mask <= maxv``.
        - If both are given, images will be masked with:
          ``minv <= mask <= maxv``.

        If there is just one minv or maxv value, all the masks will be thresholded
        using the same value. If more values are provided as comma separated list,
        they should match the number of masks.

        mask_map is a wb_command wrapper that enables easy masking of CIFTI images
        (e.g. ztstat image from PALM), using the provided list of mask files (e.g.
        p-values imaages from PALM) and thresholds. More than one mask can be used
        in which case they can be combined using a logical OR or AND operator.

    Examples:
        ::

            qunex mask_map image=sustained_anova_reg_zfstat_C0.dscalar.nii \\
                masks="FU3s_sustained_anova_tfce_zfstat_fwep_C0.dscalar.nii" \\
                maxv=0.017
    """

    print("Running mask_map\n===============")

    # --- process the arguments
    if image is None:
        raise ge.CommandError(
            "mask_map",
            "No image file specified",
            "Please provide path to input image for masking!",
        )
    elif not os.path.exists(image):
        raise ge.CommandFailed(
            "mask_map",
            "Image file not found",
            "Input image file for masking was not found!",
            "Please check path [%s]" % (image),
        )

    if masks is None:
        raise ge.CommandError(
            "mask_map",
            "No mask file specified",
            "Please provide path to file(s) used as mask(s)!",
        )
    masks = [e.strip() for e in masks.split(",")]
    for mask in masks:
        if not os.path.exists(mask):
            raise ge.CommandFailed(
                "mask_map",
                "Mask file not found",
                "Mask file for masking was not found!",
                "Please check path [%s]" % (mask),
            )
    nmasks = len(masks)

    if output is None:
        output = "Masked_" + image

    if minv is None and maxv is None:
        raise ge.CommandError(
            "mask_map",
            "Missing parameters",
            "At least `minv` or `maxv` need to be specified!",
        )

    if minv is not None:
        minv = [float(e) for e in minv.split(",")]
        if len(minv) == 1:
            minv = [minv[0] for e in range(nmasks)]
        elif len(minv) != nmasks:
            raise ge.CommandError(
                "mask_map",
                "Missmatch in input",
                "Number of provided minimum values does not match number of masks!",
                "Please check your parameters!",
            )

    if maxv is not None:
        maxv = [float(e) for e in maxv.split(",")]
        if len(maxv) == 1:
            maxv = [maxv[0] for e in range(nmasks)]
        elif len(maxv) != nmasks:
            raise ge.CommandError(
                "mask_map",
                "Missmatch in input",
                "Number of provided maximum values does not match number of masks!",
                "Please check your parameters!",
            )

    # --- build the expression
    ex = []

    for n in range(nmasks):
        if minv is None:
            ex.append("(m%d <= %.3f)" % (n, maxv[n]))
        elif maxv is None:
            ex.append("(m%d >= %.3f)" % (n, minv[n]))
        else:
            ex.append("((m%d >= %.3f) * (m%d <= %.3f))" % (n, minv[n], n, maxv[n]))

    if join == "OR":
        ex = ["((%s) > 0) * img" % (" + ".join(ex))]
    elif join == "AND":
        ex = ["((%s) > 0) * img" % (" * ".join(ex))]

    files = ["-var", "img", image]
    for n in range(nmasks):
        files += ["-var", "m%d" % (n), masks[n]]

    command = ["wb_command", "-cifti-math"] + ex + [output] + files

    if subprocess.call(command):
        raise ge.CommandFailed(
            "mask_map", "Running wb_command failed", "Call: %s" % (" ".join(command))
        )


def join_maps(images=None, output=None, names=None, originals=None):
    """
    ``join_maps images=<image file list> output=<output file name> [names=<volume names list>] [originals=<remove or keep>]``

    Concatenate the listed cifti images and name the individual volumes.

    ..  qx_command:
        type: utility

    Parameters:
        --images (str):
            A comma separated list of images to be concatenated.

        --output (str):
            The name of the resulting file.

        --names (str, default None):
            A comma separated list of image names.

        --originals (str, default 'keep'):
            Whether to keep or remove the original images after the concatenation.
            Options are 'keep' or 'remove'.

    Notes:
        join_maps is a wb_command wrapper that concatenates the listed cifti images
        and names the individual volumes, if names are provided.

    Examples:
        ::

            qunex join_maps images="sustained_AvsB_p.017.dscalar.nii, \\
                                  sustained_BvsC_p.017.dscalar.nii, \\
                                  sustained_AvsC_p.017.dscalar.nii, \\
                                  sustained_aov_p.017.dscalar.nii" \\
                          names="A > B, B > C, A > C, ANOVA" \\
                          output="sustained_results.dscalar.nii" \\
                          originals=remove
    """

    print("Running join_maps\n================")

    # --- process the arguments
    if images is None:
        raise ge.CommandError(
            "join_maps",
            "No image files specified",
            "Please provide path to input images for joining!",
        )
    images = [e.strip() for e in images.split(",")]
    for image in images:
        if not os.path.exists(image):
            raise ge.CommandFailed(
                "join_maps",
                "Image file not found",
                "The specified image file was not found!",
                "Please check path [%s]" % (image),
            )
    nimages = len(images)

    if output is None:
        raise ge.CommandError(
            "join_maps",
            "No output file specified",
            "Please provide path to desired output image file!",
        )

    if names is not None:
        names = [e.strip() for e in names.split(",")]
        if len(names) != nimages:
            raise ge.CommandError(
                "join_maps",
                "Mismatch in input",
                "List of map names (%d names) does not match the number of maps (%d)! "
                % (len(names), nimages),
            )

    # --- build the expression and merge files
    command = ["wb_command", "-cifti-merge", output]

    for image in images:
        command += ["-cifti", image]

    print(" ---> Merging maps")
    if subprocess.call(command):
        raise ge.CommandFailed(
            "join_maps",
            "Merging maps failed",
            "Running wb_command failed",
            "Call: %s" % (" ".join(command)),
        )

    # --- build the expression and name maps
    if names is not None:
        command = ["wb_command", "-set-map-names", output]
        m = 0
        for name in names:
            m += 1
            command += ["-map", str(m), name]

        print(" ---> Naming maps")
        if subprocess.call(command):
            raise ge.CommandFailed(
                "join_maps",
                "Naming maps failed",
                "Running wb_command failed",
                "Call: %s" % (" ".join(command)),
            )

    # --- remove originals
    if (originals is not None) and (originals == "remove"):
        print(" ---> Removing originals")
        for image in images:
            os.remove(image)


#
def f_nuissance(n):
    """
    Support function for create_ws_palm_design function.
    """
    ndummy = n - 1
    block = []
    for e in range(n):
        if e == 0:
            block.append([-1 for j in range(ndummy)])
        else:
            t = [0 for j in range(ndummy)]
            t[e - 1] = 1
            block.append(t)
    return block


def create_ws_palm_design(factors=None, nsubjects=None, root=None):
    """
    ``create_ws_palm_design factors=<factor string> nsubjects=<number of subjects> root=<design root name>``

    Prepare design files for a single group within-subject PALM designs.

    ..  qx_command:
        type: utility

    Parameters:
        --factors (str):
            A comma separated list of number of factor levels.

        --nsubjects (int):
            Number of subjects.

        --root (str, default 'wspalm'):
            Root name for the created files.

    Notes:
        create_ws_palm_design prepares the design file, t-contrasts, f-contrasts
        and exchangebility block files for a single group within-subject PALM
        designs. It supports full factorial designs with up to four factors.

        The function assumes the data to be organized by subject and the first
        specified factor to be the slowest varying one. The factors, their
        interactions and subject intercepts will be specified in the following
        order in the design matrix:

        1. factor design::

            F1, subjects

        2. factor design::

            F1, F2, F1*F2, subjects

        3. factor design::

            F1, F2, F3, F1*F2, F1*F3, F2*F3, F1*F2*F3, subjects

        4. factor design::

            F1, F2, F3, F4, F1*F2, F1*F3, F1*F4, F2*F3, F2*F4, F3*F4, F1*F2*F3,
            F1*F2*F4, F1*F3*F4, F2*F3*F4, F1*F2*F3*F4, subjects

        t-tests will be specified in order and f-tests will be specified in the same
        order as above.

    Examples:
        ::

            qunex create_ws_palm_design \\
                --factors="2,3" \\
                --nsubjects=33 \\
                --root="WM.type_by_load"
    """

    if factors is None:
        raise ge.CommandError(
            "create_ws_palm_design",
            "Missing parameter",
            "No factors specified!",
            "Please, check your command!",
        )
    factors = [int(e) for e in factors.split(",")]
    if len(factors) > 4:
        raise ge.CommandError(
            "create_ws_palm_design",
            "Too many factors",
            f"{len(factors)} factors were specified, designs with up to 4 are supported!",
            "Please, check your command!",
        )

    if nsubjects is None:
        raise ge.CommandError(
            "create_ws_palm_design",
            "Missing parameter",
            "Number of subjects not specified!",
            "Please, check your command!",
        )
    nsubjects = int(nsubjects)

    if root is None:
        root = "wspalm"

    dvars = [e - 1 for e in factors]
    nfactors = len(factors)
    blocks = []
    nlevels = reduce(lambda x, y: x * y, factors)

    for n in factors:
        blocks.append(f_nuissance(n))

    # -------------------------------------------------------------
    #                                            create design file
    df = open(root + "_d.csv", "w")

    for s in range(nsubjects):
        sline = [0 for e in range(nsubjects)]
        sline[s] = 1

        # ---- 1 factor within design
        if nfactors == 1:
            for f1l in blocks[0]:
                line = f1l + sline
                print(",".join([str(e) for e in line]), file=df)

        # ---- 2 factor within design
        if nfactors == 2:
            for f1l in blocks[0]:
                for f2l in blocks[1]:
                    line = f1l + f2l

                    # --- compute and add interactions
                    i12 = [i * j for i in f1l for j in f2l]

                    line += i12

                    # --- add subject intercepts

                    line += sline

                    # --- print it out

                    print(",".join([str(e) for e in line]), file=df)

        # ---- 3 factor within design
        elif nfactors == 3:
            for f1l in blocks[0]:
                for f2l in blocks[1]:
                    for f3l in blocks[2]:

                        # --- join main effects
                        line = f1l + f2l + f3l

                        # --- compute and add interactions
                        i12 = [i * j for i in f1l for j in f2l]
                        i13 = [i * j for i in f1l for j in f3l]
                        i23 = [i * j for i in f2l for j in f3l]
                        i123 = [i * j * k for i in f1l for j in f2l for k in f3l]

                        line += i12 + i13 + i23 + i123

                        # --- add subject intercepts

                        line += sline

                        # --- print it out

                        print(",".join([str(e) for e in line]), file=df)

        # ---- 4 factor within design
        elif nfactors == 4:
            for f1l in blocks[0]:
                for f2l in blocks[1]:
                    for f3l in blocks[2]:
                        for f4l in blocks[3]:

                            # --- join main effects
                            line = f1l + f2l + f3l + f4l

                            # --- compute and add interactions
                            i12 = [i * j for i in f1l for j in f2l]
                            i13 = [i * j for i in f1l for j in f3l]
                            i14 = [i * j for i in f1l for j in f4l]

                            i23 = [i * j for i in f2l for j in f3l]
                            i24 = [i * j for i in f2l for j in f4l]

                            i34 = [i * j for i in f3l for j in f4l]

                            i123 = [i * j * k for i in f1l for j in f2l for k in f3l]
                            i124 = [i * j * k for i in f1l for j in f2l for k in f4l]
                            i134 = [i * j * k for i in f1l for j in f3l for k in f4l]
                            i234 = [i * j * k for i in f2l for j in f3l for k in f4l]

                            i1234 = [
                                i * j * k * ln
                                for i in f1l
                                for j in f2l
                                for k in f3l
                                for ln in f4l
                            ]

                            line += (
                                i12
                                + i13
                                + i14
                                + i23
                                + i24
                                + i34
                                + i123
                                + i124
                                + i134
                                + i234
                                + i1234
                            )

                            # --- add subject intercepts

                            line += sline

                            # --- print it out

                            print(",".join([str(e) for e in line]), file=df)

    df.close()

    # -------------------------------------------------------------
    #                              create exchangibility block file

    ebf = open(root + "_eb.csv", "w")
    for s in range(nsubjects):
        for ln in range(nlevels):
            print(s + 1, file=ebf)
    ebf.close()

    # -------------------------------------------------------------
    #                                       create t-contrasts file

    # --- calculate number of factor variables

    if nfactors == 1:
        tlen = dvars

    elif nfactors == 2:
        tlen = dvars + [dvars[0] * dvars[1]]

    elif nfactors == 3:
        tlen = dvars + [
            dvars[0] * dvars[1],
            dvars[0] * dvars[2],
            dvars[1] * dvars[2],
            dvars[0] * dvars[1] * dvars[2],
        ]

    elif nfactors == 4:
        tlen = dvars + [
            dvars[0] * dvars[1],
            dvars[0] * dvars[2],
            dvars[0] * dvars[3],
            dvars[1] * dvars[2],
            dvars[1] * dvars[3],
            dvars[2] * dvars[3],
            dvars[0] * dvars[1] * dvars[2],
            dvars[0] * dvars[1] * dvars[3],
            dvars[0] * dvars[2] * dvars[3],
            dvars[1] * dvars[2] * dvars[3],
            dvars[0] * dvars[1] * dvars[2] * dvars[3],
        ]

    ndvars = sum(tlen)

    # --- open and save t-contralst file
    tf = open(root + "_t.csv", "w")

    for ln in range(ndvars):
        line = [0 for e in range(ndvars + nsubjects)]
        line[ln] = 1
        print(",".join([str(e) for e in line]), file=tf)
    tf.close()

    # -------------------------------------------------------------
    #                                       create f-contrasts file
    fperd = {1: 1, 2: 3, 3: 7, 4: 15}
    nfac = fperd[nfactors]
    code = {True: 1, False: 0}

    ff = open(root + "_f.csv", "w")
    for ln in range(nfac):
        line = [code[ln == e] for e in range(nfac) for i in range(tlen[e])]
        print(",".join([str(e) for e in line]), file=ff)
    ff.close()
