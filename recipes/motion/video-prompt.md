# Video Motion Prompt Authoring (Disney 12 Principles)

Video generators default to linear interpolation. Given *"she turns around over 0.6 seconds"*, a model produces a constant-velocity rotation—accurate in action, lifeless in performance. Encoding the Disney 12 principles onto a six-stage motion spine gives the generator explicit acceleration, stop, and settle rules across every cut:

```text
stillness -> preparatory action -> sudden acceleration
          -> large overshoot -> sharp stop -> delayed follow-through
```

Write this spine into the prompt once as a global `[MOTION STYLE]` header so the model applies it to every beat automatically. See [SKILL.md](../../skills/animation-12-law/SKILL.md) for entry routing.

## Scope & Production Boundary

- **Applicable targets:** Stylized 2D/3D character, creature, object/prop, mascot, and mecha animation prompts, or rewrites of existing video prompts whose motion feels floaty, evenly paced, mushy, or robotic.
- **Excluded targets:** Live-action / photoreal footage (squash-and-stretch and disabled easing read as visual glitches), pure camera-movement prompts without subject motion, and static image prompts.
- **Prompt drafting vs. production delivery:**
  - Drafting or rewriting a text prompt does not require project production setup and must never trigger unapproved external paid video APIs. When local generation is requested, execute only license-cleared local workflows through [total-comfy](../../skills/total-comfy/SKILL.md).
  - Entering actual reference video or game asset delivery requires [total/SKILL.md](../../skills/total/SKILL.md) (and project root `ART.md`): confirm usage rights, establish approved full and part-level reference art before generation, lock `SUBJECT` appearance strictly to that reference sheet rather than letting a video model invent design details, and verify outputs against the reference with matched-condition quantitative metrics plus visual inspection.
  - Never deliver raw AI video frames as finished pixel-art sprites, modular 2D animation frames, or game VFX sheets, and never use generated video to bypass [total-pixel](../../skills/total/references/pixel.md) or [total-vfx](../../skills/total/references/vfx.md) requirements (pre-production part tables, palette/grid hygiene, `.aseprite` raw asset layers, and quantitative/visual verification). At most, an approved clip may serve as a disposable timing sketch prior to proper pixel or VFX production.

## Input Contract & User Workflow

A rough user brief is sufficient:

> "10s, vertical, anime. A girl turns around, smiles, gives a peace sign, and raises both hands at the end."

Do **not** interrogate the user for focal lengths, camera heights, or per-shot timecodes. Choose sensible defaults, write the complete prompt immediately, and list your assumptions in one concise block after the prompt so the user can adjust them. Ask first **only** when a missing answer would reshape the entire piece: total duration, aspect ratio, or a reference sheet the user mentioned that you cannot see.

## The 12 Principles as Prompt Vocabulary

Each principle maps to phrasing that video models respond to reliably. Pick one preset column (`snappy`, `natural`, `weighty`) from [presets.md](../../skills/animation-12-law/references/presets.md) or tune individual dials:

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

**Principle 6 is the critical switch.** Snappy comic animation deliberately *disables* slow-in / slow-out: `"sudden acceleration and a sharp stop, no easing"` is anti-ease and produces crisp comic snap. `naturalistic-soft` and `weighty-heavy` turn easing back on.

### 2D FX Vocabulary (Keep Separate from Principles)

`motion blur`, `smear frames`, `short afterimages`, `speed lines`, and `impact frames` are hand-drawn 2D anime conventions, not universal motion principles. Add them `"sparingly"` on 2D/anime targets only; omit them completely on 3D or realistic targets to avoid surface artifacts.

## Genre Presets & Beat Alignment

Reusable `[MOTION STYLE]` blocks in `[LONG]` and `[SHORT]` form live in [presets.md](../../skills/animation-12-law/references/presets.md) (indexed in [references.md](../../skills/animation-12-law/references.md) and [samples.md](../../skills/animation-12-law/samples.md)):

| Preset | Target Genre | Beat Length |
|---|---|---|
| `snappy-comic` | Anime, mascots, idol/dance, VTuber, comedy, gacha splash | `0.5–0.7s` |
| `naturalistic-soft` | Drama, slice-of-life, emotional beats, realistic proportions | `0.8–1.2s` |
| `weighty-heavy` | Mecha, monsters, heavy armor, large creatures, heavy impact | `1.2–1.8s` |

**Beat length comes from the preset, never from habit.** A `weighty-heavy` header demanding a deep, slow load and grinding deceleration cannot physically execute inside a `0.60s` window; the prompt contradicts itself and collapses into mush. If a preset's beat window will not fit a cut, lengthen the shot or switch presets.

## Authoring Procedure

1. **Split the draft into one-beat shots.** One motion beat per shot without exception. Four named actions require four shots; divide total duration evenly unless instructed otherwise.
2. **Prepend `[MOTION STYLE]`.** Place the chosen preset block at the very start of the prompt before style, subject, or background descriptions.
3. **Write global constraint blocks.** Define `SUBJECT`, `BACKGROUND`, `LIGHT`, `TIMING RULE`, and `CAMERA RULE` so the model does not invent extra motions, drift character appearance across cuts, or let background motion compete with the silhouette.
4. **Format every shot as `still -> beat -> still`.** Use the preset's beat length consistently across shots to establish cut rhythm, and size each shot to roughly 3–4× its beat length so both holds register clearly. Write the beat as **one sentence describing the action only**—do not split anticipation, overshoot, or follow-through into sub-timecodes, because `[MOTION STYLE]` already governs them globally:

   ```text
   0.00–0.50 still: she stands with her back three-quarters to camera,
     weight on her right leg, arms down at her sides.
   0.50–1.10 beat: she rotates her whole body 135° to her left in one
     continuous turn until she faces camera front-on.
   1.10–2.50 still: standing front-on, hands loose at her sides,
     eyes on the lens, motionless.
   ```

5. **Decouple camera motion from the beat.** Give each shot one constant-speed camera move with an explicit focal length, camera height, and start/end distance. Never accelerate, reverse, or sync the camera to the action beat—synced camera pushes cancel motion snap.
6. **Lock `NEGATIVE`.** Always exclude: a second character, on-screen text and watermarks, extra cuts, walking or stepping, a second action inside a shot, costume or hair-color drift, mirrors and reflections, and mismatched rendering (`no photoreal or 3D CG rendering` for 2D targets).

## Dual Output Format & Compression Priority

Always deliver both versions plus a brief assumptions block:

- **`[LONG]`** — full structured prose following [worked-example.md](../../skills/animation-12-law/references/worked-example.md).
- **`[SHORT]`** — comma-separated keyword string plus a separate negative prompt string.

**Selecting which format to run first** (decide from pipeline constraints, not model marketing names):

- Send **`[SHORT]`** when the text encoder enforces a tight token cap (CLIP-based stacks truncate silently), when the UI uses a dedicated negative-prompt box, when the user's working prompts are keyword-based, or when a single-clip pipeline cannot execute hard cuts (emit one `[SHORT]` string per shot and stitch in post).
- Send **`[LONG]`** for full-sentence video pipelines and hosted interfaces that parse multi-shot timecodes. When uncertain, provide both and state which to test first.

**Compression priority when trimming `[LONG]` into `[SHORT]`** (keep from the top, cut below the line first):

```text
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

Staging, solid drawing, and appeal are compositional qualities that require full prose to constrain a scene; as bare keywords they waste scarce tokens.

## Common Mistakes

- **Sub-timecoding inside a beat:** Writing `0.50–0.58 anticipation / 0.58–1.02 turn / 1.02–1.10 overshoot` fails because models cannot hit 80 ms sub-windows and local sub-beats override `[MOTION STYLE]`. Keep every beat to one action sentence.
- **"Fixing" hold-duration differences:** A `[MOTION STYLE]` phrase like *"hold of 0.1–0.2 seconds at the end of each action"* describes the sharp snap-to-stillness at action end, whereas a `1.4s` shot-body `still` sets how long the finished pose stays on screen. They do not conflict; shot-body timecodes govern cut duration.
- **`"No second action"` vs. follow-through:** Forbidding a second action does not forbid hair or cloth settling during the `still`. State this explicitly whenever both rules appear:
  > Follow-through on hair and cloth continues into the still and is not counted as a second action.
- **Syncing camera pushes to the beat:** Keep one constant camera speed across the full shot, never accelerating with the subject.
- **Overstated movement:** Photoreal live action is outside this recipe. For stylized characters with realistic proportions, try `naturalistic-soft` without 2D FX terms.
- **Allowing character drift across cuts:** Repeat identical hairstyle, outfit, accessories, and palette in `SUBJECT` (anchored to approved reference art when in production) and forbid costume/hair drift in `NEGATIVE`.

## Troubleshooting

| Symptom in Generated Output | Prompt Fix |
|---|---|
| Smooth but lifeless motion | Add anticipation + overshoot; invert/disable slow-in and slow-out |
| Floaty character with no weight | Increase squash and stretch, lengthen follow-through, add `"center of gravity stays planted"` |
| Mushy, unreadable action | Enforce pose-to-pose and `"clear in silhouette"`; cut down to one beat per shot |
| Hair and cloth move as a rigid shell | Add overlapping action: `"hair and sleeves settle after the body has stopped"` |
| Unwanted walking or foot sliding | `TIMING RULE`: `"both feet stay planted exactly where they start"`; `NEGATIVE`: `no walking or stepping` |
| Cluttered shot with competing actions | `TIMING RULE`: `"exactly ONE motion beat per shot, no second action"` |
| Background steals focus | `BACKGROUND`: soft out-of-focus, low-contrast, desaturated, nothing moves |
| Snap vanishes during camera moves | Decouple camera speed: one constant velocity, unsynced to the beat |
| Later shots or rules are ignored | Text encoder is truncating; switch to `[SHORT]` (or one `[SHORT]` prompt per shot) |

To test the `[MOTION STYLE]` header, change only the header and compare the results under the same conditions. Compare the principle-annotated template in [worked-example.md](../../skills/animation-12-law/references/worked-example.md).
