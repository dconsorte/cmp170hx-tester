# Driver patches

`build-usb.sh` applies these, in the order in `patches/series`, to NVIDIA
[open-gpu-kernel-modules 615.71.09](https://github.com/NVIDIA/open-gpu-kernel-modules/tree/615.71.09)
and compiles the result for the USB drive only. Your PC's own driver is not touched.

They come from [cmpunlocker](https://github.com/amoghmunikote/cmpunlocker) through the
[Gen2 fork](https://github.com/dconsorte/cmpunlocker-gen2), plus these:

| Patch | What it adds |
|---|---|
| `fb-geometry-80g.patch` | 80 GB for an 8 GB model with exactly 10 of 12 partitions on, else 64 GB. From [cmp170hx-8gb-vfi-tools](https://github.com/darkmaniac7/cmp170hx-8gb-vfi-tools) |
| `fb-geometry-48g.patch` | 48 GB for a 10 GB model with all 12 partitions on, else 40 GB |
| `sm-report.patch` | One log line with the SMs on, and the most the chip can have |
| `bar1-resize-one-at-a-time.patch` | Starts several cards one at a time, so they don't clash over address space |

The 80 GB and 48 GB paths have not been run on real hardware by this project.

License: GPL-2.0, see [`LICENSE`](LICENSE). No warranty: see [`DISCLAIMER.md`](../DISCLAIMER.md).
