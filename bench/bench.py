"""Measure Bloodsidian and Obsidian on the same generated vault. Windows only.

    python bench/bench.py --out bench/results.jsonl [--parts size,start,idle,index,search] [--runs 5]

Needs psutil and Pillow, a build in dist/bloodsidian.exe and Obsidian installed.
Obsidian runs with a throwaway profile, so your own vaults and settings are not
read or changed. Windows open and close on their own: leave the mouse and the
keyboard alone until it ends. Every sample is one JSON line in the output.
"""

import argparse
import base64
import ctypes
import ctypes.wintypes as wt
import datetime
import json
import os
import pathlib
import platform
import shutil
import socket
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

import psutil

HERE = pathlib.Path(__file__).resolve().parent
QUERIES = ["greenhouse", "sourdough", "packet loss", "mountain hut", "dovetail"]
PORT = 9333
# The port answers the questions below. The rest keep Chromium from slowing Obsidian down
# when another window covers it.
ASK = [
    f"--remote-debugging-port={PORT}",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
]
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


# Windows


def windows(pids):
    """Visible top-level windows of these processes: (handle, title, width, height)."""
    out = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def each(h, _):
        if user32.IsWindowVisible(h):
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value in pids:
                r = wt.RECT()
                user32.GetClientRect(h, ctypes.byref(r))
                if r.right >= 200 and r.bottom >= 200:
                    n = user32.GetWindowTextLengthW(h) + 1
                    buf = ctypes.create_unicode_buffer(n)
                    user32.GetWindowTextW(h, buf, n)
                    out.append((h, buf.value, r.right, r.bottom))
        return True

    user32.EnumWindows(each, 0)
    return out


def colors(h, w, hgt):
    """How many distinct colours the window shows, sampled on a grid."""
    dc = user32.GetDC(0)
    mem = gdi32.CreateCompatibleDC(dc)
    bmp = gdi32.CreateCompatibleBitmap(dc, w, hgt)
    old = gdi32.SelectObject(mem, bmp)
    user32.PrintWindow(h, mem, 3)
    head = struct.pack("<IiiHHIIiiII", 40, w, -hgt, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * hgt * 4)
    gdi32.GetDIBits(mem, bmp, 0, hgt, buf, head, 0)
    gdi32.SelectObject(mem, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(0, dc)
    px = memoryview(buf.raw).cast("I")
    return len({px[i] for i in range(0, len(px), 7)})


# Applications


class App:
    def __init__(self, name, args, vault):
        self.name, self.args, self.vault = name, args, vault

    def launch(self, *extra):
        self.t0 = time.perf_counter()
        self.proc = subprocess.Popen([*self.args, *extra], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return self

    def tree(self):
        try:
            root = psutil.Process(self.proc.pid)
            return [root, *root.children(recursive=True)]
        except psutil.NoSuchProcess:
            return []

    def pids(self):
        return {p.pid for p in self.tree()}

    def wait_open(self, limit=60):
        """Milliseconds to the first window, and to a painted window naming the vault."""
        shown = None
        pids = {self.proc.pid}
        while time.perf_counter() - self.t0 < limit:
            for h, title, w, hgt in windows(pids):
                now = (time.perf_counter() - self.t0) * 1000
                shown = shown or now
                if self.vault.name in title and colors(h, w, hgt) > 24:
                    return shown, (time.perf_counter() - self.t0) * 1000, title
            time.sleep(0.004)
        raise SystemExit(f"{self.name} did not show the vault in {limit} s")

    def stop(self):
        for p in reversed(self.tree()):
            try:
                p.kill()
            except psutil.NoSuchProcess:
                pass
        self.proc.wait(20)
        time.sleep(1.0)


def bloodsidian(exe, vault):
    return App("Bloodsidian", [str(exe), str(vault)], vault)


def obsidian(exe, vault, profile):
    """Obsidian with its own empty profile that knows one vault."""
    if not profile.exists():
        profile.mkdir(parents=True)
        entry = {"path": str(vault), "ts": 1, "open": True}
        (profile / "obsidian.json").write_text(json.dumps({"vaults": {"b10d0000b10d0000": entry}, "updateDisabled": True}))
        # The app updates itself inside the profile. Use the version the user really runs.
        for asar in newest_asar():
            shutil.copy2(asar, profile)
    return App("Obsidian", [str(exe), f"--user-data-dir={profile}"], vault)


def newest_asar():
    found = list((pathlib.Path(os.environ["APPDATA"]) / "obsidian").glob("obsidian-*.asar"))
    return sorted(found, key=lambda p: [int(n) for n in p.stem.split("-")[1].split(".")])[-1:]


# Chrome DevTools protocol, enough of it to ask Obsidian about itself


class Page:
    def __init__(self, limit=60):
        end = time.time() + limit
        while True:
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=2))
                url = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page" and "index.html" in t["url"])
                break
            except (OSError, StopIteration, KeyError):
                if time.time() > end:
                    raise
                time.sleep(0.01)
        path = url.split(str(PORT), 1)[1]
        self.s = socket.create_connection(("127.0.0.1", PORT), 120)
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall(
            f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        self.f = self.s.makefile("rb")
        while self.f.readline() not in (b"\r\n", b""):
            pass
        self.n = 0

    def frame(self):
        data = b""
        while True:
            a, b = self.f.read(2)
            size = b & 127
            if size == 126:
                size = struct.unpack(">H", self.f.read(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self.f.read(8))[0]
            data += self.f.read(size)
            if a & 128:
                return data

    def js(self, code):
        """Run code in the page, await it, return its value."""
        self.n += 1
        params = {"expression": code, "awaitPromise": True, "returnByValue": True}
        body = json.dumps({"id": self.n, "method": "Runtime.evaluate", "params": params}).encode()
        mask = os.urandom(4)
        size = len(body)
        head = b"\x81" + (bytes([128 | size]) if size < 126 else bytes([254]) + struct.pack(">H", size))
        self.s.sendall(head + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(body)))
        while True:
            got = json.loads(self.frame())
            if got.get("id") == self.n:
                if "exceptionDetails" in got["result"]:
                    raise RuntimeError(json.dumps(got["result"]["exceptionDetails"])[:600])
                return got["result"]["result"].get("value")


# Times are the page's own clock. The start is the moment the app object exists, or
# the moment this attached if that was later, which can only shorten the number.
WAIT_INDEX = """
new Promise(done => {
  let start = null;
  const look = () => {
    const app = window.app;
    if (app && app.vault && app.metadataCache) {
      start ??= performance.now();
      const cache = app.metadataCache;
      const notes = app.vault.getMarkdownFiles ? app.vault.getMarkdownFiles().length : 0;
      // Cheap checks first: this runs on the same thread that does the indexing.
      if (notes >= COUNT && !(cache.inProgressTaskCount > 0)) {
        const linked = Object.keys(cache.resolvedLinks || {}).length;
        if (linked >= COUNT) {
          const known = Object.keys(cache.fileCache).filter(p => p.endsWith('.md') && cache.fileCache[p].hash).length;
          if (known >= COUNT) return done({ms: performance.now() - start, notes, known, linked, shown: document.visibilityState});
        }
      }
    }
    setTimeout(look, 20);
  };
  look();
})
"""

# The core search pane, from setting the query until it reports that it has finished.
SEARCH = """
(async () => {
  const plugin = app.internalPlugins.getPluginById('global-search');
  let leaf = app.workspace.getLeavesOfType('search')[0];
  if (!leaf) { plugin.instance.openGlobalSearch(''); await new Promise(r => setTimeout(r, 500)); leaf = app.workspace.getLeavesOfType('search')[0]; }
  if (leaf.loadIfDeferred) await leaf.loadIfDeferred();
  const v = leaf.view;
  v.setQuery('');
  await new Promise(r => setTimeout(r, 300));
  const t = performance.now();
  v.setQuery(QUERY);
  v.startSearch();
  while (v.dom.working || v.dom.resultDomLookup.size === 0) {
    if (performance.now() - t > 20000) break;
    await new Promise(r => setTimeout(r, 4));
  }
  return {ms: performance.now() - t, matches: v.dom.resultDomLookup.size, shown: document.visibilityState};
})()
"""


# Parts


def part_size(ctx, emit):
    exe = ctx.exe.stat().st_size
    emit(part="size", app="Bloodsidian", files=1, bytes=exe)
    files = [p for p in ctx.obsidian.parent.rglob("*") if p.is_file()]
    emit(part="size", app="Obsidian", files=len(files), bytes=sum(p.stat().st_size for p in files))
    for asar in newest_asar():
        emit(part="size", app="Obsidian update in the profile", files=1, bytes=asar.stat().st_size)


def part_start(ctx, emit):
    # One unrecorded start each: Obsidian builds its cache, and both get their files into memory.
    for run in range(ctx.runs + 1):
        for app in (bloodsidian(ctx.exe, ctx.vault), obsidian(ctx.obsidian, ctx.vault, ctx.profile)):
            app.launch()
            shown, ready, title = app.wait_open()
            if run == 0:
                time.sleep(15 if app.name == "Obsidian" else 1)
            else:
                emit(part="start", app=app.name, run=run, window_ms=round(shown, 1), vault_ms=round(ready, 1), title=title)
            app.stop()


def part_idle(ctx, emit):
    for run in range(1, 4):
        for app in (bloodsidian(ctx.exe, ctx.vault), obsidian(ctx.obsidian, ctx.vault, ctx.profile)):
            app.launch().wait_open()
            time.sleep(15)
            tree = app.tree()
            info = [p.memory_info() for p in tree]
            before = sum(sum(p.cpu_times()[:2]) for p in tree)
            time.sleep(4)
            cpu = sum(sum(p.cpu_times()[:2]) for p in tree) - before
            emit(
                part="idle", app=app.name, run=run, processes=len(tree),
                working_set=sum(i.wset for i in info), private=sum(i.private for i in info),
                each=[i.wset for i in info], cpu_percent_of_one_core=round(cpu / 4 * 100, 2),
            )
            app.stop()


def bench_cli(ctx, *queries):
    out = subprocess.run([str(ctx.exe), "--bench", str(ctx.vault), *queries], capture_output=True, text=True, check=True)
    return [json.loads(line) for line in out.stdout.splitlines()]


def part_index(ctx, emit):
    for run in range(1, ctx.runs + 1):
        emit(part="index", app="Bloodsidian", run=run, **bench_cli(ctx)[0])
    for run in range(1, ctx.runs + 1):
        profile = ctx.work / f"index-{run}"
        app = obsidian(ctx.obsidian, ctx.vault, profile).launch(*ASK)
        got = Page().js(WAIT_INDEX.replace("COUNT", str(ctx.notes)))
        emit(part="index", app="Obsidian", run=run, notes=got["notes"], index_ms=round(got["ms"], 1), page=got["shown"])
        app.stop()


def part_search(ctx, emit):
    for line in bench_cli(ctx, *QUERIES)[1:]:
        emit(part="search", app="Bloodsidian", **line)
    app = obsidian(ctx.obsidian, ctx.vault, ctx.profile).launch(*ASK)
    try:
        page = Page()
        page.js(WAIT_INDEX.replace("COUNT", str(ctx.notes)))
        time.sleep(5)
        page.js(SEARCH.replace("QUERY", json.dumps("warm up basil")))
        for q in QUERIES:
            for _ in range(5):
                got = page.js(SEARCH.replace("QUERY", json.dumps(q)))
                emit(part="search", app="Obsidian", query=q, matches=got["matches"], ms=round(got["ms"], 2), page=got["shown"])
    finally:
        app.stop()


def machine(ctx):
    cpu = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor).Name; (Get-CimInstance Win32_VideoController).Name -join ', '"],
        capture_output=True, text=True,
    ).stdout.splitlines()
    version = subprocess.run([str(ctx.exe), "--version"], capture_output=True, text=True).stdout.strip()
    asar = newest_asar()
    return dict(
        part="machine", cpu=cpu[0].strip(), gpu=cpu[1].strip(), cores=psutil.cpu_count(False), threads=psutil.cpu_count(),
        memory=psutil.virtual_memory().total, system=platform.platform(), bloodsidian=version, blood="0.0.27",
        obsidian=asar[0].stem.split("-")[1] if asar else "installer", notes=ctx.notes,
        date=datetime.datetime.now().astimezone().isoformat(timespec="seconds"), command=" ".join(sys.argv),
    )


def summary(rows):
    def middle(part, app, key, where=lambda r: True):
        got = [r[key] for r in rows if r["part"] == part and r["app"] == app and where(r)]
        return statistics.median(got) if got else None

    for app in ("Bloodsidian", "Obsidian"):
        per_query = [middle("search", app, "ms", lambda r, q=q: r["query"] == q) for q in QUERIES]
        per_query = [x for x in per_query if x is not None]
        yield dict(
            part="summary", app=app, disk_bytes=middle("size", app, "bytes"),
            window_ms=middle("start", app, "window_ms"), vault_ms=middle("start", app, "vault_ms"),
            index_ms=middle("index", app, "index_ms"), search_ms=statistics.median(per_query) if per_query else None,
            working_set=middle("idle", app, "working_set"), private=middle("idle", app, "private"),
            processes=middle("idle", app, "processes"),
        )


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--parts", default="size,start,idle,index,search")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--notes", type=int, default=5000)
    ap.add_argument("--work", default="", help="folder for the vault copy and profiles")
    ap.add_argument("--exe", type=pathlib.Path, default=HERE.parent / "dist" / "bloodsidian.exe")
    ap.add_argument("--obsidian", type=pathlib.Path, default=pathlib.Path(os.environ["LOCALAPPDATA"]) / "Programs/Obsidian/Obsidian.exe")
    ap.add_argument("--out", type=pathlib.Path)
    ctx = ap.parse_args()

    for p in psutil.process_iter(["name"]):
        if (p.info["name"] or "").lower() in ("obsidian.exe", "bloodsidian.exe"):
            raise SystemExit("close Obsidian and Bloodsidian first")
    ctx.exe = ctx.exe.resolve()
    ctx.work = pathlib.Path(tempfile.mkdtemp(prefix="bloodsidian-bench-", dir=ctx.work or None))
    ctx.vault = ctx.work / "vault-5000"
    ctx.profile = ctx.work / "profile"
    subprocess.run([sys.executable, str(HERE / "generate_vault.py"), str(ctx.vault), "--notes", str(ctx.notes)], check=True)

    rows = []

    def emit(**row):
        rows.append(row)
        line = json.dumps(row)
        print(line, flush=True)
        if ctx.out:
            with ctx.out.open("a", encoding="utf-8", newline="\n") as f:
                f.write(line + "\n")

    try:
        emit(**machine(ctx))
        for part in ctx.parts.split(","):
            globals()[f"part_{part}"](ctx, emit)
        for row in summary(rows):
            emit(**row)
    finally:
        shutil.rmtree(ctx.work, ignore_errors=True)


if __name__ == "__main__":
    main()
