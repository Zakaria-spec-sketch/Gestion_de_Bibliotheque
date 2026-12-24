(() => {
  const root = document.documentElement;
  const motion = window.strixMotion = matchMedia('(prefers-reduced-motion: reduce)');
  const sync = () => root.classList.toggle('quiet', motion.matches);
  sync();
  motion.addEventListener('change', sync);
  function daylight() {
    const hour = new Date().getHours();
    root.dataset.sky = hour < 6 || hour >= 20 ? 'night' : hour < 9 ? 'dawn' : hour < 17 ? 'day' : 'sunset';
  }
  daylight();
  setInterval(daylight, 60000);
  document.addEventListener('DOMContentLoaded', () => {
    const owl = document.querySelector('#strix-owl');
    let last = Date.now();
    function wake() {
      last = Date.now();
      owl.classList.remove('asleep','reading');
    }
    setInterval(() => {
      if (motion.matches || document.hidden) return;
      const idle = Date.now() - last;
      owl.classList.toggle('reading', idle > 7000 && idle < 24000);
      owl.classList.toggle('asleep', idle >= 24000);
    }, 1000);
    document.addEventListener('keydown', wake);
    document.addEventListener('pointerdown', wake);
    document.addEventListener('pointermove', e => {
      if (motion.matches) return;
      wake();
      const box = owl.getBoundingClientRect();
      const x = e.clientX - box.left - box.width/2;
      const y = e.clientY - box.top - box.height/2;
      const scale = 5 / Math.max(70, Math.hypot(x,y));
      owl.style.setProperty('--look', 'translate(' + x*scale + 'px,' + y*scale + 'px)');
    });
    function greet() {
      if (motion.matches || !owl.animate) return;
      owl.animate([{transform:'none'},{transform:'translateY(-7px) rotate(-12deg)'},
        {transform:'rotate(9deg)'},{transform:'none'}],{duration:660});
    }
    owl.onclick = greet;
    if (document.querySelector('.msg.ok,body.arrival')) greet();
  });
})();
