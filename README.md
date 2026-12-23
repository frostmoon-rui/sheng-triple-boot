# Xiaomi Pad 6S Pro 12.4 · sheng triple boot

[Project notes](https://frostmoonrui.com/en/notes/sheng-triple-boot/) · [ESP manifest](esp/SHA256SUMS) · [Display handoff patch](kernel/display-handoff.patch)

This source archive documents the 12 GB / 256 GB SM8550 tablet on HyperOS OS3.0.306.0.WNXMIXM. The menu shows **HyperOS → Windows 11 → SteamOS → Fastboot**. SteamOS here launches Ubuntu 24.04 ARM64 with a Steam interface. HyperOS, Windows ARM and the accelerated Linux desktop were observed at different stages. Only the menu and HyperOS were confirmed immediately after final menu cleanup.

## Boot chain

1. [UEFI](uefi/) contains incremental menu diffs against local pre-finalization sources derived from [SharkyWoA/UEFI-sheng](https://github.com/SharkyWoA/UEFI-sheng/tree/e1b9595ae859f8257c5646d1bca9f35d6f16c60d). Preserve SHENG_12GB_MEMORY_MAP=1 for this device. Diff filenames are archival labels. Compare context before applying.
2. [Embedded GRUB config](esp/EFI/steamos/embedded.cfg) finds [the final menu](esp/EFI/steamos/grub.cfg). The second menu has zero timeout. The ESP carries linux/Image, linux/sheng.dtb and linux/initrd.img. Run sha256sum -c SHA256SUMS from an ESP copy with the manifest present.
3. [Kernel build](kernel/build.sh) expects [sm8550-mainline](https://github.com/ianchb/sm8550-mainline) at 87ac0f2347eb, the original 7.3.4 config and clang 21.1.8. Credit to DotRedstone for the display clock patch. The original panel went black during clock handoff. Avoid the failed IOMMU passthrough experiment.
4. [Early userspace](init-v5) loads exFAT and mounts the ext4 image at SharedData/linux/linux_root.img. This is a device-specific reference. Inspect hardcoded storage paths before use. Never repartition from this example.
5. [Firmware assembly](merge-firmware.sh) expects local vendor files and pil-squasher. Wi-Fi uses WCN7850 hw2.0 with regulatory data. Bluetooth uses hmtbtfw20.tlv and hmtnv20.bin. Supply firmware from your device.

## User environment

[Controls and splash](desktop/) include the touchscreen panel, peripheral handling and startup animation. The original environment used Turnip on Adreno 740, Weston and XWayland. The panel expects local helpers such as sheng-screen-off. Camera, microphone, game input and remote streaming quality still require device testing. [Android switch app](winreboot-app/) includes source and resources only. Review privileged operations before building with your own signing key.

No flashable images, account files, proprietary firmware, private backups or signing keys are included. Keep independent recovery media. Maintained by CacheTide.
