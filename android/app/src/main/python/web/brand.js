/* 小场面 brand page — one-shot section reveal.
 * Content is visible by default; `.js` only enables the entrance.
 */
(() => {
  "use strict";
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const targets = [...document.querySelectorAll(".brand-intro, .section")];
  if (!targets.length) return;
  if (reduced.matches || !("IntersectionObserver" in window)) {
    targets.forEach((el) => el.classList.add("in"));
    return;
  }
  targets.forEach((el) => el.classList.add("brand-reveal"));
  const io = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      entry.target.classList.add("in");
      io.unobserve(entry.target);
    });
  }, { threshold: 0.12, rootMargin: "0px 0px -8% 0px" });
  targets.forEach((el) => io.observe(el));
})();
