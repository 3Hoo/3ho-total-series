document.addEventListener("DOMContentLoaded", () => {
  const links = Array.from(document.querySelectorAll("aside.sidebar nav a[href^='#']"));
  const sections = links
    .map((link) => document.querySelector(link.getAttribute("href")))
    .filter(Boolean);

  const onScroll = () => {
    const pos = window.scrollY + 140;
    let activeId = sections[0]?.id || "";
    for (const sec of sections) {
      if (sec.offsetTop <= pos) {
        activeId = sec.id;
      }
    }
    for (const link of links) {
      link.classList.toggle("active", link.getAttribute("href") === `#${activeId}`);
    }
  };

  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();
});
