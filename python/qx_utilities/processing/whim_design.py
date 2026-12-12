#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
``whim_design.py``

The statistics of fsl_whim_glm: the design and its contrasts, built from the
groups and covariates of the sessions or read from the user's files, and the
effect and t maps.
"""

import os.path
import re
from itertools import permutations
from typing import NamedTuple

import numpy as np

# the group of every session when none of them states one
ONE_GROUP = "all"


class Design(NamedTuple):
    """A design with a row per session, and contrasts with a row each."""

    matrix: np.ndarray
    contrasts: np.ndarray
    names: list  # of the contrasts
    columns: list


class DesignError(Exception):
    """A design that can not be used, with every reason in `problems`."""

    def __init__(self, problems: list):
        super().__init__("; ".join(problems))
        self.problems = problems


def split_list(value) -> list:
    """The items of a comma separated parameter."""
    return [e.strip() for e in (value or "").split(",") if e.strip()]


def field(session: dict, name: str) -> str:
    """A field of a session. One read from a list file holds a list of values."""
    value = session.get(name)
    if isinstance(value, list):
        value = value[0] if value else None
    return "" if value is None else str(value).strip()


def _groups(sessions: list, covariates: list, problems: list) -> dict:
    """A column for each group, in the order the groups appear."""
    groups = [field(e, "group") for e in sessions]
    if covariates and not any(groups):
        groups = [ONE_GROUP] * len(sessions)
    missing = [e["id"] for e, group in zip(sessions, groups) if not group]
    if missing:
        problems.append(
            f"no group is stated for session(s) {', '.join(missing)}, add a `group: <name>` line "
            "to the batch file and use --info=group when making the list file"
        )
    return {
        name: np.array([float(e == name) for e in groups])
        for name in dict.fromkeys(groups)
        if name
    }


def _covariates(sessions: list, covariates: list, problems: list) -> dict:
    """A demeaned column for each covariate."""
    columns = {}
    for name in covariates:
        values = []
        for session in sessions:
            value = field(session, name)
            try:
                number = float(value)
            except ValueError:
                number = np.nan
            if not np.isfinite(number):
                problems.append(
                    f"{name} of session {session['id']} is not a number: {value}"
                    if value
                    else f"session {session['id']} has no {name}"
                )
            values.append(number)
        columns[name] = np.array(values) - np.mean(values)
    return columns


def _contrast(name: str, columns: list) -> np.ndarray:
    """The weights of `a>b`, `a` or `-a`, None when it names an unknown column."""
    if ">" in name:
        terms = [(e.strip(), sign) for e, sign in zip(name.split(">"), (1.0, -1.0))]
        if name.count(">") > 1 or terms[0][0] == terms[1][0]:
            return None
    elif name in columns:
        terms = [(name, 1.0)]
    else:
        terms = [(name[1:].strip(), -1.0)] if name.startswith("-") else [(name, 1.0)]

    if any(e not in columns for e, _ in terms):
        return None
    weights = np.zeros(len(columns))
    for column, sign in terms:
        weights[columns.index(column)] = sign
    return weights


def build_design(sessions: list, covariates: list, contrasts: list) -> Design:
    """
    A column for each group and a demeaned one for each covariate.

    Parameters:
        sessions: the session records, in the order of the rows.
        covariates: the fields to add as covariates.
        contrasts: `a>b`, `a` or `-a`, over groups and covariates. When empty,
            each pair of groups both ways, or with one group each covariate
            both ways.

    Raises:
        DesignError: naming everything that is wrong.
    """
    problems = []
    groups = _groups(sessions, covariates, problems)
    columns = {**groups, **_covariates(sessions, covariates, problems)}
    if len(columns) < len(groups) + len(covariates):
        problems.append("a covariate is given twice, or has the name of a group")
    if problems:
        raise DesignError(problems)

    if not contrasts:
        contrasts = [f"{a}>{b}" for a, b in permutations(groups, 2)]
        contrasts = contrasts or [f"{sign}{e}" for e in covariates for sign in ("", "-")]

    weights = {e: _contrast(e, list(columns)) for e in contrasts}
    unknown = [e for e, value in weights.items() if value is None]
    if unknown:
        raise DesignError(
            [
                f"contrast {', '.join(unknown)} can not be made from {', '.join(columns)}, "
                "state it as a>b, a or -a"
            ]
        )

    matrix = np.stack(list(columns.values()), axis=1)
    size = (len(weights), len(columns))
    design = Design(matrix, np.array(list(weights.values())).reshape(size), list(weights), list(columns))
    check_design(design, len(sessions))
    return design


def read_matrix(path: str) -> tuple:
    """
    A matrix from an FSL design or contrast file, or from a csv or text file.

    Returns:
        `(matrix, names)`, the names being those an FSL contrast file states.
    """
    rows, names = [], []
    with open(path, encoding="utf-8") as source:
        for line in source:
            line = line.strip()
            if line.startswith("/ContrastName"):
                names.append(" ".join(line.split()[1:]))
            elif line and line[0] not in "/#":
                rows.append(re.split(r"[\s,]+", line.strip(",")))
    if not rows:
        raise DesignError([f"{path} is empty"])
    try:
        return np.array(rows, dtype=float).reshape(len(rows), -1), names
    except ValueError:
        raise DesignError(
            [f"{path} has to hold numbers only, with as many in each row"]
        ) from None


def read_design(design_file: str, contrast_file: str, sessions: int) -> Design:
    """The user's own design and contrasts, checked as a built one is."""
    matrix, _ = read_matrix(design_file)
    contrasts, names = read_matrix(contrast_file)
    if len(names) != len(contrasts):
        names = [f"C{i + 1}" for i in range(len(contrasts))]
    columns = [f"EV{i + 1}" for i in range(matrix.shape[1])]
    design = Design(matrix, contrasts, names, columns)
    check_design(design, sessions)
    return design


def check_design(design: Design, sessions: int) -> None:
    """Refuse a design that WHIM crashes on or that has no answer."""
    matrix, contrasts, names, _ = design
    rows, columns = matrix.shape
    problems = []

    if not np.isfinite(matrix).all() or not np.isfinite(contrasts).all():
        raise DesignError(["the design and the contrasts can hold finite numbers only"])
    if rows != sessions:
        problems.append(f"the design has {rows} row(s) for {sessions} session(s)")
    if contrasts.shape[1] != columns:
        problems.append(
            f"the contrasts have {contrasts.shape[1]} column(s) and the design {columns}"
        )
    if columns < 2:
        problems.append(
            "the design has a single column, which WHIM can not use: "
            "it takes two groups, or one group and a covariate"
        )
    elif np.linalg.matrix_rank(matrix) < columns:
        problems.append(
            "the columns of the design are not independent: a covariate may be the same "
            "for all the sessions, or tell the groups apart"
        )
    if rows <= columns:
        problems.append(f"{rows} session(s) are too few for a design with {columns} columns")
    problems += [f"contrast {e} is all zeros" for e, c in zip(names, contrasts) if not c.any()]
    if problems:
        raise DesignError(problems)


def _vest(path: str, matrix: np.ndarray, rows: str, names: list) -> None:
    """Write a matrix in the format of FSL's design files."""
    lines = [f"/ContrastName{i + 1}\t{name}" for i, name in enumerate(names)]
    lines += [f"/NumWaves\t{matrix.shape[1]}", f"/{rows}\t{matrix.shape[0]}"]
    lines += ["/PPheights\t" + "\t".join(f"{e:.6e}" for e in np.ptp(matrix, axis=0))]
    lines += ["", "/Matrix"] + ["\t".join(f"{e:.10g}" for e in row) for row in matrix]
    with open(path, "w", encoding="utf-8") as target:
        target.write("\n".join(lines) + "\n")


def write_design(design: Design, folder: str) -> None:
    """Write design.mat and design.con."""
    _vest(os.path.join(folder, "design.mat"), design.matrix, "NumPoints", [])
    _vest(os.path.join(folder, "design.con"), design.contrasts, "NumContrasts", design.names)


def describe(design: Design, sessions: list) -> list:
    """The design as text, a line per session and per contrast."""
    first = max(len(e["id"]) for e in sessions)
    widths = [max(len(e), 8) for e in design.columns]
    lines = [" " * first + "  " + "  ".join(f"{e:>{w}}" for e, w in zip(design.columns, widths))]
    lines += [
        f"{e['id']:{first}}  " + "  ".join(f"{value:{w}.3f}" for value, w in zip(row, widths))
        for e, row in zip(sessions, design.matrix)
    ]
    lines += [
        f"contrast {i + 1}, {name}: " + " ".join(f"{value:g}" for value in row)
        for i, (name, row) in enumerate(zip(design.names, design.contrasts))
    ]
    return lines


def t_maps(data: np.ndarray, design: Design) -> tuple:
    """
    The effect and the t value of each contrast.

    WHIM's `zscore` is the effect over its variance, not over its standard
    error, so it is neither a z nor a t value. These are ordinary least squares
    t values, with as many degrees of freedom as sessions less columns.

    Parameters:
        data: a row per session and a column per voxel.
        design: the design.

    Returns:
        `(effect, t)`, a row per contrast and a column per voxel. A voxel where
        a session has no value, or where they do not vary, is nan.
    """
    x, c = design.matrix, design.contrasts
    effect = np.full((len(c), data.shape[1]), np.nan)
    t = effect.copy()

    tested = np.isfinite(data).all(axis=0)
    y = data[:, tested].astype(float)
    beta = np.linalg.pinv(x) @ y
    residual = np.sum((y - x @ beta) ** 2, axis=0) / (x.shape[0] - x.shape[1])
    # rounding leaves a little of a voxel the design explains in full
    residual[residual <= 1e-12 * np.mean(y**2, axis=0)] = np.nan

    factor = np.sum((c @ np.linalg.inv(x.T @ x)) * c, axis=1)
    effect[:, tested] = np.where(np.isnan(residual), np.nan, c @ beta)
    t[:, tested] = (c @ beta) / np.sqrt(np.outer(factor, residual))
    return effect, t
