#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
``hcp_mapping.py``

The mapping configuration of map_hcp_data: reading it, checking it, choosing
the mappings a run asks for and turning their patterns into the files of one
session. It decides what is mapped and never writes anything; map_hcp_data does
the mapping.
"""

import glob
import os
import os.path
import re
from typing import NamedTuple, Optional

import yaml

import qx_utilities.general.exceptions as ge

# the configuration that ships with QuNex
DEFAULT_CONFIG = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "templates",
    "map_hcp_data.yaml",
)

# what can be done with a file besides linking it. Each is a function of
# map_hcp_data, so a configuration can name a step but not bring one
ACTIONS = ("link", "resample_to_bold", "movement")

# the options of map_hcp_data that a path can hold
OPTIONS = (
    "hcp_suffix",
    "hcp_bold_variant",
    "bold_variant",
    "hcp_nifti_tail",
    "hcp_cifti_tail",
    "qx_nifti_tail",
    "qx_cifti_tail",
)
SESSION_FIELDS = ("session", "hcp_movement_tail") + OPTIONS
BOLD_FIELDS = ("bold", "hcp_bold")

MAPPING_KEYS = {"default", "per", "files"}
FILE_KEYS = {"source", "target", "action", "reference", "required", "strip_prefix"}

_FIELD = re.compile(r"\{([^{}]*)\}")


class MappedFile(NamedTuple):
    """One entry of a mapping, its paths still holding their placeholders."""

    sources: tuple
    target: str
    action: str = "link"
    reference: Optional[str] = None
    required: bool = True
    strip_prefix: bool = False


class Mapping(NamedTuple):
    """A named set of files that is mapped together."""

    name: str
    files: tuple
    default: bool = False
    per_bold: bool = False


def _is_pattern(path: str) -> bool:
    return glob.has_magic(path)


def _check_path(path, where: str, fields: tuple, problems: list) -> None:
    """Note what is wrong with a path that can hold placeholders."""
    if not isinstance(path, str) or not path.strip():
        problems.append(f"{where} has to be a path, not {path!r}")
        return
    for field in _FIELD.findall(path):
        if field in BOLD_FIELDS and field not in fields:
            problems.append(f"{where} uses {{{field}}}, which needs `per: bold`")
        elif field not in fields:
            problems.append(
                f"{where} uses the unknown placeholder {{{field}}}, known are: "
                + ", ".join(fields)
            )


def _check_target(target, where: str, problems: list) -> None:
    """Note a target that is not inside the images folder."""
    if not isinstance(target, str):
        return
    if os.path.isabs(target) or ".." in target.split("/"):
        problems.append(f"{where} has to be inside the images folder: {target}")
    if _is_pattern(target):
        problems.append(f"{where} can not be a pattern: {target}")


def _parse_file(entry, where: str, fields: tuple, problems: list) -> Optional[MappedFile]:
    """One item of a mapping's `files`, or None when it can not be used."""
    if not isinstance(entry, dict):
        problems.append(f"{where} has to have a source and a target")
        return None

    found = len(problems)
    for key in entry.keys() - FILE_KEYS:
        problems.append(f"{where} has an unknown key `{key}`")

    sources = entry.get("source")
    sources = sources if isinstance(sources, list) else [sources]
    if not sources:
        problems.append(f"{where}: source is empty")
    for source in sources:
        _check_path(source, f"{where}: source", fields, problems)
    target = entry.get("target")
    _check_path(target, f"{where}: target", fields, problems)
    _check_target(target, f"{where}: target", problems)

    action = entry.get("action", "link")
    if action not in ACTIONS:
        problems.append(
            f"{where} has an unknown action `{action}`, known are: {', '.join(ACTIONS)}"
        )
    reference = entry.get("reference")
    if action == "resample_to_bold":
        _check_path(reference, f"{where}: reference", fields, problems)
    elif reference is not None:
        problems.append(f"{where}: reference is only used by resample_to_bold")

    for key in ("required", "strip_prefix"):
        if not isinstance(entry.get(key, False), bool):
            problems.append(f"{where}: {key} has to be true or false")

    # checked last, as it reads paths the checks above have to pass first
    if len(problems) == found and any(_is_pattern(e) for e in sources):
        if not target.endswith("/"):
            problems.append(f"{where}: the target of a pattern has to be a folder, ending with /")
        if action != "link":
            problems.append(f"{where}: {action} takes one file, not a pattern")

    if len(problems) > found:
        return None
    return MappedFile(
        sources=tuple(sources),
        target=target,
        action=action,
        reference=reference,
        required=entry.get("required", True),
        strip_prefix=entry.get("strip_prefix", False),
    )


def _parse_mapping(name, entry, problems: list) -> Optional[Mapping]:
    """One named mapping, or None when it can not be used."""
    if not isinstance(name, str) or not re.fullmatch(r"[\w.+-]+", name) or name == "all":
        problems.append(
            f"`{name}` can not name a mapping: use letters, digits, _, -, + and ., and not `all`"
        )
        return None
    if not isinstance(entry, dict) or not isinstance(entry.get("files"), list) or not entry["files"]:
        problems.append(f"{name} has to have a list of files")
        return None

    for key in entry.keys() - MAPPING_KEYS:
        problems.append(f"{name} has an unknown key `{key}`")
    if not isinstance(entry.get("default", False), bool):
        problems.append(f"{name}: default has to be true or false")
    if entry.get("per") not in (None, "bold"):
        problems.append(f"{name}: per can only be `bold`, not `{entry['per']}`")

    per_bold = entry.get("per") == "bold"
    fields = SESSION_FIELDS + (BOLD_FIELDS if per_bold else ())
    files = [
        _parse_file(e, f"{name}, file {n}", fields, problems)
        for n, e in enumerate(entry["files"], 1)
    ]
    return Mapping(
        name=name,
        files=tuple(e for e in files if e),
        default=entry.get("default", False) is True,
        per_bold=per_bold,
    )


def read_config(path: str) -> dict:
    """
    Read and check one mapping configuration.

    Parameters:
        path: the path to the YAML file.

    Returns:
        The mappings by their names, in the order of the file.

    Raises:
        CommandFailed: the file can not be read, or with every problem in it.
    """
    try:
        with open(path, "r", encoding="UTF-8") as f:
            data = yaml.safe_load(f)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        raise ge.CommandFailed(
            "map_hcp_data", "Mapping configuration can not be read", f"{path}: {e}"
        )

    if not isinstance(data, dict) or not isinstance(data.get("mappings"), dict):
        raise ge.CommandFailed(
            "map_hcp_data",
            "Invalid mapping configuration",
            f"{path} has to have the mappings under the key `mappings`!",
        )

    problems = [f"unknown key `{e}` beside `mappings`" for e in data if e != "mappings"]
    mappings = {
        name: _parse_mapping(name, entry, problems)
        for name, entry in data["mappings"].items()
    }
    if problems:
        raise ge.CommandFailed(
            "map_hcp_data", f"Invalid mapping configuration {path}", *problems
        )
    return mappings


def load_mappings(config: Optional[str] = None) -> dict:
    """
    The mappings QuNex ships, with those of `config` added to them. One that
    has the name of a shipped mapping takes its place.
    """
    mappings = read_config(DEFAULT_CONFIG)
    if config:
        mappings.update(read_config(config))
    return mappings


def select_mappings(mappings: dict, requested: Optional[str] = None) -> tuple:
    """
    The mappings a run asks for.

    Parameters:
        mappings: the mappings by their names.
        requested: names separated by commas or spaces, `all`, or nothing for
            the ones that are mapped by default.

    Returns:
        The list of mappings, and whether one a session has no data for is to
        be skipped rather than reported as an error, which is so for `all`.

    Raises:
        CommandFailed: an unknown name, or two files with the same target.
    """
    names = [e for e in re.split(r"[\s,]+", requested or "") if e]
    everything = "all" in names

    unknown = [e for e in names if e != "all" and e not in mappings]
    if unknown:
        raise ge.CommandFailed(
            "map_hcp_data",
            "Unknown mapping",
            f"There is no mapping named: {', '.join(unknown)}!",
            f"The mappings are: {', '.join(mappings)}, or all.",
        )

    if everything:
        selected = list(mappings.values())
    elif names:
        selected = [mappings[e] for e in dict.fromkeys(names)]
    else:
        selected = [e for e in mappings.values() if e.default]

    owners = {}
    clashes = []
    for mapping in selected:
        for entry in mapping.files:
            # files of two patterns can share a folder
            if entry.target.endswith("/"):
                continue
            target = os.path.normpath(entry.target)
            if target in owners:
                clashes.append(f"{owners[target]} and {mapping.name} both map to {target}")
            owners[target] = mapping.name
    if clashes:
        raise ge.CommandFailed("map_hcp_data", "Mappings with the same target", *clashes)

    return selected, everything


def session_values(session: str, options: dict) -> dict:
    """The values of the placeholders that are the same for the whole session."""
    values = {name: options[name] or "" for name in OPTIONS}
    values["session"] = session
    # hcp_icafix names the regressors after the volume data
    values["hcp_movement_tail"] = values["hcp_nifti_tail"].replace("_Atlas", "")
    return values


def fill(path: str, values: dict) -> str:
    """Replace the placeholders of a path with their values."""
    return _FIELD.sub(lambda m: values[m.group(1)], path)


def find_sources(entry: MappedFile, folder: str, values: dict) -> tuple:
    """
    The existing files an entry maps, those of the first of its sources that
    has any, and whether that is one further down the list.
    """
    for n, source in enumerate(entry.sources):
        if _is_pattern(source):
            # only what the configuration wrote is a pattern, not a session id
            # or a folder that happens to hold a bracket
            pattern = fill(source, {k: glob.escape(v) for k, v in values.items()})
            found = sorted(
                e
                for e in glob.glob(os.path.join(glob.escape(folder), pattern))
                if os.path.isfile(e)
            )
            if found:
                return found, n > 0
        else:
            path = os.path.join(folder, fill(source, values))
            if os.path.exists(path):
                return [path], n > 0
    return [], False


def target_path(entry: MappedFile, source: str, folder: str, values: dict) -> str:
    """Where a source file is mapped to."""
    target = os.path.join(folder, fill(entry.target, values))
    if not entry.target.endswith("/"):
        return target
    name = os.path.basename(source)
    if entry.strip_prefix:
        name = name.partition(".")[2] or name
    return os.path.join(target, name)
