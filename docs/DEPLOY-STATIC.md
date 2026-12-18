# Deploy the landing page and mock demo on any static host

Rows 84, 85 and 86. The public face is plain static files. There
is no build step, no server code, no tracker and no webfont, so
any static host works: a VPS with nginx or Caddy, object storage
with a CDN, or any static hosting service. Pick the host you
already pay for. Nothing here needs a specific vendor.

## What ships

Keep this shape, because the pages link to each other with
relative paths:

```
site/
  landing/
    index.html
    demo-video.mp4
    demo-poster.jpg
  demo/
    index.html
```

The landing page links to `../demo/` and the demo links back to
`../landing/`. Serve the `site/` folder as the document root, or
point the host at a folder that contains both `landing/` and
`demo/` side by side. The video and poster are mock data, labelled
on the page. The demo uses fictional roles, sending is disabled,
and it makes no network requests.

## Steps, any host

1. Copy `landing/` and `demo/` from the release into one folder,
   side by side as above. Leave `make_demo_video.py` out; it is
   the render script, not part of the site.
2. Upload that folder to your static host, or point your web
   server document root at it.
3. Serve over HTTPS. Any free certificate route your host offers
   is fine. Plain HTTP is fine only for a local preview.
4. Set long cache headers for `demo-video.mp4` and
   `demo-poster.jpg`, and short or no cache for the two
   `index.html` files, so copy fixes land at once.
5. Optional hardening headers: `X-Content-Type-Options: nosniff`,
   `Referrer-Policy: no-referrer`, and a content security policy
   that allows only same-origin scripts, styles and media. The
   pages need no third-party origin.

## Verify after deploy

- Open `/landing/` and confirm the video poster shows, the video
  plays, and the caption says the data is mock.
- Open `/demo/` and confirm it says the roles are fictional and
  sending is disabled. Approve and skip should work locally and
  send nothing.
- Check the download link reaches the latest release.
- Resize to a phone width. Nothing should scroll sideways, and
  the animation pause control should work.

## Updating

Replace the two folders from the new release and re-check the
four points above. There is no database and no state to migrate.
