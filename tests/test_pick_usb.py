# Tests for the drive list. The fake drives are plain data, so no USB drive is needed.
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import pick_usb as p


def node(size, parts=(), model="Stick", **kw):
    kids = [dict(path="/dev/sdx%d" % (i + 1), type="part", size=x.get("size", size), fstype=x.get("fs"),
                 label=x.get("label"), mountpoints=[x.get("at")]) for i, x in enumerate(parts)]
    n = dict(path="/dev/sdx", type="disk", tran="usb", size=size, model=model, fstype=None, label=None,
             mountpoints=[None])
    n.update(kw)
    if kids:
        n["children"] = kids
    return n


def drive(size, parts=(), looks=(), path="usb-x", blank=False, **kw):
    """looks = what each partition holds: (files, bytes, names, finished, readable) or None."""
    with mock.patch.object(p, "look_at_partition", side_effect=list(looks)), \
            mock.patch.object(p, "all_zero", return_value=blank):
        return p.inspect(path, node(size, parts, **kw))


def held(files, size=0, names=(), done=True, ok=True):
    return files, size, list(names), done, ok


FAT = [{"fs": "vfat"}]


class Pick(unittest.TestCase):
    def test_small_empty_drive_is_suggested(self):
        big_empty = drive(256e9, FAT, [held(0)], "big")
        small_full = drive(16e9, FAT, [held(900, 9e9)], "full")
        small_empty = drive(32e9, FAT, [held(3, 1000)], "good")
        r = p.rank([big_empty, small_full, small_empty])
        self.assertEqual([d["path"] for d in r], ["good", "big", "full"])
        self.assertEqual(p.suggestion(r)["path"], "good")

    def test_nothing_suggested_when_all_hold_files(self):
        r = p.rank([drive(16e9, FAT, [held(900)]), drive(64e9, FAT, [held(2, 40e9)])])
        self.assertIsNone(p.suggestion(r))

    def test_unreadable_is_never_suggested(self):
        for d in (drive(16e9, [{"fs": "crypto_LUKS"}], [None]), drive(16e9, [{}]),
                  drive(16e9, FAT, [held(0, ok=False)])):
            self.assertEqual(d["level"], 3)
            self.assertIsNone(p.suggestion([d]))

    def test_no_format(self):
        blank, secret = drive(16e9, blank=True), drive(16e9)
        self.assertEqual((blank["level"], secret["level"]), (0, 3))
        self.assertIn("blank", blank["notes"][0])
        self.assertIsNone(p.suggestion([secret]))

    def test_uncounted_files_mean_many(self):
        self.assertEqual(drive(16e9, FAT, [held(5, done=False)])["level"], 2)

    def test_too_small_and_in_use(self):
        small = drive(4e9, FAT, [held(0)])
        system = drive(64e9, [{"fs": "ext4", "at": "/"}], [held(0)])
        desktop = drive(64e9, [{"fs": "vfat", "at": "/media/me/STICK"}], [held(0)])
        self.assertIn("too small", small["busy"])
        self.assertIn("in use", system["busy"])
        self.assertEqual(desktop["busy"], "")
        self.assertIsNone(p.suggestion(p.rank([small, system])))

    def test_old_tester_drive_warns_about_results(self):
        parts = [{"fs": "vfat", "label": "CMPBOOT"}, {"fs": "vfat", "label": "CMPRESULTS"},
                 {"fs": "ext4", "label": "cmproot"}]
        used = drive(64e9, parts, [held(3, 100, ["README.TXT", "log.csv", "results.csv"])])
        self.assertEqual((used["files"], used["level"]), (2, 0))
        self.assertIn("COPY ITS SAVED RESULTS", used["notes"][0])
        self.assertNotIn("COPY", drive(64e9, parts, [held(1, 100, ["README.TXT"])])["notes"][0])

    def test_choose(self):
        a, b, c = drive(16e9, FAT, [held(0)], "a"), drive(32e9, FAT, [held(0)], "b"), drive(4e9, FAT, [held(0)], "c")
        r = p.rank([c, b, a])

        def pick(best, *answers):
            it = iter(answers)
            with mock.patch("sys.stderr"):
                d = p.choose(r, best, lambda q: next(it))
            return d and d["path"]
        self.assertEqual(pick(a, "\n"), "a")
        self.assertEqual(pick(a, "2"), "b")
        self.assertIsNone(pick(a, "q"))
        self.assertEqual(pick(a, "3", "9", "x", "0", "-1", "1"), "a")
        self.assertEqual(pick(None, "", "2"), "b")      # Enter does nothing without a suggestion

    def test_names_cannot_control_the_terminal(self):
        d = drive(16e9, FAT, [held(1, 5, ["\x1b[2Jevil\n"])], model="A\x1b[31mB")
        self.assertNotIn("\x1b", "".join(p.describe(d)))


if __name__ == "__main__":
    unittest.main()
