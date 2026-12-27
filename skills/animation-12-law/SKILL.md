---
name: animation-12-law
description: Use when authoring a prompt for an AI video or animation generator (Veo, Kling, Sora, Runway, Luma, or a local ComfyUI graph running WAN / Hunyuan / LTX / AnimateDiff) from a user's rough shot draft, and whenever generated motion comes out floaty, weightless, evenly interpolated, mushy, or robotic.
---

# Animation 12 Laws — Motion Prompt Authoring

## Overview

Video models interpolate. Given "she turns around over 0.6 seconds" a model
produces a constant-velocity rotation: correct, and dead. The Disney 12
principles are the vocabulary that turns an interpolation into a performance.

**Core principle — every motion beat has six stages, not one:**

```
stillness -> preparatory action -> sudden acceleration
          -> large overshoot -> sharp stop -> delayed follow-through
```

Every one of the 12 principles attaches to a stage of that spine. Write the
spine into the prompt as a global style rule and the model applies it to
every beat. That is the whole technique.

## When to Use

- User gives a rough animation idea and wants a generator-ready prompt
- Output motion looks lifeless, floaty, or evenly-paced despite a correct description
- Rewriting an existing video prompt that describes *what* moves but not *how*
- Character animation, creature animation, object/prop animation, mecha, mascot

**Not for:** live-action / photoreal footage prompts (exaggeration and squash
and stretch read as artifacts), pure camera-move prompts with no subject
motion, static image generation.

## Input Contract

Assume the user gives you something like:

> "10s, vertical, anime. A girl turns around, smiles, gives a peace sign, and raises both hands at the end."

That is enough. **Do not interrogate the user for lens lengths, camera
heights, or timecodes** — choose sane values, write the full prompt, and list
your assumptions in one short block after the prompt so they can correct you.

Only ask when a choice would change the whole piece: total duration, aspect
ratio, or a reference sheet you were told exists but cannot see.

## The 12 Principles as Prompt Vocabulary

Each principle maps to phrasing a video model actually responds to. The three
right-hand columns are **dial settings** — pick a preset (below), or tune
individual principles.

| # | Principle | Prompt vocabulary | snappy | natural | weighty |
|---|---|---|---|---|---|
| 1 | Squash and Stretch | "cartoonish squash and stretch on impact and extension" | large | off | large, slow |
| 2 | Anticipation | "strong preparatory action before every move: a dip, a wind-up, a lean away from the direction of travel" | strong | slight | deep and slow |
| 3 | Staging | "poses are clear in silhouette, one idea per shot, easy to read" | on | on | on |
| 4 | Pose to Pose | "pose-to-pose animation: distinct key poses held, transitions snapped between them" | on | soft | on |
| 5 | Follow Through / Overlapping | "hair, sleeves, cloth and accessories continue and settle after the body has already stopped" | short | medium | long |
| 6 | Slow In and Slow Out | "ease into and out of every move" — or its inverse, "sudden acceleration and a sharp stop, no easing" | **inverted** | on | on |
| 7 | Arc | "limbs and head travel along curved arcs, never straight lines" | weak | emphasized | emphasized |
| 8 | Secondary Action | "a small supporting action accompanies the main one: a blink, a breath, fingers curling" | minimal | on | minimal |
| 9 | Timing | "hold still poses firmly, then snap to the next; vary the pacing, never a constant rhythm" | beats 0.5–0.7s | beats 0.8–1.2s | beats 1.2–1.8s |
| 10 | Exaggeration | "push the pose beyond realistic range; facial changes are broad and comical" | large | low | medium |
| 11 | Solid Drawing | "footing and center of gravity stay believable; the figure has real volume and weight" | on | on | on |
| 12 | Appeal | "readable, charming silhouette; the eye goes straight to the character" | on | on | on |

**Principle 6 is the one people get wrong.** Snappy comic animation
*deliberately disables* slow-in / slow-out — "sudden acceleration, sharp stop"
is anti-ease, and that is exactly where the snap comes from. The natural and
weighty presets turn it back on.

### 2D FX vocabulary (NOT principles — keep separate)

`motion blur`, `smear frames`, `short afterimages`, `speed lines`,
`impact frames`. These are hand-drawn anime techniques, not animation
principles. Include them **"sparingly"** and only for 2D / anime styles — on a
3D or photoreal target they produce artifacts.

## Presets

Three tuned `[MOTION STYLE]` blocks, each in a LONG and a SHORT version, are
in `references/presets.md`. Pick by genre:

| Preset | Use for | Beat length |
|---|---|---|
| `snappy-comic` | anime, mascots, idol / dance, VTuber, comedy, gacha splash | 0.5–0.7s |
| `naturalistic-soft` | drama, slice-of-life, emotional beats, realistic-proportion characters | 0.8–1.2s |
| `weighty-heavy` | mecha, monsters, heavy armor, large creatures, impact and destruction | 1.2–1.8s |

**Beat length comes from the preset, not from habit.** A `weighty-heavy` block
describing a deep slow load and a grinding deceleration cannot execute inside a
0.60s beat — the prompt then contradicts itself and the model splits the
difference into mush. If a preset's beat will not fit the shot, lengthen the
shot or change the preset.

## Authoring Procedure

1. **Split the draft into shots.** One beat per shot, no exceptions. If the
   user's draft names four actions, that is four shots. Divide total duration
   evenly unless they asked otherwise.

2. **Pick a preset** and prepend its `[MOTION STYLE]` block as the very first
   thing in the prompt, before the style / subject / background lines.

3. **Write the global constraint blocks** — `SUBJECT`, `BACKGROUND`, `LIGHT`,
   `TIMING RULE`, `CAMERA RULE`. These stop the model from inventing extra
   actions, drifting the character design, or letting the background compete.

4. **Write each shot as three timecoded segments:** `still -> beat -> still`.
   Take the beat length from the preset table above, and keep it the same
   across every shot so the cuts carry a rhythm. Each shot needs enough room
   for a still before and after, so a shot runs roughly three to four times
   its beat length.
   The beat is **one sentence describing the action only.** Do not decompose
   anticipation / overshoot / follow-through into sub-timecodes — the
   `[MOTION STYLE]` block already applies them globally, and per-beat
   timecodes fight the global rule and produce mush.

   ```
   0.00–0.50 still: she stands with her back three-quarters to camera,
     weight on her right leg, arms down at her sides.
   0.50–1.10 beat: she rotates her whole body 135° to her left in one
     continuous turn until she faces camera front-on.
   1.10–2.50 still: standing front-on, hands loose at her sides,
     eyes on the lens, motionless.
   ```

5. **Give each shot one constant-speed camera move** with a real lens, camera
   height, and start / end distance. Critically: the camera move must **not**
   be synced to the beat. A camera that accelerates with the action cancels
   the snap the motion principles just bought you.

6. **Write NEGATIVE.** Always include: second character, on-screen text and
   watermarks, extra cuts, walking / stepping, second action inside a shot,
   costume or hair-color drift, mirrors and reflections, and the wrong render
   style (`no photoreal or 3D CG rendering` for a 2D target).

## Output Format

Always produce **both** versions, labeled:

**`[LONG]`** — full structured prose, the shape shown in
`references/worked-example.md`.

**`[SHORT]`** — a comma-separated keyword string plus a separate negative
string.

**Which one to send.** Do not guess from the model's name; check the pipeline:

- **SHORT** when the text encoder has a hard token cap (CLIP-based stacks such
  as AnimateDiff and SVD truncate silently), when the UI exposes a separate
  negative-prompt field, or when the user's existing working prompts are
  keyword-style.
- **SHORT** when the pipeline generates a single continuous clip. It cannot
  honour hard cuts, so emit one string per shot and stitch afterwards.
- **LONG** otherwise — hosted video APIs and any pipeline the user is already
  prompting with full sentences.

When unsure, hand over both and say which you would try first. The two
versions cost nothing extra to produce.

**Compression priority when cutting to SHORT.** Keep in this order; drop from
the bottom:

```
1. anticipation          <- highest value per token
2. overshoot
3. follow-through / delayed settle
4. hold / sharp stop
5. squash and stretch
6. smear + speed lines
---- cut below this line first ----
7. arc
8. staging / silhouette
9. secondary action
10. solid drawing
11. appeal
```

Staging, appeal and solid drawing are compositional — they need prose to mean
anything and are wasted as bare keywords.

## Common Mistakes

**Decomposing the beat into sub-timecodes.** `0.50–0.58 anticipation /
0.58–1.02 turn / 1.02–1.10 overshoot` looks more precise and performs worse.
Models cannot hit 80ms windows, and the explicit sub-beats override the global
style block. Keep the beat as one sentence.

**Treating the hold durations as a contradiction.** The style block says "hold
of 0.1–0.2 seconds at the end of each action" while shot bodies hold for 1.4
seconds. These are not in conflict and you should not "fix" it: the style
block's hold means *the snap-to-stillness at the end of the move*; the shot
body's hold is *how long the finished pose stays on screen*. The shot body
always wins on duration.

**"No second action" vs. follow-through.** A `TIMING RULE` saying "there is no
second action anywhere" appears to forbid hair settling after the body stops.
It does not — follow-through is residual motion *inside* the hold, not a
second action. When both appear in one prompt, say so explicitly:

> Follow-through on hair and cloth continues into the still and is not
> counted as a second action.

**Syncing the camera to the motion.** The single most common way to kill snap.
One constant speed across the full shot, never reversing, never accelerating.

**Applying snappy to a photoreal target.** Squash and stretch plus disabled
easing on realistic humans reads as a glitch, not as style. Use
`naturalistic-soft` and drop the FX vocabulary entirely.

**Letting the character design drift.** Restate identical hairstyle, outfit,
accessories and palette in the `SUBJECT` block, and put costume / hair changes
in `NEGATIVE`. Models drift across hard cuts.

## Quick Reference

| Symptom in the output | Fix in the prompt |
|---|---|
| Motion is smooth but lifeless | Add anticipation + overshoot; disable slow-in / slow-out |
| Character floats, no weight | Raise squash and stretch, lengthen follow-through, add "center of gravity stays planted" |
| Action is mushy, unreadable | Add pose-to-pose and "clear in silhouette"; cut to one beat per shot |
| Hair and cloth move as one rigid piece | Add overlapping action: "hair and sleeves settle after the body has stopped" |
| Character drifts or walks | `TIMING RULE`: "both feet stay planted exactly where they start"; `NEGATIVE`: no walking or stepping |
| Too busy, several things happening | `TIMING RULE`: "exactly ONE motion beat per shot, no second action" |
| Background pulls the eye | `BACKGROUND`: soft out-of-focus, low-contrast, desaturated, nothing moves |
| Snap disappears on camera pushes | Decouple the camera: one constant speed, not synced to the beat |
| Only the opening of the prompt seems to land | The encoder is truncating — send SHORT |

## Evidence

The `[MOTION STYLE]` block is the *only* difference between two otherwise
byte-identical prompts, and it is the difference between interpolated motion
and animation with life. See `references/worked-example.md` for that prompt
with the principle mapping annotated, and
`references/_original-verified-prompt.txt` for the raw text as it was run.
