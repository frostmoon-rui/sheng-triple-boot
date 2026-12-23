#!/bin/bash
set -eu
script_dir="$(cd "$(dirname "$0")" && pwd)"
cd /opt/sheng-finalize/vendor
for n in adsp adsp_dtb cdsp cdsp_dtb ipa_fws; do
 /opt/sheng-finalize/pil-squasher/pil-squasher ../firmware/qcom/sm8550/sheng/$n.mbn $n.mdt
done

ls -lh ../firmware/qcom/sm8550/sheng
