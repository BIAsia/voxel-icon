# Voxel Icon

`voxel-icon` is a self-contained Codex Skill for generating clean, playful, low-density isometric voxel icons and explicitly requested four-frame physically credible loops.

![Voxel Icon generation process](docs/voxel-icon-process.gif)

## What it produces

- One isolated subject built from a small number of large rectilinear blocks.
- A fixed orthographic three-quarter camera and shared coarse base-module scale.
- Opaque polished face-lit acrylic with broad whole-face highlights, not edge shine.
- A suspended composition with weak or absent external shadow.
- An opaque RGB output with exact `#F4F4F4` background.
- Optional four-frame `rest → forward → rest → back` physical-motion loops with fixed connections and real 3D pose changes.

## Palette modes

| Mode | Behavior |
| --- | --- |
| `native` | Default. Preserves the source object or emoji's complete recognizable component colors and functional black/white. |
| `directed` | Opt-in. Selects one complete relationship from the bundled 40-preset Oreo-derived registry. |
| `directed-aggressive` | Opt-in. Allocates colors across distinct real layers while keeping every continuous face flat. |

Native mode has no fixed hue whitelist and does not collapse unrelated subjects into one recurring palette. Directed modes preserve the approved geometry and change color only.

## Install

Clone the repository and copy the complete Skill folder into your Codex Skills directory:

```bash
git clone https://github.com/BIAsia/voxel-icon.git
mkdir -p ~/.codex/skills/voxel-icon
rsync -a voxel-icon/skill/voxel-icon/ ~/.codex/skills/voxel-icon/
python3 -m pip install -r ~/.codex/skills/voxel-icon/scripts/requirements.txt
```

Restart or reload Codex after installation so the Skill can be discovered.

## Use

```text
Use $voxel-icon to turn 🎧 into a native-palette voxel icon.
Use $voxel-icon to create a directed-palette voxel icon of a camera.
Use $voxel-icon to turn the approved alarm clock into a four-frame loop.
```

If no palette or motion mode is specified, the Skill uses `palette_mode: native` and `output_mode: still`.

## Package contents

```text
skill/voxel-icon/
├── SKILL.md
├── agents/
│   └── openai.yaml
├── assets/
│   ├── reference-sheet.png
│   └── macro-block-reference.png
├── references/
│   ├── style-spec.md
│   ├── palette-standard.md
│   ├── oreo-palette-library.md
│   ├── palette-standard-aggressive.md
│   └── loop-animation.md
└── scripts/
    ├── normalize-gray-background.py
    ├── build-generated-loop.py
    └── requirements.txt
```

The package is closed-loop at runtime. Its calibration images are internally generated, the complete directed palette registry is bundled locally, and no external image, palette repository, or generation-history checkout is required.

## Deterministic utilities

Normalize an accepted still without rerendering its subject:

```bash
python3 skill/voxel-icon/scripts/normalize-gray-background.py INPUT.png OUTPUT.png
```

Assemble three complete generated RGB keyframes into a verified four-frame GIF and WebP loop:

```bash
python3 skill/voxel-icon/scripts/build-generated-loop.py \
  BASE.png POSE_FORWARD.png POSE_BACK.png OUTPUT_DIR \
  --moving-part first_part \
  --moving-part second_part
```

The assembler copies complete frames without masks, inpainting, local compositing, recoloring, or geometry repair.
