"""Write a synthetic Markdown vault for the benchmark.

    python bench/generate_vault.py [FOLDER] [--notes 5000] [--seed 20261228]

The same seed gives the same bytes on every machine. Every name and number is
made up. The last line printed is a SHA-256 over all paths and contents.
"""

import argparse
import datetime
import hashlib
import pathlib
import random

MARK = ".bloodsidian-fixture"

SUBJECTS = {
    "Garden": ["tomato", "basil", "compost", "raised bed", "drip line", "seedling", "mulch", "greenhouse", "pruning", "soil test"],
    "Kitchen": ["sourdough", "stock", "pickle", "cast iron", "risotto", "ferment", "spice blend", "slow roast", "pastry", "knife care"],
    "Astronomy": ["red dwarf", "transit", "spectrum", "star chart", "nebula", "eyepiece", "eclipse", "meteor", "dark sky", "orbit"],
    "Woodwork": ["dovetail", "hand plane", "workbench", "oak board", "finish", "chisel", "clamp", "mortise", "jig", "veneer"],
    "Networks": ["router", "packet loss", "subnet", "switch", "latency", "firewall", "cable run", "access point", "backup link", "uptime"],
    "Music": ["bass line", "chord chart", "tempo", "mix", "rehearsal", "arpeggio", "set list", "reverb", "field recording", "rhythm"],
    "Travel": ["night train", "ferry", "packing list", "mountain hut", "bike route", "museum", "coastline", "border stop", "campsite", "old town"],
    "Writing": ["outline", "first draft", "dialogue", "revision", "chapter", "point of view", "style sheet", "scene", "closing line", "research"],
}
KINDS = ["log", "plan", "review", "checklist", "comparison", "notes", "question", "summary", "experiment", "reference"]
STATES = ["idea", "active", "waiting", "done"]
OPENERS = [
    "The {a} worked better once the {b} was sorted out.",
    "Start with the {a}, then look at the {b} again.",
    "Three attempts at the {a} and the {b} still needs work.",
    "The {b} takes longer than the {a}, so it goes first.",
    "Nothing about the {a} changed after the {b}.",
    "Keep the {a} simple and write down what the {b} did.",
    "A smaller {a} would have saved an hour on the {b}.",
    "Compared the {a} with last month and the {b} came out ahead.",
    "The {a} is ready. The {b} waits until the weekend.",
    "Measured the {a} twice because the first {b} looked wrong.",
    "If the {a} fails again, swap the {b} and repeat.",
    "Most of the cost is in the {b}, not in the {a}.",
]
CODE = {
    "python": "def average(values):\n    return sum(values) / len(values)\n\nprint(average([{x}, {y}, {z}]))",
    "sh": "for f in notes/*.md; do\n  wc -w \"$f\"\ndone | sort -n | tail -{x}",
    "json": "{{\n  \"samples\": {x},\n  \"passed\": {y},\n  \"limit\": {z}\n}}",
    "sql": "SELECT day, count(*)\nFROM readings\nWHERE value > {x}\nGROUP BY day\nLIMIT {y};",
}

# Notes with fixed text, so a screenshot or a demo always has somewhere to start.
FIXED = {
    "Home.md": """---
tags: [start]
---
# Home

A made-up vault for measuring and for screenshots. Nothing here belongs to anybody.

## Now

- [x] Sow the [[Tomato plan|tomatoes]]
- [x] Fix the leak in the [[Greenhouse]]
- [ ] Calibrate the [[Soil sensors]]
- [ ] Write up the [[Watering schedule]]

## Areas

| Area | Start here | State |
| :--- | :--- | ---: |
| Garden | [[Greenhouse]] | active |
| Garden | [[Watering schedule]] | active |
| Networks | [[Soil sensors]] | waiting |

> Write the note first. File it later.

#start #garden
""",
    "Projects/Greenhouse.md": """---
tags: [garden, project/greenhouse]
status: active
started: 2026-03-14
---
# Greenhouse

A 3 by 2 metre greenhouse against the south wall. The frame is up, the beds are full and the [[Watering schedule]] has been running for two weeks.

## What is left

- [x] Seal the north vent
- [x] Lay the drip line, see [[Tomato plan]]
- [ ] Mount the [[Soil sensors]] at **10 cm**, not at the surface
- [ ] Shade cloth before *December*

## Readings

| Bed | Moisture | Target | Plants |
| :--- | ---: | ---: | :--- |
| North | 31% | 35% | basil, chives |
| Centre | 38% | 35% | tomatoes |
| South | 24% | 30% | peppers |

> The south bed dries first. It gets sun from ten in the morning and the wall gives heat back at night.

### Alert rule

```python
def needs_water(reading, target):
    return reading < target - 4
```

The vent motor is documented at [example.org](https://example.org/vent). Parts are listed in [[Greenhouse parts]].

#garden #project/greenhouse
""",
    "Projects/Watering schedule.md": """---
tags: [garden, project/greenhouse]
status: active
---
# Watering schedule

Twice a day in summer, once in winter. The [[Greenhouse]] runs on its own line.

1. North bed, 6 minutes at 07:00
2. Centre bed, 9 minutes at 07:10
3. South bed, 9 minutes at 07:20 and again at 19:00

Skip a run when the [[Soil sensors]] read above target.

#garden/water
""",
    "Projects/Soil sensors.md": """---
tags: [garden, networks]
status: waiting
---
# Soil sensors

Four capacitive probes, one per bed and one spare. They report to the shed router every five minutes.

- Probe 3 reads **6% low**, corrected in software
- The [[Greenhouse]] needs a longer cable for the south bed

Waiting for the cable. See [[Watering schedule]] for what the readings change.

#garden #networks/shed
""",
    "Projects/Tomato plan.md": """---
tags: [garden]
status: active
---
# Tomato plan

Six plants in the centre bed of the [[Greenhouse]], 45 cm apart, tied to a single wire.

- [x] Sow indoors
- [x] Move out at 15 cm
- [ ] Pinch side shoots every week

#garden/tomato
""",
    "Projects/Greenhouse parts.md": """---
tags: [garden, project/greenhouse]
status: done
---
# Greenhouse parts

| Part | Amount |
| :--- | ---: |
| Polycarbonate sheet | 8 |
| Drip emitter | 36 |
| Vent motor | 1 |

Everything arrived. Back to [[Greenhouse]].
""",
}


def sentence(rng, words):
    a, b = rng.sample(words, 2)
    return rng.choice(OPENERS).format(a=a, b=b)


def paragraph(rng, words, links):
    out = [sentence(rng, words) for _ in range(rng.randint(3, 6))]
    if links and rng.random() < 0.6:
        out.insert(rng.randrange(len(out)), f"See [[{links.pop()}]].")
    return " ".join(out)


def section(rng, words, links):
    kind = rng.random()
    if kind < 0.45:
        return paragraph(rng, words, links)
    if kind < 0.65:
        return "\n".join(f"- {sentence(rng, words)}" for _ in range(rng.randint(3, 6)))
    if kind < 0.80:
        return "\n".join(f"- [{rng.choice('x ')}] {sentence(rng, words)}" for _ in range(rng.randint(3, 6)))
    if kind < 0.88:
        return f"> {sentence(rng, words)}"
    if kind < 0.94:
        rows = [f"| {w} | {rng.randint(1, 99)} | {rng.choice(STATES)} |" for w in rng.sample(words, 4)]
        return "\n".join(["| Item | Count | State |", "| :--- | ---: | :--- |", *rows])
    lang = rng.choice(sorted(CODE))
    body = CODE[lang].format(x=rng.randint(2, 9), y=rng.randint(10, 99), z=rng.randint(100, 999))
    return f"```{lang}\n{body}\n```"


def plan(rng, count):
    """Path, subject and date of every generated note."""
    start = datetime.date(2019, 1, 1)
    out = []
    daily = count // 4
    for i in range(daily):
        day = start + datetime.timedelta(days=i)
        out.append((f"Journal/{day:%Y}/{day:%m}/{day:%Y-%m-%d}.md", rng.choice(sorted(SUBJECTS)), day))
    taken = set()
    number = 0
    while len(out) < count:
        subject = rng.choice(sorted(SUBJECTS))
        number += 1
        name = f"{rng.choice(SUBJECTS[subject]).capitalize()} {rng.choice(KINDS)} {number:04d}"
        if name in taken:
            continue
        taken.add(name)
        folder = f"{subject}/{rng.choice(KINDS).capitalize()}" if rng.random() < 0.7 else subject
        out.append((f"{folder}/{name}.md", subject, start + datetime.timedelta(days=rng.randrange(2900))))
    return out


def note(rng, path, subject, day, names):
    words = SUBJECTS[subject]
    links = rng.sample(names, rng.randint(1, 6))
    tag = subject.lower()
    title = pathlib.PurePosixPath(path).stem
    parts = []
    if rng.random() < 0.6:
        parts.append(f"---\ntags: [{tag}, {rng.choice(STATES)}]\ncreated: {day:%Y-%m-%d}\n---\n# {title}")
    else:
        parts.append(f"# {title}")
    parts.append(paragraph(rng, words, links))
    for _ in range(rng.randint(1, 5)):
        parts.append(f"## {rng.choice(words).capitalize()}")
        for _ in range(rng.randint(1, 3)):
            parts.append(section(rng, words, links))
    if links:
        parts.append("Related: " + ", ".join(f"[[{n}]]" for n in links))
    parts.append(f"#{tag}/{rng.choice(words).replace(' ', '-')} #{rng.choice(STATES)}")
    return "\n\n".join(parts) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder", nargs="?", default=str(pathlib.Path(__file__).parent / "vault"))
    ap.add_argument("--notes", type=int, default=5000)
    ap.add_argument("--seed", type=int, default=20261228)
    args = ap.parse_args()

    root = pathlib.Path(args.folder)
    if root.exists() and any(root.iterdir()) and not (root / MARK).exists():
        raise SystemExit(f"{root} is not empty and was not made by this script")

    rng = random.Random(args.seed)
    plans = plan(rng, args.notes - len(FIXED))
    names = [pathlib.PurePosixPath(p).stem for p, _, _ in plans] + [pathlib.PurePosixPath(p).stem for p in FIXED]
    notes = dict(FIXED)
    for path, subject, day in plans:
        notes[path] = note(rng, path, subject, day, names)

    digest = hashlib.sha256()
    size = 0
    root.mkdir(parents=True, exist_ok=True)
    (root / MARK).write_text("made by bench/generate_vault.py\n", encoding="utf-8", newline="\n")
    for old in root.rglob("*.md"):
        if old.relative_to(root).as_posix() not in notes:
            old.unlink()
    for path in sorted(notes):
        data = notes[path].encode("utf-8")
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        digest.update(path.encode("utf-8") + b"\0" + data + b"\0")
        size += len(data)
    print(f"{len(notes)} notes, {size} bytes, in {root}")
    print(f"sha256 {digest.hexdigest()}")


if __name__ == "__main__":
    main()
