import getpass
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import nibabel as nib
import numpy as np
import pytest

import qx_utilities.general.exceptions as ge
from qx_utilities.general import matlab as gm
from qx_utilities.general import palm
from qx_utilities.general.palm import run_palm

from .utils import get_test_data_path

# run_palm runs PALM in Octave or MATLAB, shells out to wb_command and reads the
# HCP templates under QUNEXPATH, none of which exist outside a QuNex install, so
# skip rather than fail there (this is what keeps the test out of the way on a CI
# runner)
_missing = [
    name
    for name in (gm.mcommand.split()[0], "wb_command")
    if shutil.which(name) is None
]
_missing += [name for name in ("QUNEXPATH", "PALMDIR") if name not in os.environ]

requires_palm = pytest.mark.skipif(
    bool(_missing),
    reason=f"run_palm needs {', '.join(_missing)}",
)


@requires_palm
def test_run_palm():
    """Test run_palm"""

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    temp_dir = os.path.join(tempfile.gettempdir(), f'fc_tests_{getpass.getuser()}', timestamp)

    run_palm(
        image=get_test_data_path("gbc_diff.dscalar.nii"),
        design="name:zero",
        palm_args="n:5|C:3.1|zstat",
        root=f"{temp_dir}/C/gbc_diff",
        cleanup="No"
    )

    assert os.path.exists(os.path.join(temp_dir, "C", "gbc_diff_R_elapsed.csv"))
    assert os.path.exists(os.path.join(temp_dir, "C", "gbc_diff_volume_elapsed.csv"))
    assert os.path.exists(os.path.join(temp_dir, "C", "gbc_diff_L_elapsed.csv"))

    run_palm(
        image=get_test_data_path("gbc_diff.dscalar.nii"),
        design="name:zero",
        palm_args="n:5|zstat",
        root=f"{temp_dir}/gbc_diff",
        cleanup="No"
    )

    assert os.path.exists(os.path.join(temp_dir, "gbc_diff_elapsed.csv"))


@pytest.fixture
def palm_calls(monkeypatch, tmp_path):
    """
    Record the calls to PALM instead of making them, in an empty folder: the
    command, and the arguments PALM is given in it.
    """
    calls = []

    def call(command):
        arguments = _palm_arguments(command)
        # the files are removed at the end, so note now which extensions the mask has
        mask = arguments[arguments.index("-m") + 1]
        codes = [int(e.get_code()) for e in _extensions(nib.load(mask))]
        calls.append(
            {"command": command, "arguments": arguments, "mask": mask, "codes": codes}
        )
        return 0

    monkeypatch.setattr(palm.subprocess, "call", call)
    monkeypatch.setattr(gm, "mcommand", OCTAVE)
    monkeypatch.setenv("QUNEXPATH", str(tmp_path))
    monkeypatch.setenv("PALMDIR", str(_palm_folder(tmp_path)))
    monkeypatch.chdir(tmp_path)
    return calls


# QUNEXMCOMMAND as env/qunex_environment.sh sets it, with USEOCTAVE and without
OCTAVE = "octave -q --eval"
MATLAB = "matlab -nodisplay -nosplash -r"


def _palm_folder(tmp_path):
    """A PALM that writes the arguments it is given, and fails when one is `-fail`."""
    folder = tmp_path / "palm's folder"
    folder.mkdir()
    (folder / "palm.m").write_text(
        "function palm(varargin)\n"
        "fprintf('[%s]\\n', varargin{:});\n"
        "if any(strcmp(varargin, '-fail')), error('PALM went wrong'); end\n"
    )
    (folder / "palm_error.m").write_text(
        "function palm_error(ME)\nfprintf('%s\\n', ME.message);\n"
    )
    return folder


def _palm_arguments(command):
    """The arguments in the call to PALM, the last word of the command."""
    call = re.search(r"try, palm\((.*)\); catch ME, ", command[-1]).group(1)
    return [e.replace("''", "'") for e in re.findall(r"'((?:[^']|'')*)'", call)]


def _extensions(image):
    header = image.nifti_header if isinstance(image, nib.Cifti2Image) else image.header
    return header.extensions


def _cifti(path, data, qunex_metadata=False):
    """Save a dense scalar image, with the metadata block QuNex adds if asked."""
    brain = nib.cifti2.BrainModelAxis.from_mask(np.ones(data.shape[1]), "CortexLeft")
    maps = nib.cifti2.ScalarAxis([f"map {n}" for n in range(len(data))])
    image = nib.Cifti2Image(data.astype(np.float32), (maps, brain))
    if qunex_metadata:
        block = nib.nifti1.Nifti1Extension(64, b"QuNex metadata")
        image.nifti_header.extensions.append(block)
    nib.save(image, path)


def _volume(path, data):
    nib.save(nib.Nifti1Image(data.astype(np.float32), np.eye(4)), path)


def test_cifti_mask_is_passed_without_qunex_metadata(palm_calls):
    """PALM fails to read a cifti file with any extension but the cifti one."""
    mask = np.array([[1, 0, 1, 0, 1]])
    _cifti("image.dscalar.nii", np.ones((4, 5)), qunex_metadata=True)
    _cifti("mask.dscalar.nii", mask, qunex_metadata=True)

    run_palm("image.dscalar.nii", mask="mask.dscalar.nii", root="out", cleanup="no")

    assert [call["codes"] for call in palm_calls] == [[32]]
    assert np.array_equal(nib.load(palm_calls[0]["mask"]).get_fdata(), mask)
    # the mask of the user is left as it was
    assert len(_extensions(nib.load("mask.dscalar.nii"))) == 2


def test_overwrite_keeps_the_input(palm_calls):
    """An image and a mask that start with the root are not earlier results."""
    _volume("f_1.nii.gz", np.ones((2, 2, 2, 4)))
    _volume("f_1_mask.nii.gz", np.ones((2, 2, 2)))
    _volume("f_1_volume_vox_tstat_c1.nii", np.ones((2, 2, 2)))

    run_palm("f_1.nii.gz", mask="f_1_mask.nii.gz", root="f_1", overwrite="yes")

    assert len(palm_calls) == 1
    assert os.path.exists("f_1.nii.gz") and os.path.exists("f_1_mask.nii.gz")
    assert not os.path.exists("f_1_volume_vox_tstat_c1.nii")


def test_volume_input_takes_the_3d_tfce_settings(palm_calls):
    _volume("image.nii.gz", np.ones((2, 2, 2, 4)))
    _volume("mask.nii.gz", np.ones((2, 2, 2)))

    run_palm(
        "image.nii.gz", mask="mask.nii.gz", root="out", palm_args="T|T3DHEC:4:1:6"
    )

    # each an argument of its own: PALM is called as a function, and does not
    # know an option given as one text with its value
    assert palm_calls[0]["arguments"][-6:] == [
        "-tfce_H", "4", "-tfce_E", "1", "-tfce_C", "6"
    ]


def test_unknown_image_format_is_reported(palm_calls):
    _volume("image.nii", np.ones((2, 2, 2, 4)))

    with pytest.raises(ge.CommandFailed) as error:
        run_palm("image.nii", root="out")

    assert "Unsuported file format" in error.value.report
    assert not palm_calls


@pytest.fixture
def split_palm(palm_calls, monkeypatch):
    """
    Stand-ins for PALM and wb_command on an image that is split: PALM leaves the
    files in `results`, named without the root `out`, and a combined image holds
    the files it is made of.
    """
    split = {"calls": [], "results": []}

    def parallel(jobs, cores=None):
        split["calls"] += jobs
        for name in split["results"]:
            Path("out" + name).write_text(name)
        return [{"name": job["name"], "exit": 0, "log": job["sout"]} for job in jobs]

    def call(command):
        if command[1] == "-cifti-create-dense-scalar":
            options = ("-volume", "-left-metric", "-right-metric")
            used = [command[command.index(e) + 1] for e in options if e in command]
            Path(command[2]).write_text(" ".join(Path(e).read_text() for e in used))
        return 0

    monkeypatch.setattr(palm.gc, "run_external_parallel", parallel)
    monkeypatch.setattr(palm.subprocess, "call", call)
    _cifti("image.dscalar.nii", np.ones((4, 5)))
    return split


def _parts(volume, surface, volume_extension=".nii"):
    """The three files PALM writes for a result of a split image."""
    return [f"_volume{volume}{volume_extension}", f"_L{surface}.gii", f"_R{surface}.gii"]


def _combined():
    return {path.name: path.read_text().split() for path in Path().glob("out_*.dscalar.nii")}


def test_split_cifti_input_takes_the_tfce_settings(split_palm):
    """The volume takes the 3D settings and the surfaces the 2D ones."""
    split_palm["results"] = _parts("_vox_tstat", "_dpv_tstat")

    run_palm("image.dscalar.nii", root="out", palm_args="T|T2DHEC:2:1:26|T3DHEC:4:1:6")

    tails = {call["name"]: _palm_arguments(call["args"])[-6:] for call in split_palm["calls"]}
    surface = ["-tfce_H", "2", "-tfce_E", "1", "-tfce_C", "26"]
    assert tails == {
        "PALM Volume": ["-tfce_H", "4", "-tfce_E", "1", "-tfce_C", "6"],
        "PALM Left Surface": surface,
        "PALM Right Surface": surface,
    }


@pytest.mark.parametrize("extension", [".nii", ".nii.gz"])
def test_split_results_are_combined(split_palm, extension):
    """
    PALM writes a volume as .nii.gz when it reads it without its NIfTI class,
    and run_palm ended with an IndexError.
    """
    names = {
        "out_reg_ztstat_C1": ("_vox_ztstat_c1", "_dpv_ztstat_c1"),
        "out_reg_ztstat_fwep_C1": ("_vox_ztstat_fwep_c1", "_dpv_ztstat_fwep_c1"),
        "out_tfce_ztstat_uncp_C10": ("_tfce_ztstat_uncp_c10", "_tfce_ztstat_uncp_c10"),
    }
    parts = {name: _parts(*files, extension) for name, files in names.items()}
    split_palm["results"] = [file for files in parts.values() for file in files]

    run_palm("image.dscalar.nii", root="out", palm_args="T")

    assert _combined() == {f"{name}.dscalar.nii": files for name, files in parts.items()}
    # and the parts are removed
    assert not [path for path in Path().iterdir() if path.suffix in (".gii", ".gz")]


def test_every_split_result_has_an_image_of_its_own(split_palm):
    """
    `_uncp*` took in the parametric `_uncparap` too, which replaced the p values
    of the permutations, and with one contrast the second image replaced the first.
    """
    tails = {
        "out_reg_tstat_uncp_C1": "_tstat_uncp_c1",
        "out_reg_tstat_uncparap_C1": "_tstat_uncparap_c1",
        "out_reg_tstat_fdrp_C1": "_tstat_fdrp_c1",
        "out_reg_tstat_fdrparap_C1": "_tstat_fdrparap_c1",
        "out_reg_fstat_M1_C0": "_fstat_m1",
        "out_reg_fstat_M2_C0": "_fstat_m2",
        "out_reg_vstat_M2_C3": "_vstat_m2_d1_c3",
        "out_reg_gstat_C1": "_gstat_c1",
        "out_reg_gstat_C1_perm000002": "_gstat_c1_perm000002",
    }
    parts = {name: _parts("_vox" + tail, "_dpv" + tail) for name, tail in tails.items()}
    split_palm["results"] = [file for files in parts.values() for file in files]

    run_palm("image.dscalar.nii", root="out", palm_args="T")

    assert _combined() == {f"{name}.dscalar.nii": files for name, files in parts.items()}


def test_surface_results_need_no_volume(split_palm):
    files = _parts("", "_clustere_tstat_fwep_c1")[1:]
    split_palm["results"] = files

    run_palm("image.dscalar.nii", root="out", palm_args="C:3.1", surface="yes")

    assert _combined() == {"out_clustere_tstat_fwep_C1.dscalar.nii": files}


@pytest.mark.parametrize(
    "results, error",
    [
        ([], "No PALM results"),
        (_parts("_vox_tstat", "_dpv_tstat")[1:], "PALM results incomplete"),
    ],
)
def test_missing_split_results_name_the_logs(split_palm, results, error):
    complete = _parts("_tfce_tstat", "_tfce_tstat") if results else []
    split_palm["results"] = results + complete

    with pytest.raises(ge.CommandFailed) as raised:
        run_palm("image.dscalar.nii", root="out", palm_args="T")

    report = raised.value.report
    assert report[0] == error
    assert ("- out_reg_tstat_C0.dscalar.nii: no result for volume" in report) == bool(results)
    assert {f"- out_{e}.log" for e in ("volume", "left_surface", "right_surface")} < set(report)
    # nothing is combined or removed, what PALM wrote can be looked at
    assert _combined() == {}
    assert all(Path("out" + name).exists() for name in split_palm["results"])


def test_palm_args_are_words(palm_calls):
    """PALM's launcher dropped an empty argument and split one at its spaces."""
    _volume("image.nii.gz", np.ones((2, 2, 2, 4)))
    _volume("mask.nii.gz", np.ones((2, 2, 2)))

    run_palm(
        "image.nii.gz", mask="mask.nii.gz", root="out",
        palm_args="n: 500|zstat:remove|accel tail|fdr:|",
    )

    arguments = palm_calls[0]["arguments"]
    assert arguments[4:-2] == ["-n", "500", "-accel", "tail", "-fdr"]


# ==============================================================================
#                                                the runtime, Octave or MATLAB


@pytest.mark.parametrize(
    "mcommand, runtime",
    [
        (OCTAVE, ["octave", "-q", "--eval"]),
        (MATLAB, ["matlab", "-singleCompThread", "-nodisplay", "-nosplash", "-r"]),
    ],
)
def test_palm_runs_in_the_runtime_of_qunex(palm_calls, monkeypatch, mcommand, runtime):
    """PALM's own launcher takes it from a setting inside the file instead."""
    monkeypatch.setattr(gm, "mcommand", mcommand)
    _volume("image.nii.gz", np.ones((2, 2, 2, 4)))
    _volume("mask.nii.gz", np.ones((2, 2, 2)))

    run_palm("image.nii.gz", mask="mask.nii.gz", root="out")

    assert palm_calls[0]["command"][:-1] == runtime


def test_palm_that_is_not_there_is_reported(palm_calls, monkeypatch, tmp_path):
    _volume("image.nii.gz", np.ones((2, 2, 2, 4)))
    _volume("out_earlier.nii.gz", np.ones((2, 2, 2)))

    for palmdir in (None, str(tmp_path)):
        if palmdir is None:
            monkeypatch.delenv("PALMDIR")
        else:
            monkeypatch.setenv("PALMDIR", palmdir)
        with pytest.raises(ge.CommandError) as error:
            run_palm("image.nii.gz", root="out", overwrite="yes")
        assert "PALM not found." in error.value.report

    # found out before the results of an earlier run are removed
    assert os.path.exists("out_earlier.nii.gz")


@pytest.mark.skipif(shutil.which("octave") is None, reason="needs octave")
def test_octave_hands_the_arguments_on_and_fails_with_palm(monkeypatch, tmp_path):
    monkeypatch.setattr(gm, "mcommand", OCTAVE)
    monkeypatch.setenv("PALMDIR", str(_palm_folder(tmp_path)))
    arguments = ["-i", "it's a file.nii", "-n", "100", "-o", 'a "b" $HOME %s\\n']

    done = subprocess.run(
        palm._palm_command(arguments), capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == "".join(f"[{e}]\n" for e in arguments)

    failed = subprocess.run(
        palm._palm_command(["-fail"]), capture_output=True, text=True
    )
    assert failed.returncode == 1
    assert "PALM went wrong" in failed.stdout
