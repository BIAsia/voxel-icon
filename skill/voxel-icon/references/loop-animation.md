# Four-frame voxel loop

Use this workflow only when the user explicitly requests a loop, animated icon,
GIF, animated WebP, or four-frame motion. Generate and approve the still image
first. Use that approved still as the visual source for complete generated
keyframes.

## Motion contract

Record one loop plan before producing frames:

```yaml
output_mode: loop
loop:
  frame_count: 4
  duration_ms: 300
  motion: articulated
  moving_parts: [bell_caps, long_hand]
  sequence: [rest, forward, rest, back]
```

- Keep `output_mode: still` as the default.
- Use exactly four frames in the sequence
  `rest → forward → rest → back`.
- Keep each frame at 300 ms unless the user explicitly requests another
  duration.
- Animate at least two independently named semantic parts. A whole-object
  rotation, translation, scale, or bob does not count as a moving part and
  cannot be the only motion.
- Choose one coordinated motion idea that clarifies the object. Do not animate
  every part.
- Keep motion discrete and readable. Do not add motion blur, smear frames,
  speed lines, particles, or camera movement.

## Voxel style lock

Before generating poses, record the invariants inherited from the approved
still:

```yaml
style_lock:
  identity: approved subject and defining cues
  construction: coarse voxel topology and component count
  palette: approved native or directed color plan
  material: opaque face-lit cast acrylic
  camera: approved orthographic isometric view
  composition: canvas size, object scale, position, and framing
  background: exact flat "#F4F4F4"
```

Keep every style-lock value unchanged across the loop. Only the named moving
parts may change pose. Preserve the same three isometric axes and shared
base-module scale in every frame.

## Generate complete keyframes

Plan one coordinated action across at least two semantic parts, such as a lid
opening while an indicator moves. Generate exactly two additional complete
poses from the approved still: one `forward` pose and one `back` pose. Each pose
prompt must name both moving parts and their exact state while explicitly
restating the voxel style lock.

Use every accepted generated pose as a complete frame. Do not mask, composite,
inpaint, recolor, repair, normalize the background, or transform any region
after generation. If a complete pose introduces unacceptable drift, regenerate
the complete pose rather than repairing it locally.

## Assemble the generated-frame loop

Pass the approved complete images directly to the assembler:

```bash
python scripts/build-generated-loop.py \
  BASE.png POSE_FORWARD.png POSE_BACK.png OUTPUT_DIR \
  --moving-part bell_caps \
  --moving-part long_hand \
  --duration-ms 300
```

The script rejects a plan with fewer than two independently named parts and
copies the source PNG files without changing their pixels. It arranges the
complete frames as `base → forward → base → back`, then writes a contact sheet,
a lossless animated WebP, a GIF fallback, and a manifest containing source and
frame hashes. Prefer animated WebP for product use and keep GIF as the
compatibility artifact.

## Frame invariants

- Every source must be a complete opaque RGB PNG on the same canvas.
- Keep frames 0 and 2 byte-identical copies of the approved base PNG.
- Keep frames 1 and 3 byte-identical copies of their generated pose PNGs.
- Preserve every recorded voxel style-lock value.
- Verify that at least two recorded semantic parts visibly change.
- Return to the starting state cleanly. Avoid an unintended pause caused by
  duplicating the final and first pose.
- Do not use masks, local compositing, inpainting, background normalization,
  color matching, or post-generation transforms.
- Evaluate the complete generated frames at actual speed because full-frame
  lighting, geometry, or background drift reads as flicker.
