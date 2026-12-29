"""Reads fuse words into plain numbers, and scores a card. No hardware access here.

USE AT YOUR OWN RISK. No warranty. Register meanings are community research, not NVIDIA
documentation, and may be wrong. See DISCLAIMER.md.      SPDX-License-Identifier: MIT
"""

MODELS = {"20c2": ("CMP 170HX 8GB model", 8, 64), "2082": ("CMP 170HX 10GB model", 4, 40)}
SLOTS = 12          # memory partitions on the chip
FULL_SM = 128


def bits(x):
    return bin(x).count("1")


def parse_words(text):
    words = {}
    for line in text.splitlines():
        p = line.split()
        if "CMPFUSE" in p:
            p = p[p.index("CMPFUSE"):]
            if len(p) == 4:
                try:
                    words[p[1]] = int(p[3], 16)
                except ValueError:
                    pass
    return words


def read_fuses(words, model):
    """Returns a dict, or raises ValueError when the reading can't be trusted."""
    need = ["pmc_boot_0", "fbp_disable.fused", "defective.fbp_defective",
            "gpc_disable.fused", "defective.gpc_defective"]
    need += ["tpc_gpc%d_disable.fused" % n for n in range(8)]
    need += ["defective.tpc_gpc%d_defective" % n for n in range(8)]
    missing = [n for n in need if n not in words]
    if missing:
        raise ValueError("fuse reading is incomplete (%d values missing)" % len(missing))
    if words["pmc_boot_0"] == 0xffffffff:
        raise ValueError("the card did not answer the fuse reading")
    if words["pmc_boot_0"] >> 20 != 0x170:
        raise ValueError("this is not a GA100 chip (boot=0x%08x)" % words["pmc_boot_0"])
    # Unreadable registers come back as ffffffff or badfxxxx, never as a real mask.
    for n in need[1:]:
        if words[n] >> 12:
            raise ValueError("fuse value %s is not believable (0x%08x)" % (n, words[n]))

    _, gb_per, _ = MODELS[model]
    off, dead = words["fbp_disable.fused"], words["defective.fbp_defective"]
    on = SLOTS - bits(off)
    good = SLOTS - bits(dead)
    gpc_off, gpc_dead = words["gpc_disable.fused"], words["defective.gpc_defective"]
    active_tpc = max_tpc = 0
    for n in range(8):
        t_off = words["tpc_gpc%d_disable.fused" % n] & 0xff
        t_dead = words["defective.tpc_gpc%d_defective" % n] & 0xff
        if not gpc_off >> n & 1:
            active_tpc += 8 - bits(t_off)
        if not gpc_dead >> n & 1:
            max_tpc += 8 - bits(t_dead)

    f = {"parts_on": on, "parts_dead": bits(dead), "parts_good": good,
         "gb_now": on * gb_per, "gb_theory": good * gb_per, "sm_fused": active_tpc * 2, "sm_max": max_tpc * 2, "notes": []}
    if off & dead != dead:
        f["notes"].append("a memory section marked defective is switched ON")
    if model == "20c2":
        # What today's 80 GB driver can use: 10 good sections. 12 has never been seen.
        f["gb_max"] = 80 if good >= 10 else 64 if good >= 8 else good * gb_per
        if good == 12:
            f["notes"].append("all 12 sections look good: 96 GB in theory, but no card is known "
                              "to have reached it. Scored as 80")
        elif good == 11:
            f["notes"].append("11 good sections is unusual. Scored as 80")
        elif good == 9:
            f["notes"].append("9 good sections: only 64 GB is usable")
    else:
        f["gb_max"] = 48 if good == 12 else 40 if good >= 10 else good * gb_per
        if good == 12:
            f["notes"].append("48 GB is unproven. No public example was found")
    f["gb_max"] = max(f["gb_max"], min(f["gb_now"], 80))
    return f


MEMORY_POINTS = ((80, 70), (64, 30), (48, 12), (40, 0))


def score(f, sm_active):
    """0-100. Memory potential counts most, so any 80 GB card beats any 64 GB card.

    memory potential  up to 70   (80 GB 70, 64 GB 30, 48 GB 12, 40 GB 0)
    SM potential      up to 25   (70 SMs 0, 128 SMs 25)
    SMs working now   up to 5    (74 or more 5)
    """
    mem = next((p for gb, p in MEMORY_POINTS if f["gb_max"] >= gb), 0)
    pot = 25.0 * min(max(f["sm_max"] - 70, 0), 58) / 58
    act = 5.0 * min(sm_active, 74) / 74
    total = int(round(mem + pot + act))
    grade = "A" if total >= 85 else "B" if total >= 70 else "C" if total >= 50 else "D"
    return total, grade


def expected_gb(f, model):
    """Memory the driver should show right now for this card."""
    if model == "20c2":
        return 80 if f["parts_on"] == 10 else 64
    return 48 if f["parts_on"] == 12 and f["parts_dead"] == 0 else 40


def verdict(r):
    """r: dict with fuses, driver_ok, size_ok, mem, stress, new_ecc, xid. -> (word, reasons)"""
    skip, retest = [], []
    f = r.get("fuses")
    if f is None:
        retest.append(r.get("fuse_error") or "the fuses could not be read")
    else:
        least = 8 if r["model"] == "20c2" else 10
        if f["parts_on"] < least:
            skip.append("only %d of 12 memory sections are on (needs %d)" % (f["parts_on"], least))
        if any("marked defective is switched ON" in n for n in f["notes"]):
            skip.append("a dead memory section is switched on")
    if not r.get("driver_ok"):
        retest.append("the driver could not start the card")
    elif not r.get("size_ok"):
        retest.append("the card shows the wrong memory size")
    for key, label in (("mem", "memory check"), ("stress", "stress test")):
        t = r.get(key)
        if t is None:
            if key == "mem" and r.get("driver_ok") and r.get("size_ok"):
                retest.append("the memory check has not finished")
            continue
        if t["result"] == "errors":
            skip.append("%s found errors" % label)
        elif t["result"] == "hot":
            retest.append("%s stopped: too hot (check the fan and shroud)" % label)
        elif t["result"] != "pass":
            retest.append("%s did not finish: %s" % (label, t.get("reason", "unknown")))
    if r.get("new_ecc"):
        skip.append("the card corrected or reported memory errors (ECC)")
    if r.get("xid"):
        retest.append("the driver logged a GPU fault")
    if skip:
        return "SKIP", skip + retest
    if retest:
        return "RETEST", retest
    return "BUY", []
