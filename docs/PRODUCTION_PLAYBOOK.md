# Production playbook

This is the producer's operating brief for the editor and the agent. It is a template.
Set the total and the split for each production before any spend.

## 1. Budget (example split, total USD 100,000)

| Line | Share | USD | What it covers |
|---|---:|---:|---|
| Pre-production | 10% | 10,000 | Scripts and translations, location scouting, permits, scheduling |
| Production | 35% | 35,000 | Crew, camera and lighting hire, drone operator, travel, talent |
| Visuals and motion graphics | 15% | 15,000 | Illustrative visuals, titles, lower thirds, 2D or 3D animation, stock |
| Post: edit, colour, sound | 20% | 20,000 | Editing and grading in DaVinci Resolve, sound design, mix |
| Music and licences | 5% | 5,000 | Music, SFX, fonts, footage and image licences |
| Localisation | 5% | 5,000 | Subtitles and voice-over in each language version |
| Delivery and QC | 3% | 3,000 | Encoding, platform versions, quality check |
| Contingency | 7% | 7,000 | Held back. Released only with the producer's sign-off |

Rule: the contingency is never spent without a written decision. Track each line as
committed, spent and remaining.

## 2. Roles

- **Producer (the user):** approves scope, budget, versions and every outward-facing action.
- **Editor (the agent):** builds and checks timelines in DaVinci Resolve, follows the reference template, and reports what changed.
- **Visuals lead:** makes illustrative visuals and motion graphics to brief, and hands them over as files.
- **Reviewer:** the user. Nothing reaches a client or a platform without their approval.

## 3. Workflow

1. **Brief.** Write the goal, audience, length, languages, platforms and the reference project.
2. **Reference analysis.** Run `resolve-editor inspect --timeline "<reference>"` and record the track layout from the cached template.
3. **Ingest.** Import footage into a dated bin and leave the files where they are. Never rename the originals.
4. **Rough cut** on a duplicated timeline, following the template track order.
5. **Visuals.** Build the illustrative visuals as separate files, then place them on the template's graphics tracks.
6. **Fine cut and sound.** Match the template's audio tracks. Add music only when the client asks for it, and check its licence before the mix. Put a single speaker's microphone on both sides.
7. **Colour and subtitles.** Apply the grade. Check the subtitle track against each language's script.
8. **QC.** Re-run `resolve-editor inspect --timeline "<version>"` and compare with the template. Check durations, track counts, missing media (offline clips), and audio levels.
9. **Review.** Show the user the timeline. Wait for approval.
10. **Deliver.** Render only after approval, and only the versions the brief names.

## 4. Quality gates (every version)

- [ ] Connection check passes (`resolve-editor check`).
- [ ] No offline or missing media in the timeline.
- [ ] Track counts match the template, or each difference is explained.
- [ ] Each language version has the right subtitles and voice-over.
- [ ] Music and footage licences are recorded.
- [ ] The original timelines are untouched.
- [ ] The user has approved the cut.

## 5. Project brief: questions to answer first

Every production starts with these answers. Record them in the project's notes folder in the
cache (`.cache/resolve/projects/<slug>/notes/`), not in the repository.

1. Which timeline, if any, is the reference, and must the new version match it exactly or be rebuilt?
2. Which languages and platforms are the deliverables?
3. What is the target runtime?
4. Who approves the cut?
5. What is the total budget, and how does the split in section 1 change?

Per-project facts such as timeline names, track counts and media bins come from the inspection,
so they are not repeated in this document.
