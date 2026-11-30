// The diary's month strip: on a narrow screen the strip scrolls sideways, so the shown
// month is moved into view. Without this script the strip starts at January.
// `block: "nearest"` keeps the page where it is, and only the strip moves.
for (const month of document.querySelectorAll(".strip [aria-current]")) {
  month.scrollIntoView({ inline: "center", block: "nearest" });
}
