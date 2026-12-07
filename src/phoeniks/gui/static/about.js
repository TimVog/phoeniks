// The about window: who made phoeniks, how to cite it, and what it is built on.
//
// Loaded in the head, so the theme the program window passed along as ?theme= is in force
// before the first paint. Everything else waits for the document.

(function pinTheme() {
  const theme = new URLSearchParams(window.location.search).get("theme");
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
})();

const REPOSITORY = "https://github.com/TimVog/phoeniks";

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// One package as a row. With license texts it folds open to show them, without it is a row
// and nothing more.
function packageRow(entry) {
  const head = [element("span", "pkg-name", entry.name),
                element("span", "pkg-version", entry.version),
                element("span", "pkg-license", entry.license)];
  if (!entry.texts.length) {
    const row = element("div", "pkg");
    row.append(...head);
    return row;
  }
  const fold = element("details", "pkg");
  const summary = element("summary");
  summary.append(...head);
  fold.append(summary);
  for (const text of entry.texts) {
    if (entry.texts.length > 1) fold.append(element("h3", "pkg-file", text.file));
    fold.append(element("pre", "license-text", text.text));
  }
  return fold;
}

// The license's name in the sentence opens its text below the sentence
function ownLicense(own) {
  if (!own) return;
  const name = document.getElementById("own-license-name");
  const text = document.getElementById("own-license-text");
  name.textContent = own.license;
  text.textContent = own.texts.map((entry) => entry.text).join("\n\n");
  if (own.texts.length) {
    name.addEventListener("click", () => {
      text.hidden = !text.hidden;
      name.setAttribute("aria-expanded", String(!text.hidden));
    });
  } else {
    name.disabled = true;
  }
  document.getElementById("own-license").hidden = false;
}

// The copy buttons name the element whose text they copy, and say so for a moment after
async function copy(button) {
  const source = document.getElementById(button.dataset.copy);
  try {
    await navigator.clipboard.writeText(source.textContent.trim());
    button.textContent = "copied";
  } catch {
    button.textContent = "copy failed";
  }
  setTimeout(() => { button.textContent = "copy"; }, 1500);
}

async function fill() {
  for (const button of document.querySelectorAll("[data-copy]")) {
    button.addEventListener("click", () => copy(button));
  }
  let about;
  try {
    const answer = await fetch("/api/about");
    about = await answer.json();
  } catch {
    return;
  }
  document.getElementById("citation").textContent =
    `Tim Vogel, phoeniks, version ${about.version}, ${REPOSITORY}`;
  ownLicense(about.phoeniks);
  document.getElementById("packages").append(...about.packages.map(packageRow));
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", fill);
} else {
  fill();
}
