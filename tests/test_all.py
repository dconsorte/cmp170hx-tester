import os, sys, tempfile, unittest, csv, copy
from unittest import mock
P = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tester")
sys.path.insert(0, P)
os.environ["CMP_RESULTS"] = tempfile.mkdtemp()
import cards, cmpbuy
EX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "card1.txt")
C1 = open(EX).read()
W1 = cards.parse_words(C1)
W2 = cards.parse_words(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "card2.txt")).read())

def rec(w, model="20c2", **k):
    r = dict(model=model, fuses=cards.read_fuses(w, model), driver_ok=True, size_ok=True,
             mem={"result": "pass", "passes": 9}, peaks={}, time="t", usable=64)
    r.update(k); return r

class Fuses(unittest.TestCase):
    def test_card1(self):
        f = cards.read_fuses(W1, "20c2")
        self.assertEqual((f["gb_now"], f["gb_max"], f["sm_fused"], f["sm_max"]), (64, 64, 74, 124))
    def test_card2(self):
        f = cards.read_fuses(W2, "20c2")
        self.assertEqual((f["gb_now"], f["gb_max"], f["sm_fused"], f["sm_max"]), (64, 80, 74, 108))
    def test_dmesg_prefix(self):
        self.assertEqual(cards.parse_words("\n".join("[  1.0] " + x for x in C1.splitlines())), W1)
    def test_burned_80(self):
        f = cards.read_fuses(dict(W2, **{"fbp_disable.fused": 0x180}), "20c2")
        self.assertEqual((f["gb_now"], f["gb_max"], cards.expected_gb(f, "20c2")), (80, 80, 80))
    def test_10gb(self):
        w = dict(W1, **{"fbp_disable.fused": 0x180, "defective.fbp_defective": 0x180})
        f = cards.read_fuses(w, "2082"); self.assertEqual((f["gb_now"], f["gb_max"], cards.expected_gb(f, "2082")), (40, 40, 40))
        f = cards.read_fuses(dict(w, **{"defective.fbp_defective": 0}), "2082")
        self.assertEqual((f["gb_now"], f["gb_max"], cards.expected_gb(f, "2082")), (40, 48, 40))
    def test_bad_reads(self):
        for ch in ({"pmc_boot_0": 0xffffffff}, {"pmc_boot_0": 0x1b2000a1}, {"fbp_disable.fused": 0xbadf1100}):
            with self.assertRaises(ValueError): cards.read_fuses(dict(W1, **ch), "20c2")
        w = dict(W1); del w["gpc_disable.fused"]
        with self.assertRaises(ValueError): cards.read_fuses(w, "20c2")

class Score(unittest.TestCase):
    def test_any_80_beats_any_64(self):
        f80 = {"gb_max": 80, "sm_max": 60}; f64 = {"gb_max": 64, "sm_max": 128}; f40 = {"gb_max": 40, "sm_max": 128}
        self.assertGreater(cards.score(f80, 60)[0], cards.score(f64, 74)[0])
        self.assertGreaterEqual(cards.score({"gb_max": 64, "sm_max": 70}, 70)[0], cards.score(f40, 74)[0])
    def test_known_cards(self):
        self.assertEqual(cards.score(cards.read_fuses(W1, "20c2"), 74), (58, "C"))
        self.assertEqual(cards.score(cards.read_fuses(W2, "20c2"), 74), (91, "A"))
    def test_more_sm_is_better(self):
        s = [cards.score({"gb_max": 64, "sm_max": n}, 74)[0] for n in (80, 100, 124)]
        self.assertEqual(s, sorted(set(s)))

class Verdict(unittest.TestCase):
    def v(self, **k): return cards.verdict(rec(W1, **k))[0]
    def test_cases(self):
        self.assertEqual(self.v(), "BUY")
        self.assertEqual(self.v(mem={"result": "errors"}), "SKIP")
        self.assertEqual(self.v(mem={"result": "hot"}), "RETEST")
        self.assertEqual(self.v(mem=None), "RETEST")
        self.assertEqual(self.v(mem={"result": "failed"}), "RETEST")
        self.assertEqual(self.v(size_ok=False, mem=None), "RETEST")
        self.assertEqual(self.v(driver_ok=False, size_ok=False, mem=None), "RETEST")
        self.assertEqual(self.v(new_ecc=True), "SKIP")
        self.assertEqual(self.v(xid=True), "RETEST")
        self.assertEqual(self.v(stress={"result": "errors"}), "SKIP")
        self.assertEqual(self.v(fuses=None, fuse_error="x"), "RETEST")
        few = dict(W1, **{"fbp_disable.fused": 0x3f, "defective.fbp_defective": 0x3f})
        self.assertEqual(cards.verdict(rec(few))[0], "SKIP")
    def test_96(self):
        f = cards.read_fuses(dict(W2, **{"defective.fbp_defective": 0}), "20c2")
        self.assertEqual((f["gb_theory"], f["gb_max"]), (96, 80))

SMI = {"serial": "123", "uuid": "GPU-1", "vbios_version": "92", "memory.total": "65536",
       "pcie.link.gen.current": "2", "pcie.link.width.current": "2", "temperature.gpu": "50",
       "temperature.memory": "60", "power.draw": "140", "power.limit": "150",
       "ecc.errors.corrected.volatile.total": "0", "ecc.errors.uncorrected.volatile.total": "0"}

class Flow(unittest.TestCase):
    """The whole program with a stand-in card and a stand-in gpucheck."""
    def go(self, gc, smi=None, fuse=C1, model="20c2"):
        s = dict(SMI, **(smi or {}))
        fake = os.path.join(tempfile.mkdtemp(), "gc")
        open(fake, "w").write("#!/bin/sh\n" + gc); os.chmod(fake, 0o755)
        with mock.patch.multiple(cmpbuy, GPUCHECK=fake, smi=lambda b, f: {k: s[k] for k in f},
                read_fuse_text=lambda b: fuse, sh=lambda *a, **k: (0, "")):
            return cmpbuy.check("0000:01:00.0", model)
    OK = 'echo \'device name="x" sm=74 memory_gib=64\'; echo "covered gib=63 of=64"; echo "result=pass passes=5 gbps=900"\n'
    def test_pass(self):
        r = self.go(self.OK); self.assertEqual(r["verdict"], "BUY"); self.assertEqual(r["sm"], 74)
        self.go(self.OK); self.assertEqual(len([x for x in cmpbuy.load_rows() if x["serial"] == "123"]), 1)
    def test_errors(self):
        self.assertEqual(self.go('echo "error kind=address words=3"; echo "result=errors passes=1"; exit 1', {"serial": "E"})["verdict"], "SKIP")
    def test_hot(self):
        r = self.go("sleep 30\n", {"temperature.memory": "86", "serial": "H"})
        self.assertEqual((r["verdict"], r["mem"]["result"]), ("RETEST", "hot"))
    def test_crash(self): self.assertEqual(self.go("exit 139\n", {"serial": "C"})["verdict"], "RETEST")
    def test_wrong_size(self):
        r = self.go(self.OK, {"memory.total": "8192", "serial": "W"}); self.assertEqual(r["verdict"], "RETEST"); self.assertIsNone(r.get("mem"))
    def test_dead_fuses(self): self.assertEqual(self.go(self.OK, {"serial": "F"}, fuse="")["verdict"], "RETEST")
    def test_no_power_limit(self): self.assertTrue(self.go(self.OK, {"power.limit": "250", "serial": "P"})["no_limit"])

if __name__ == "__main__": unittest.main()
