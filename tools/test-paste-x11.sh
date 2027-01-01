#!/usr/bin/env bash
# Run inside a disposable X server. This replaces the X clipboard.
set -euo pipefail
root=$(mktemp -d)
export HOME="$root" XDG_CONFIG_HOME="$root/config"
unset WAYLAND_DISPLAY
vault="$root/PasteTest"
mkdir -p "$vault/.obsidian" "$XDG_CONFIG_HOME"
echo '{"attachmentFolderPath":"assets"}' > "$vault/.obsidian/app.json"
echo 'Original text' > "$vault/Note.md"
convert -size 8x4 xc:red "PNG32:$root/input.png"
dist/bloodsidian "$vault/Note.md" &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
window=$(timeout 30s xdotool search --sync --onlyvisible --name 'PasteTest.*Bloodsidian' | head -1)
xdotool windowfocus --sync "$window"
sleep 2
xclip -selection clipboard -target image/png -in < "$root/input.png"
xclip -selection clipboard -target image/png -out | cmp "$root/input.png" -
xdotool key --delay 100 ctrl+e
sleep 1
xdotool mousemove --window "$window" 540 180 click 1
xdotool key --delay 100 ctrl+v
sleep 1
xdotool key --delay 100 ctrl+s
for i in {1..50}; do
    if grep -Fq '![[assets/' "$vault/Note.md"; then break; fi
    sleep 0.2
done
cat "$vault/Note.md"
if ! grep -Fq '![[assets/' "$vault/Note.md"; then
    find "$root" -type f -name 'tabs-*' -print -exec cat {} \;
    find "$vault" -type f
    import -window root shot-linux.png
    exit 1
fi
files=("$vault"/assets/*.png)
test "${#files[@]}" -eq 1
cmp "$root/input.png" "${files[0]}"
grep -Fq "![[assets/$(basename "${files[0]}")]]" "$vault/Note.md"
grep -Fq 'Original text' "$vault/Note.md"
