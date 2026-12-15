import getpass
import os
import shutil
import tempfile
from datetime import datetime

import nibabel as nib
import numpy as np
import pytest

import qx_utilities.general.exceptions as ge
from qx_utilities.general import palm
from qx_utilities.general.palm import run_palm

from .utils import get_test_data_path

# run_palm shells out to palm and wb_command and reads the HCP templates under
# QUNEXPATH, none of which exist outside a QuNex install, so skip rather than
# fail there (this is what keeps the test out of the way on a CI runner)
_missing = [
    name
    for name in ("palm", "wb_command")
    if shutil.which(name) is None
]
if "QUNEXPATH" not in os.environ:
    _missing.append("QUNEXPATH")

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
    """Record the calls to PALM instead of making them, in an empty folder."""
    calls = []

    def call(command):
        # the files are removed at the end, so note now which extensions the mask has
        mask = command[command.index("-m") + 1]
        codes = [int(e.get_code()) for e in _extensions(nib.load(mask))]
        calls.append({"command": command, "mask": mask, "codes": codes})
        return 0

    monkeypatch.setattr(palm.subprocess, "call", call)
    monkeypatch.setenv("QUNEXPATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return calls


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

    command = " ".join(palm_calls[0]["command"])
    assert command.endswith("-tfce_H 4 -tfce_E 1 -tfce_C 6")


def test_unknown_image_format_is_reported(palm_calls):
    _volume("image.nii", np.ones((2, 2, 2, 4)))

    with pytest.raises(ge.CommandFailed) as error:
        run_palm("image.nii", root="out")

    assert "Unsuported file format" in error.value.report
    assert not palm_calls
