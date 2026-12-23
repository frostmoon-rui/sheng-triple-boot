#!/bin/bash
set -eu
script_dir="$(cd "$(dirname "$0")" && pwd)"
cd "$HOME/sheng-dispcc-build"
export PATH="$(dirname "$(find "$PWD" -path '*/bin/clang' -print -quit)"):$PATH"
clang --version | head -2
clang --version | grep -q '21.1.8'
out="$PWD/out"
save="$script_dir"
mkdir -p "$out"
cd linux
[[ "$(git rev-parse HEAD)" == 87ac0f2347eb* ]]
patchfile="$save/display-handoff.patch"
if git diff --quiet; then git apply "$patchfile"; fi
git apply --reverse --check "$patchfile"
[[ "$(git diff --name-only)" == drivers/clk/qcom/dispcc-sm8550.c ]]
release=7.3.4-sm8550-00104-g87ac0f2347eb
cp "/opt/sheng_rootfs/boot/config-$release" "$out/.config"
args=(ARCH=arm64 LLVM=1 "O=$out" "KERNELRELEASE=$release")
make "${args[@]}" olddefconfig
scripts/diffconfig "/opt/sheng_rootfs/boot/config-$release" "$out/.config" | tee "$save/config-diff.txt"
make "${args[@]}" -j20 Image > "$out/build.log" 2>&1
grep -F "\"$release\"" "$out/include/generated/utsrelease.h"
cp "$out/arch/arm64/boot/Image" "$save/Image-dispcc"
sha256sum "$save/Image-dispcc"