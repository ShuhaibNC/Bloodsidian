"""Build dist/bloodsidian.exe so it runs on a PC without the Visual C++ runtime.

`blood build` names vcruntime.lib, which makes the program load VCRUNTIME140.dll.
Putting the static libvcruntime.lib first on LIB under that name links it in instead.
The rest of the C runtime stays in the copy Windows ships.
"""

import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "bloodsidian.exe"


def imports(exe):
    """Names of the DLLs a 64-bit program loads at start."""
    data = exe.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    count = struct.unpack_from("<H", data, pe + 6)[0]
    opt = pe + 24
    first_section = opt + struct.unpack_from("<H", data, pe + 20)[0]
    sections = [struct.unpack_from("<IIII", data, first_section + 40 * i + 8) for i in range(count)]

    def offset(rva):
        for size, start, raw_size, raw in sections:
            if start <= rva < start + max(size, raw_size):
                return rva - start + raw
        raise ValueError(f"address {rva:#x} is outside every section")

    at = offset(struct.unpack_from("<I", data, opt + 120)[0])
    names = []
    while name := struct.unpack_from("<I", data, at + 12)[0]:
        start = offset(name)
        names.append(data[start : data.index(b"\0", start)].decode())
        at += 20
    return names


def portable_command(root):
    # Share the installer's stable tag, exact asset URL and SHA-256 checks.
    installer = (root / "tools/Install-Bloodsidian.ps1").read_text(encoding="utf-8")
    release = re.search(r"^function Get-BloodsidianRelease \{.*?^\}", installer, re.M | re.S)
    main = (root / "src/main.blood").read_text(encoding="utf-8")
    version = re.search(r'priv const VERSION: str = "(\d+\.\d+\.\d+)"', main)
    if not release or not version:
        sys.exit("Could not embed the portable update check")
    updater = (root / "tools/Update-Portable.ps1").read_text(encoding="utf-8")
    script = f"$runningVersion = '{version[1]}'\n{release[0]}\n{updater}"
    return 'powershell.exe -NoLogo -NoProfile -NonInteractive -Command "' + script.replace('"', '\\"') + '"'


def release_tree(dest):
    for name in ("src", "c", "vendor"):
        shutil.copytree(ROOT / name, dest / name)
    for name in ("package.blood", "package.lock", "docs/bloodsidian.ico"):
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest / name)
    command = json.dumps(portable_command(ROOT))
    (dest / "c/bv_portable.h").write_text(f"static wchar_t bv_update_command[] = L{command};\n", encoding="ascii")


def main():
    dirs = [pathlib.Path(d) for d in os.environ.get("LIB", "").split(os.pathsep) if d]
    static = next((d / "libvcruntime.lib" for d in dirs if (d / "libvcruntime.lib").is_file()), None)
    if static is None:
        sys.exit("libvcruntime.lib is not in any folder of LIB")
    with tempfile.TemporaryDirectory() as shim:
        shutil.copy(static, pathlib.Path(shim) / "vcruntime.lib")
        env = dict(os.environ, LIB=os.pathsep.join([shim, os.environ["LIB"]]))
        source = pathlib.Path(shim) / "bloodsidian"
        release_tree(source)
        OUT.parent.mkdir(exist_ok=True)
        code = subprocess.run(["blood", "build", "-o", str(OUT)], cwd=source, env=env).returncode
    if code:
        sys.exit(code)
    if portable_command(ROOT).encode("utf-16-le") not in OUT.read_bytes():
        sys.exit("Portable updater missing or stale in the Windows build")
    bad = [n for n in imports(OUT) if n.lower().startswith(("vcruntime", "msvcp"))]
    if bad:
        sys.exit(f"{OUT.name} still needs {', '.join(bad)}")
    print(f"{OUT}  {OUT.stat().st_size} bytes, no Visual C++ runtime needed")


if __name__ == "__main__":
    main()
