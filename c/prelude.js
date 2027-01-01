// The part of Obsidian a plugin sees, rebuilt over plain text messages. A plugin gets the
// open note and its own data.json, and hands back the note. Nothing else is reachable.
"use strict";
(function () {
  const add = (name, value) => Object.defineProperty(Array.prototype, name, { value, configurable: true, writable: true });
  add("first", function () { return this[0]; });
  add("last", function () { return this[this.length - 1]; });
  add("contains", function (x) { return this.includes(x); });
  add("remove", function (x) { const i = this.indexOf(x); if (i >= 0) this.splice(i, 1); });
  add("unique", function () { return [...new Set(this)]; });
  add("shuffle", function () {
    for (let i = this.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [this[i], this[j]] = [this[j], this[i]];
    }
    return this;
  });

  // The engine has no Intl. Case is ignored and runs of digits compare as numbers.
  const compare = (a, b) => {
    const parts = (s) => String(s).toLowerCase().replace(/[^\p{L}\p{N}\s]/gu, "").match(/\d+|\D+/g) || [];
    const x = parts(a), y = parts(b);
    for (let i = 0; i < Math.min(x.length, y.length); i++) {
      if (x[i] === y[i]) continue;
      if (/^\d/.test(x[i]) && /^\d/.test(y[i])) { if (+x[i] !== +y[i]) return +x[i] - +y[i]; continue; }
      return x[i] < y[i] ? -1 : 1;
    }
    return x.length - y.length;
  };
  globalThis.Intl = { Collator: class { compare(a, b) { return compare(a, b); } } };
  globalThis.navigator = { language: "en" };
  globalThis.console = { log() {}, info() {}, warn() {}, error() {}, debug() {} };

  let text = "", from = 0, to = 0, path = "Note.md", data = null;
  const notices = [];
  const commands = new Map();
  let made = null, reply = null;

  const clamp = (n) => Math.max(0, Math.min(text.length, n));
  const toPos = (offset) => {
    const before = text.slice(0, offset).split("\n");
    return { line: before.length - 1, ch: before[before.length - 1].length };
  };
  const toOffset = (p) => {
    const lines = text.split("\n");
    const line = Math.max(0, Math.min(lines.length - 1, p.line));
    let n = 0;
    for (let i = 0; i < line; i++) n += lines[i].length + 1;
    return n + Math.max(0, Math.min(lines[line].length, p.ch));
  };

  const editor = {
    getValue: () => text,
    setValue: (v) => { text = String(v); from = clamp(from); to = clamp(to); },
    getCursor: (which) => toPos(which === "from" || which === "anchor" ? from : to),
    setCursor: (p, ch) => { from = to = toOffset(typeof p === "number" ? { line: p, ch: ch || 0 } : p); },
    setSelection: (a, b = a) => { const x = toOffset(a), y = toOffset(b); from = Math.min(x, y); to = Math.max(x, y); },
    getLine: (n) => text.split("\n")[n] ?? "",
    setLine: (n, v) => editor.replaceRange(String(v), { line: n, ch: 0 }, { line: n, ch: editor.getLine(n).length }),
    lineCount: () => text.split("\n").length,
    lastLine: () => text.split("\n").length - 1,
    posToOffset: toOffset,
    offsetToPos: toPos,
    getRange: (a, b) => text.slice(toOffset(a), toOffset(b)),
    getSelection: () => text.slice(from, to),
    somethingSelected: () => to > from,
    listSelections: () => [{ anchor: toPos(from), head: toPos(to) }],
    replaceSelection: (v) => { text = text.slice(0, from) + v + text.slice(to); from = to = from + String(v).length; },
    replaceRange: (v, a, b = a) => {
      const x = toOffset(a), y = Math.max(x, toOffset(b));
      text = text.slice(0, x) + v + text.slice(y);
      const moved = (at) => (at <= x ? at : at >= y ? at + String(v).length - (y - x) : x + String(v).length);
      from = moved(from);
      to = moved(to);
    },
    focus() {},
  };

  // Headings, links, list items and blocks of the open note, in the shape the metadata cache
  // gives them. Plugins read these positions to decide which lines they may rewrite.
  const cache = () => {
    const rows = text.split("\n");
    const out = { headings: [], links: [], embeds: [], listItems: [], sections: [] };
    const at = (first, col, last, endCol) => ({ start: { line: first, col }, end: { line: last, col: endCol } });
    const block = (type, first, last) => out.sections.push({ type, position: at(first, 0, last, rows[last].length) });
    const fence = /^\s*(```|~~~)/;
    const heading = /^(#{1,6})\s+(.*)$/;
    const item = /^(\s*)(?:[-*+]|\d+[.)])(?:\s|$)/;
    const plain = (row) => row.trim() !== "" && !fence.test(row) && !heading.test(row);
    const links = (row, line) => {
      for (const m of row.matchAll(/(!?)\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g)) {
        const link = { link: m[2], displayText: m[3] || m[2], position: at(line, m.index, line, m.index + m[0].length) };
        (m[1] ? out.embeds : out.links).push(link);
      }
    };

    let line = 0;
    if (rows[0].trimEnd() === "---") {
      const close = rows.findIndex((row, i) => i > 0 && row.trimEnd() === "---");
      if (close > 0) {
        out.frontmatterPosition = at(0, 0, close, rows[close].length);
        block("yaml", 0, close);
        line = close + 1;
      }
    }
    while (line < rows.length) {
      const row = rows[line];
      if (row.trim() === "") { line++; continue; }
      const opens = fence.exec(row);
      const head = heading.exec(row);
      let end = line;
      if (opens) {
        end++;
        while (end < rows.length && !rows[end].trimStart().startsWith(opens[1])) end++;
        end = Math.min(end, rows.length - 1);
        block("code", line, end);
        end++;
      } else if (head) {
        out.headings.push({ heading: head[2], level: head[1].length, position: at(line, 0, line, row.length) });
        links(row, line);
        block("heading", line, line);
        end++;
      } else if (item.test(row)) {
        // A root item points at minus the line the list starts on, the others at their parent.
        const above = [];
        for (; end < rows.length && plain(rows[end]); end++) {
          const m = item.exec(rows[end]);
          if (m) {
            const indent = m[1].length;
            while (above.length && above[above.length - 1].indent >= indent) above.pop();
            const parent = above.length ? above[above.length - 1].line : -(line || 1);
            out.listItems.push({ parent, position: at(end, indent, end, rows[end].length) });
            above.push({ indent, line: end });
          }
          links(rows[end], end);
        }
        block("list", line, end - 1);
      } else {
        for (; end < rows.length && plain(rows[end]) && !item.test(rows[end]); end++) links(rows[end], end);
        block(row.startsWith(">") ? "blockquote" : row.startsWith("|") ? "table" : "paragraph", line, end - 1);
      }
      line = end;
    }
    return out;
  };

  const file = () => ({ path, name: path.replace(/^.*\//, ""), basename: path.replace(/^.*\//, "").replace(/\.(md|markdown)$/i, ""), extension: path.split(".").pop() });
  class MarkdownView {}
  const view = () => Object.assign(new MarkdownView(), { editor, file: file() });
  class Plugin {
    constructor(app, manifest) { this.app = app; this.manifest = manifest; }
    addCommand(c) { commands.set(c.id, c); return c; }
    addRibbonIcon() { return {}; }
    addStatusBarItem() { return { setText() {} }; }
    addSettingTab() {}
    registerEvent() {}
    registerDomEvent() {}
    registerInterval() {}
    registerMarkdownCodeBlockProcessor() {}
    registerMarkdownPostProcessor() {}
    register() {}
    async loadData() { return data; }
    async saveData() {}
  }
  const app = {
    workspace: {
      getActiveViewOfType: view,
      getActiveFile: file,
      get activeEditor() { return { editor, file: file() }; },
      on: () => ({}),
      onLayoutReady: (f) => f(),
    },
    metadataCache: { getFileCache: cache, on: () => ({}) },
    vault: { on: () => ({}) },
  };
  const obsidian = {
    Plugin,
    MarkdownView,
    PluginSettingTab: class {},
    Modal: class {},
    SuggestModal: class {},
    FuzzySuggestModal: class {},
    EditorSuggest: class {},
    Setting: class {},
    Notice: class { constructor(message) { notices.push(String(message)); } },
    normalizePath: (p) => String(p).replace(/\\/g, "/").replace(/\/+/g, "/").replace(/^\/|\/$/g, ""),
    Platform: { isDesktop: true, isMobile: false, isDesktopApp: true },
  };
  globalThis.require = (name) => {
    if (name === "obsidian") return obsidian;
    throw new Error("Bloodsidian has no '" + name + "' for plugins");
  };

  // Runs the plugin's main.js, which puts its class in module.exports.
  globalThis.bvRun = (body) => {
    const module = { exports: {} };
    body(module, module.exports, globalThis.require);
    const Made = module.exports.default || module.exports;
    made = new Made(app, {});
  };

  const canRun = (c) => {
    if (c.editorCheckCallback) return c.editorCheckCallback(true, editor, view());
    if (c.checkCallback) return c.checkCallback(true);
    return true;
  };

  globalThis.bvSend = (message) => {
    const m = JSON.parse(message);
    reply = null;
    if (m.op === "load") {
      try { data = m.data ? JSON.parse(m.data) : null; } catch { data = null; }
      Promise.resolve(made.onload()).then(() => {
        reply = { commands: [...commands.values()].map((c) => ({ id: String(c.id), name: String(c.name) })) };
      });
      return;
    }
    text = m.head + m.sel + m.tail;
    from = m.head.length;
    to = from + m.sel.length;
    path = m.path;
    const c = commands.get(m.id);
    if (!c) throw new Error("the plugin has no command " + m.id);
    let ran;
    if (canRun(c) === false) notices.push("This command does not apply here");
    else if (c.editorCallback) ran = c.editorCallback(editor, view());
    else if (c.editorCheckCallback) ran = c.editorCheckCallback(false, editor, view());
    else if (c.checkCallback) ran = c.checkCallback(false);
    else if (c.callback) ran = c.callback();
    Promise.resolve(ran).then(() => {
      reply = { head: text.slice(0, from), sel: text.slice(from, to), tail: text.slice(to), notices };
    });
  };
  globalThis.bvTake = () => (reply ? JSON.stringify(reply) : "");
})();
