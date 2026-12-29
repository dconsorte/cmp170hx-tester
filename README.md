# CMP 170HX Tester: check a used card's memory and cores before you buy

[![Sponsor on GitHub](https://img.shields.io/badge/Sponsor-GitHub-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/dconsorte)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-ffdd00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/consorte)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue)](LICENSE)

**A bootable USB drive that tests an NVIDIA CMP 170HX in about 4 minutes.** Plug in the card, start the PC, and
the test runs by itself. It unlocks the card's memory, writes and checks nearly all of it for 2 minutes, reads how
many cores (SMs) work, and shows **BUY, SKIP or RETEST** with a score. Test a stack of cards and it ranks them.

It's made for buying used cards in person: no typing, no internet, and nothing permanent is changed on the card.

**Website:** [dconsorte.github.io/cmp170hx-tester](https://dconsorte.github.io/cmp170hx-tester/)

> ⚠️ **Read [`DISCLAIMER.md`](DISCLAIMER.md) first.** Using this repo means you accept it. Building the drive
> **erases a USB drive**. The drive runs an **unofficial, modified NVIDIA driver**. A pass is **not a guarantee**,
> and BUY is **not advice**.

> **Only need the fuses?** [CMP 170HX Fuse Check](https://github.com/dconsorte/cmp170hx-fuse-check) reads them on a
> PC that already runs Linux, with no load on the card. It suits a remote seller, but it doesn't test the memory.

## What the result looks like

Sample output for an 8 GB model that could reach 80 GB:

```
==================================================================
   BUY    SCORE 91/100  GRADE A
==================================================================
 Card ............... CMP 170HX 8GB model, serial (hidden)
 Usable memory now .. 64 GB, all but a little checked
 Possible memory .... 80 GB  (needs a fuse burn; the extra 16 GB is UNTESTED)
 Memory sections .... 8 on, 2 dead, of 12
 SMs working now .... 74
 SMs possible ....... up to 108  (needs a fuse burn; the rest are UNTESTED)
 Memory check ....... PASS, 431 passes over 63.08 GB
 Peaks .............. core 55 C, memory 69 C, 214 W

 CARDS SO FAR, best first (1)
  #  label      result  score  GB now  GB max    SM/max
  1> box 1      BUY      91 A      64      80    74/108
```

## What it checks

| Step | Time | What it does |
|---|---|---|
| 1. Size and SMs | seconds | Reads the fuses, and confirms the unlocked memory size and working SMs |
| 2. Memory check | 2 min | Fills nearly all the memory with patterns, then reads all of it back, hundreds of times. Catches bad bits, and memory that isn't really there |
| 3. Stress test | 90 s, optional | Compute and memory together. Press **S** after a pass |

It asks for a 150 W limit, and stops at 75 °C core or 85 °C memory.

| Result | Meaning |
|---|---|
| **BUY** | The card passed. Use the score to decide what it's worth to you |
| **SKIP** | Memory or compute errors, or too few working memory sections |
| **RETEST** | Something else went wrong, such as heat, a driver fault or a bad connection. Reseat the card and try once more |

## What you need

- **A PC** with an M.2 (NVMe) or PCIe slot, UEFI start-up, 8 GB of RAM or more, and **its own video output**. The
  CMP has none. A mini PC works well.
- **Secure Boot off**, and **Above 4G Decoding on** if the BIOS offers it.
- **Any USB drive of 8 GB or more.** It will be erased. 16 GB or more is the safer choice, see
  [what has been tested](#what-has-been-tested-so-far).
- **To make the drive:** Ubuntu or Debian on a 64-bit Intel or AMD PC, with internet and about 10 GB free.
- **For an M.2 slot:** an M.2 to PCIe adapter, and a power supply for the card.
- **The right power cable:** the card takes an **8-pin EPS (CPU-style)** plug. A PCIe plug can damage it.
- **A strong fan on the card.** It has no fan of its own.

## Make the USB drive

```bash
git clone https://github.com/dconsorte/cmp170hx-tester && cd cmp170hx-tester && sudo ./build-usb.sh
```

Type `I ACCEPT`. The script then lists every USB drive on the PC with its size, how many files it holds and what
they are. It suggests the **smallest drive with few or no files**. It never suggests a drive that is full of files or
that it can't read. Press Enter to take the suggestion, or type another number:

```
  1) 31 GB  SanDisk Ultra  (/dev/sdc)   <-- SUGGESTED
     empty or nearly empty: 2 files, 14 KB
     holds: notes.txt, readme.pdf

  2) 1.0 TB  Backup Drive  (/dev/sdb)
     MANY FILES: more than 20000 files, 410 GB
     holds: Documents/, Music/, Photos/
```

It shows the drive once more, and nothing is erased until you type `ERASE`. To only see the list, run
`sudo ./build-usb.sh --list`.

It downloads Ubuntu and NVIDIA's files, and
compiles the driver, so allow **about an hour** on a small PC. It leaves your PC's own drives and start-up settings
alone, apart from installing a few standard build tools if they're missing.

Building again erases earlier results, so copy them off first.

## Test a card

1. With everything off, fit the card, its power cable and its fan.
2. Turn on the card's power supply, then the PC. Start from the USB drive. Put USB first in the BIOS boot order
   so this happens by itself for every card.
3. Wait for the result.
4. Press a key: **S** stress test, **L** label the card, **P** power off, **T** terminal.
5. Turn off the card's power supply before you swap cards. **Never swap a card while anything is powered.**

Results are saved on the drive's `CMPRESULTS` partition, which opens on any PC: `results.csv` has one line per card,
best first. **The files contain card serial numbers**, so remove those before you share anything.

## How the score works

| Part | Points |
|---|---|
| Possible memory | 80 GB = 70, 64 GB = 30, 48 GB = 12, 40 GB = 0 |
| Possible SMs | 0 at 70 SMs, up to 25 at 128 |
| SMs working now | up to 5, full marks at 74 |

A is 85 or more, B is 70, C is 50, and D is below that. SKIP always scores 0. Memory comes first on purpose: any
80 GB card beats any 64 GB card. To change the weights, edit `score()` in [`tester/cards.py`](tester/cards.py).

## FAQ

### How do I test a CMP 170HX before buying it?
Meet the seller with this drive, a mini PC, an adapter, a power supply and a fan. Test the card in front of them
before you pay. If you can't meet, ask for a [Fuse Check](https://github.com/dconsorte/cmp170hx-fuse-check) report,
but remember that a screenshot can be faked. Use a payment method with buyer protection.

### Do I need a special PC, or does any Linux PC work?
The drive starts its own small Linux system, so the PC you test on can have any operating system, or none.
It needs a 64-bit Intel or AMD processor, UEFI start-up with Secure Boot off, a free M.2 or PCIe slot, and its own video output.
Some BIOSes can't map a card with this much memory, so try it with one card before a big visit.
You need an Ubuntu or Debian PC only once, to make the drive.

### How much memory does a CMP 170HX really have?

| Card | Stock driver | Unlocked, no hardware work | After a permanent fuse burn |
|---|---|---|---|
| 8 GB model (`10de:20c2`) | 8 GB | 64 GB | 80 GB on some cards |
| 10 GB model (`10de:2082`) | 10 GB | 40 GB | 48 GB, unproven |

### Can it test the extra 16 GB on an 80 GB card?
Not on an unmodified card. That memory is switched off until its fuses are burned, so "possible" is a rating, not a
test. The author of the 80 GB patch reports that about 1 in 10 burned cards has only 64 GB usable.

### Can a CMP 170HX reach 96 GB?
Don't count on it. [One lab's notes](https://github.com/darkmaniac7/cmp170hx-8gb-vfi-tools/blob/main/docs/FUSES.md)
say no card has reached it, and every card they read had two dead memory sections.

### Does a pass mean the card is good?
It means the test found no fault in a few minutes. It catches clearly bad cards, not every weak one. Run a test of
an hour or more before you rely on a card, and agree on a return window if you can.

### Does it change the card?
Nothing it does survives a power-off. It doesn't burn fuses, flash firmware or glitch the card.

### Can I swap cards without shutting down?
No. Shut down and cut the card's power every time, or you can damage the card and the PC.

### It says NO CARD SEEN
Check the card's power supply is on before the PC, then the adapter, the cable and the seating. Many M.2 slots
disappear when they're empty at start-up, so a full restart is needed.

## What has been tested so far

- **On a real card:** one 8 GB model in the M.2 slot of an Intel N100 mini PC. The 64 GB size, 74 SMs, the fuse
  reading and the 2-minute memory check all worked, with no errors.
- **In a virtual PC and in simulation:** building and starting the drive, plus simulated memory errors, missing
  memory, overheating, crashes and bad fuse readings.
- **Not tested on real hardware:** the drive list and an 8 GB USB drive, the 10 GB model, cards already modified to 80 or 48 GB, a card known to be bad,
  and the stress test.

The compiled driver on that mini PC was built separately from the same patches. This version of `build-usb.sh` was
tested on a disk image, without its step that installs NVIDIA's own files. Please report how it goes for you in
Issues, good or bad, with serial numbers removed.

## How it works

- [`build-usb.sh`](build-usb.sh) makes a small Ubuntu 24.04 system with kernel 6.14 and NVIDIA 615.71.09.
- [`driver/`](driver/) holds the patches that unlock the memory, from
  [cmpunlocker](https://github.com/amoghmunikote/cmpunlocker) and others.
- [`tester/gpucheck.c`](tester/gpucheck.c) is the memory check and stress test. It works entirely on the GPU, so a
  slow PCIe link doesn't matter.
- [`tester/cards.py`](tester/cards.py) turns the fuses into sizes, SM counts and a score.
- Run the tests with `python3 -B tests/test_all.py` and `python3 -B tests/test_pick_usb.py`. They need no card.
- [`pick_usb.py`](pick_usb.py) lists the USB drives and suggests one. It only reads them.

## Related tools

- [CMP 170HX Fuse Check](https://github.com/dconsorte/cmp170hx-fuse-check): a read-only report for buyers and sellers
- [CMP 170HX Gen2 fix](https://github.com/dconsorte/cmpunlocker-gen2): for cards stuck at PCIe Gen1

## Support this project

If this saved you from a bad card, a small sponsorship or a coffee helps pay for testing on more hardware.

[![Sponsor on GitHub](https://img.shields.io/badge/Sponsor-GitHub-ea4aaa?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/dconsorte)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-ffdd00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/consorte)

## Credits, license and disclaimer

The unlock is the work of others: see [`CREDITS.md`](CREDITS.md). The tester is [MIT](LICENSE), and the driver patches
are [GPL-2.0](driver/LICENSE). Provided "AS IS", with no warranty and no liability. By using it you accept
[`DISCLAIMER.md`](DISCLAIMER.md). Not affiliated with NVIDIA or any marketplace.
