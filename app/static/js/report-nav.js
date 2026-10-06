(function () {
  const links = document.querySelectorAll(".section-link");
  const sections = document.querySelectorAll(".report-section");
  if (!links.length || !sections.length) return;

  const linkFor = {};
  links.forEach((link) => { linkFor[link.dataset.section] = link; });

  if (!("IntersectionObserver" in window)) return; // links still work as plain anchors without this

  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        const id = entry.target.id;
        links.forEach((l) => l.classList.toggle("is-active", l.dataset.section === id));
      });
    },
    { rootMargin: "-20% 0px -70% 0px" } // "active" once a section is near the top of the viewport
  );

  sections.forEach((section) => observer.observe(section));

  // The trigger band above never reaches a short trailing section (e.g. the FAQ,
  // which has little content below it) on a typical/tall viewport — the page
  // bottoms out first, so that section's own observer entry never fires. Force
  // the last link active once the user has actually scrolled to the bottom.
  const lastLink = links[links.length - 1];
  function checkAtBottom() {
    const atBottom = window.scrollY + window.innerHeight >= document.body.scrollHeight - 4;
    if (atBottom) {
      links.forEach((l) => l.classList.toggle("is-active", l === lastLink));
    }
  }
  window.addEventListener("scroll", checkAtBottom, { passive: true });
  checkAtBottom();
})();
