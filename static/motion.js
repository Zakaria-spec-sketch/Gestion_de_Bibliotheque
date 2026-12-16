(() => {
  const reduced = window.rochdMotion;
  const counters = [...document.querySelectorAll('[data-count]')];
  if (counters.length && !reduced.matches) {
    const start = performance.now();
    function count(now) {
      const progress = reduced.matches ? 1 : Math.min(1, Math.max(0, now - start) / 780);
      for (const counter of counters) {
        const value = Math.round(Number(counter.dataset.count) * (1 - (1 - progress) ** 3));
        if (counter.textContent !== String(value)) counter.textContent = value;
      }
      if (progress < 1) requestAnimationFrame(count);
    }
    count(start);
  }

  for (const hero of document.querySelectorAll('.hero')) {
    const dust = document.createElement('div');
    dust.className = 'dust';
    dust.setAttribute('aria-hidden', 'true');
    for (let i = 0; i < 30; i++) {
      const dot = document.createElement('i');
      const size = 1 + Math.random() * 2.5;
      Object.assign(dot.style, {
        left: Math.random() * 100 + '%', top: Math.random() * 115 + '%',
        width: size + 'px', height: size + 'px',
        animationDelay: -Math.random() * 10 + 's',
        animationDuration: 6 + Math.random() * 6 + 's'
      });
      dust.append(dot);
    }
    hero.prepend(dust);
  }

  for (const item of document.querySelectorAll('.hero, .book')) {
    const book = item.classList.contains('book');
    const keys = book ? ['--yaw', '--pitch'] : ['--mx', '--my'];
    let frame;
    item.addEventListener('pointermove', event => {
      if (reduced.matches || event.pointerType !== 'mouse') return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const bounds = item.getBoundingClientRect();
        const x = (event.clientX - bounds.left) / bounds.width - .5;
        const y = (event.clientY - bounds.top) / bounds.height - .5;
        item.style.setProperty(keys[0], book ? x * 26 + 'deg' : x * 12 + 'px');
        item.style.setProperty(keys[1], book ? -y * 16 + 'deg' : y * 9 + 'px');
      });
    });
    item.addEventListener('pointerleave', () => {
      cancelAnimationFrame(frame);
      for (const key of keys) item.style.removeProperty(key);
    });
  }
})();

(() => {
  const reduced = window.rochdMotion;
  if (reduced.matches) return;

  if ('IntersectionObserver' in window) {
    const observer = new IntersectionObserver(entries => {
      let order = 0;
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const element = entry.target;
        observer.unobserve(element);
        element.style.setProperty('--wait', Math.min(order++, 5) * 48 + 'ms');
        element.classList.add('entering');
      }
    });
    document.querySelectorAll('.shelf > *, .kpi a, .rate, .card:not(:has(.shelf,.rate))')
      .forEach(element => observer.observe(element));
  }

  document.addEventListener('pointerdown', event => {
    const button = event.target.closest('button');
    if (!button || button.disabled || reduced.matches || event.button !== 0) return;
    const box = button.getBoundingClientRect();
    const radius = Math.hypot(box.width, box.height);
    const wave = document.createElement('i');
    wave.className = 'wave';
    wave.setAttribute('aria-hidden', 'true');
    Object.assign(wave.style, {
      left: event.clientX - box.left - radius + 'px',
      top: event.clientY - box.top - radius + 'px',
      width: 2 * radius + 'px', height: 2 * radius + 'px'
    });
    button.append(wave);
    setTimeout(() => wave.remove(), 550);
  });
})();
