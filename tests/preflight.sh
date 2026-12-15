#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
script=skills/jianmi-install/scripts/preflight.sh
sh -n "$script"

tmp=$(mktemp -d ./.preflight-test.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
dir="$tmp/测试 数据卷"
mkdir "$dir"

invalid() {
    status=0
    sh "$script" "$@" >/dev/null 2>&1 || status=$?
    [ "$status" = 2 ]
}
invalid
invalid ""
invalid "$tmp/不存在"
invalid "$dir" "$dir"

# PATH 中的 Docker 只用于确认能否找到命令，脚本不应执行它。
cat >"$tmp/docker" <<'STUB'
#!/bin/sh
touch "$MARKER"
STUB
chmod +x "$tmp/docker"
export MARKER="$PWD/$tmp/ran-docker"
out=$(PATH="$PWD/$tmp:$PATH" sh "$script" "$dir")
[ ! -e "$MARKER" ]
[ -z "$(ls -A "$dir")" ]
for label in '主机系统与架构' '可见内存总量' '数据卷可用空间' 'Docker 命令     已找到' '加速设备线索'; do
    printf '%s\n' "$out" | grep -Fq "$label"
done
case "$out" in *"$dir"*) exit 1 ;; esac
sh "$script" "$PWD/$dir" >/dev/null
printf '%s\n' '预检脚本自测通过'
