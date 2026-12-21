// The browser icon always uses the packaged SURFACE artwork.
// Decode the new header first so slow responses never flash a blank image.
(() => {
  let revision = 0;
  window.showSurfaceLogo = async (url) => {
    const host = document.getElementById('wizard-brand');
    const id = ++revision;
    const image = new Image();
    image.alt = '';
    image.src = url;
    try {
      await image.decode();
    } catch {
      if (id === revision) host.replaceChildren();
      return;
    }
    if (id !== revision) return;
    host.append(image);
    const finish = () => {
      if (image.isConnected) host.replaceChildren(image);
    };
    if (matchMedia('(prefers-reduced-motion: reduce)').matches || !image.animate) return finish();
    const fade = image.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 240, easing: 'ease-out' });
    fade.onfinish = () => {
      if (id === revision) finish();
    };
  };
})();

// Preserve native navigation for modified clicks and reduced motion.
document.addEventListener('DOMContentLoaded', () => {
  const home = document.getElementById('wizard-brand');
  home?.addEventListener('click', (event) => {
    // Keep the shared background and header steady while the card fades.
    const card = document.getElementById('installer-ui');
    if (
      event.button ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey ||
      matchMedia('(prefers-reduced-motion: reduce)').matches ||
      !card?.animate
    )
      return;
    event.preventDefault();
    const fade = card.animate([{ opacity: 1 }, { opacity: 0.05 }], {
      duration: 150,
      fill: 'forwards',
    });
    window.addEventListener('pageshow', () => fade.cancel(), { once: true });
    fade.onfinish = () => location.assign(home.href);
  });
});
