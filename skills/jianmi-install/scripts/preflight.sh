#!/bin/sh
# 只读检查指定的本地卷，不连接 Docker 服务或模型端点。
set -eu
export LC_ALL=C

if [ "$#" -ne 1 ] || [ -z "$1" ]; then
    printf '用法  sh "%s" "已挂载的本地数据目录"\n' "$0" >&2
    exit 2
fi
case "$1" in
    /*) target=$1 ;;
    *)  target=./$1 ;;
esac
if ! CDPATH='' cd -P "$target" 2>/dev/null; then
    printf '%s\n' '数据目录不存在或不可进入。请确认路径和挂载状态。' >&2
    exit 2
fi

os=$(uname -s)
memory=''
case "$os" in
    Linux) memory=$(awk '/^MemTotal:/ {printf "%.1f GiB", $2/1048576}' /proc/meminfo 2>/dev/null || true) ;;
    Darwin) memory=$(sysctl -n hw.memsize 2>/dev/null | awk '$1 > 0 {printf "%.1f GiB", $1/1073741824}') ;;
esac
free=$(df -Pk . 2>/dev/null | awk 'NR > 1 {
    for (i=5; i<=NF; i++) if ($i ~ /^[0-9]+%$/ && $(i-1) ~ /^[0-9]+$/) {
        printf "%.1f GiB", $(i-1)/1048576
        exit
    }
}')
docker='未找到'
if command -v docker >/dev/null 2>&1; then docker='已找到'; fi
gpu='未检测到设备节点'
if [ -c /dev/nvidia0 ]; then gpu='NVIDIA 设备节点'
elif [ -c /dev/dri/renderD128 ]; then gpu='DRM 渲染节点'
fi

printf '主机系统与架构  %s %s\n' "$os" "$(uname -m)"
printf '可见内存总量    %s\n' "${memory:-未知}"
printf '数据卷可用空间  %s\n' "${free:-未知}"
printf 'Docker 命令     %s\n' "$docker"
printf '加速设备线索    %s\n' "$gpu"
