# Vendored frontend assets

These files are served from disk, never from a CDN, so the app runs on a machine with no
network. CDN addresses also change over the decades that scientific software stays in use,
and a local copy is never stranded.

Do not edit them. To add or refresh one, change the pinned version in `tools/fetch_vendor.py`
and run it. The licence text of each package sits beside it, which is what the permissive
licences ask for in return.

| file | package | version |
|---|---|---|
| `plotly-basic.min.js` | `plotly.js-basic-dist-min` | 3.7.0 |

Vue was here and is gone. The frontend runs plain DOM instead, which at this size needs no
framework and leaves one less thing to keep pinned.

## Read this before debugging a plot that does not appear

Plotly ships as several bundles and this is the **basic** one, which is 1.1 MB and carries
only the `scatter`, `bar` and `pie` trace types. Everything the app draws today is lines and
markers, so basic is enough, and it was chosen deliberately rather than by default.

**If a plot fails to render, or the console reports an unknown trace type, check the bundle
before you look at anything else.** Growing it is replacing this one file and the pinned name
in `tools/fetch_vendor.py`. The API is identical and no calling code changes.

- `plotly.js-cartesian-dist-min` adds `heatmap`, `contour`, `box` and the histograms. This is
  the one to reach for first, for instance if an error landscape over n and k ever gets drawn.
- `plotly.js-dist-min` is the full build at roughly 4.6 MB, adding 3D, geographic and finance
  charts. Unlikely to be needed here.

Note that axis settings are not trace types. A logarithmic frequency or absorption axis is
`type: "log"` on the axis and works in every bundle.

The reason to start small is not speed. Parsing a megabyte of JavaScript off a local disk is
not something a user notices. It is that git carries the file in every clone forever, and it
lands in whatever the app is eventually packaged into.
