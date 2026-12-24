const dateLabel = document.querySelector('[data-date]');
if (dateLabel) {
  dateLabel.textContent = new Intl.DateTimeFormat('fr-FR', {dateStyle:'full'})
    .format(new Date()).toUpperCase();
}
const menu = document.querySelector('.chart-nav');
if (menu) {
  const charts = [...document.querySelectorAll('.chart')];
  function show(index) {
    charts.forEach((chart, i) => {
      chart.hidden = i !== index;
      menu.children[i].setAttribute('aria-pressed', String(i === index));
    });
  }
  charts.forEach((chart, i) => {
    const button = document.createElement('button');
    button.textContent = chart.querySelector('h2').textContent;
    button.addEventListener('click', () => show(i));
    menu.append(button);
  });
  show(0);
  menu.hidden = false;
}

const volume = document.querySelector('.volume');
if (volume) {
  const isLoginBook = volume.closest('.welcome') !== null;
  const turnInterval = isLoginBook ? 5000 : 2500;
  const turnDuration = isLoginBook ? 850 : 340;
  const spreads = [...volume.querySelectorAll('.spread')];
  const controls = document.querySelector('.turns');
  const [prev, next] = controls.querySelectorAll('button');
  const reduced = window.strixMotion;
  let current = 0;
  let timer;
  const output = controls.querySelector('output');
  function schedule() {
    clearInterval(timer);
    output.setAttribute('aria-live', reduced.matches ? 'polite' : 'off');
    if (!reduced.matches && !document.hidden && !volume.contains(document.activeElement)) {
      timer = setInterval(() => turn(1), turnInterval);
    }
  }
  document.addEventListener('visibilitychange', schedule);
  volume.addEventListener('focusin', () => clearInterval(timer));
  volume.addEventListener('focusout', () => queueMicrotask(schedule));
  reduced.addEventListener('change', schedule);
  function manual(direction) {
    turn(direction);
    schedule();
  }
  function turn(direction) {
    volume.querySelector('.flipper')?.remove();
    const old = spreads[current];
    current = (current + direction + spreads.length) % spreads.length;
    const page = spreads[current];
    old.hidden = true;
    page.hidden = false;
    controls.querySelector('output').textContent = 'Page ' + (current + 1) + ' sur ' + spreads.length;
    if (reduced.matches || !volume.animate) return;
    const flap = document.createElement('div');
    flap.className = 'flipper';
    const right = direction > 0 ? old : page;
    const left = direction > 0 ? page : old;
    flap.append(right.lastElementChild.cloneNode(true), left.firstElementChild.cloneNode(true));
    const arch = flap.querySelector("clipPath");
    flap.setAttribute('aria-hidden', 'true');
    flap.inert = true;
    if (arch) {
      arch.id = 'turning-arch';
      flap.querySelector('[clip-path]').setAttribute('clip-path', 'url(#turning-arch)');
    }
    volume.append(flap);
    const motion = flap.animate([{transform:'rotateY(0deg)'},{transform:'rotateY(-180deg)'}],
      {duration:turnDuration, easing:'ease-in-out', direction:direction > 0 ? 'normal' : 'reverse'});
    motion.onfinish = () => flap.remove();
  }
  controls.hidden = spreads.length < 2;
  if (spreads.length > 1) {
    prev.onclick = () => manual(-1);
    next.onclick = () => manual(1);
    volume.style.cursor = 'pointer';
    let start;
    volume.onpointerdown = e => {
      if (e.target.closest('a') || e.button !== 0) return;
      start = e.clientX;
      volume.setPointerCapture(e.pointerId);
    };
    volume.onpointerup = e => {
      if (!volume.hasPointerCapture(e.pointerId)) return;
      const delta = e.clientX - start;
      const box = volume.getBoundingClientRect();
      manual(Math.abs(delta) > 25 ? -Math.sign(delta) : e.clientX < box.left + box.width/2 ? -1 : 1);
    };
    controls.onkeydown = e => {
      if (e.key === 'ArrowLeft') manual(-1);
      if (e.key === 'ArrowRight') manual(1);
    };

    schedule();
  }
}
