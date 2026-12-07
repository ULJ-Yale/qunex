#!/bin/bash

# Copyright (C) 2015 Anticevic Lab, Yale University
# Copyright (C) 2015 MBLAB, University of Ljubljana
# SPDX-FileCopyrightText: 2021 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

# ------------------------------------------------------------------------------
# -- General help usage function
# ------------------------------------------------------------------------------

usage() {
    cat << EOF
``dwi_probtrackx_dense_gpu``

Run the probtrackxgpu dense whole-brain connectome generation by
calling run_matrix1.sh or run_matrix3.sh from the --scriptsfolder folder.

Warning:
    The command assumes the Human Connectome Project folder structure and
    completed dwi_bedpostx_gpu and dwi_pre_tractography functions processing:

    - HCP Pipelines
    - FSL 5.0.9 or greater

    Processed DWI data needs to be here::

        <sessionsfolder>/<session>/hcp/<session>/T1w/Diffusion

    BedpostX output data needs to be here::

        <sessionsfolder>/<session>/hcp/<session>/T1w/Diffusion.bedpostX

    You can use the --diffusion_folder parameter to change this if needed.

    T1w images need to be in MNINonLinear space here::

        <sessionsfolder>/<session>/hcp/<session>/MNINonLinear

..  qx_command:
    type: processing.session
    language: bash

Parameters:
    --studyfolder (str):
        The path to the study folder. The sessions are in its ``sessions``
        folder, unless --sessionsfolder names another one.

    --sessionsfolder (str, default '<studyfolder>/sessions'):
        The path to the folder with the sessions. Set it only when the
        sessions are not in the ``sessions`` folder of the study. One of
        --studyfolder and --sessionsfolder has to be given.

    --sessions (str):
        Comma separated list of sessions to run.

    --diffusion_folder (str):
        Path to the folder with the BedpostX outputs, used instead of
        ``<sessionsfolder>/<session>/hcp/<session>/T1w/Diffusion.bedpostX``.
        Unlike in dwi_bedpostx_gpu, this is the ``.bedpostX`` folder itself
        and not the diffusion folder bedpostx was run on.

    --overwrite (str, default 'no'):
        Whether to overwrite existing data (yes) or not (no). Note that
        previous data is deleted before the run, so in the case of a failed
        command run, previous results are lost. With --postprocess='only',
        only the post-processing is redone.

    --omatrix1 (str):
        Specify if you wish to run matrix 1 model [yes or omit flag]

    --omatrix3 (str):
        Specify if you wish to run matrix 3 model [yes or omit flag]

    --nsamplesmatrix1 (str, default '10000'):
        Number of samples.

    --nsamplesmatrix3 (str, default '3000'):
        Number of samples.

    --distancecorrection (str, default 'no'):
        Use distance correction.

    --storestreamlineslength (str, default 'no'):
        Store average length of the streamlines.

    --forcematrix1 (str, default 'no'):
        Whether to force matrix1 model calculation when storestreamlineslength
        is set to yes. This is not advised, as it can lead to erroneous path
        length calculations.

    --scriptsfolder (str):
        Location of the probtrackX GPU scripts.

    --loopcheck (flag):
        Generic parameter set by default (will be parameterized in the future).

    --forcedir (flag):
        Generic parameter set by default (will be parameterized in the future).

    --fibthresh (str, default '0.01'):
        Generic parameter set by default (will be parameterized in the future).

    --c (str, default '0.2'):
        Generic parameter set by default (will be parameterized in the future).

    --sampvox (str, default '2'):
        Generic parameter set by default (will be parameterized in the future).

    --randfib (str, default '1'):
        Generic parameter set by default (will be parameterized in the future).

    --S (str, default '2000'):
        Generic parameter set by default (will be parameterized in the future).

    --steplength (str, default '0.5'):
        Generic parameter set by default (will be parameterized in the future).

    --nogpu (flag, default 'no'):
        If set, this command will be processed using a CPU instead of a GPU.

    --postprocess (str, default 'yes'):
        Whether to post-process the tracked matrices into the dense
        connectomes:

        - 'yes' ... track and post-process. A matrix an earlier run tracked
          but did not post-process is only post-processed,
        - 'no' ... only track, and leave the post-processing for a later run,
        - 'only' ... only post-process the matrices an earlier run tracked.

        See the note on running the tracking and the post-processing as
        separate jobs below.

Output files:
    Dense Connectome CIFTI Results in MNI space for Matrix1 will be here::

       <sessionsfolder>/<session>/hcp/<session>/MNINonLinear/Results/Tractography/Conn1.dconn.nii.gz

    Dense Connectome CIFTI Results in MNI space for Matrix3 will be here::

       <sessionsfolder>/<session>/hcp/<session>/MNINonLinear/Results/Tractography/Conn3.dconn.nii.gz

Notes:
    Use:
        The function calls either of these based on the --omatrix1 and --omatrix3 flags::

            $HCPPIPEDIR_dMRITractFull/tractography_gpu_scripts/run_matrix1.sh
            $HCPPIPEDIR_dMRITractFull/tractography_gpu_scripts/run_matrix3.sh

    Note on waytotal normalization and log transformation of streamline counts:
        waytotal normalization is computed automatically as part of the run
        prior to any inter-session or group comparisons to account for
        individual differences in geometry and brain size. The function divides
        the dense connectome by the waytotal value, turning absolute streamline
        counts into relative proportions of the total streamline count in each
        session.

        Next, a log transformation is computed on the waytotal normalized data,
        which will yield stronger connectivity values for long-range
        projections. Log-transformation accounts for algorithmic distance bias
        in tract generation (path probabilities drop with distance as
        uncertainty is accumulated).

        See Donahue et al. (2016) The Journal of Neuroscience, 36(25):6758–6770.
        DOI: https://doi.org/10.1523/JNEUROSCI.0493-16.2016

        The outputs for these files will be in::

            <sessionsfolder>/<session>/hcp/<session>/MNINonLinear/Results/Tractography/<MatrixName>_waytotnorm.dconn.nii.gz
            <sessionsfolder>/<session>/hcp/<session>/MNINonLinear/Results/Tractography/<MatrixName>_waytotnorm_log.dconn.nii.gz

    Running the tracking and the post-processing as separate jobs:
        Only the tracking uses the GPU. The post-processing, which turns the
        tracked matrix into the dense connectomes with wb_command and
        compresses them, runs on the CPU and holds the GPU while it does. To
        free the GPU sooner, run the command with --postprocess='no' in a GPU
        job, and, once that job has finished, again with --postprocess='only'
        in a CPU job. A matrix is marked as tracked with
        ``Mat<N>_tracking.done`` in the Tractography folder once probtrackx
        has completed, and a run with --postprocess='yes' (the default) also
        uses it: after a failed post-processing it post-processes the matrix
        again without tracking it again.

    Apptainer (Singularity) and GPU support:
        If nogpu is not provided, this command will facilitate GPUs to speed
        up processing. Since the command uses CUDA binaries, an NVIDIA GPU
        is required. To give access to CUDA drivers to the system inside the
        Apptainer (Singularity) container, you need to use the --nv flag
        of the qunex_container script.

Examples:

    Example with a scheduler and GPU processing:

    ::

        qunex dwi_probtrackx_dense_gpu \\
            --studyfolder='<path_to_study_folder>' \\
            --sessions='<comma_separated_list_of_cases>' \\
            --scheduler='<name_of_scheduler_and_options>' \\
            --omatrix1='yes' \\
            --nsamplesmatrix1='10000' \\
            --overwrite='no'

    Example without GPU processing:

    ::

        qunex dwi_probtrackx_dense_gpu \\
            --studyfolder='<path_to_study_folder>' \\
            --sessions='<comma_separated_list_of_cases>' \\
            --scheduler='<name_of_scheduler_and_options>' \\
            --omatrix1='yes' \\
            --nsamplesmatrix1='10000' \\
            --overwrite='no' \\
            --nogpu='yes'

    Example with the tracking in a GPU job and the post-processing in a
    CPU job, run once the GPU job has finished:

    ::

        qunex dwi_probtrackx_dense_gpu \\
            --studyfolder='<path_to_study_folder>' \\
            --sessions='<comma_separated_list_of_cases>' \\
            --scheduler='<name_of_scheduler_and_gpu_options>' \\
            --omatrix3='yes' \\
            --postprocess='no'

        qunex dwi_probtrackx_dense_gpu \\
            --studyfolder='<path_to_study_folder>' \\
            --sessions='<comma_separated_list_of_cases>' \\
            --scheduler='<name_of_scheduler_and_cpu_options>' \\
            --omatrix3='yes' \\
            --postprocess='only'

EOF
    exit 0
}

# ------------------------------------------------------------------------------------------------------
# ----------------------------------- dwi_probtrackx_dense_gpu CODE ------------------------------------
# ------------------------------------------------------------------------------------------------------


# ------------------------------------------------------------------------------
# -- Check for help
# ------------------------------------------------------------------------------

if [[ $1 == "" ]] || [[ $1 == "--help" ]] || [[ $1 == "-help" ]] || [[ $1 == "--usage" ]] || [[ $1 == "-usage" ]]; then
    usage
fi

# -- Get the command line options for this script
get_options() {
    # -- Set general options functions
    opts_GetOpt() {
    sopt="$1"
    shift 1
    for fn in "$@" ; do
        if [[ `echo $fn | grep -- "^${sopt}=" | wc -w` -gt 0 ]]; then
            echo $fn | sed "s/^${sopt}=//"
            return 0
        fi
    done
    }

    # -- Initialize global output variables
    unset StudyFolder
    unset SessionsFolder
    unset Session
    unset Overwrite
    unset ScriptsFolder
    unset NSamplesMatrixOne
    unset NSamplesMatrixThree
    unset MatrixOne
    unset MatrixThree
    unset minimumfilesize
    unset distance_correction
    unset store_streamlines_length
    unset force_matrix1
    unset nogpu
    unset DiffusionFolder
    unset PostProcess

    # -- Parse arguments
    StudyFolder=`opts_GetOpt "--studyfolder" $@`
    SessionsFolder=`opts_GetOpt "--sessionsfolder" $@`
    CASE=`opts_GetOpt "--session" "$@" | sed 's/,/ /g;s/|/ /g'`
    # the documented spelling, and the one qunex passes; --session is what the
    # shell front end passed and is kept
    if [ -z "$CASE" ]; then CASE=`opts_GetOpt "--sessions" "$@" | sed 's/,/ /g;s/|/ /g'`; fi
    Overwrite=`opts_GetOpt "--overwrite" $@`
    ScriptsFolder=`opts_GetOpt "--scriptsfolder" $@`
    MatrixOne=`opts_GetOpt "--omatrix1" $@`
    MatrixThree=`opts_GetOpt "--omatrix3" $@`
    NSamplesMatrixOne=`opts_GetOpt "--nsamplesmatrix1" $@`
    NSamplesMatrixThree=`opts_GetOpt "--nsamplesmatrix3" $@`
    distance_correction=`opts_GetOpt "--distancecorrection" $@`
    store_streamlines_length=`opts_GetOpt "--storestreamlineslength" $@`
    force_matrix1=`opts_GetOpt "--forcematrix1" $@`
    nogpu=`opts_GetOpt "--nogpu" $@`
    # --nogpu is a flag, and given without a value it asks for the cpu
    for fn in "$@"; do
        if [[ "$fn" == "--nogpu" ]]; then nogpu="yes"; fi
    done
    # --nogpu='true' asks for the cpu as well
    if [[ "${nogpu,,}" == "true" ]] || [[ "${nogpu,,}" == "yes" ]]; then nogpu="yes"; fi
    DiffusionFolder=`opts_GetOpt "--diffusion_folder" $@`
    PostProcess=`opts_GetOpt "--postprocess" $@`

    # the sessions are in the sessions folder of the study, unless
    # --sessionsfolder names another one
    if [[ -z ${SessionsFolder} ]] && [[ -n ${StudyFolder} ]]; then
        SessionsFolder="${StudyFolder}/sessions"
    fi

    if [[ -z ${SessionsFolder} ]]; then
        echo "ERROR: Neither --studyfolder nor --sessionsfolder specified"
        echo ""
        exit 1
    fi
    if [[ -z ${CASE} ]]; then
        echo "ERROR: <sessions> not specified"
        echo ""
        exit 1
    fi

    # -- Check if Matrix 1 or 3 flag set
    if [[ -z "$MatrixOne" ]]  && [[ -z "$MatrixThree" ]]; then
        echo "WARNING: Matrix option missing, setting both omatrix1 and omatrix3 to yes!"
        MatrixOne="yes"
        MatrixThree="yes"
    fi
    if [ -z "$MatrixOne" ]; then MatrixOne="no"; fi
    if [ -z "$MatrixThree" ]; then MatrixThree="no"; fi
    if [[ -z "$NSamplesMatrixOne" ]]; then NSamplesMatrixOne=10000; fi
    if [[ -z "$NSamplesMatrixThree" ]]; then NSamplesMatrixThree=3000; fi
    if [[ "$MatrixOne" == "yes" ]] && [[ "$MatrixThree" == "yes" ]]; then
        MNumber="1 3"
    elif [[ "$MatrixOne" == "yes" ]]; then
        MNumber="1"
    elif [[ "$MatrixThree" == "yes" ]]; then
        MNumber="3"
    fi

    # -- post-processing: yes, no or only
    PostProcess="${PostProcess,,}"
    if [[ -z ${PostProcess} ]]; then PostProcess="yes"; fi
    if [[ ${PostProcess} != "yes" ]] && [[ ${PostProcess} != "no" ]] && [[ ${PostProcess} != "only" ]]; then
        echo "ERROR: --postprocess has to be yes, no or only, not '${PostProcess}'"
        echo ""
        exit 1
    fi

    # -- Optional parameters
    if [[ -z ${ScriptsFolder} ]]; then ScriptsFolder="${HCPPIPEDIR_dMRITractFull}/tractography_gpu_scripts"; fi

    # run_matrix*.sh reads its arguments by position, so an empty nogpu would
    # hand it the diffusion folder in the place of nogpu
    if [[ -z ${nogpu} ]]; then nogpu="no"; fi

    # minimumfilesize
    minimumfilesize="100000000"

    # the study folder, when not given, is the folder the sessions folder is
    # in; found in a subshell, so that the working directory does not change
    StudyFolder="${StudyFolder:-$(cd "${SessionsFolder}/.." 2> /dev/null && pwd)}"

    # -- distance correction flag
    if [ "$distance_correction" == "yes" ] || [ "$distance_correction" == "YES" ]; then
        distance_correction="yes"
    else
        distance_correction="no"
    fi

    # -- store streamlines length flag
    if [ "$store_streamlines_length" == "yes" ] || [ "$store_streamlines_length" == "YES" ]; then
        store_streamlines_length="yes"
    else
        store_streamlines_length="no"
    fi

    # -- force matrix1 flag
    if [ "$force_matrix1" == "yes" ] || [ "$force_matrix1" == "YES" ]; then
        force_matrix1="yes"
    else
        force_matrix1="no"
    fi

    # if store_streamlines_length is set to yes and MatrixOne is set to yes error out unless force_matrix1 is set to yes
    if [[ "$store_streamlines_length" == "yes" ]] && [[ "$MatrixOne" == "yes" ]] && [[ "$force_matrix1" == "no" ]]; then
        echo ""
        echo "ERROR: storestreamlineslength is set to yes and matrix1 model is enabled."
        echo "ERROR: Matrix1 symmetrisation step can lead to bimodal distributions in path lengths (in cases where tractography can track from A->B, but not from B->A), which after averaging can lead to small path length values between cortical regions (i.e. smaller than the respective Euclidean distance). It is advised to use the matrix3 model for calculating path lenghts. If you want to run this nevertheless, you need to set the forcematrix1 parameter to yes."
        exit 1
    elif [[ "$store_streamlines_length" == "yes" ]] && [[ "$MatrixOne" == "yes" ]] && [[ "$force_matrix1" == "yes" ]]; then
        echo ""
        echo "WARNING: storestreamlineslength is set to yes, matrix1 model is enabled and forcematrix1 is set to yes."
        echo "WARNING: Matrix1 symmetrisation step can lead to bimodal distributions in path lengths (in cases where tractography can track from A->B, but not from B->A), which after averaging can lead to small path length values between cortical regions (i.e. smaller than the respective Euclidean distance). It is advised to use the matrix3 model for calculating path lenghts. Be carefule when using path lenghts obtained by the matrix1 model here!"
    fi

    scriptName=$(basename ${0})
    # -- Report options
    echo ""
    echo ""
    echo "-- ${scriptName}: Specified Command-Line Options - Start --"
    echo "   Study Folder: ${StudyFolder}"
    echo "   Sessions Folder: ${SessionsFolder}"
    echo "   Session: ${CASE}"
    echo "   Diffusion Folder: ${DiffusionFolder}"
    echo "   probtrackX GPU scripts Folder: ${ScriptsFolder}"
    echo "   Compute Matrix1: ${MatrixOne}"
    echo "   Compute Matrix3: ${MatrixThree}"
    echo "   Number of samples for Matrix1: ${NSamplesMatrixOne}"
    echo "   Number of samples for Matrix3: ${NSamplesMatrixThree}"
    echo "   Distance correction: ${distance_correction}"
    echo "   Store streamlines length: ${store_streamlines_length}"
    echo "   Force Matrix1: ${force_matrix1}"
    echo "   Overwrite prior run: ${Overwrite}"
    echo "   No GPU: ${nogpu}"
    echo "   Post-processing: ${PostProcess}"
    echo "-- ${scriptName}: Specified Command-Line Options - End --"
    echo ""
    echo "------------------------- Start of work --------------------------------"
    echo ""
}

# -- a matrix counts as complete only if its dconn exists and has the expected size
dconn_complete() {
    local dconn="${OutFolder}/Conn${1}.dconn.nii.gz"
    local actualfilesize
    if [[ ! -f ${dconn} ]]; then return 1; fi
    actualfilesize=`wc -c < "${dconn}" 2> /dev/null`
    [[ ${actualfilesize:-0} -ge ${minimumfilesize} ]]
}

# -- a matrix is tracked once run_matrix<N>.sh has marked it; the
#    post-processing compresses it once it has converted it
tracking_complete() {
    [[ -f ${OutFolder}/Mat${1}_tracking.done ]] \
        && { [[ -f ${OutFolder}/fdt_matrix${1}.dot ]] || [[ -f ${OutFolder}/fdt_matrix${1}.dot.gz ]]; }
}

# -- tracks a matrix, and post-processes it unless --postprocess is no
track_matrix() {
    local MNum=$1
    local NSamples=$2
    local status
    local matrix_command=("${ScriptsFolder}/run_matrix${MNum}.sh" "${SessionsFolder}" "${CASE}" "${NSamples}"
        "${distance_correction}" "${store_streamlines_length}" "${nogpu}" "${DiffusionFolder}" "${PostProcess}")

    echo ""
    echo "ProbtrackX Matrix ${MNum} solution and dense connectome incomplete for $CASE. Starting run with $NSamples samples..."
    echo ""
    echo "Running the following probtrackX GPU command: "
    echo ""
    echo "---------------------------"
    echo ""
    echo "  $(printf ' %q' "${matrix_command[@]}")"
    echo ""
    echo "---------------------------"

    "${matrix_command[@]}"
    status=$?
    if [[ ${status} -ne 0 ]]; then
        echo ""
        echo "ERROR: run_matrix${MNum}.sh exited with code ${status} for $CASE."
        echo ""
    fi
    return ${status}
}

# -- post-processes a matrix an earlier run tracked, without tracking it again;
#    whether it worked is judged by the dconn it writes
post_process_matrix() {
    local MNum=$1
    local matrix
    local post_command=("${ScriptsFolder}/post_proc_matrix${MNum}.sh" "${SessionsFolder}" "${CASE}"
        "${QUNEXLIBRARYETC}/diffusion_tractography_dense/templates" "Conn${MNum}.dconn.nii")

    echo ""
    echo "ProbtrackX Matrix ${MNum} was tracked for $CASE, running its post-processing only:"
    echo ""

    # -- a matrix post-processed before was compressed, and is converted again
    #    from the uncompressed one, the streamline lengths too
    for matrix in fdt_matrix${MNum} fdt_matrix${MNum}_lengths; do
        if [[ ! -f ${OutFolder}/${matrix}.dot ]] && [[ -f ${OutFolder}/${matrix}.dot.gz ]]; then
            echo "  Decompressing ${OutFolder}/${matrix}.dot.gz"
            gzip -d -f "${OutFolder}/${matrix}.dot.gz" || return 1
        fi
    done
    echo "  $(printf ' %q' "${post_command[@]}")"
    echo ""

    bash "${post_command[@]}"
}

######################################### DO WORK ##########################################

main() {
    get_options "$@"

    # -------------------------------
    # -- Do work for Matrix 1 or 3 --
    # -------------------------------

    # completion check, matrices that did not complete
    FAILEDMATRICES=""

    # output folder
    OutFolder="${SessionsFolder}/${CASE}/hcp/${CASE}/MNINonLinear/Results/Tractography";

    # -- Generate the results and log folders
    mkdir ${OutFolder}  &> /dev/null

    # -- Echo probtrackX log
    echo ""
    echo "   --- probtrackX GPU for session $CASE..."
    echo ""

    for MNum in $MNumber; do
        if [[ "$MNum" == "1" ]]; then NSamples="${NSamplesMatrixOne}"; fi
        if [[ "$MNum" == "3" ]]; then NSamples="${NSamplesMatrixThree}"; fi

        # -- Check of overwrite flag was set, a post-processing only run keeps
        #    the tracking it is to post-process
        if [[ "$Overwrite" == "yes" ]]; then
            echo ""
            echo " --- Removing existing Probtrackxgpu Matrix${MNum} dense run for $CASE..."
            echo ""
            rm -f ${OutFolder}/Conn${MNum}.dconn.nii.gz &> /dev/null
            if [[ "$PostProcess" != "only" ]]; then
                rm -f ${OutFolder}/Mat${MNum}_tracking.done &> /dev/null
            fi
        fi

        # -- Check for Matrix completion
        echo ""
        echo "Checking if ProbtrackX Matrix ${MNum} and dense connectome was completed on $CASE..."
        echo ""

        MatrixComplete="no"
        if dconn_complete ${MNum}; then
            MatrixComplete="yes"
            echo ""
            echo "DONE -- ProbtrackX Matrix ${MNum} solution and dense connectome was completed for ${CASE}"
            echo "To re-run set overwrite flag to 'yes'"
            echo ""
            echo "--------------------------------------------------------------"
            echo ""
        else
            # -- a dconn below the expected size is a truncated prior run, do not keep it
            if [[ -f ${OutFolder}/Conn${MNum}.dconn.nii.gz ]]; then
                echo ""
                echo "WARNING: ${OutFolder}/Conn${MNum}.dconn.nii.gz is smaller than the expected ${minimumfilesize} bytes,"
                echo "WARNING: treating the prior Matrix ${MNum} run as incomplete and removing it..."
                echo ""
                rm -f ${OutFolder}/Conn${MNum}.dconn.nii.gz &> /dev/null
            fi

            if tracking_complete ${MNum}; then
                # -- a tracked matrix is not tracked again
                if [[ "$PostProcess" == "no" ]]; then
                    echo ""
                    echo "ProbtrackX Matrix ${MNum} was already tracked for $CASE, post-process it with --postprocess='only'."
                    echo ""
                    MatrixComplete="yes"
                else
                    post_process_matrix ${MNum}
                    if dconn_complete ${MNum}; then MatrixComplete="yes"; fi
                fi
            elif [[ "$PostProcess" == "only" ]]; then
                echo ""
                echo "ERROR: ProbtrackX Matrix ${MNum} has not been tracked for $CASE, there is nothing to post-process."
                echo "ERROR: Track it with --postprocess='no' or 'yes' first."
                echo ""
            elif track_matrix ${MNum} ${NSamples}; then
                # -- the run has to have written a full dconn, or with
                #    --postprocess='no' the tracked matrix
                if dconn_complete ${MNum}; then
                    MatrixComplete="yes"
                elif [[ "$PostProcess" == "no" ]] && tracking_complete ${MNum}; then
                    MatrixComplete="yes"
                fi
            fi
        fi

        # completion check for this matrix
        if [[ "$MatrixComplete" == "yes" ]]; then
            # print success for this matrix
            echo "dwi_probtrackx_dense_gpu Matrix ${MNum} for $CASE completed successfully!"
        else
            # print error for this matrix and remember it, a later matrix must not mask it
            echo "ERROR: dwi_probtrackx_dense_gpu Matrix ${MNum} for $CASE failed!"
            FAILEDMATRICES="${FAILEDMATRICES} ${MNum}"
        fi
    done

    # final completion check, every requested matrix has to have completed
    if [[ -z "${FAILEDMATRICES}" ]]; then
        echo ""
        echo "------------------------- Successful completion of work --------------------------------"
        echo ""
        exit 0
    else
        echo ""
        echo "ERROR: dwi_probtrackx_dense_gpu did not complete successfully for $CASE, failed matrices:${FAILEDMATRICES}"
        echo ""
        exit 1
    fi
}

# ---------------------------------------------------------
# -- Invoke the main function to get things started -------
# ---------------------------------------------------------

main $@
