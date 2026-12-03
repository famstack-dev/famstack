// The AI box's older stamp: a phone has no hover, so a tap opens its tip and a second tap closes it.
// The stamp is blurred when it closes, so a focus left by the tap does not keep the tip open.
for (const stamp of document.querySelectorAll(".view-newer")) {
  stamp.addEventListener("click", () => {
    stamp.classList.toggle("open");
    if (!stamp.classList.contains("open")) stamp.blur();
  });
}

// A long text on a phone shows 6 lines and a button. The cap is the class `clamped`; the text's own height
// against its capped height says whether it was longer, and only then the button shows. The check runs again
// when the web font has loaded and when the window's width changes, because both change the line count.
// A box a reader opened stays open while the viewport stays a phone.
const phone = window.matchMedia("(max-width: 480px)");
for (const box of document.querySelectorAll(".view")) {
  const text = box.querySelector(".sum"), button = box.querySelector(".view-more");
  if (!text || !button) continue;
  let open = false, longer = false, width = window.innerWidth;
  const show = () => {
    button.textContent = open ? button.dataset.less : button.dataset.more;
    button.setAttribute("aria-expanded", String(open));
    text.classList.toggle("clamped", longer && !open);
  };
  const fit = () => {
    longer = false;
    if (phone.matches) {
      text.classList.add("clamped");
      longer = text.scrollHeight > text.clientHeight;
    }
    if (!longer) open = false;
    button.hidden = !longer;
    show();
  };
  button.addEventListener("click", () => { open = !open; show(); });
  phone.addEventListener("change", fit);
  window.addEventListener("resize", () => { if (window.innerWidth !== width) { width = window.innerWidth; fit(); } });
  if (document.fonts) document.fonts.ready.then(fit);
  fit();
}
