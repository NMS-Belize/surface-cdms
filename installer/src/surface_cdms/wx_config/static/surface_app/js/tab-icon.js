// Keep the current favicon until its replacement has decoded successfully.
(() => {
  const original = document.querySelector('link[rel="icon"]');
  const fallback = original.dataset.fallback || original.href;
  let revision = 0;

  async function render(url) {
    const image = new Image();
    image.src = url;
    await image.decode();

    // Fit rectangular country artwork into a square, transparent tab icon.
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 64;
    const ctx = canvas.getContext('2d');
    ctx.imageSmoothingQuality = 'high';
    const ratio = 64 / Math.max(image.naturalWidth, image.naturalHeight);
    const w = image.naturalWidth * ratio;
    const h = image.naturalHeight * ratio;
    ctx.drawImage(image, (64 - w) / 2, (64 - h) / 2, w, h);
    const png = canvas.toDataURL('image/png');
    const check = new Image();
    check.src = png;
    await check.decode();
    return png;
  }

  window.setSurfaceTabIcon = async url => {
    const current = ++revision;
    for (const source of new Set([url, fallback])) {
      if (!source || current !== revision) return;
      try {
        const png = await render(source);
        if (current !== revision) return;
        const icon = document.createElement('link');
        icon.rel = 'icon';
        icon.type = 'image/png';
        icon.setAttribute('sizes', '64x64');
        icon.href = png;
        icon.dataset.source = source;
        document.querySelector('link[rel="icon"]').replaceWith(icon);
        return;
      } catch {
        // Another request may already have selected a different country.
      }
    }
  };
  window.setSurfaceTabIcon(original.href);
})();
