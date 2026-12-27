# Worked Example

One rough draft in, a generator-ready prompt out. The LONG output below is the
verified prompt — it was actually run, and the `[MOTION STYLE]` block was the
only thing separating a lively result from a dead one.

Raw text exactly as it was run: `_original-verified-prompt.txt`. The LONG
output below adds one clause to `TIMING RULE` that the original lacked —
the sentence exempting follow-through from "no second action" (see *Common
Mistakes* in `../SKILL.md`). Everything else is unchanged.

---

## Input (what the user gave)

> "10s, vertical, anime. A girl turns around, smiles, gives a peace sign, and raises both hands at the end.
> Character sheet and background sheet are provided."

Four actions named, so four shots. 10 seconds total, so 2.50s each.
Everything else below is an assumption — stated back to the user at the end,
not asked about up front.

---

## Step-by-step decisions

| Step | Decision | Why |
|---|---|---|
| 1. Split | 4 shots x 2.50s, one beat each | The draft names four actions. One beat per shot is the hard rule. |
| 2. Preset | `snappy-comic` | "anime" + a cheerful peace-sign / arms-up routine. |
| 3. Globals | SUBJECT / BACKGROUND / LIGHT / TIMING RULE / CAMERA RULE | Reference sheets exist, so lock identity; background must not compete. |
| 4. Beats | `still -> beat -> still`, beat = one sentence, 0.60s each | Uniform beat length gives the cuts a rhythm; the style block supplies the internal shape. |
| 5. Camera | 4 different lenses / heights, each one constant move | Variety across cuts; never synced to the beat. |
| 6. Negative | identity drift, extra cuts, walking, second action, reflections, 3D | The failure modes this exact shape invites. |

Shot-to-shot escalation is deliberate: full body -> close-up -> medium-full
rising -> low angle. Each cut changes both the size and the angle so the hard
cut reads as a cut, not a jump.

---

## Output — `[LONG]`

For Veo, Kling, Sora, Runway, Luma.

```
[MOTION STYLE]
Emphasize snappy animation with lively energy, pose-to-pose, strong anticipation, overshoot, squash and stretch, quick switches in facial expressions, and follow-through on hair and sleeves. Give the movements a distinctive rhythm with variation in pacing: Hold still poses firmly for a split second, then transition to the next movement with a quick, bouncy snap. Make it comical and well-timed, but keep the actions easy to read. Movements follow: "stillness → preparatory action → sudden acceleration → large overshoot → sharp stop → hair and sleeves sway delayed." Facial changes are exaggerated and comical. Poses are clear in silhouette, with a solid hold of 0.1–0.2 seconds at the end of each action. Use cartoonish squash & stretch, motion blur, short afterimages, dramatic smear frames and speed lines sparingly. Physics are slightly exaggerated beyond reality, but the character's footing and center of gravity don't break.

Action Sheet is the reference sheet of the girl's looks.
BG is the reference of the background.

Hand-drawn 2D anime, cel shading, flat crisp linework. Vertical 9:16 frame. 10 seconds, four equal-length shots joined by three hard cuts at exactly 2.50s, 5.00s and 7.50s. Every shot is exactly 2.50 seconds long.

SUBJECT: one character only — the woman from @character_sheet. Identical hairstyle, outfit, accessories and color palette in every shot. She is 165cm tall. She is the only sharp, saturated, high-contrast element in the frame and the sole focus of every shot.

BACKGROUND: the location from @background_sheet, rendered as a soft out-of-focus low-contrast painting in desaturated color. Nothing in the background moves, and nothing in it is detailed enough to pull the eye off her.

LIGHT: even flat frontal daylight, identical color grade in all four shots.

TIMING RULE (mandatory): each shot contains exactly ONE motion beat, and every beat lasts 0.60 seconds. She holds a completely still pose before the beat and a completely still pose after it. She never walks, never takes a step, and never shifts her standing position — both feet stay planted exactly where they start in every shot. There is no second action anywhere. Follow-through on hair and sleeves continues into the still and is not counted as a second action.

CAMERA RULE: each shot has one camera move that runs at a single constant speed across that shot's full 2.50 seconds. It never stops, never reverses, never accelerates, and is never synced to her movement. No handheld shake, no snap zoom, no whip pan, no roll.

SHOT 1 — 0.00s to 2.50s — full body, eye level.
35mm lens, camera 150cm high, starting 2.1m from her and pushing straight in at constant speed to 1.85m. She fills about 78% of frame height, centered.
0.00–0.50 still: she stands with her back three-quarters to camera, weight on her right leg, arms down at her sides, face turned away from the lens.
0.50–1.10 beat: she rotates her whole body 135° to her left in one continuous turn until she faces camera front-on.
1.10–2.50 still: standing front-on, feet shoulder-width apart, hands loose at her sides, eyes on the lens, motionless.

HARD CUT at 2.50s.

SHOT 2 — 2.50s to 5.00s — close-up, eye level.
85mm lens, camera 155cm high, starting 1.20m from her face and pushing straight in at constant speed to 1.10m. Her head fills about 43% of frame height, centered. Only her head and the tops of her shoulders are in frame.
2.50–3.00 still: front-on, neutral expression, mouth closed, eyes half-lidded, head level.
3.00–3.60 beat: simultaneously her eyes open wide, her eyebrows lift, her mouth opens into a broad open-mouthed grin, and her head cocks 15° to her right.
3.60–5.00 still: the grin and the head tilt are held, eyes on the lens, motionless.

HARD CUT at 5.00s.

SHOT 3 — 5.00s to 7.50s — medium-full, knees up.
50mm lens, camera held 2.1m from her, starting 110cm high and rising at constant speed to 145cm. She fills about 82% of frame height from knee to head, centered.
5.00–5.50 still: front-on, both arms down at her sides, weight even on both feet, neutral expression.
5.50–6.10 beat: simultaneously she leans her upper body forward toward the lens, brings her right hand up beside her face into a peace sign, and drops her left hand onto her hip.
6.10–7.50 still: leaning slightly toward the lens, peace sign held beside her face, smiling, motionless.

HARD CUT at 7.50s.

SHOT 4 — 7.50s to 10.00s — full body, low angle.
35mm lens, camera fixed at 40cm height and angled 12° upward, starting 1.9m from her and pushing straight in at constant speed to 1.7m. She fills about 85% of frame height, centered, facing camera front-on.
7.50–8.00 still: both hands held together in front of her chest, elbows tucked in, chin slightly lowered.
8.00–8.60 beat: she throws both arms outward and upward into a wide V, her chest opening and her chin lifting.
8.60–10.00 still: the open V pose is held, eyes on the lens, motionless, to the final frame.

NEGATIVE: no second character, no crowd, no on-screen text, captions, logos or watermarks. No cut other than the three specified, and no scene, location or time-of-day change. No walking or stepping. No second action inside any shot. No costume, hairstyle or hair-color change. No mirror and no reflected image of the character on any surface. No props other than those stated. No photoreal or 3D CG rendering.
```

---

## Output — `[SHORT]`

For a pipeline that generates one continuous clip. One string per shot, four
generations stitched afterwards, since these models do not handle hard cuts.

```
positive (shot 1):
hand-drawn 2d anime, cel shading, vertical 9:16, one girl, full body, eye
level, slow constant dolly in, blurred desaturated background,
snappy pose-to-pose motion, she turns 135 degrees to face camera,
strong anticipation dip, sudden acceleration, large overshoot, sharp stop,
hair and sleeves follow-through delayed, held pose, smear frame

positive (shot 2):
close-up of her face, eye level, slow constant dolly in, snappy anime motion,
eyes snap wide open, eyebrows lift, broad open-mouth grin, head cocks
15 degrees, exaggerated comical expression change, overshoot then sharp stop,
hair follow-through, held pose

positive (shot 3):
medium-full knees up, camera craning up at constant speed, snappy anime
motion, she leans forward and snaps right hand into a peace sign beside her
face, left hand to hip, anticipation dip, overshoot, sharp stop, sleeves
follow-through delayed, held pose, speed lines

positive (shot 4):
full body low angle looking up, slow constant dolly in, snappy anime motion,
hands together at chest then thrown outward and upward into a wide V, chest
opens, chin lifts, strong anticipation, large overshoot, sharp stop,
hair and sleeves follow-through delayed, held pose, smear frame

negative (all shots):
slow motion, smooth easing, floaty, weightless, drifting, constant speed
motion, walking, stepping, second character, crowd, text, watermark, caption,
mirror, reflection, costume change, hair color change, 3d render, photoreal,
cgi
```

---

## Assumptions stated back to the user

> Set 4 shots of 2.50s each (your draft named four actions). Assumed
> `snappy-comic` style, flat daylight, static blurred background, and chose
> lenses 35/85/50/35mm with a different angle per cut. Camera pushes are slow
> and constant and deliberately **not** synced to her movement. Tell me if you
> want a different shot count, a softer style, or a moving background.
