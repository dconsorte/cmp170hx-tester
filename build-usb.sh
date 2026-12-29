#!/bin/bash
# Builds the CMP 170HX tester on a USB drive. ERASES THAT DRIVE.
#   sudo ./build-usb.sh                              (lists your USB drives, suggests one, asks before erasing)
#   sudo ./build-usb.sh --list                       (only lists them)
#   sudo ./build-usb.sh /dev/disk/by-id/usb-...      (or say which one)
# This PC's own drives, boot files and boot list are not touched.
#
# USE AT YOUR OWN RISK. No warranty, no liability. This erases a drive, and the drive it makes
# runs an unofficial, modified NVIDIA driver as root. By running this you accept DISCLAIMER.md.
# https://github.com/dconsorte/cmp170hx-tester      SPDX-License-Identifier: MIT
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
KVER=6.14.0-37-generic
NV=615.71.09
RUN=NVIDIA-Linux-x86_64-$NV.run
RUN_SHA=cdceed22bbeb61248d1a6deabc2596673e3a6501698ee71ac8d2fdc28f3b70fe
URL=https://us.download.nvidia.com/XFree86/Linux-x86_64/$NV/$RUN
SRC_TAR=open-gpu-kernel-modules-$NV.tar.gz
SRC_SHA=caf48cda7d5fe7374d1d24ca4a90efb4dc783eefabfad5fa4b64fdc24213b62a
SRC_URL=https://github.com/NVIDIA/open-gpu-kernel-modules/archive/refs/tags/$NV.tar.gz
MIN=7400000000      # smallest drive, bytes (sold as 8 GB)
MIRROR=${MIRROR:-http://archive.ubuntu.com/ubuntu}
die() { echo "STOPPED: $*" >&2; exit 1; }
say() { echo; echo "== $*"; }

[ "$(id -u)" = 0 ] || die "run with sudo"
command -v python3 >/dev/null || die "python3 is missing: sudo apt install python3"
if [ "${1:-}" = --list ]; then exec python3 "$HERE/pick_usb.py"; fi
cat <<'EOT'
=====================================================================
 cmp170hx-tester - makes a bootable CMP 170HX test drive
 USE AT YOUR OWN RISK. No warranty. The author is NOT responsible for
 any damage, bricked cards, data loss, bad purchases, or wrong results.
 This ERASES a USB drive and puts an unofficial NVIDIA driver on it.
 Full terms: DISCLAIMER.md
=====================================================================
EOT
if [ "${ACCEPT_RISK:-0}" != 1 ]; then
	[ -t 0 ] || die "not interactive: set ACCEPT_RISK=1 to confirm that you accept DISCLAIMER.md"
	read -r -p "Type 'I ACCEPT' to continue: " a; [ "$a" = "I ACCEPT" ] || die "not accepted; nothing was changed"
fi
if [ $# = 0 ]; then
	[ -t 0 ] || die "not interactive: give the drive's path, see: sudo ./build-usb.sh --list"
	pick=$(python3 "$HERE/pick_usb.py" --choose) || exit 1
	set -- "$pick"
fi
TEST=${CMP_TEST_IMAGE:-0}      # 1 = target is a loop device, for testing this script
if [ "$TEST" = 0 ]; then
	case "$1" in /dev/disk/by-id/usb-*) ;; *) die "use the /dev/disk/by-id/usb-... path";; esac
	case "$1" in *-part[0-9]*) die "give the whole drive, not a partition";; esac
fi
DEV=$(readlink -f "$1")
[ -b "$DEV" ] || die "$1 is not there. Is the USB drive plugged in?"
SIZE=$(blockdev --getsize64 "$DEV")
if [ "$TEST" = 0 ]; then
	[ "$(lsblk -dno TRAN "$DEV")" = usb ] || die "$DEV is not a USB drive"
	[ "$(lsblk -dno TYPE "$DEV")" = disk ] || die "$DEV is not a whole drive"
	[ "$SIZE" -ge "$MIN" ] || die "$DEV is too small, 8 GB or more is needed"
	while read -r m; do
		case "$m" in ""|/media/*|/run/media/*) ;; *) die "$DEV is in use at $m";; esac
	done < <(lsblk -nro MOUNTPOINT "$DEV")
fi

say "Checking the files"
for f in pick_usb.py tester/cmpbuy.py tester/cards.py tester/gpucheck.c tester/fuse/cmpfuse.c driver/patches/series; do
	[ -s "$HERE/$f" ] || die "missing $f"
done
need=(); for c in debootstrap:debootstrap sgdisk:gdisk mkfs.vfat:dosfstools mcopy:mtools patch:patch strip:binutils grub-mkimage:grub-common curl:curl; do
	command -v "${c%%:*}" >/dev/null || need+=("${c##*:}")
done
if [ ${#need[@]} -gt 0 ]; then
	say "Installing build tools: ${need[*]}"; apt-get install -y "${need[@]}"
fi
CACHE=${CMP_CACHE:-$HERE/downloads}; mkdir -p "$CACHE"
fetch() {	# name url sha256 description
	if ! echo "$3  $CACHE/$1" | sha256sum -c --status 2>/dev/null; then
		say "Downloading $4"
		curl -fL --retry 3 -o "$CACHE/$1" "$2" || die "the download failed: $2"
		echo "$3  $CACHE/$1" | sha256sum -c --quiet || die "the download is damaged: $1"
	fi
}
fetch "$SRC_TAR" "$SRC_URL" "$SRC_SHA" "the NVIDIA $NV driver source"
if [ "$TEST" = 0 ]; then
	fetch "$RUN" "$URL" "$RUN_SHA" "the NVIDIA $NV files (505 MB)"
	[ "$(readlink -f "$1") $(blockdev --getsize64 "$DEV")" = "$DEV $SIZE" ] || die "the USB drives changed, start again"
	say "EVERYTHING on this drive will be ERASED:"
	python3 "$HERE/pick_usb.py" --describe "$1" || die "this drive can't be used"
	read -r -p "Type ERASE to go on: " a; [ "$a" = ERASE ] || die "nothing was changed"
fi

RULE=/run/udev/rules.d/99-cmp-tester-build.rules
R=$(mktemp -d /tmp/cmpusb.XXXX)
W=$(mktemp -d /var/tmp/cmpbuild.XXXX)	# compiling here is faster than on the USB drive
cleanup() {
	set +e
	rm -f "$RULE" && udevadm control --reload 2>/dev/null
	for m in build dev/pts dev proc sys ""; do mountpoint -q "$R/$m" && umount "$R/$m"; done
	rmdir "$R" 2>/dev/null
	rm -rf "$W"
}
trap cleanup EXIT
# Keep the desktop from mounting the drive while it is being built.
mkdir -p /run/udev/rules.d
echo "KERNEL==\"$(basename "$DEV")*\", ENV{UDISKS_IGNORE}=\"1\"" > "$RULE"
udevadm control --reload 2>/dev/null || true

say "Partitioning"
# Up to 12 GB for the system and 1 GB for results. Small drives get less.
MB=$((SIZE / 1048576)); RES=1024; [ "$MB" -ge 14000 ] || RES=400
ROOT=$((MB - 300 - RES - 16)); [ "$ROOT" -le 12288 ] || ROOT=12288
for p in $(lsblk -nro NAME "$DEV" | tail -n +2); do umount "/dev/$p" 2>/dev/null || true; done
wipefs -aq "$DEV"
sgdisk -Z "$DEV" >/dev/null 2>&1 || true
sgdisk -n1:0:+300M -t1:ef00 -c1:CMPBOOT -n2:0:+"$RES"M -t2:0700 -c2:RESULTS -n3:0:+"$ROOT"M -t3:8300 -c3:cmproot "$DEV" >/dev/null
if [ "$TEST" = 1 ]; then partx -u "$DEV" 2>/dev/null || partx -a "$DEV" || true; else partprobe "$DEV"; fi
udevadm settle 2>/dev/null || sleep 2
case "$DEV" in *[0-9]) P=${DEV}p;; *) P=$DEV;; esac
for i in 1 2 3; do [ -b "$P$i" ] || die "partition $i did not appear"; done
mkfs.vfat -F32 -n CMPBOOT "${P}1" >/dev/null
mkfs.vfat -F32 -n CMPRESULTS "${P}2" >/dev/null
mkfs.ext4 -qF -L cmproot "${P}3"
mount -o noatime "${P}3" "$R"

say "Installing a small Ubuntu 24.04 (about 10 minutes on a USB stick)"
debootstrap --variant=minbase --components=main,universe \
	--include=systemd-sysv,udev,kmod,python3-minimal,python3,ocl-icd-libopencl1,pciutils,less,nano \
	noble "$R" "$MIRROR"
mkdir -p "$R/results"
mount --bind /dev "$R/dev"; mount --bind /dev/pts "$R/dev/pts"
mount -t proc proc "$R/proc"; mount -t sysfs sysfs "$R/sys"
cat > "$R/etc/apt/sources.list" <<EOT
deb $MIRROR noble main universe
deb $MIRROR noble-updates main universe
deb $MIRROR noble-security main universe
EOT
cp -L /etc/resolv.conf "$R/etc/resolv.conf"
[ "$TEST" = 0 ] || cp /etc/apt/apt.conf.d/*proxy* "$R/etc/apt/apt.conf.d/" 2>/dev/null || true
uuid() { blkid -c /dev/null -s UUID -o value "$1"; }
printf 'UUID=%s / ext4 noatime,errors=remount-ro 0 1\nUUID=%s /results vfat umask=0022,nofail 0 0\n' \
	"$(uuid "${P}3")" "$(uuid "${P}2")" > "$R/etc/fstab"
echo cmp-tester > "$R/etc/hostname"
rm -f "$R/etc/localtime"; cp -L /etc/localtime "$R/etc/localtime"
echo -e 'LC_ALL=C.UTF-8' > "$R/etc/default/locale"
export DEBIAN_FRONTEND=noninteractive LC_ALL=C
chroot "$R" apt-get update -q
# grub-efi-amd64-bin holds files only. The full GRUB package could edit this PC's boot list.
chroot "$R" apt-get install -y -q --no-install-recommends initramfs-tools zstd \
	"linux-image-$KVER" "linux-modules-$KVER" "linux-headers-$KVER" grub-efi-amd64-bin \
	gcc g++ make patch xz-utils libc6-dev ocl-icd-opencl-dev opencl-c-headers
chroot "$R" apt-mark hold "linux-image-$KVER" "linux-modules-$KVER" >/dev/null
[ "$(ls "$R/lib/modules")" = "$KVER" ] || die "unexpected kernels: $(ls "$R/lib/modules")"

say "Compiling the CMP driver (15 to 40 minutes on a small PC)"
mkdir -p "$R/build"; mount --bind "$W" "$R/build"
tar -xzf "$CACHE/$SRC_TAR" -C "$W"; N=open-gpu-kernel-modules-$NV
cp -r "$HERE/driver/patches" "$HERE/tester" "$W/"
while read -r p; do
	patch -s -d "$W/$N" -p1 < "$W/patches/$p" || die "patch $p did not apply"
done < "$W/patches/series"
chroot "$R" make -C "/build/$N" -j"$(nproc)" modules SYSSRC="/lib/modules/$KVER/build" CC=gcc > "$W/driver.log" 2>&1 \
	|| { grep -nE '\*\*\*|rror:|not found' "$W/driver.log" | head -20; die "the driver did not compile"; }
chroot "$R" make -C "/lib/modules/$KVER/build" M=/build/tester/fuse modules > "$W/fuse.log" 2>&1 \
	|| { tail -30 "$W/fuse.log"; die "the fuse reader did not compile"; }
chroot "$R" gcc -O2 -Wall -o /build/tester/gpucheck /build/tester/gpucheck.c -lOpenCL || die "gpucheck did not compile"

say "Installing the CMP driver"
D=$R/lib/modules/$KVER/updates/cmpunlocker
mkdir -p "$D"; for m in nvidia nvidia-uvm nvidia-modeset nvidia-drm nvidia-peermem; do
	strip --strip-debug -o "$D/$m.ko" "$W/$N/kernel-open/$m.ko"
done
# The tester loads the driver itself, so a bad card can't block start-up.
printf 'blacklist nouveau\noptions nouveau modeset=0\nblacklist nvidia\nblacklist nvidia-drm\nblacklist nvidia-modeset\nblacklist nvidia-peermem\n' > "$R/etc/modprobe.d/cmp-tester.conf"
if [ "$TEST" = 0 ]; then
	# Unpacked on this PC's disk, to save room on a small USB drive.
	cp "$CACHE/$RUN" "$W/"; mkdir -p "$W/tmp"
	chroot "$R" env TMPDIR=/build/tmp sh "/build/$RUN" --silent --no-kernel-modules --no-x-check --no-nouveau-check --no-systemd \
		|| chroot "$R" env TMPDIR=/build/tmp sh "/build/$RUN" --silent --no-kernel-modules \
		|| { tail -20 "$R/var/log/nvidia-installer.log"; die "the NVIDIA files did not install"; }
	[ -x "$R/usr/bin/nvidia-smi" ] || die "nvidia-smi is missing"
	ls "$R/lib/firmware/nvidia/$NV/"gsp_*.bin >/dev/null || die "the GPU firmware is missing"
	ls "$R/etc/OpenCL/vendors/nvidia.icd" >/dev/null || die "NVIDIA OpenCL is missing"
	find "$R/usr/lib" -name "libnvidia-opencl.so.$NV" | grep -q . || die "the NVIDIA OpenCL library is missing"
	chroot "$R" ldd /usr/bin/nvidia-smi | grep -q "not found" && die "nvidia-smi is missing a library"
fi
# The NVIDIA installer may add its own files; ours must be the only modules.
other=$(find "$R/lib/modules" \( -name 'nvidia.ko*' -o -name 'nvidia-uvm.ko*' -o -name 'nvidia-modeset.ko*' -o -name 'nvidia-drm.ko*' \) ! -path '*/updates/cmpunlocker/*')
[ -z "$other" ] || die "a second NVIDIA driver is present: $other"
chroot "$R" depmod -a "$KVER"
chroot "$R" modinfo -k "$KVER" -F version nvidia | grep -qx "$NV" || die "wrong driver version"

say "Installing the tester"
mkdir -p "$R/opt/cmpbuy"; cp "$HERE"/tester/*.py "$HERE/tester/cmpbuy.service" "$HERE/tester/gpucheck.c" "$HERE/DISCLAIMER.md" "$HERE/LICENSE" "$W/tester/gpucheck" "$R/opt/cmpbuy/"
mkdir -p "$R/opt/cmpbuy/fuse"; cp "$W"/tester/fuse/cmpfuse.{c,ko} "$R/opt/cmpbuy/fuse/"
chmod 755 "$R/opt/cmpbuy/gpucheck" "$R/opt/cmpbuy/cmpbuy.py"
chroot "$R" ldd /opt/cmpbuy/gpucheck | grep -q 'not found' && die "gpucheck is missing a library"
chroot "$R" modinfo -F vermagic /opt/cmpbuy/fuse/cmpfuse.ko | grep -q "^$KVER " || die "fuse reader is for another kernel"
mv "$R/opt/cmpbuy/cmpbuy.service" "$R/etc/systemd/system/"
chroot "$R" systemctl enable cmpbuy.service
chroot "$R" systemctl mask getty@tty1.service apt-daily.timer apt-daily-upgrade.timer systemd-networkd-wait-online.service >/dev/null 2>&1 || true
mkdir -p "$R/etc/systemd/system.conf.d" "$R/etc/systemd/journald.conf.d" "$R/etc/sysctl.d"
printf '[Manager]\nDefaultTimeoutStopSec=5s\n' > "$R/etc/systemd/system.conf.d/cmp.conf"
printf '[Journal]\nStorage=volatile\n' > "$R/etc/systemd/journald.conf.d/cmp.conf"
echo 'kernel.printk = 3 4 1 3' > "$R/etc/sysctl.d/99-cmp.conf"

say "Making it bootable"
chroot "$R" update-initramfs -u -k "$KVER"
[ -s "$R/boot/initrd.img-$KVER" ] || die "the start-up image was not made"
# The boot file is made by hand and copied to the USB drive only.
U=$(uuid "${P}3")
mkdir -p "$R/boot/grub"; cp -r "$R/usr/lib/grub/x86_64-efi" "$R/boot/grub/"
cat > "$R/boot/grub/grub.cfg" <<EOT
set timeout=1
set default=0
${GRUB_EXTRA:-}
insmod all_video
menuentry "CMP 170HX buying check" {
	search --no-floppy --fs-uuid --set=root $U
	linux /boot/vmlinuz-$KVER root=UUID=$U ro quiet loglevel=3 ${EXTRA_CMDLINE:-}
	initrd /boot/initrd.img-$KVER
}
EOT
# shellcheck disable=SC2016
printf 'search --no-floppy --fs-uuid --set=root %s\nset prefix=($root)/boot/grub\nconfigfile $prefix/grub.cfg\n' "$U" > "$R/root/early.cfg"
grub-mkimage -d "$R/usr/lib/grub/x86_64-efi" -O x86_64-efi -p /boot/grub -c "$R/root/early.cfg" -o "$R/root/BOOTX64.EFI" \
	part_gpt part_msdos fat ext2 search search_fs_uuid normal configfile linux echo all_video serial
mmd -i "${P}1" ::/EFI ::/EFI/BOOT
mcopy -i "${P}1" "$R/root/BOOTX64.EFI" ::/EFI/BOOT/BOOTX64.EFI
printf 'Results from the CMP 170HX buying check are saved here.\r\nresults.csv = one line per card, best first. log.csv = every run.\r\nThese files hold card serial numbers. Remove them before you share anything.\r\nUse at your own risk, no warranty: github.com/dconsorte/cmp170hx-tester\r\n' > "$R/root/README.TXT"
mcopy -i "${P}2" "$R/root/README.TXT" ::/README.TXT
echo "Space used: $(df -h --output=used,size "$R" | tail -1)"
umount "$R/build"; rmdir "$R/build"
rm -rf "$R/var/cache/apt/archives/"*.deb "$R/etc/resolv.conf"
say "Writing everything to the drive (can take a few minutes)"
sync
cleanup; trap - EXIT
fsck.ext4 -fn "${P}3" >/dev/null || die "the drive failed its final check"
say "DONE. The tester drive is ready."
