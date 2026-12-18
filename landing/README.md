# Landing page

One static file, `index.html`, plus the demo video and poster.
No build step, no trackers, no webfonts. Open it in a browser or
serve the folder with any static host; the demo link expects the
sibling `demo/` folder beside it.

The video is rendered from mock data by `make_demo_video.py`
(Pillow plus ffmpeg): six scenes, 25 seconds, 1280 by 720, with
the poster taken from the first scene. Every company and score in
it is fictional and labelled as mock data on screen.

Claims on the page trace to the main README. No testimonials, no
user counts, no logos. Design checks and their limits are recorded
in `docs/DESIGN-GATE.md`.

Deploy on any static host with the sibling `demo/` folder beside
this one. Generic steps, headers and the verify checklist are in
`docs/DEPLOY-STATIC.md`. Proof labels for the landing page, video
and demo are in `docs/PROOF-LEDGER.md`.
