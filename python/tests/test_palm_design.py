# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""The files ``create_ws_palm_design`` writes, for each number of factors."""

from math import prod

import numpy as np
import pytest

import qx_utilities.general.exceptions as ge
from qx_utilities.general.palm import create_ws_palm_design

SUBJECTS = 3


def _read(root, name):
    return np.loadtxt(f"{root}_{name}.csv", delimiter=",", ndmin=2)


@pytest.mark.parametrize("factors", [[3], [3, 2], [2, 3, 4], [2, 3, 2, 4], [2, 2, 2, 2]])
def test_the_design_models_every_effect_once(factors, tmp_path):
    """
    With four factors the F1*F3*F4 interaction was not there, and F1*F2*F3*F4
    was made from the third factor twice.
    """
    root = str(tmp_path / "ws")
    create_ws_palm_design(",".join(str(e) for e in factors), SUBJECTS, root)

    levels = prod(factors)
    effects = levels - 1
    design = _read(root, "d")
    assert design.shape == (levels * SUBJECTS, effects + SUBJECTS)
    assert np.linalg.matrix_rank(design) == effects + SUBJECTS
    # each of the effects sums to zero over the levels of a subject
    assert not design[:levels, :effects].sum(axis=0).any()

    assert np.array_equal(_read(root, "t"), np.eye(effects, effects + SUBJECTS))

    # one F test for each main effect and interaction, with its own t contrasts
    f = _read(root, "f")
    assert f.shape == (2 ** len(factors) - 1, effects)
    assert (f.sum(axis=0) == 1).all()

    assert _read(root, "eb")[:, 0].tolist() == [s + 1 for s in range(SUBJECTS) for _ in range(levels)]


def test_the_f_tests_of_four_factors_cover_the_columns_of_their_effect(tmp_path):
    root = str(tmp_path / "ws")
    create_ws_palm_design("2,3,4,5", 1, root)

    # F1 to F4, the pairs, the triplets in the order of the help, and all four
    assert _read(root, "f").sum(axis=1).tolist() == [
        1, 2, 3, 4, 2, 3, 4, 6, 8, 12, 6, 8, 12, 24, 24,
    ]  # fmt: skip


def test_more_than_four_factors_are_refused_before_a_file_is_written(tmp_path):
    with pytest.raises(ge.CommandError, match="create_ws_palm_design"):
        create_ws_palm_design("2,2,2,2,2", 1, str(tmp_path / "ws"))
    assert not list(tmp_path.iterdir())
