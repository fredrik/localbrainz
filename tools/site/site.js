/* localbrainz site. Source: tools/site/site.js, copied to site/assets/ by tools/build-site.
   Everything here is an enhancement: the pages read fine without it. */
(() => {
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const nf = n => Math.round(n).toLocaleString('en-US').replace(/,/g, ' ');

  /* reveal on scroll */
  const reveals = $$('.reveal');
  if (!('IntersectionObserver' in window) || reduce) reveals.forEach(el => el.classList.add('in'));
  else {
    const io = new IntersectionObserver(es => es.forEach(e => {
      if (!e.isIntersecting) return;
      e.target.classList.add('in');
      io.unobserve(e.target);
    }), { threshold: .08 });
    reveals.forEach(el => io.observe(el));
  }

  /* count up the hero figures */
  if (!reduce) $$('.hero [data-count]').forEach(el => {
    const to = +el.dataset.count, t0 = performance.now(), ms = 1500;
    (function f(t) {
      const p = Math.min(1, (t - t0) / ms), e = 1 - Math.pow(1 - p, 4);
      el.textContent = nf(to * e);
      if (p < 1) requestAnimationFrame(f);
    })(t0);
  });

  /* tooltip for chart marks: data-tip="label|value" */
  const tip = document.getElementById('tip');
  if (tip) {
    const show = (x, y, t) => {
      const [a, b] = t.dataset.tip.split('|');
      tip.textContent = '';
      const s = document.createElement('b'); s.textContent = a; tip.appendChild(s);
      if (b) { const v = document.createElement('span'); v.textContent = b; tip.appendChild(v); }
      tip.style.left = Math.min(innerWidth - 130, Math.max(130, x)) + 'px';
      tip.style.top = y + 'px'; tip.style.opacity = 1;
    };
    document.addEventListener('mousemove', e => {
      const t = e.target.closest && e.target.closest('[data-tip]');
      if (t) show(e.clientX, e.clientY, t); else tip.style.opacity = 0;
    });
    document.addEventListener('focusin', e => {
      const t = e.target.closest && e.target.closest('[data-tip]');
      if (!t) { tip.style.opacity = 0; return; }
      const r = t.getBoundingClientRect(); show(r.left + r.width / 2, r.top, t);
    });
  }

  /* architecture diagram: services show their details, paths light up */
  $$('.dgm-wrap').forEach(wrap => {
    const detail = wrap.querySelector('.dgm-detail');
    const idle = detail ? detail.innerHTML : '';
    let pinned = null, pinnedPath = null;
    const info = id => wrap.querySelector('.dgm-info[data-for="' + id + '"]');
    const showNode = id => {
      $$('.node', wrap).forEach(n => n.classList.toggle('on', n.dataset.node === id));
      if (!detail) return;
      const i = id && info(id);
      detail.innerHTML = i ? i.innerHTML : idle;
    };
    const showPath = p => { if (p) wrap.dataset.path = p; else delete wrap.dataset.path; };
    $$('.node', wrap).forEach(n => {
      const id = n.dataset.node;
      n.addEventListener('mouseenter', () => showNode(id));
      n.addEventListener('mouseleave', () => showNode(pinned));
      n.addEventListener('focus', () => showNode(id));
      n.addEventListener('blur', () => showNode(pinned));
      const pin = () => { pinned = pinned === id ? null : id; showNode(pinned || id); };
      n.addEventListener('click', pin);
      n.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pin(); } });
    });
    $$('.path', wrap).forEach(b => {
      const p = b.dataset.path;
      b.addEventListener('mouseenter', () => showPath(p));
      b.addEventListener('mouseleave', () => showPath(pinnedPath));
      b.addEventListener('focus', () => showPath(p));
      b.addEventListener('blur', () => showPath(pinnedPath));
      b.addEventListener('click', () => {
        pinnedPath = pinnedPath === p ? null : p;
        $$('.path', wrap).forEach(o => o.setAttribute('aria-pressed', String(o.dataset.path === pinnedPath)));
        showPath(pinnedPath);
      });
    });
    document.addEventListener('keydown', e => {
      if (e.key !== 'Escape') return;
      pinned = pinnedPath = null; showNode(null); showPath(null);
      $$('.path', wrap).forEach(o => o.setAttribute('aria-pressed', 'false'));
    });
  });

  /* documentation pages: copy buttons */
  $$('.pre-wrap').forEach(w => {
    const pre = w.querySelector('pre');
    if (!pre || !navigator.clipboard) return;
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'copy'; b.textContent = 'Copy';
    b.addEventListener('click', () => navigator.clipboard.writeText(pre.innerText.replace(/\n$/, '')).then(() => {
      b.textContent = 'Copied'; setTimeout(() => { b.textContent = 'Copy'; }, 1400);
    }, () => {}));
    w.appendChild(b);
  });

  /* documentation pages: mark the section being read in the table of contents */
  const tocLinks = $$('.toc a');
  if (tocLinks.length && 'IntersectionObserver' in window) {
    const byId = new Map(tocLinks.map(a => [decodeURIComponent(a.getAttribute('href').slice(1)), a]));
    const heads = $$('.prose h2[id], .prose h3[id]').filter(h => byId.has(h.id));
    const set = () => {
      let cur = heads[0];
      for (const h of heads) { if (h.getBoundingClientRect().top <= 120) cur = h; else break; }
      tocLinks.forEach(a => a.classList.remove('on'));
      if (cur && scrollY > 40) byId.get(cur.id).classList.add('on');
    };
    let raf = 0;
    addEventListener('scroll', () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; set(); }); }, { passive: true });
    set();
  }

  /* close the mobile page menu after a choice or a click elsewhere */
  $$('.mnav').forEach(d => {
    document.addEventListener('click', e => { if (d.open && !d.contains(e.target)) d.open = false; });
    d.addEventListener('keydown', e => { if (e.key === 'Escape') d.open = false; });
  });
})();
