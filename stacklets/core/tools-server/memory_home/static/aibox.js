// The AI box's older stamp: a phone has no hover, so a tap opens its tip and a second tap closes it.
// The stamp is blurred when it closes, so a focus left by the tap does not keep the tip open.
for (const stamp of document.querySelectorAll(".view-newer")) {
  stamp.addEventListener("click", () => {
    stamp.classList.toggle("open");
    if (!stamp.classList.contains("open")) stamp.blur();
  });
}
