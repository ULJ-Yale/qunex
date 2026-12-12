#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
The statistics of fsl_whim_glm: the design and the contrasts built from the
sessions, the user's own files, what is refused, and the t maps.
"""

import numpy as np
import pytest

import qx_utilities.processing.whim_design as wd


def _sessions(groups, **fields):
    """Session records with the given groups and covariates, ids S1, S2, ..."""
    return [
        {"id": f"S{i + 1}", "group": group, **{k: str(v[i]) for k, v in fields.items()}}
        for i, group in enumerate(groups)
    ]


def _problems(*args):
    with pytest.raises(wd.DesignError) as raised:
        wd.build_design(*args)
    return " | ".join(raised.value.problems)


TWO_GROUPS = _sessions("aabbb", age=[20, 30, 40, 60, 50])


def test_two_groups_and_a_covariate():
    design = wd.build_design(TWO_GROUPS, ["age"], [])

    assert design.matrix.tolist() == [
        [1, 0, -20], [1, 0, -10], [0, 1, 0], [0, 1, 20], [0, 1, 10],
    ]
    assert dict(zip(design.names, design.contrasts.tolist())) == {
        "a>b": [1, -1, 0],
        "b>a": [-1, 1, 0],
    }


def test_records_of_a_list_file_hold_lists():
    listed = [{**e, "group": [e["group"]], "age": [e["age"]]} for e in TWO_GROUPS]

    built, expected = (wd.build_design(e, ["age"], []) for e in (listed, TWO_GROUPS))

    assert np.array_equal(built.matrix, expected.matrix)


def test_three_groups_are_compared_in_pairs_both_ways():
    names = wd.build_design(_sessions("aabbcc"), [], []).names

    assert sorted(names) == ["a>b", "a>c", "b>a", "b>c", "c>a", "c>b"]


def test_sessions_without_groups_are_one_group_related_to_the_covariates():
    sessions = _sessions([None] * 4, age=[1, 2, 3, 6])

    design = wd.build_design(sessions, ["age"], [])

    assert design.matrix.tolist() == [[1, -2], [1, -1], [1, 0], [1, 3]]
    assert dict(zip(design.names, design.contrasts.tolist())) == {"age": [0, 1], "-age": [0, -1]}


def test_contrasts_by_name():
    design = wd.build_design(TWO_GROUPS, ["age"], ["b > a", "-age", "a"])

    assert design.contrasts.tolist() == [[-1, 1, 0], [0, 0, -1], [1, 0, 0]]


def test_a_group_with_a_dash_in_front_is_itself():
    sessions = _sessions(["-x", "-x", "x", "x"])

    assert wd.build_design(sessions, [], ["-x"]).contrasts.tolist() == [[1, 0]]


@pytest.mark.parametrize("contrast", ["a>c", "a>a", "a>b>a", "sex", ">a"])
def test_an_unknown_contrast_is_refused(contrast):
    assert f"contrast {contrast} can not be made from a, b" in _problems(TWO_GROUPS, [], [contrast])


def test_what_the_sessions_miss_is_named_all_at_once():
    sessions = _sessions(["a", None, "b", "b"], age=[20, 30, "old", "nan"])
    del sessions[0]["age"]

    problems = _problems(sessions, ["age"], [])

    assert "no group is stated for session(s) S2," in problems
    assert "session S1 has no age" in problems
    assert "age of session S3 is not a number: old" in problems
    assert "age of session S4 is not a number: nan" in problems


@pytest.mark.parametrize(
    "sessions, covariates, expected",
    [
        (_sessions("aaa"), [], "a single column"),
        (_sessions("aabb", site=[1, 1, 2, 2]), ["site"], "not independent"),
        (_sessions("aabb", iq=[9, 9, 9, 9]), ["iq"], "not independent"),
        (_sessions("ab"), [], "too few"),
        (_sessions("aabb", a=[1, 2, 3, 5]), ["a"], "has the name of a group"),
        (_sessions("aabb", iq=[1, 2, 3, 5]), ["iq", "iq"], "given twice"),
    ],
)
def test_a_design_without_an_answer_is_refused(sessions, covariates, expected):
    assert expected in _problems(sessions, covariates, [])


def test_a_written_design_reads_back(tmp_path):
    design = wd.build_design(TWO_GROUPS, ["age"], ["b>a", "age"])
    wd.write_design(design, str(tmp_path))

    read = wd.read_design(str(tmp_path / "design.mat"), str(tmp_path / "design.con"), 5)

    assert np.allclose(read.matrix, design.matrix)
    assert np.array_equal(read.contrasts, design.contrasts)
    assert read.names == ["b>a", "age"]
    # as `whim glm` reads them
    assert np.allclose(np.loadtxt(tmp_path / "design.mat", comments=["/"]), design.matrix)
    assert np.allclose(np.loadtxt(tmp_path / "design.con", comments=["/"]), design.contrasts)


def test_a_design_of_the_user_can_be_csv(tmp_path):
    (tmp_path / "d.csv").write_text("# mine\n1,0\n1, 0\n0,1\n0,1\n")
    (tmp_path / "c.csv").write_text("1,-1\n")

    design = wd.read_design(str(tmp_path / "d.csv"), str(tmp_path / "c.csv"), 4)

    assert design.matrix.tolist() == [[1, 0], [1, 0], [0, 1], [0, 1]]
    assert design.contrasts.tolist() == [[1, -1]]
    assert design.names == ["C1"]


@pytest.mark.parametrize(
    "design, contrast, expected",
    [
        ("1 0\n0 1\n0 1\n", "1 -1\n", "3 row(s) for 4 session(s)"),
        ("1 0\n1 0\n0 1\n0 1\n", "1 -1 0\n", "3 column(s) and the design 2"),
        ("1 0\n1 0\n0 1\n0 1\n", "0 0\n", "contrast C1 is all zeros"),
        ("1 0\n1 0\n0 1\n0 1\n", "", "c.txt is empty"),
        ("a b\n1 0\n1 0\n0 1\n", "1 -1\n", "numbers only"),
        ("1 0\n1\n0 1\n0 1\n", "1 -1\n", "numbers only"),
        ("1 0\n1 nan\n0 1\n0 1\n", "1 -1\n", "finite numbers"),
    ],
)
def test_a_wrong_design_of_the_user_is_refused(tmp_path, design, contrast, expected):
    (tmp_path / "d.txt").write_text(design)
    (tmp_path / "c.txt").write_text(contrast)

    with pytest.raises(wd.DesignError) as raised:
        wd.read_design(str(tmp_path / "d.txt"), str(tmp_path / "c.txt"), 4)

    assert expected in " | ".join(raised.value.problems)


# ---------------------------------------------------------------------------
# the t maps


def test_two_groups_give_the_t_of_a_two_sample_test():
    rng = np.random.default_rng(1)
    data = rng.normal(5, 2, (9, 50))
    design = wd.build_design(_sessions("aaaabbbbb"), [], ["a>b"])

    effect, t = wd.t_maps(data, design)

    a, b = data[:4], data[4:]
    pooled = (3 * a.var(axis=0, ddof=1) + 4 * b.var(axis=0, ddof=1)) / 7
    assert np.allclose(effect[0], a.mean(axis=0) - b.mean(axis=0))
    assert np.allclose(t[0], effect[0] / np.sqrt(pooled * (1 / 4 + 1 / 5)))


def test_a_covariate_gives_the_t_of_its_correlation():
    rng = np.random.default_rng(2)
    age = rng.uniform(20, 60, 12)
    data = rng.normal(size=(12, 30))
    design = wd.build_design(_sessions(["x"] * 12, age=age), ["age"], ["age"])

    _, t = wd.t_maps(data, design)

    r = np.array([np.corrcoef(age, e)[0, 1] for e in data.T])
    assert np.allclose(t[0], r * np.sqrt(10 / (1 - r**2)))


def test_the_t_does_not_depend_on_the_units_of_the_metric():
    """The zscore of WHIM does: it is the effect over its variance."""
    data = np.random.default_rng(3).normal(1, 0.1, (8, 20))
    design = wd.build_design(_sessions("aaaabbbb"), [], [])

    assert np.allclose(wd.t_maps(data, design)[1], wd.t_maps(data * 0.05, design)[1])


def test_a_voxel_that_can_not_be_tested_is_nan():
    data = np.random.default_rng(4).normal(size=(6, 4))
    data[2, 0] = np.nan
    data[:, 1] = 0.3
    data[:, 2] = [1, 1, 1, 2, 2, 2]
    design = wd.build_design(_sessions("aaabbb"), [], [])

    effect, t = wd.t_maps(data, design)

    assert np.isnan(t).all(axis=0).tolist() == [True, True, True, False]
    assert np.array_equal(np.isnan(effect), np.isnan(t))
