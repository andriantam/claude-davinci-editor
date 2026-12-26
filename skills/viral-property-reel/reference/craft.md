# Craft: what to do, with numbers

Measured frame by frame, then improved. Times are seconds; `f` is a frame at 60 fps.

## 1. Structure

The story comes from the `viral-storyline` skill: hook, intro, storyline with a turn, call to action. The table below is how each beat can look (times for a 45 s reel):

| Beat | Time | Job | How it looks |
|---|---|---|---|
| **1 Contradiction** | 0 to 3 | Say what everyone says, then break it | Presenter already moving, floor or behind-the-head type, first punch at the key word |
| **2 Payoff early** | 3 to 7 | The one number or view that proves it | The build, or the best aerial, **on the music's lift**. Number counts up |
| **3 Where** | 7 to 14 | Make it real | Route or travel rings drawn on the real aerial, place names as they are said |
| **4 Life** | 14 to 26 | Two or three scenes the buyer sees themselves in | Presenter doing, not standing. One slow, quiet shot. Day to night here |
| **5 Proof stack** | 26 to 36 | Sizes, connection, facilities, trend | Three facts, one per 2 beats, spec card or sourced chart |
| **6 Name it** | 36 to 40 | The line people remember | Music drops out, pull back wide, name stacks up word by word |
| **7 One action** | 40 to 45 | Keyword or button, said and shown | Calm picture, last frame matches the first for the loop |

Open a question in beat 1 that only beat 6 answers. Put the second-best shot first and the best on the lift.
Hooks that work for property: "Everyone says X. They are wrong about Y." / "This was empty land in [year]." / "You can walk from this pool to [place]."
/ "RM X here buys this. RM X there buys that." Use only what the facts support.

## 2. Camera on the presenter

- **Hold still by default.** At most two moves in a one-minute reel, each with a reason you can say in a sentence: closer means "this matters to you",
  wider means "now see all of it". Moves on ordinary sentences are what make a reel feel jumpy.
- **When a punch is earned**, it lands on the one word that carries the meaning. 1.3 to 1.6 times, starting 1 to 3 frames before the word.
  Fast start, long settle: most of the move is over in 0.15, all of it by 0.45. That is `ease: out`.
- **Pull back on the answer.** Punch in for the claim, pull out (0.65 to 0.75 of the zoom) for the context.
- **Drift** (`drift.zoom`), 1% a second or less, counts as a move: use it on one shot, not on all of them. Never on a drone or walking shot.
- Two punches in a row must differ in size. Three in a row is a tic. Leave 1.5 s or more between them.
- `hits` (a short shake with a thud) at most twice in a reel, on the biggest words.
- Anchor the zoom near the eyes: `anchor: [0.5, 0.36]` for a chest-up shot.

## 3. Transitions

**Plain cuts, with at most one special transition in a reel, on its biggest moment.** The table says which one to pick.

The invisible part: both shots move **in the same direction at the same speed at the cut**, both are blurred there, and edges are
mirrored so nothing black shows. The way out speeds up over 0.2 to 0.3; the way in settles over 0.5.
Brightness rises 1 to 1.5 stops at the cut and falls in 0.2, which hides the change of light.

| Use | When |
|---|---|
| `pullpush` | Into the reveal. Eases back first, then shoots forward. Once or twice in a reel |
| `push` | Going deeper: outside to inside, map to street, question to answer |
| `pull` | Going wider: detail to building, room to skyline |
| `whip-left/right/up/down` | Same energy, new place. Match the direction the subject or camera already moves |
| `spin` | One playful moment at most |
| `slide` | Side by side ideas: city, then forest |
| `match` | Same framing, different time: day and night, before and after |
| `flash` | On a musical hit only |
| `cut` | Nearly all cuts. A hard cut on the beat is often strongest, and makes the big moves feel big |

Never repeat the same move twice in a row, except inside a deliberate run.

## 4. Speed

- **Ramp** cutaways: `speed: {"fast": 4, "slow": 0.5}` rushes in, floats, rushes out. Slowest moment on the beat.
- **Freeze** 0.3 to 0.6 as a title or outline lands on the building, then release on the next beat.
- Slow motion makes real in-between frames, which can bend fast hands and railings: look, or use `smooth: false`.
- Speech is always at speed 1.

## 5. Type

Two families, three voices: **condensed capitals** for facts and places, **tight heavy italic** for emotion, **light italic** for the
connecting words. Letter spacing is negative on the italics (about -4.5%). White, plus one accent with a gradient; red only for the
idea being knocked down. Set `brand` to the project's colours.

- **Speech becomes lettering, with air around it.** Use `stacks`. Two looks were rejected: one thin centred font with small captions (lame), then
  huge words with thick 3D sides and picture-filled letters (cheap, and no room to breathe).
- **Size, measured from the reference reel:** the widest line is about half the frame (0.48, rarely over 0.66). All the text together covers about 4% of the
  picture. Its middle sits near the middle of the frame. At 0.84 wide and 11% covered, it looked cheap.
- **Two fonts:** a clean grotesque (Helvetica Neue Bold, spacing -4%) for the speech, and an elegant bold italic serif (Garamond) for the one key word, about three times larger.
- **Flat colour, or one smooth gradient.** Never a texture, a picture inside the letters, or a thick side. The shadow is wide and soft, so it is felt and not seen.
- **Colour by background:** white over people; blue over places; red only for loss and the catch, and not on brown earth.
- **Motion:** letters come from soft focus to sharp in about 0.34 s, sliding a little (`reveal: "soft"`).
- **Leave out filler words** such as "such as". Never leave out a word that changes the meaning: "whether", "can be", "could", "about", "from". An advert must not claim more than the host said.
  Every word needs 0.2 s fully sharp. Let a list build up line by line instead of replacing each name.
- **Once in a film:** words lying on the ground, small and plain.
- **Stack, do not write sentences.** One word 2 to 3 times larger than the rest, small words tucked into its corner, slightly offset.
- **As it is said**: big letters arrive one by one, 0.035 to 0.045 apart, each fading and gliding in from the right with a blur. Start on the word's first sound.
- **Vary the entrance by meaning**: `cascade` for names, `slam` for verdicts, `flicker` for something switching on, `rise` for growth, `count` for quantities.
- **Behind the person** when the head can cover up to a third of the letters. The word must still be readable. Make it larger than feels right.
- **On the floor or a wall** (`quad`) in high wide shots: it is part of the place, so camera moves carry it.
- **Small captions** for the rest: 2 to 3 words, at 0.62 to 0.70 of the height, never at the same time as a big stack saying the same thing.
- Contrast: over a busy or mid-tone picture use white. Teal on a brown jacket and dark green on trees both failed in the reference.
- Sizes at 1080 wide: hero 220 to 430, support 90 to 130, captions 56 to 64, legal note 26 or more.

## 6. Builds

Clean plate, the ground marked, outline first, floors stacking up from the ground, shadow growing with it, dust at the base, a small overshoot, then rest.
Bring buildings up one after another on eighth notes, back to front, tallest on the lift. Text above in the sky while it happens.
`grow` with the architect's render from the same angle is the most convincing. `towers` is a massing model, not a likeness: keep it wide and brief.
For a photoreal building that does not exist as a render, make the picture first with the `blueprint` skill, then use `grow`.
Always label it. Never place a building where the approved plan does not.

## 7. Time of day

Two real shots with the same framing beat any effect: hide the change in a small roll with a `match`. From one shot, `relight` goes
day, golden, night over 1 to 1.5 s: set the `horizon`, use `city` only on wide views of buildings, and place `lights` where lamps
and windows really are. Put the change on a beat with a low sound under it, and say something about living there at night.

## 8. Graphics that prove a point

| Claim | Show |
|---|---|
| Near something | A drive film from the `draw-map` skill, used as its own shot. Or `route` on the aerial, or `rings` with minutes. State how it was measured and at what time of day |
| How big, how many | `count` with a comparison people can picture |
| Sizes, prices, types | `card`, two or three rows, 1.2 s or more to read per row |
| Growth, demand | `trend` or `bars`, zero-based, source shown |

One graphic, one message. Never over a face: put it on the chest, in clear space, or on a cutaway. Keep the "Artist's impression" note on plain ground or sky, not across the building. Hold the finished state for at least 1 s. Two seconds of motion need two seconds of reading.

## 9. Sound

Three layers: voice, music, effects. Finished at -14 LUFS, peaks under -1 dB.

- **Whoosh** peaks exactly on the cut. Pan it with whips. **Boom** only under the biggest two or three cuts. **Riser** into the reveal. **Ticks** for counters and lines. **Thud** when something lands.
- Add real sounds where the picture earns them: water at the pool, birds, a cup on a saucer, a train. They sell a place more than music does.
- Voice is always clear: music dips 8 dB under it.
- **Silence is an effect.** Drop the music to a muffled bed for 1 to 2 beats before the key line, and bring it back on it (`drops`).

## 10. Music and the cut

Work in beats. At 125 bpm one beat is 0.48 s: cutaways last 6 to 10 beats, presenter lines run free, big moments land on a bar.
Put cutaway cuts, build steps, counts and list items on beats. Do not force speech onto beats: move the picture instead (`~`).
Let intensity follow the song: calm hook, lift at the reveal, breathe in the life section, second lift for the proof, near silence before the name.

## 11. Picture

Balance every clip on something white, then one look for all: contrast about 1.1, saturation about 1.15, skin natural, greens not neon.
Stabilise pans and drone shots at 0.8 to 1. Less on walking shots, or they float. Keep verticals vertical in interiors.
Sharp, clean and bright beats moody for homes. Keep one shot in five quiet, so the rest has something to push against.
