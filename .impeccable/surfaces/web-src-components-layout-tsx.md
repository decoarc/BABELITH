---
version: 1
slug: "web-src-components-layout-tsx"
primary_target: "web/src/components/Layout.tsx"
related_targets: ["web/src/pages"]
---

# Surface brief: web app shell (M7a: Painel, Biblioteca, Novo job, Fila)

Mode: Operate. Built code-led (working screens are always code-led).
Audience/job: the owner of the PC, a student of drawing and painting. They queue whole courses for local subtitling and dubbing, then come back to check progress, failures and what needs review (PRODUCT.md).
Constraints: offline (no CDN), PT-BR strings, keyboard first, state never shown by colour alone, Windows display scaling at 125–150%, CJK file names.
Unattended: the user asked to proceed without new questions, so the assigned direction was taken without a decision round. Seed roll candidates, ordered by resonance:
1. the painter's value scale or notan study;
2. a pigment manufacturer's colour chart;
3. a dubbing studio's cue sheet and subtitle spotting list (assigned);
4. museum tombstone labels;
5. seal and rice paper;
6. the atelier critique wall;
7. the sketchbook.

## Direction contract

THESIS: The queue is a dubbing cue sheet, the multipart form a studio fills one line at a time. Each job is a line, and each stage is a column of take boxes that get ticked as work lands. It refuses the category default of grey cards, one blue accent and percentage pills.

OWN-WORLD: The ground is the white top copy. The navigation rail is the canary copy of a carbonless form. Ink is carbon blue-black, and the form's printed rules are a cool blue-grey hairline. Primary actions use carbon indigo. Failure is grease-pencil red. Review rows sit on the pink copy. Labels are printed in small form caps. Figures are tabular and right-aligned against the margin. There are no shadows, gradients or rounded cards: regions are ruled, not boxed.

STORY: In one glance the user sees whether the worker is running, what is moving and what needs them (failure or review), then acts on that line.

FIRST VIEWPORT: The canary rail on the left holds the BABELITH wordmark, four navigation items and the worker block pinned to its bottom (state word, start/stop). On the right, the white sheet carries a ruled title block and then the work area.

FORM: candidate 3 of 7, the cue sheet; seed:d56b8cca8d649ac2. Signature move: per-stage take boxes. Each box shows one of four states: empty, a count such as 12/40, ticked, or struck through with an X. Raises:
- from the type specimen: hierarchy comes from scale and weight on a strict 4px baseline only, never from extra boxes;
- from the developer console: destructive actions sit apart and stay outline until focused;
- from the cassette j-card: durations and counts are right-aligned tight to the margin, in tabular figures.
Verdicts:
- developer console: competitive (it holds product clarity but loses audience identity);
- type specimen, j-card, star atlas, streaming wall and zoo map: declined.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
