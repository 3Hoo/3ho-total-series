# Motion Style Presets

Three tunings of the same six-stage spine. Prepend the LONG block as the first
thing in a structured prompt; use the SHORT strings for ComfyUI text encoders.

Pick by genre, then adjust individual dials using the principle table in
`../SKILL.md`.

---

## 1. `snappy-comic`

Anime, mascots, idol and dance, VTuber, comedy, gacha splash. Slow-in /
slow-out is **deliberately disabled** — that is where the snap lives.

This is the verified block. It has been run against a real generation and
produced a clear improvement over the same prompt without it.

### LONG

```
[MOTION STYLE]
Emphasize snappy animation with lively energy, pose-to-pose, strong anticipation, overshoot, squash and stretch, quick switches in facial expressions, and follow-through on hair and sleeves. Give the movements a distinctive rhythm with variation in pacing: Hold still poses firmly for a split second, then transition to the next movement with a quick, bouncy snap. Make it comical and well-timed, but keep the actions easy to read. Movements follow: "stillness → preparatory action → sudden acceleration → large overshoot → sharp stop → hair and sleeves sway delayed." Facial changes are exaggerated and comical. Poses are clear in silhouette, with a solid hold of 0.1–0.2 seconds at the end of each action. Use cartoonish squash & stretch, motion blur, short afterimages, dramatic smear frames and speed lines sparingly. Physics are slightly exaggerated beyond reality, but the character's footing and center of gravity don't break.
```

### SHORT

```
positive: snappy pose-to-pose anime motion, strong anticipation dip before
each move, sudden acceleration, large overshoot, sharp stop, hair and sleeves
follow-through delayed, cartoonish squash and stretch, exaggerated comical
expression, crisp held pose, smear frame, speed lines

negative: slow motion, smooth easing, floaty, weightless, drifting,
constant speed, walking, stepping, 3d render, photoreal
```

---

## 2. `naturalistic-soft`

Drama, slice-of-life, emotional beats, realistic-proportion characters. Easing
is **on**, arcs are emphasized, squash and stretch is **off**, and the FX
vocabulary is dropped entirely.

### LONG

```
[MOTION STYLE]
Emphasize natural, grounded animation with believable weight. Every move eases in and eases out: it begins gently, reaches its fastest point in the middle, and settles softly rather than stopping abruptly. Limbs, head and torso travel along curved arcs, never straight lines. Before each move there is a slight preparatory shift — a small lean, a breath, a change of weight — and after it the hair, cloth and accessories continue briefly and settle on their own. Movements follow: "stillness → small preparatory shift → smooth acceleration → gentle deceleration → soft settle → hair and cloth drift to rest." A quiet secondary action accompanies each main action: a blink, a breath, fingers curling, a shoulder easing down. Expressions change gradually and are restrained rather than broad. Pacing is even and unhurried. The figure keeps real volume, believable footing and a stable center of gravity. No squash and stretch, no smear frames, no speed lines, no motion blur.
```

### SHORT

```
positive: natural grounded animation, smooth ease in and ease out, curved
arcs of motion, subtle preparatory shift, gentle deceleration, soft settle,
hair and cloth drift to rest, quiet secondary action, blink, breath,
restrained expression, believable weight, stable footing

negative: snappy, jerky, robotic, constant speed, linear interpolation,
squash and stretch, smear frames, speed lines, exaggerated cartoon motion,
floaty, weightless
```

---

## 3. `weighty-heavy`

Mecha, monsters, heavy armor, large creatures, impact and destruction.
Anticipation is **deep and slow**, follow-through is **long**, squash and
stretch is large but slow, holds are long.

### LONG

```
[MOTION STYLE]
Emphasize mass and inertia. Nothing starts or stops instantly: every move begins with a deep, slow preparatory load — the body sinks, the weight gathers, the structure braces — then drives through with heavy momentum and takes time to arrest. Movements follow: "stillness → deep slow load → heavy drive → momentum carries past the target → grinding deceleration → long settle as armor, cloth, cables and debris catch up." The mass of the subject visibly compresses on impact and extends under load, slowly and with resistance rather than cartoonishly. Limbs and body travel along wide curved arcs. Every landing and impact sends a jolt through the whole structure and disturbs the ground. Secondary elements — straps, cloth, cables, dust, loose plating — lag well behind the main body and settle last. Poses are held long and read clearly in silhouette. Pacing is deliberate: long holds, slow builds, decisive strikes. Footing and center of gravity stay believable at all times; the subject never floats or slides.
```

### SHORT

```
positive: heavy weighty animation, deep slow anticipation load, gathering
momentum, grinding deceleration, long settle, armor and cables lag behind and
settle last, slow compression on impact, wide curved arcs, ground shakes on
landing, long held pose, deliberate pacing, massive inertia

negative: floaty, weightless, snappy, fast twitchy motion, instant stop,
light and bouncy, constant speed, sliding feet, cartoon squash
```

---

## Tuning individual dials

To build a hybrid, start from the closest preset and swap one clause. The
clauses are independent:

| Dial | Turn ON with | Turn OFF with |
|---|---|---|
| Slow In / Slow Out | "every move eases in and eases out" | "sudden acceleration and a sharp stop, no easing" |
| Squash and Stretch | "cartoonish squash and stretch on impact and extension" | "no squash and stretch" |
| Arc | "limbs and head travel along curved arcs, never straight lines" | omit (models default to straight lines) |
| Secondary Action | "a quiet secondary action accompanies each main action: a blink, a breath, fingers curling" | omit, and add "no second action" to TIMING RULE |
| Exaggeration | "push the pose beyond realistic range; facial changes are broad and comical" | "expressions change gradually and are restrained" |
| Follow-through length | "settle last, well behind the main body" (long) | "settle almost immediately after the body stops" (short) |
| 2D FX | "smear frames, speed lines, short afterimages, used sparingly" | "no smear frames, no speed lines, no motion blur" |
