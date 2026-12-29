#!/usr/bin/env python3
# Lists the USB drives on this PC, shows what is on each one, and suggests the best to erase:
# the smallest drive that holds few or no files. It only reads. It never writes to a drive.
#   sudo ./pick_usb.py            list the drives
# build-usb.sh uses it to ask which drive to erase.
# USE AT YOUR OWN RISK, see DISCLAIMER.md.      SPDX-License-Identifier: MIT
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import time

MIN = 7_400_000_000             # an "8 GB" drive
MAX_FILES = 20000               # stop counting here
MAX_SECONDS = 20                # or after this long on one drive
# Folders that computers add by themselves.
SYSTEM = {"system volume information", "$recycle.bin", "lost+found", ".trashes", ".spotlight-v100",
          ".fseventsd", ".trash-1000", ".trash-0"}
RO = {"ext2": "ro,noload", "ext3": "ro,noload", "ext4": "ro,noload", "xfs": "ro,norecovery"}
LEVELS = ["empty or nearly empty", "some files", "MANY FILES", "CAN'T BE READ, may hold data"]


def run(*cmd):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)


def clean(name):
    """File names come from the drive, so drop anything that could upset the terminal."""
    s = "".join(c if c.isprintable() else "?" for c in name)
    return s[:27] + "..." if len(s) > 30 else s


def size_text(n):
    for unit, div in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6), ("KB", 1e3)):
        if n >= div:
            v = n / div
            return "%.*f %s" % (0 if v >= 10 else 1, v, unit)
    return "%d bytes" % n


def look(folder, deadline):
    """Count the files under a folder. Returns files, bytes, top-level names, finished, readable."""
    files = size = 0
    top, errors = [], []
    for here, dirs, names in os.walk(folder, onerror=errors.append):
        if here == folder:
            dirs[:] = [d for d in dirs if d.lower() not in SYSTEM]
            top = sorted(d + "/" for d in dirs) + sorted(names)
        dirs[:] = [d for d in dirs if not os.path.ismount(os.path.join(here, d))]
        for n in names:
            try:
                size += os.lstat(os.path.join(here, n)).st_size
            except OSError as e:
                errors.append(e)
            files += 1
            if files >= MAX_FILES:
                return files, size, top, False, not errors
        if time.monotonic() > deadline:
            return files, size, top, False, not errors
    return files, size, top, True, not errors


def look_at_partition(part, deadline):
    mounts = [m for m in part.get("mountpoints") or [] if m and m.startswith("/")]
    if mounts:
        return look(mounts[0], deadline)
    with tempfile.TemporaryDirectory(prefix="cmplook.") as d:
        fs = part["fstype"]
        opts = RO.get(fs, "ro") + ",nosuid,nodev,noexec"
        kinds = ["ntfs3", "ntfs-3g", "ntfs"] if fs == "ntfs" else [fs]
        if not any(run("mount", "-t", k, "-o", opts, part["path"], d).returncode == 0 for k in kinds):
            return None
        try:
            return look(d, deadline)
        finally:
            if run("umount", d).returncode:
                run("umount", "-l", d)


def all_zero(dev, size):
    """Sample a drive or partition that has no known format: True if nothing seems to be written on it."""
    try:
        with open(dev, "rb") as f:
            for i in range(200):
                f.seek(int(max(0, size - 65536) * i / 199) // 4096 * 4096)
                if any(f.read(65536)):
                    return False
        return True
    except OSError:
        return False


def level_of(files, size, unread):
    """0 = nearly empty, 1 = some files, 2 = many files, 3 = can't tell."""
    if unread:
        return 3
    if files > 500 or size > 5e9:
        return 2
    if files > 20 or size > 200e6:
        return 1
    return 0


def inspect(path, node):
    """Everything the list shows about one drive."""
    parts, stack = [], [node]
    while stack:
        n = stack.pop(0)
        parts.append(n)
        stack = (n.get("children") or []) + stack
    labels = {p.get("label") for p in parts}
    ours = {"cmproot", "CMPRESULTS"} <= labels      # a tester drive made earlier
    d = {"path": path, "dev": node["path"], "bytes": node["size"], "files": 0, "used": 0, "top": [],
         "notes": [], "busy": "", "model": clean(" ".join((node.get("model") or "USB drive").split()))}
    for p in parts:
        for m in p.get("mountpoints") or []:
            if m and not m.startswith(("/media/", "/run/media/")):
                d["busy"] = "in use at " + clean(m)
    unread, complete = False, True
    deadline = time.monotonic() + MAX_SECONDS
    for p in parts:
        fs, label = p.get("fstype"), p.get("label")
        if p.get("children") and not fs:
            continue
        if not fs:
            # No known format: blank, or encrypted. A tiny partition is only a gap filler.
            if p is node or p["size"] > 32e6:
                what = "the drive" if p is node else "a %s partition" % size_text(p["size"])
                if all_zero(p["path"], p["size"]):
                    d["notes"].append(what + " is blank")
                else:
                    unread = True
                    d["notes"].append(what + " holds data in a format this PC can't recognize")
            continue
        if fs == "swap" or (ours and label in ("cmproot", "CMPBOOT")):
            continue
        got = look_at_partition(p, deadline)
        if got is None:
            unread = True
            d["notes"].append("can't read the %s partition %s" % (clean(fs), clean(label or "")))
            continue
        files, size, top, done, readable = got
        if ours and label == "CMPRESULTS":
            top = [t for t in top if t != "README.TXT"]
            files = max(0, files - 1)
        d["files"] += files
        d["used"] += size
        d["top"] += top
        complete = complete and done
        if not readable:
            unread = True
            d["notes"].append("some folders can't be read")
    if ours:
        d["notes"].append("a CMP tester drive made earlier" +
                          (", COPY ITS SAVED RESULTS FIRST" if d["files"] else ""))
    d["more"] = not complete
    d["level"] = level_of(d["files"], d["used"], unread)
    if not complete:
        d["level"] = max(d["level"], 2)
    if d["bytes"] < MIN:
        d["busy"] = d["busy"] or "too small, 8 GB or more is needed"
    return d


def rank(drives):
    """Best first: usable, then emptiest, then smallest."""
    return sorted(drives, key=lambda d: (bool(d["busy"]), d["level"], d["bytes"], d["files"], d["path"]))


def suggestion(drives):
    """Only a drive with few or no files is ever suggested."""
    return drives[0] if drives and not drives[0]["busy"] and drives[0]["level"] <= 1 else None


def describe(d):
    count = "%s%d file%s, %s" % ("more than " if d["more"] else "", d["files"],
                                 "" if d["files"] == 1 else "s", size_text(d["used"]))
    out = ["%s  %s  (%s)" % (size_text(d["bytes"]), d["model"], d["dev"]),
           LEVELS[d["level"]] + (": " + count if d["files"] or d["level"] < 3 else "")]
    if d["top"]:
        rest = len(d["top"]) - 6
        out.append("holds: " + ", ".join(clean(t) for t in d["top"][:6]) + (", and %d more" % rest if rest > 0 else ""))
    out += ["note: " + n for n in d["notes"]]
    if d["busy"]:
        out.append("CAN'T USE: " + d["busy"])
    return out


def find_drives():
    seen, out = set(), []
    for path in sorted(glob.glob("/dev/disk/by-id/usb-*")):
        if re.search(r"-part\d+$", path):
            continue
        dev = os.path.realpath(path)
        if dev in seen:
            continue
        seen.add(dev)
        node = lsblk(dev)
        if node and node["type"] == "disk" and node["tran"] == "usb" and node["size"]:
            out.append(inspect(path, node))
    return rank(out)


def lsblk(dev):
    r = run("lsblk", "-Jbpo", "NAME,PATH,SIZE,TYPE,TRAN,MODEL,FSTYPE,LABEL,MOUNTPOINTS", dev)
    try:
        node = json.loads(r.stdout)["blockdevices"][0]
    except (ValueError, KeyError, IndexError):
        return None
    stack = [node]
    while stack:
        n = stack.pop()
        stack += n.get("children") or []
        for key, tag in (("fstype", "TYPE"), ("label", "LABEL")):
            if not n.get(key):      # lsblk can miss these, so read them from the drive itself
                n[key] = run("blkid", "-p", "-s", tag, "-o", "value", n["path"]).stdout.strip() or None
    return node


def show(drives, best):
    print("\nUSB drives on this PC, best choice first:", file=sys.stderr)
    for i, d in enumerate(drives, 1):
        lines = describe(d)
        print("\n %2d) %s%s" % (i, lines[0], "   <-- SUGGESTED" if d is best else ""), file=sys.stderr)
        for s in lines[1:]:
            print("     " + s, file=sys.stderr)
    print(file=sys.stderr)


def choose(drives, best, ask):
    """Returns the chosen drive, or None to stop."""
    if not any(not d["busy"] for d in drives):
        return None
    if not best:
        print("No drive looks empty, so none is suggested. The one you pick will lose everything on it.", file=sys.stderr)
    while True:
        a = ask("Number of the drive to erase%s, or Q to stop: " % (" [Enter = 1]" if best else "")).strip().lower()
        if a == "q":
            return None
        if a == "" and best:
            return best
        if a.isascii() and a.isdigit() and 1 <= int(a) <= len(drives):
            d = drives[int(a) - 1]
            if not d["busy"]:
                return d
            print("That one can't be used: " + d["busy"], file=sys.stderr)


def ask_terminal(prompt):
    print(prompt, end="", file=sys.stderr, flush=True)
    line = sys.stdin.readline()
    return line if line else "q"


def main():
    if os.geteuid() != 0:
        sys.exit("run with sudo, so the drives can be read")
    if len(sys.argv) == 3 and sys.argv[1] == "--describe":      # one drive, before it is erased
        node = lsblk(os.path.realpath(sys.argv[2]))
        if not node:
            sys.exit("can't read " + sys.argv[2])
        d = inspect(sys.argv[2], node)
        print("  " + "\n  ".join(describe(d)))
        sys.exit(1 if d["busy"] else 0)
    print("Looking at the USB drives. Nothing is changed...", file=sys.stderr)
    drives = find_drives()
    if not drives:
        sys.exit("No USB drive found. Plug one in and try again.")
    best = suggestion(drives)
    show(drives, best)
    if sys.argv[1:] == ["--choose"]:
        d = choose(drives, best, ask_terminal)
        if not d:
            sys.exit("No drive was chosen. Nothing was changed.")
        print(d["path"])


if __name__ == "__main__":
    main()
