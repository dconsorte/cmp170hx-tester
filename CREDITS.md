# Credits

This tester stands on other people's work. Please credit and support them.

- **[cmpunlocker](https://github.com/amoghmunikote/cmpunlocker)** by Amogh Munikote and contributors:
  the driver patches that unlock the memory. Without them a stock driver shows only 8 or 10 GB.
- **[cmp170hx-8gb-vfi-tools](https://github.com/darkmaniac7/cmp170hx-8gb-vfi-tools)** by darkmaniac7:
  the per-card 80 GB patch, and the notes on which memory partitions can come back.
- **[cmp170hx-ffcalc](https://github.com/sayhellotojungle/cmp170hx-ffcalc)** by sayhellotojungle:
  the GA100 fuse map that every register offset here comes from.
- **[kmike](https://github.com/amoghmunikote/cmpunlocker/pull/35)** and
  **[rjohny55](https://github.com/amoghmunikote/cmpunlocker/pull/65)**: earlier work on PCIe Gen2.
- **[open-gpu-kernel-modules](https://github.com/NVIDIA/open-gpu-kernel-modules)** by NVIDIA: the driver source.

From the same author: [CMP 170HX Fuse Check](https://github.com/dconsorte/cmp170hx-fuse-check) and the
[Gen2 fix](https://github.com/dconsorte/cmpunlocker-gen2).

If you are listed here and want your entry changed or removed, open an issue.

## Licenses

The tester, build script and documentation are MIT ([`LICENSE`](LICENSE)). Everything in `driver/` is
GPL-2.0 ([`driver/LICENSE`](driver/LICENSE)). NVIDIA's files are downloaded from NVIDIA when you build
the drive, and stay under NVIDIA's own license.
