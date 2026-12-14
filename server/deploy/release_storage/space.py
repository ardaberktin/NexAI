#!/usr/bin/python3 -B
"""System disk preflight shared by deployment commands for any project."""

import shutil
import sys

GIB = 2**30
WARNING_BYTES = 20 * GIB


def check_space():
    free = shutil.disk_usage("/").free
    status = f"System SSD (/) has {free / GIB:.2f} GiB available"
    if free < WARNING_BYTES:
        print(f"WARNING: {status}, below 20 GiB", file=sys.stderr)
    else:
        print(status, file=sys.stderr)
    return free


if __name__ == "__main__":
    check_space()
