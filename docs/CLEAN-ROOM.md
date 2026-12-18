# Clean-room rule for imported behaviour

Some features here follow behaviour patterns seen in other job-search
tools: wider board coverage, duplicate checks before tailoring,
liveness checks, repost flags, fact checks on tailored documents,
requirement weights that name their source, and a scan history.

The rule for all of it:

- behaviour only, in our own implementation. Ideas and observable behaviour may be reimplemented
  in this project's own shapes, with its own names and tests.
- No third-party code. Nothing is copied, translated line by line, or
  adapted from another project's source.
- No third-party registry data. Employer lists, board tokens, and
  company data come from the user, verified seed by seed, never from
  an imported dataset.
- No attribution names for source projects anywhere in this repo: no
  names in code, docs, comments, fixtures, or release notes. The work
  stands on its own, so no notice obligation is created.
- Board adapters read each employer's own public board surface, the
  same JSON, feed, or list an anonymous visitor is served. Vendor
  names appear only to identify the board system a seed points at.
- Posting text belongs to the employer. It is stored for the user's
  own application work and never republished as a dataset.

When a future feature cannot be built under this rule, it is not
built. The alternative is a licence review with the owner first,
recorded before any code lands.
