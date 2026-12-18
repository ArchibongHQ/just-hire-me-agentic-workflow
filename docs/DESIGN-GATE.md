# Design gate record: landing page and mock demo

Checked 18 December 2026, against `landing/index.html` and
`demo/index.html` as shipped in this release. Zero failures waived.
The waivers below cover tool limits only: things this check could not
measure, named plainly instead of passed silently.

## Checks run

- Contrast, computed from the shipped colour tokens. Body text on
  background: 17.5 to 1 light, 16.4 to 1 dark. Muted text: 6.7 to 1
  light, 8.5 to 1 dark. White on the accent button: 6.2 to 1. Dark
  text on the dark-mode accent: 6.5 to 1. Demo warning banner: 5.4 to
  1. All pass WCAG AA for normal text (4.5 to 1).
- Motion. The ticker and hero reveal animate by default, with a
  visible pause button that stops both, and `prefers-reduced-motion`
  turns them off entirely. Content is visible without JavaScript and
  never gated behind animation.
- Structure. One `h1` per page, sections in reading order, FAQ uses
  native `details`, demo decisions announce through `aria-live`, focus
  outlines are explicit on both pages.
- Proof discipline. No testimonials, no user counts, no logos, no
  download numbers. Every claim on the landing page traces to the
  README: hunt times, freshness rings, approval default, checklist
  gate, MIT licence. Demo companies are labelled fictional on the
  page, in the video and on the poster.
- Copy bans. No "AI-powered", "seamless", "unlock", "elevate" or
  superlative claims in the hero or primary sections. Headline is an
  outcome, subhead carries the mechanism and the approval limit.
- Tap targets, from the shipped CSS. Primary buttons pad 13 by 24
  pixels around 17 pixel text, giving roughly 50 pixel height. Demo
  buttons pad 9 by 16 around 16 pixel text, roughly 42 pixel height.
  Nav links are text links in a header row; they are the smallest
  targets on the page and the first thing to enlarge if mobile
  testing shows misses.

## Waivers (tool limits, not failures)

1. No physical phone check in this run. Layout is fluid with a
   1060 pixel cap and auto-fit grids, and the video is 16:9, but
   "looks right on a phone" is unproven until someone opens it on
   one.
2. No screen reader pass. Semantics were written for it and checked
   by reading the markup, which is not the same as hearing it.
3. No live performance budget measurement. The pages are single
   files with inline CSS, no webfonts and no trackers, and the video
   loads only on play (`preload="none"` with a poster). That is a
   design argument, not a measured score.
4. Tap-target sizes were computed from CSS, not measured on a
   rendered page at device pixel ratios.

## How to re-run

Open both pages, tab through them, toggle dark mode, enable reduced
motion, and read the claims against the README. The automated half
lives in `tests/test_public_face.py`.
