#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2026 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
``batch_labels.py``

Labels of the sessions in a batch file: the `<key>: <value>` lines of a session,
such as its group, that `--filter` selects by and that group analyses read.
"""

import contextlib
import csv
import os
import re

import qx_utilities.general.batch_io as bio
import qx_utilities.general.core as gc
import qx_utilities.general.exceptions as ge
import qx_utilities.general.filelock as fl
import qx_utilities.general.folders as gf
import qx_utilities.general.log as gl
from qx_utilities.general.parsing import as_bool, flag

_COMMAND = "add_batch_labels"

# the lines of a session that say which session it is and where its data are
_IDENTITY = ("id", "session", "subject") + gf.SESSION_FOLDER_FIELDS
_RESERVED = _IDENTITY + ("hcpready",)

# the columns of a label file that can name the sessions, in order of preference
_SESSION_COLUMNS = ("session", "id", "subject")

# what the batch file reader takes for an image or a conc file
_IMAGE_KEY = re.compile(r"[0-9]+$|c[0-9]+$")

# a key `--filter` and `create_list --info` can name
_KEY = re.compile(r"[A-Za-z][^:,|&#\r\n]*$")

# with more values than this a label is a measure, such as age, and not a group
_MAX_GROUPS = 10

# as the other code that rewrites batch files: what is not utf-8 is kept as it is
_TEXT = {"encoding": "utf-8", "errors": "surrogateescape"}


def add_batch_labels(
    batchfile=None,
    labels=None,
    labelfile=None,
    sessions=None,
    filter=None,
    overwrite="no",
    test=False,
    _log=None,
):
    """
    ``add_batch_labels batchfile=<path to batch file> [labels=<key>:<value>,<key>:<value>] [labelfile=<path to table>] [sessions=None] [filter=None] [overwrite=no] [test]``

    Add labels, such as the group, to the sessions in a batch file.

    ..  qx_command:
        type: utility

    Parameters:
        --batchfile (str):
            The path to the batch file to add the labels to. The file is
            changed in place.

        --labels (str, default None):
            A comma separated list of `<key>:<value>` pairs to add to each of
            the selected sessions, e.g. `group:control` or
            `group:control,site:Yale`. Give either `labels` or `labelfile`.

        --labelfile (str, default None):
            The path to a table with the labels of each session, to add
            different labels to different sessions in one call. See the notes
            for its format.

        --sessions (str, default None):
            A comma separated list of the sessions to label. Glob patterns
            (`*`, `?`, `[abc]`) may be used, e.g. `"C*,T01"`. A `*.list` file
            may be given instead. Without `sessions` and `filter` all the
            sessions in the batch file are labelled.

        --filter (str, default None):
            An optional string of `<key>:<value>` pairs joined by `|` (OR) or
            by `&` (AND) — one operator at a time. Only the sessions the filter
            selects are labelled. Values may be glob patterns.

        --overwrite (str, default 'no'):
            What to do when a session already has a label with another value:
            replace the value ('yes') or stop without changing the batch file
            ('no').

        --test (flag):
            Report what would be added without changing the batch file.

    Notes:
        A label is a `<key>: <value>` line in the block of a session, next to
        the other information on it::

            ---
            session: C01
            subject: C01
            hcp: hcp

            group: control

        Once there, the label can be used to select sessions, e.g. with
        `--filter="group:control"`, and `create_list --info="group"` copies it
        to a list file for group analyses.

        Only the lines of the labels are changed. All the labels are checked
        before the file is written, so a call that fails leaves the batch file
        as it was. The command ends by listing how many sessions of the batch
        file have each value of the label, and which ones have none.

        Labels:
            The key of a label has to start with a letter, and can not have
            `:`, `,`, `|`, `&` or `#` in it. A value can not be empty or have a
            `#` in it. The lines that identify a session and its data (`id`,
            `session`, `subject`, `dicom`, `raw_data`, `data`, `hcp`, `bids`,
            `hcpls`, `nhp` and `hcpready`) can not be set with this command.

        Label file:
            A comma, semicolon or tab separated table. The first row names the
            columns. The column `session` (or `id`) names the sessions; without
            it, the column `subject` does, and the labels are added to all the
            sessions of each subject. Every other column is a label::

                session,group,age
                C01,control,34
                C02,control,29
                T01,test,31

            Sessions and subjects can be glob patterns, so groups that follow
            from the names of the sessions need one row each::

                session,group
                C*,control
                T*,test

            A label is not added where its cell is empty. Rows that match no
            session are reported and skipped, so the table can list more
            sessions than the batch file. Lines that start with `#` are
            ignored.

        Creating the batch file again:
            `create_batch` compiles the batch file from the session files, so
            `create_batch --overwrite=yes` removes the labels, and
            `--overwrite=append` removes those of the sessions it adds again.
            Keep the labels in a label file to add them again with one call.

    Examples:
        Add all the sessions with ids that start with C to the control group::

            qunex add_batch_labels \\
                --batchfile="/data/my_study/processing/batch.txt" \\
                --labels="group:control" \\
                --sessions="C*"

        See what would be added to the sessions of one site, without changing
        the batch file::

            qunex add_batch_labels \\
                --batchfile="/data/my_study/processing/batch.txt" \\
                --labels="scanner:prisma,wave:1" \\
                --filter="site:Yale" \\
                --test

        Add the labels listed in a table and replace the existing ones::

            qunex add_batch_labels \\
                --studyfolder="/data/my_study" \\
                --batchfile="processing/batch.txt" \\
                --labelfile="processing/labels.csv" \\
                --overwrite="yes"
    """
    log = gl.log_or_console(_log)
    run = "test" if flag(test) else "run"
    replace = _check_call(batchfile, labels, labelfile, overwrite)
    batchfile = os.path.abspath(batchfile)

    rows = _read_labelfile(labelfile) if labelfile else None
    labels = None if rows else _parse_labels(labels)

    # read inside the lock, so that nothing another process adds is lost
    with contextlib.nullcontext() if run == "test" else _locked(batchfile):
        selected = _select(batchfile, sessions, filter, log)
        if rows:
            assigned = _assign(rows, selected, log)
        else:
            assigned = {session["id"]: labels for session in selected}

        records, _ = bio.read_batch(batchfile)
        log.action("Labelling", "%d sessions in %s" % (len(assigned), batchfile), run)
        changed = _report_changes(records, assigned, replace, log)

        if changed and run == "run":
            _write_labels(batchfile, assigned)

    if not changed:
        log.step("All the labels are already there, the batch file was not changed")
    elif run == "test":
        log.step("test, not changed: %s" % batchfile)
    _report_values(records, assigned, log)


def _failed(error, *hints):
    """The exception a call that can not be carried out raises."""
    return ge.CommandFailed(_COMMAND, error, *hints)


def _check_call(batchfile, labels, labelfile, overwrite):
    """Refuses a call that does not say what to do; returns `overwrite` as a bool."""
    for name, value in (
        ("batchfile", batchfile),
        ("labels", labels),
        ("labelfile", labelfile),
    ):
        if isinstance(value, bool):
            raise ge.CommandError(_COMMAND, "--%s was given without a value" % name)

    if not batchfile:
        raise ge.CommandError(_COMMAND, "No batch file specified")
    if batchfile.strip().endswith(".list"):
        raise ge.CommandError(
            _COMMAND,
            "Labels can not be added to a list file [%s]" % batchfile,
            "Add them to the batch file and copy them with create_list --info!",
        )
    if bool(labels) == bool(labelfile):
        raise ge.CommandError(
            _COMMAND,
            "Both labels and labelfile specified" if labels else "No labels specified",
            "Please specify either labels, e.g. --labels=group:control, or labelfile!",
        )

    replace = as_bool(overwrite)
    if replace is None:
        raise ge.CommandError(
            _COMMAND,
            "Invalid overwrite value [%s]" % overwrite,
            "Please set overwrite to `yes` or `no`!",
        )
    return replace


@contextlib.contextmanager
def _locked(batchfile):
    """Holds the lock of the batch file, the one `create_batch` takes as well."""
    if not os.access(batchfile, os.W_OK):
        raise _failed("The batch file can not be written", batchfile)
    fl.lock(batchfile)
    try:
        yield
    finally:
        fl.unlock(batchfile)


# ------------------------------------------------------------------------------
#                                                            The labels to be set


def _label_problem(key, value):
    """What keeps `key: value` from being a label, None when nothing does."""
    if key.lower() in _RESERVED:
        return "%s: is not a label, it identifies the session or its data" % key
    if not _KEY.match(key) or _IMAGE_KEY.match(key):
        return (
            "[%s]: not a valid key, it has to start with a letter and have none "
            "of : , | & # in it" % key
        )
    if not value:
        return "%s: has no value" % key
    if re.search(r"[#\r\n]", value):
        return "%s: the value can not have a # or a line break in it [%s]" % (key, value)
    return None


def _clean(value):
    """`value` as the batch file reader returns it: no spaces around colons."""
    return ":".join(e.strip() for e in value.split(":"))


def _parse_labels(labels):
    """The labels a `<key>:<value>,<key>:<value>` string states, as a dictionary."""
    parsed, problems = {}, []
    for label in labels.split(","):
        key, colon, value = label.partition(":")
        key, value = key.strip(), _clean(value)
        if not colon:
            problems.append("[%s]: not a <key>:<value> pair" % label.strip())
        elif _label_problem(key, value):
            problems.append(_label_problem(key, value))
        elif parsed.setdefault(key, value) != value:
            problems.append("%s: has two values [%s, %s]" % (key, parsed[key], value))
    if problems:
        raise _failed("Invalid labels", *problems)
    return parsed


def _read_labelfile(labelfile):
    """
    The rows of a label file, each as the name of the column that names the
    sessions, its value and the dictionary of the labels the row states.
    """
    try:
        # utf-8-sig: a table saved by Excel begins with a byte order mark
        with open(labelfile, encoding="utf-8-sig") as f:
            lines = [e for e in f if e.strip() and not e.startswith("#")]
    except (OSError, UnicodeDecodeError) as e:
        raise _failed("Could not read the label file [%s]" % labelfile, str(e))

    heading = lines[0] if lines else ""
    delimiter = next((e for e in "\t;," if e in heading), ",")
    table = [[e.strip() for e in row] for row in csv.reader(lines, delimiter=delimiter)]
    columns = table[0] if table else []

    names = [e.lower() for e in columns]
    by = next((e for e in _SESSION_COLUMNS if e in names), None)
    if by is None:
        raise _failed(
            "No session or subject column in the label file [%s]" % labelfile,
            "Its columns are: %s" % ", ".join(columns),
        )

    rows, problems = [], []
    for cells in table[1:]:
        if not any(cells):
            continue
        pattern = cells[names.index(by)] if len(cells) > names.index(by) else ""
        if not pattern or len(cells) > len(columns):
            problems.append("row [%s] does not match the columns" % ", ".join(cells))
            continue
        # an empty cell states nothing
        labels = {
            key: _clean(value)
            for key, value in zip(columns, cells)
            if value and key.lower() not in _SESSION_COLUMNS
        }
        problems += [
            "%s, %s" % (pattern, _label_problem(key, value))
            for key, value in labels.items()
            if _label_problem(key, value)
        ]
        rows.append((by, pattern, labels))

    if problems:
        raise _failed("Invalid label file [%s]" % labelfile, *problems)
    if not any(labels for _, _, labels in rows):
        raise _failed("No labels in the label file [%s]" % labelfile)
    return rows


def _select(batchfile, sessions, filter, log):
    """The sessions of the batch file to label, reporting the ones it lacks."""
    selected, _ = gc.resolve_sessions(
        batchfile=batchfile, sessions=sessions, filter=filter, command=_COMMAND
    )
    if not selected:
        raise _failed(
            "No session selected",
            "No session in %s matches the sessions and filter parameters" % batchfile,
        )

    ids = [session["id"] for session in selected]
    absent = [e for e in bio.as_stated(selected, sessions, filter) if e not in ids]
    if absent:
        log.warning("Not in the batch file: %s" % ", ".join(absent))
    return selected


def _assign(rows, selected, log):
    """The labels the rows of a label file give each selected session, by its id."""
    assigned, clashes, unused = {}, [], []
    for by, pattern, labels in rows:
        matched = selected.filter_by_key("id" if by == "session" else by, [pattern])
        if not matched:
            unused.append(pattern)
        for sid in dict.fromkeys(session["id"] for session in matched):
            given = assigned.setdefault(sid, {})
            for key, value in labels.items():
                if given.setdefault(key, value) != value:
                    clashes.append(
                        "%s: %s is both %s and %s" % (sid, key, given[key], value)
                    )

    if clashes:
        raise _failed("The rows of the label file contradict each other", *clashes)
    if not any(assigned.values()):
        raise _failed("The label file has no labels for the selected sessions")
    if unused:
        log.step("No selected session for these rows: %s" % ", ".join(unused))
    return {sid: labels for sid, labels in assigned.items() if labels}


# ------------------------------------------------------------------------------
#                                                                      Reporting


def _report_changes(records, assigned, replace, log):
    """
    Reports what becomes of each label. Returns whether the batch file has to
    change, and raises when a value would be replaced that is not to be.
    """
    lines, taken, changed = [], [], False
    for record in records:
        sid = record["id"]
        for key, value in assigned.get(sid, {}).items():
            current = record.get(key)
            if current == value:
                lines.append("%s: %s: %s, already there" % (sid, key, value))
                continue
            changed = True
            if current:
                taken.append("%s: %s is already %s" % (sid, key, current))
                lines.append("%s: %s: %s, replacing %s" % (sid, key, value, current))
            else:
                lines.append("%s: %s: %s" % (sid, key, value))

    if taken and not replace:
        raise _failed(
            "Some sessions already have another value, the batch file was not changed",
            *dict.fromkeys(taken),
            "Please set overwrite to `yes` to replace the values!",
        )
    # a session can have more than one block in a batch file
    for line in dict.fromkeys(lines):
        log.detail(line)
    return changed


def _report_values(records, assigned, log):
    """Reports how many sessions of the batch file have each value of the labels."""
    for key in dict.fromkeys(key for labels in assigned.values() for key in labels):
        values = {}
        for record in records:
            value = assigned.get(record["id"], {}).get(key) or record.get(key)
            values.setdefault(value or None, {})[record["id"]] = True

        without = list(values.pop(None, {}))
        if len(values) > _MAX_GROUPS:
            counts = "%d different values" % len(values)
        else:
            counts = ", ".join("%s (%d)" % (e, len(values[e])) for e in sorted(values))
        log.step("%s in the batch file: %s" % (key, counts))
        if without:
            log.detail("sessions without it (%d): %s" % (len(without), ", ".join(without)))


# ------------------------------------------------------------------------------
#                                                        Writing the batch file


def _write_labels(batchfile, assigned):
    """Sets the `assigned` labels in the batch file."""
    with open(batchfile, **_TEXT) as f:
        content = f.read()
    content = _set_labels(content, assigned)
    with open(batchfile, "w", **_TEXT) as f:
        f.write(content)


def _set_labels(content, assigned):
    """
    The text of a batch file with the `assigned` labels, a dictionary for each
    session id, set in the blocks of their sessions and all else as it was.
    """
    # split as read_batch does, keeping the separators: the header comes first,
    # then a separator and a block in turn
    parts = re.split(r"((?:^|\n)---)", content)
    for n in range(2, len(parts), 2):
        lines = parts[n].split("\n")
        fields = _fields(lines)
        ids = fields.get("id") or fields.get("session")
        if ids:
            sid = lines[ids[-1]].split("#")[0].partition(":")[2].strip()
            parts[n] = "\n".join(_labelled(lines, fields, assigned.get(sid, {})))
    return "".join(parts)


def _fields(lines):
    """The keys of the `<key>: <value>` lines of a block, with their line numbers."""
    fields = {}
    for n, line in enumerate(lines):
        key, colon, _ = line.split("#")[0].partition(":")
        key = key.strip()
        # an image, a conc file and a parameter are not information on the session
        if colon and not key.startswith(("-", "_")) and not _IMAGE_KEY.match(key):
            fields.setdefault(key, []).append(n)
    return fields


def _labelled(lines, fields, labels):
    """The lines of a block with the labels set: in their line, or in a new one."""
    lines = list(lines)
    added = []
    for key, value in labels.items():
        for n in fields.get(key, []):
            text, mark, comment = lines[n].partition("#")
            start, colon, current = text.partition(":")
            if _clean(current) != value:
                spaces = text[len(text.rstrip()):] if mark else ""
                lines[n] = start + colon + " " + value + spaces + mark + comment
        if key not in fields:
            added.append("%s: %s" % (key, value))

    if added:
        # after the last of the information on the session, and apart from the
        # lines that say where its data are
        last, key = max((n[-1], key) for key, n in fields.items() if key != "hcpready")
        if key in _IDENTITY:
            added.insert(0, "")
        lines[last + 1:last + 1] = added
    return lines
