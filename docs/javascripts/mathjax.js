// MathJax configuration for the arithmatex extension, which rewrites the markup
// but does not typeset it. Without the loader below the equations stay as raw text.
//
// MathJax itself is vendored beside this file, pinned to 3.2.2, rather than loaded
// from a CDN. A CDN is fine for a public site and useless offline, and the manual
// has to be readable on a machine that has no network. Refresh it with:
//
//   curl -o docs/javascripts/tex-mml-svg.js \
//        https://cdn.jsdelivr.net/npm/mathjax@<version>/es5/tex-mml-svg.js
//
// and update the version here and the licence file beside it.
//
// The SVG build, not the CHTML one, because CHTML keeps its glyphs in a separate
// directory of web fonts and asks for them at render time relative to the script it
// was loaded from. Vendoring the single file would leave the equations set in
// whatever the browser falls back to. The SVG build carries every glyph as a path
// inside the file and fetches nothing, which is the property actually wanted here.
window.MathJax = {
  tex: {
    inlineMath: [["\\(", "\\)"]],
    displayMath: [["\\[", "\\]"]],
    processEscapes: true,
    processEnvironments: true
  },
  options: {
    ignoreHtmlClass: ".*|",
    processHtmlClass: "arithmatex"
  }
};

// Re-typeset after the theme swaps the page content. clearFontCache, not the
// clearCache of the snippet that circulates for this: that method is on the CHTML
// output jax, and calling it on the SVG one throws.
document$.subscribe(() => {
  MathJax.startup.output.clearFontCache();
  MathJax.typesetClear();
  MathJax.texReset();
  MathJax.typesetPromise();
});
