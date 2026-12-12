#!/usr/bin/env python
# encoding: utf-8

# SPDX-FileCopyrightText: 2021 QuNex development team <https://qunex.yale.edu/>
#
# SPDX-License-Identifier: GPL-3.0-or-later

"""
``filelock.py``

A python filelocking library.
"""

from __future__ import print_function

import os
import shutil
import time
import atexit
import random


# create a lock file for a file
def lock(filename, delay=0.5, identifier="Python process"):
    lock_file = filename + ".lock"

    # if the lock_file is older than 30 minutes, remove it
    if os.path.isfile(lock_file):
        if time.time() - os.stat(lock_file).st_mtime > 1800:
            try:
                os.remove(lock_file)
            except Exception:
                pass

    # wait while file exists
    while True:
        # create lock file
        try:
            f = os.open(lock_file, os.O_CREAT|os.O_EXCL|os.O_WRONLY)
            os.write(f, bytes(identifier, encoding='utf8'))
            os.close(f)

            # store lock file
            locks.append(lock_file)
            break
        except FileExistsError as e:
            # held by another process; any other error, such as a folder that
            # can not be written, would never go away and is raised
            print(e)

        # try again soon
        time.sleep(delay + random.random() * delay)


# remove a lock file for a file
def unlock(filename):
    lock_file = filename + ".lock"

    if os.path.isfile(lock_file):
        try:
            os.unlink(lock_file)
        except Exception:
            pass

    # remove from storage
    if lock_file in locks:
        locks.remove(lock_file)


# lock a file, write into it, then unlock it
def safe_write(string, filename, delay=1):
    # lock
    lock(filename, delay=delay)

    # open file
    f = open(filename, "a")

    # write
    f.write(string)

    # close file
    f.close()

    # unlock
    unlock(filename)


# delete all lock files on exit
def cleanup():
    for lock_file in locks:
        if os.path.isfile(lock_file):
            os.unlink(lock_file)

    for status_file in statuses:
        with open(status_file, 'r') as f:
            status = f.read().strip()
        if 'done' not in status:
            os.unlink(status_file)


# open a locked status file
def open_status(filename, status=""):
    try:
        f = os.open(filename, os.O_CREAT|os.O_EXCL|os.O_WRONLY)
        os.write(f, bytes(status, encoding='utf8'))
        os.close(f)

        # store lock file
        statuses.append(filename)

        return None

    except (OSError, IOError) as e:
        return e.strerror


# write to the status file
def write_status(filename, status="", mode="w"):
    try:
        with open(filename, mode) as f:
            f.write(status)
        return True
    except Exception:
        return False


# wait for status to be done
def wait_status(filename, status, delay=0.5):

    while True:
        try:
            # check content
            with open(filename, 'r') as f:
                content = f.read()
            if status in content:
                return status

            # try again soon
            time.sleep(delay + random.random() * delay)

        except (OSError, IOError) as e:
            return e.strerror


# remove status file
# ==================  Safe creation functions

# create folders
def makedirs(folder):
    try:
        os.makedirs(folder)
        return None
    except (OSError, IOError) as e:
        return e.strerror


# create hardlink
def link(source, target):
    try:
        os.link(source, target)
        return None
    except (OSError, IOError) as e:
        return e.strerror


# remove folders
def rmtree(folder):
    try:
        shutil.rmtree(folder)
        return None
    except (OSError, IOError) as e:
        return e.strerror


# remove file
def remove(filename):
    try:
        os.remove(filename)
        return None
    except (OSError, IOError) as e:
        return e.strerror


# lock storage
locks = []
statuses = []

# clenup on exit
atexit.register(cleanup)
