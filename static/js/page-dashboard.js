// progress bar
document.querySelectorAll('.progress-bar[data-progress]').forEach((el) => {
    const raw = Number(el.dataset.progress);
    const pct = Number.isFinite(raw) ? Math.min(100, Math.max(0, raw)) : 0;
    el.style.width = `${pct}%`;

    // dynamic progress bar background
    if (pct > 0 && pct <= 25) {
        el.className += ` bg-warning`;
    } else if (pct > 25 && pct <= 50) {
        el.className += ` bg-warning`;
    } else if (pct > 50 && pct <= 75) {
        el.className += ` bg-success`;
    } else if (pct > 75) {
        el.className += ` bg-success`;
    } else {
        el.className += `bg-secondary`;
    }
  });