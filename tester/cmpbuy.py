#!/usr/bin/env python3
"""CMP 170HX buying check: size, memory check, optional stress test, score.

Runs by itself on the tester USB drive. Only reads the card's fuses. Changes nothing
that survives a power-off.   cmpbuy.py [--rank]

USE AT YOUR OWN RISK. No warranty, no liability. A pass does not prove that a card is good,
and BUY is not advice. Fuse meanings are community research, not NVIDIA documentation, and may
be wrong. By running this you accept DISCLAIMER.md.
https://github.com/dconsorte/cmp170hx-tester      SPDX-License-Identifier: MIT
"""
import csv
import datetime
import glob
import os
import re
import select
import subprocess
import sys
import termios
import time
import tty

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cards  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.environ.get("CMP_RESULTS", "/results")
GPUCHECK = os.path.join(HERE, "gpucheck")
MEM_SECONDS = int(os.environ.get("CMP_MEM_SECONDS", "120"))
STRESS_SECONDS = int(os.environ.get("CMP_STRESS_SECONDS", "90"))
WATTS = 150
CORE_LIMIT, MEM_LIMIT = 75, 85
FIELDS = ["time", "label", "serial", "uuid", "model", "verdict", "score", "grade", "usable_gb",
          "max_gb", "sm_active", "sm_max", "parts_on", "parts_dead", "mem_result", "mem_passes",
          "stress_result", "peak_core_c", "peak_mem_c", "peak_w", "vbios", "link", "reasons", "notes"]
COL = {"BUY": "42;30", "SKIP": "41;97", "RETEST": "43;30"}


def sh(cmd, timeout=20):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout, universal_newlines=True, errors="replace")
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        return 99, str(e)


def find_card():
    found = []
    for d in sorted(glob.glob("/sys/bus/pci/devices/*")):
        try:
            ven, dev = (open(d + "/" + n).read().strip()[2:] for n in ("vendor", "device"))
        except OSError:
            continue
        if ven == "10de" and dev in cards.MODELS:
            found.append((os.path.basename(d), dev))
    return found


def smi(bdf, fields):
    rc, out = sh(["nvidia-smi", "-i", bdf, "--query-gpu=" + ",".join(fields),
                  "--format=csv,noheader,nounits"])
    vals = [v.strip() for v in out.strip().splitlines()[-1].split(",")] if out.strip() else []
    return dict(zip(fields, vals)) if rc == 0 and len(vals) == len(fields) else None


def num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def wait_driver(bdf, seconds=45):
    """Loads the driver here, not at boot, so a bad card can't freeze the start-up screen."""
    print("   starting the driver...", flush=True)
    try:
        subprocess.Popen(["sh", "-c", "modprobe nvidia; modprobe nvidia-uvm"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass
    end = time.time() + seconds
    while time.time() < end:
        if smi(bdf, ["memory.total"]):
            return True
        time.sleep(1)
    return False


def read_fuse_text(bdf):
    dev = "/sys/bus/pci/devices/" + bdf
    try:
        if open(dev + "/enable").read().strip() == "0":
            open(dev + "/enable", "w").write("1")
    except OSError:
        pass
    bar0 = open(dev + "/resource").readline().split()[0]
    if int(bar0, 16) == 0:
        raise ValueError("the BIOS gave the card no address")
    mark = "cmpbuy-%d-%d" % (os.getpid(), time.time())
    with open("/dev/kmsg", "w") as k:
        k.write(mark + "\n")
    msg = sh(["insmod", os.path.join(HERE, "fuse", "cmpfuse.ko"), "bar0=" + bar0])[1]  # unloads itself
    text = sh(["dmesg"])[1].split(mark)[-1]
    if "CMPFUSE done" not in text:
        why = [x.split("CMPFUSE", 1)[1].strip() for x in text.splitlines() if "CMPFUSE" in x]
        raise ValueError("the fuse reader did not run: " + (why[-1] if why else msg.strip())[:120])
    return text


def ecc(bdf):
    v = smi(bdf, ["ecc.errors.corrected.volatile.total", "ecc.errors.uncorrected.volatile.total"])
    return [num(x) or 0 for x in v.values()] if v else [0, 0]


def xids():
    return len(re.findall(r"NVRM: Xid", sh(["dmesg"])[1]))


def run_check(kind, seconds, gib, bdf, peaks):
    """Runs gpucheck while watching temperature. Returns a result dict."""
    res = {"result": "failed", "reason": "stopped without a result", "passes": 0}
    try:
        p = subprocess.Popen([GPUCHECK, kind, str(seconds), str(gib)], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True, bufsize=1)
    except OSError as e:
        res["reason"] = str(e)
        return res
    os.set_blocking(p.stdout.fileno(), False)
    start, tail, misses, last = time.time(), "", 0, ""
    while True:
        ended = p.poll() is not None
        try:
            chunk = p.stdout.read() or ""
        except (OSError, TypeError):
            chunk = ""
        tail += chunk
        *lines, tail = tail.split("\n")
        for line in lines:
            kv = {k: v.strip('"') for k, v in re.findall(r'(\w+)=("[^"]*"|\S+)', line)}
            if line.startswith("device"):
                res["sm"] = int(kv.get("sm", 0))
            elif line.startswith("covered"):
                res["covered"] = kv.get("gib")
            elif line.startswith("progress"):
                last = "%s passes, %s errors" % (kv.get("passes"), kv.get("errors"))
            elif line.startswith("error"):
                print("\n   ERROR in %s check: %s wrong values" % (kv.get("kind"), kv.get("words")))
            elif line.startswith("result"):
                res.update(result=kv["result"], reason=kv.get("reason", ""),
                           passes=int(kv.get("passes", 0)), gbps=kv.get("gbps", ""))
        if ended:
            break
        t = smi(bdf, ["temperature.gpu", "temperature.memory", "power.draw"])
        misses = 0 if t else misses + 1
        if t:
            core, mem, watts = (num(x) for x in t.values())
            for k, v in (("core", core), ("mem", mem), ("w", watts)):
                if v is not None:
                    peaks[k] = max(peaks.get(k, 0), v)
            print("\r   %3d / %d s   core %s C   memory %s C   %s W   %s      "
                  % (time.time() - start, seconds, t["temperature.gpu"], t["temperature.memory"],
                     t["power.draw"], last), end="", flush=True)
            if (core or 0) >= CORE_LIMIT or (mem or 0) >= MEM_LIMIT:
                p.kill()
                p.wait()
                res["result"] = "hot"
                break
        if misses >= 3 or time.time() - start > seconds + 60:
            p.kill()
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                pass
            res["reason"] = "the card stopped answering"
            break
        time.sleep(0.7)
    print()
    return res


def load_rows():
    try:
        with open(os.path.join(RESULTS, "results.csv"), newline="") as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def key_of(row):
    s = row.get("serial", "")
    return s if s and s not in ("[N/A]", "0") else row.get("uuid") or row.get("time")


def save(row):
    """One line per card: a retest replaces the earlier line. Every run stays in log.csv."""
    os.makedirs(RESULTS, exist_ok=True)
    log = os.path.join(RESULTS, "log.csv")
    fresh = not os.path.exists(log)
    with open(log, "a", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        if fresh:
            w.writeheader()
        w.writerow(row)
    rows = [r for r in load_rows() if key_of(r) != key_of(row)] + [row]
    rows.sort(key=lambda r: ({"BUY": 0, "RETEST": 1}.get(r["verdict"], 2), -int(r["score"] or 0)))
    tmp = os.path.join(RESULTS, "results.tmp")
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, os.path.join(RESULTS, "results.csv"))
    os.sync()
    return rows


def ranking(rows, current=None):
    print("\n CARDS SO FAR, best first (%d)" % len(rows))
    print("  #  %-10s %-7s %5s %7s %7s %9s" % ("label", "result", "score", "GB now", "GB max", "SM/max"))
    for i, r in enumerate(rows, 1):
        if current and i > 10 and key_of(r) != key_of(current):
            continue   # keep the report above on the screen; --rank shows them all
        print(" %2d%s %-10s %-7s %3s %s %7s %7s %9s" % (
            i, ">" if current and key_of(r) == key_of(current) else " ",
            (r["label"] or (r["serial"] or r["uuid"])[-6:])[:10], r["verdict"], r["score"], r["grade"],
            r["usable_gb"], r["max_gb"], "%s/%s" % (r["sm_active"], r["sm_max"])))


def report(r, row):
    f = r.get("fuses")
    print("\n" + "=" * 66)
    print("\033[%sm   %-62s \033[0m" % (COL[r["verdict"]], "%s    SCORE %s/100  GRADE %s" % (
        r["verdict"], row["score"] or "-", row["grade"] or "-")))
    print("=" * 66)
    print(" Card ............... %s, serial %s" % (cards.MODELS[r["model"]][0], row["serial"] or "?"))
    print(" Usable memory now .. %s GB%s" % (row["usable_gb"] or "?",
          ", all but a little checked" if (r.get("mem") or {}).get("result") == "pass" else ""))
    if f:
        extra = f["gb_max"] - max(r.get("usable", 0), min(f["gb_now"], f["gb_max"]))
        print(" Possible memory .... %d GB%s" % (f["gb_max"],
              "  (needs a fuse burn; the extra %d GB is UNTESTED)" % extra if r.get("usable") and extra > 0
              else "  (no further unlock)"))
        if f["gb_theory"] > f["gb_max"]:
            print(" In theory .......... %d GB  (never seen working, no driver support)" % f["gb_theory"])
        print(" Memory sections .... %d on, %d dead, of 12" % (f["parts_on"], f["parts_dead"]))
        print(" SMs working now .... %s" % (row["sm_active"] or "?"))
        print(" SMs possible ....... up to %d  (needs a fuse burn; the rest are UNTESTED)" % f["sm_max"])
    for key, name in (("mem", "Memory check"), ("stress", "Stress test")):
        t = r.get(key)
        if t:
            print(" %-20s %s, %d passes over %s GB" % (name + " " + "." * (19 - len(name)),
                  t["result"].upper(), t["passes"], t.get("covered", "?")))
    pk = r["peaks"]
    if pk:
        print(" Peaks .............. core %.0f C, memory %.0f C, %.0f W" % (
            pk.get("core", 0), pk.get("mem", 0), pk.get("w", 0)))
    for x in r["reasons"]:
        print(" WHY ................ " + x)
    for x in (f or {}).get("notes", []):
        print(" NOTE ............... " + x)
    if r["verdict"] == "RETEST":
        print(" Power off, reseat the card and its power cable, and try once more.")


def finish(r):
    """Works out the verdict, prints it and saves it."""
    r["verdict"], r["reasons"] = cards.verdict(r)
    f, info = r.get("fuses"), r.get("info") or {}
    sm = r.get("sm") or (f or {}).get("sm_fused", 0)
    total, grade = cards.score(f, sm) if f else ("", "")
    if r["verdict"] == "SKIP":
        total, grade = 0, "F"
    na = lambda s: "" if (s or "").startswith("[") else s or ""
    pk = r["peaks"]
    row = {"time": r["time"], "label": r.get("label", ""), "serial": na(info.get("serial")),
           "uuid": na(info.get("uuid")), "model": r["model"], "verdict": r["verdict"], "score": total,
           "grade": grade, "usable_gb": r.get("usable") or "", "max_gb": f["gb_max"] if f else "",
           "sm_active": sm or "", "sm_max": f["sm_max"] if f else "",
           "parts_on": f["parts_on"] if f else "", "parts_dead": f["parts_dead"] if f else "",
           "mem_result": (r.get("mem") or {}).get("result", ""),
           "mem_passes": (r.get("mem") or {}).get("passes", ""),
           "stress_result": (r.get("stress") or {}).get("result", ""),
           "peak_core_c": pk.get("core", ""), "peak_mem_c": pk.get("mem", ""), "peak_w": pk.get("w", ""),
           "vbios": na(info.get("vbios_version")),
           "link": "Gen%s x%s" % (info.get("pcie.link.gen.current", "?"), info.get("pcie.link.width.current", "?")),
           "reasons": "; ".join(r["reasons"]), "notes": "; ".join((f or {}).get("notes", []))}
    report(r, row)
    r["rows"] = save(row)
    r["row"] = row
    if r["verdict"] != "BUY":
        os.makedirs(os.path.join(RESULTS, "logs"), exist_ok=True)
        name = re.sub(r"\W", "", row["serial"] or row["uuid"] or row["time"])
        with open(os.path.join(RESULTS, "logs", name + ".txt"), "w") as out:
            out.write(sh(["dmesg"])[1])
        os.sync()
    ranking(r["rows"], row)


def check(bdf, model):
    r = {"model": model, "peaks": {}, "time": datetime.datetime.now().isoformat(" ", "seconds")}
    print("\n 1. Memory size and SMs")
    r["driver_ok"] = wait_driver(bdf)
    try:
        text = read_fuse_text(bdf)
        r["fuses"] = cards.read_fuses(cards.parse_words(text), model)
    except (OSError, ValueError) as e:
        r["fuses"], r["fuse_error"], text = None, str(e), ""
        print("   fuse reading failed: %s" % e)
    if r["driver_ok"]:
        r["info"] = smi(bdf, ["serial", "uuid", "vbios_version", "memory.total",
                              "pcie.link.gen.current", "pcie.link.width.current"]) or {}
        gib = (num(r["info"].get("memory.total")) or 0) / 1024
        r["usable"] = int(round(gib))
        want = cards.expected_gb(r["fuses"], model) if r["fuses"] else cards.MODELS[model][2]
        r["size_ok"] = abs(gib - want) <= want * 0.06
        print("   driver shows %.1f GB (expected about %d)" % (gib, want))
        # Persistence mode keeps the driver awake, or the limit is lost between commands.
        sh(["nvidia-smi", "-i", bdf, "-pm", "1"])
        # Without a working limit the card could draw far more than the test is meant to.
        rc, out = sh(["nvidia-smi", "-i", bdf, "-pl", str(WATTS)])
        limit = num((smi(bdf, ["power.limit"]) or {}).get("power.limit"))
        if limit is None or limit > WATTS + 1:
            print("   WARNING: could not set the %d W limit: %s" % (WATTS, out.strip()[:80]))
            r["no_limit"] = True
    if text:
        os.makedirs(os.path.join(RESULTS, "fuses"), exist_ok=True)
        inf = r.get("info") or {}
        ident = next((x for x in (inf.get("serial"), inf.get("uuid")) if x and not x.startswith("[")), r["time"])
        ident = re.sub(r"\W", "", ident)
        with open(os.path.join(RESULTS, "fuses", ident + ".txt"), "w") as f:
            f.write("\n".join(x for x in text.splitlines() if "CMPFUSE" in x) + "\n")
    f = r["fuses"]
    if f:
        print("   possible: %d GB, %d SMs" % (f["gb_max"], f["sm_max"]))
    early = f and cards.verdict(dict(r, mem={"result": "pass"}))[0] == "SKIP"
    if r["driver_ok"] and r["size_ok"] and not early:
        r["ecc0"], r["xid0"] = ecc(bdf), xids()
        print("\n 2. Memory check (%d s)" % MEM_SECONDS)
        r["mem"] = run_check("mem", MEM_SECONDS, r["usable"], bdf, r["peaks"])
        r["sm"] = r["mem"].get("sm")
        faults(r, bdf)
    finish(r)
    return r


def faults(r, bdf):
    r["new_ecc"] = any(a > b for a, b in zip(ecc(bdf), r["ecc0"]))
    r["xid"] = xids() > r["xid0"]


def getkey():
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        termios.tcflush(fd, termios.TCIFLUSH)
        tty.setcbreak(fd)
        select.select([fd], [], [])
        return os.read(fd, 1).decode(errors="ignore").lower()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def main():
    if "--rank" in sys.argv:
        ranking(load_rows())
        return 0
    print("\033[2J\033[H CMP 170HX BUYING CHECK   github.com/dconsorte/cmp170hx-tester\n"
          " Use at your own risk, no warranty. A pass is not a guarantee. See DISCLAIMER.md.")
    # The results partition can be a moment behind at start-up. Never save to the folder under it.
    for _ in range(10):
        if os.path.ismount(RESULTS):
            break
        sh(["mount", RESULTS])
        time.sleep(1)
    else:
        print("\n WARNING: the results partition did not open. Results stay on the tester's own\n"
              " partition. Photograph each result to be safe.")
    found = []
    for _ in range(10):
        found = find_card()
        if found:
            break
        time.sleep(1)
    r = None
    if len(found) == 1:
        try:
            r = check(*found[0])
        except Exception as e:  # keep the menu alive whatever a bad card does
            print("\n The check stopped unexpectedly: %r\n Treat this card as RETEST." % e)
    elif found:
        print("\n More than one CMP is fitted. Test one at a time.")
    else:
        print("\n\033[43;30m   NO CARD SEEN   \033[0m\n Power off. Reseat the card, the M.2 adapter and the power cable,\n"
              " and make sure the card's power supply is on before the PC. If it is\n"
              " still not seen a second time, skip this card.")
    while True:
        can = r and r["verdict"] == "BUY" and not r.get("no_limit")
        print("\n [P] power off for the next card" + ("   [L] label this card" if r and r.get("row") else "") +
              ("   [S] stress test %d s" % STRESS_SECONDS if can else "") + "   [T] terminal", flush=True)
        k = getkey()
        if k == "p":
            os.sync()
            print(" Powering off. Then switch off the card's power supply before you swap.")
            sys.stdout.flush()
            sh(["systemctl", "poweroff", "--force"], 15)
            time.sleep(10)
            try:  # a bad card can block a normal power-off; everything is saved already
                open("/proc/sysrq-trigger", "w").write("o")
            except OSError:
                print(" Hold the power button until the PC turns off.")
        elif k == "l" and r and r.get("row"):
            r["label"] = r["row"]["label"] = input(" Label (for example the box number): ").strip()[:20]
            r["rows"] = save(r["row"])
            ranking(r["rows"], r["row"])
        elif k == "s" and can:
            print("\n 3. Stress test (%d s, %d W)" % (STRESS_SECONDS, WATTS))
            r["stress"] = run_check("stress", STRESS_SECONDS, r["usable"], found[0][0], r["peaks"])
            faults(r, found[0][0])
            finish(r)
        elif k == "t":
            print(" Type exit to come back.")
            subprocess.call(["bash", "--login"])


if __name__ == "__main__":
    sys.exit(main())
