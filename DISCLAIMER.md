# Disclaimer and Agreement

**Read this before cloning, downloading, building, or running anything in this repository. By doing any of
those things, you agree to everything below. If you do not agree, do not use this repository.**

## Use entirely at your own risk

This repository provides a script that **erases a USB drive** and makes it into a bootable test system. That
system runs an **unofficial, modified NVIDIA kernel driver** as root and puts a graphics card under load. All of
it is provided **"AS IS", without warranty of any kind**, express or implied, including but not limited to the
warranties of merchantability, fitness for a particular purpose, accuracy, and non-infringement.

You are solely responsible for anything you do with this material. **You assume all risk.**

## No liability

To the maximum extent permitted by law, the author and contributors of this repository are **not liable** for
any damage or loss of any kind arising from the use of, or inability to use, this repository or anything it
links to, including but not limited to:

- **damaged, bricked, degraded, or destroyed hardware** (GPUs, cards, motherboards, adapters, power supplies,
  or anything else),
- **money lost on a card you bought, sold, or turned down** because of a result, score, or verdict,
- data loss, including erasing the wrong drive, downtime, lost work, or lost revenue,
- disputes between buyers and sellers,
- fire, electric shock, personal injury or property damage,
- any direct, indirect, incidental, special, consequential, or punitive damages.

This applies even if the author has been advised of the possibility of such damage.

## A result is not a guarantee, and not advice

- **BUY, SKIP, RETEST, the score and the grade are automatic labels from a short test.** They are not purchase,
  investment, or financial advice, and not a valuation.
- **A pass does not prove that a card is good.** A two-minute check can miss faults that show up later, when
  hot, or under other kinds of work. Run a much longer test before you rely on a card.
- **A failure does not prove that a card is bad, or that a seller did anything wrong.** Adapters, power, cooling,
  the PC, or a bug in this tester can cause one.
- **"Possible" memory and SMs are read from fuses and are not tested.** Reaching them needs a permanent,
  irreversible hardware modification by third-party methods that can destroy the card and may not work.
- Results can be faked or altered. Do not rely on a screenshot or photo alone.

## The information may be wrong

Register offsets, masks, memory sizes, and interpretations here come from **community reverse-engineering, not
from NVIDIA documentation**, and may be incomplete, outdated, or simply **incorrect**. Hardware varies from card
to card. Verify everything independently before you rely on it.

## What this software does

- `build-usb.sh` **erases the USB drive you confirm** and may install a few standard build tools on the PC you run
  it on. Check the drive it shows you before you type `ERASE`.
  The drive it suggests is only a guess from size and file count, and **it can be wrong**. What you erase is your
  choice.
- The test system **turns on memory and features that NVIDIA disabled** on this product. This can cause
  instability, crashes, or wrong results. It does **not** write fuses, flash firmware, or glitch the card.
- It asks the card for a 150 W limit and stops at 75 C core or 85 C memory. **These limits may fail.** Short power
  spikes well above the limit are normal. You are responsible for proper cooling, power, and cables.
- **Never connect or remove a card while anything is powered.**
- Turning Secure Boot off **weakens your PC's boot security**. That decision and its consequences are yours.

## Your responsibilities

Modified drivers may **void warranties**, may **violate the manufacturer's terms or license agreements**, and may
be **restricted or illegal in your jurisdiction**. You are responsible for determining what is lawful and
permitted for you, and for complying with it. You represent that you own the hardware you operate on, or have
**the owner's permission to test it**.

## Not professional advice

Nothing here is legal, financial, engineering, or other professional advice. This project is not affiliated with
or endorsed by NVIDIA, or by any marketplace or seller.

## Agreement

**By cloning, downloading, building, running, or otherwise using any part of this repository, you acknowledge
that you have read and understood this disclaimer and agree to be bound by it, and you release the author and
contributors from any and all liability arising from your use of it.**

The build script asks you to confirm acceptance before it does anything.
