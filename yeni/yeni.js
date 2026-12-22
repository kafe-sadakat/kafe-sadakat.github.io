/* Mührüm · yeni arayüz (deneme). Dış kitaplık yok. */
(() => {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const fine = matchMedia('(hover: hover) and (pointer: fine)').matches;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];

  requestAnimationFrame(() => document.body.classList.add('is-loaded'));
  const yr = $('#yr'); if (yr) yr.textContent = new Date().getFullYear();

  /* scroll reveal */
  const io = new IntersectionObserver((es) => es.forEach(e => {
    if (e.isIntersecting) { e.target.classList.add('is-in'); io.unobserve(e.target); }
  }), { threshold: 0.12, rootMargin: '0px 0px -8% 0px' });
  const watch = (els) => els.forEach(el => io.observe(el));
  watch($$('.reveal'));

  /* progress bar + hide nav on scroll down */
  const bar = $('.progress span'), nav = $('.nav');
  let lastY = 0, ticking = false;
  const onScroll = () => {
    const y = scrollY, h = document.documentElement.scrollHeight - innerHeight;
    bar.style.transform = `scaleX(${h > 0 ? y / h : 0})`;
    nav.classList.toggle('is-hidden', y > lastY && y > 300);
    lastY = y; ticking = false;
  };
  addEventListener('scroll', () => { if (!ticking) { ticking = true; requestAnimationFrame(onScroll); } }, { passive: true });

  /* cursor + magnetic buttons + tilt (only fine pointers, no reduced motion) */
  if (fine && !reduce) {
    const cur = $('.cursor');
    let cx = innerWidth / 2, cy = innerHeight / 2, tx = cx, ty = cy;
    addEventListener('mousemove', e => { tx = e.clientX; ty = e.clientY; });
    (function loop() { cx += (tx - cx) * .2; cy += (ty - cy) * .2; cur.style.transform = `translate(${cx}px,${cy}px)`; requestAnimationFrame(loop); })();
    document.addEventListener('mouseover', e => cur.classList.toggle('is-big', !!e.target.closest('a,button')));

    $$('.magnetic').forEach(el => {
      el.addEventListener('mousemove', e => {
        const r = el.getBoundingClientRect();
        el.style.transform = `translate(${(e.clientX - r.left - r.width / 2) * .25}px,${(e.clientY - r.top - r.height / 2) * .35}px)`;
      });
      el.addEventListener('mouseleave', () => { el.style.transform = ''; });
    });
    $$('.tilt').forEach(el => {
      el.addEventListener('mousemove', e => {
        const r = el.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
        el.style.transform = `perspective(900px) rotateX(${-y * 6}deg) rotateY(${x * 8}deg)`;
      });
      el.addEventListener('mouseleave', () => { el.style.transform = ''; });
    });
  }

  /* interactive stamp card */
  const TARGET = 6, grid = $('#sc-grid'), btn = $('#sc-btn'), count = $('#sc-count'), done = $('#sc-done');
  const STAMP = '<svg viewBox="0 0 40 40" aria-hidden="true"><circle cx="20" cy="20" r="18" fill="#D7FF3A"/><circle cx="20" cy="20" r="14" fill="none" stroke="#16122B" stroke-width="1.6" stroke-dasharray="2.4 2.4"/><path d="M13.5 20.5l4.2 4.2 8.8-9.4" fill="none" stroke="#16122B" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  let n = 0;
  for (let i = 0; i < TARGET; i++) {
    const s = document.createElement('div');
    s.className = 'slot'; s.setAttribute('role', 'listitem'); s.setAttribute('aria-label', `Mühür ${i + 1}: boş`);
    s.style.setProperty('--rot', `${Math.round(Math.random() * 40 - 20)}deg`);
    s.innerHTML = STAMP; grid.appendChild(s);
  }
  const slots = $$('.slot', grid);
  const render = () => {
    slots.forEach((s, i) => { s.classList.toggle('is-on', i < n); s.setAttribute('aria-label', `Mühür ${i + 1}: ${i < n ? 'dolu' : 'boş'}`); });
    count.textContent = `${n} / ${TARGET}`;
  };
  btn.addEventListener('click', () => {
    if (n >= TARGET) return;
    n++; render();
    if (navigator.vibrate) navigator.vibrate(12);
    if (n === TARGET) setTimeout(() => {
      done.innerHTML = '<div><b>Ödül hazır!</b><p>1 Kahve İkram seni bekliyor.</p><button type="button">Yeni kart</button></div>';
      done.classList.add('is-on');
      $('button', done).addEventListener('click', () => { n = 0; render(); done.classList.remove('is-on'); btn.focus(); });
      $('button', done).focus();
    }, 450);
  });
  render();

  /* live directory from /dizin.json (built by tools/build_directory.py) */
  const cards = $('#cards'), note = $('#dir-note');
  const esc = (t) => String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const okColor = (c) => /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(c || '') ? c : '#5B2EFF';
  const initials = (name) => String(name || '?').replace(/^Demo\s+/i, '').split(/\s+/).slice(0, 2).map(w => w[0] || '').join('').toLocaleUpperCase('tr-TR');

  const load = async () => {
    for (const url of ['/dizin.json', '../dizin.json', 'dizin.json']) {
      try { const r = await fetch(url, { cache: 'no-store' }); if (r.ok) return await r.json(); } catch (_) { /* try next */ }
    }
    throw new Error('dizin yok');
  };
  load().then(d => {
    const list = (d.cafes || []).slice().sort((a, b) => (b.isFeatured - a.isFeatured) || String(a.name).localeCompare(String(b.name), 'tr'));
    if (!list.length) { note.textContent = 'Henüz listelenen işletme yok.'; return; }
    const demo = list.some(c => /^Demo\b/i.test(c.name || '') || /demo/i.test(c.address || ''));
    note.textContent = `${list.length} işletme${demo ? ' · Şu an listedekiler deneme amaçlı örnek işletmelerdir, gerçek değildir.' : ''}`;
    cards.innerHTML = list.map((c, i) => {
      const t = Math.max(1, Math.min(12, Number(c.stampTarget) || 6));
      const filled = Math.min(t - 1, (i * 7) % t);
      const dots = Array.from({ length: t }, (_, k) => `<i class="${k < filled ? 'on' : ''}"></i>`).join('');
      const loc = [c.district, c.city].filter(Boolean).map(esc).join(', ');
      return `<article class="biz" data-cat="${esc(c.categoryLabel)}" style="--c:${okColor(c.accentColor)}">
        <span class="cat">${esc(c.categoryLabel)}</span>
        <div class="biz-top"><span class="biz-av" aria-hidden="true">${esc(initials(c.name))}</span>
          <div><h3>${esc(c.name)}</h3><p class="loc">${loc}</p></div></div>
        <p class="rw">Ödül: <b>${esc(c.rewardName || 'Sürpriz')}</b> · ${t} mühür</p>
        <div class="dots" aria-hidden="true">${dots}</div>
      </article>`;
    }).join('');
    const bizEls = $$('.biz', cards);
    bizEls.forEach((el, i) => el.style.transitionDelay = `${(i % 4) * 70}ms`);
    if (reduce) bizEls.forEach(el => el.classList.add('is-in')); else watch(bizEls);
  }).catch(() => { note.textContent = 'İşletme listesi şu an yüklenemedi.'; });

  /* filter chips */
  $$('.chip').forEach(ch => ch.addEventListener('click', () => {
    $$('.chip').forEach(c => c.classList.toggle('is-on', c === ch));
    const f = ch.dataset.filter;
    $$('.biz', cards).forEach(b => b.classList.toggle('is-hidden', f !== 'all' && b.dataset.cat !== f));
  }));
})();
