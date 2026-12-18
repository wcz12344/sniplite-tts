#!/usr/bin/env bash
# Build sniplite.exe with MinGW-w64 (w64devkit) on PATH.
# Same compiler flags as build.bat; only the main application is built.
set -euo pipefail
cd "$(dirname "$0")/.."

command -v gcc >/dev/null || { echo "gcc not found: put MinGW-w64 (e.g. w64devkit) on PATH" >&2; exit 1; }
mkdir -p build

# Generate the language table from the editable text rows (host tool, links libc).
gcc -Isrc -std=c11 -Os -Wall -Wextra -D_WIN32_WINNT=0x0A00 \
    src/tools/pack_languages.c -lcabinet -o build/pack-lang.exe
build/pack-lang.exe > build/lang_packed.h

# Resource: icon, manifest, version info, dialogs.
windres --input-format=rc -O coff -I res res/sniplite.rc build/sniplite.res

CF="-Isrc -Ires -Ibuild -std=c11 -Os -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers
    -D_WIN32_WINNT=0x0A00 -DWINVER=0x0A00 -fno-math-errno -ffunction-sections -fno-data-sections -fno-ident
    -fno-unwind-tables -fno-asynchronous-unwind-tables -fmerge-all-constants"
LDFLAGS="-nostdlib -nostartfiles -e start -s -Wl,--gc-sections -Wl,--nxcompat -Wl,--dynamicbase -Wl,--high-entropy-va"
APP_SRC="src/start.S src/main.c src/cli.c src/process.c src/ov_base.S src/ov_edit.S
    src/ov_paint.S src/ov_show.S src/ov_input.S src/present.S src/shot.S src/draw.S src/pin.c src/image.S src/image_file.c
    src/config.c src/ini.c src/settings.c src/ripple.c src/util.c src/ipc.c src/lang.c src/crt.c
    src/ocr.c src/ocr_ui.c src/ocr_table.c src/ocr_get.c src/tts.c src/scroll.c src/snap.c
    src/rec.c src/rec_av.c src/hdr.c src/wgc.c src/image_edit.c src/ov_style.c src/ov_rot.c"
APP_LIBS="$LDFLAGS -lkernel32 -luser32 -lgdi32 -ldwmapi -limm32 -lshell32 -luuid -lwinmm -lgcc"

# shellcheck disable=SC2086
gcc $CF -fno-function-sections -Wl,--subsystem,windows -o build/sniplite.exe \
    $APP_SRC src/update.c src/uninstall.c build/sniplite.res $APP_LIBS -lwinhttp -ladvapi32

ls -l build/sniplite.exe
