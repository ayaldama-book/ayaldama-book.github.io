/* Аялдама — читалка: настройки, оглавление, место чтения, «поделиться». Без библиотек. */
(() => {
  'use strict';
  const d = document;
  const html = d.documentElement;
  const body = d.body;
  const { kind, lang, slug } = body.dataset;
  let ui = {};
  try { ui = JSON.parse(d.getElementById('ui-strings').textContent) || {}; } catch (e) { /* нет строк */ }

  const store = {
    get(key, fallback) {
      try {
        const v = localStorage.getItem('ayaldama:' + key);
        return v === null ? fallback : JSON.parse(v);
      } catch (e) { return fallback; }
    },
    set(key, value) {
      try { localStorage.setItem('ayaldama:' + key, JSON.stringify(value)); } catch (e) { /* приватный режим */ }
    },
  };
  const count = (path) => {
    try { if (window.goatcounter && window.goatcounter.count) window.goatcounter.count({ path, title: path, event: true }); } catch (e) { /* */ }
  };
  const $$ = (sel, root = d) => Array.from(root.querySelectorAll(sel));

  /* ---------- всплывающее сообщение ---------- */
  const toastEl = d.getElementById('toast');
  let toastTimer = 0;
  function hideToast() {
    if (!toastEl) return;
    toastEl.classList.remove('is-on');
    setTimeout(() => { if (!toastEl.classList.contains('is-on')) toastEl.hidden = true; }, 250);
  }
  function toast(message, actionLabel, action) {
    if (!toastEl) return;
    toastEl.textContent = '';
    const text = d.createElement('span');
    text.textContent = message;
    toastEl.append(text);
    if (actionLabel) {
      const btn = d.createElement('button');
      btn.type = 'button';
      btn.textContent = actionLabel;
      btn.addEventListener('click', () => { hideToast(); action(); });
      toastEl.append(btn);
    }
    toastEl.hidden = false;
    requestAnimationFrame(() => requestAnimationFrame(() => toastEl.classList.add('is-on')));
    clearTimeout(toastTimer);
    toastTimer = setTimeout(hideToast, actionLabel ? 8000 : 2500);
  }

  /* ---------- место чтения ---------- */
  const text = d.getElementById('text');
  const textTop = () => text.getBoundingClientRect().top + window.scrollY;
  // доля текста, которая уже ушла за верхнюю четверть экрана
  const readingPos = () => {
    const h = text.offsetHeight;
    return h ? Math.min(1, Math.max(0, (window.scrollY + window.innerHeight * 0.25 - textTop()) / h)) : 0;
  };
  const posToY = (p) => Math.max(0, textTop() + p * text.offsetHeight - window.innerHeight * 0.25);
  function keepPlace(change) {
    if (!text || window.scrollY < 20) { change(); return; }
    const p = readingPos();
    change();
    window.scrollTo(0, posToY(p));
  }
  function savePos(key, p) {
    const all = store.get('pos', {});
    delete all[key];
    all[key] = Math.round(p * 1000) / 1000;
    const keys = Object.keys(all);
    if (keys.length > 80) delete all[keys[0]];
    store.set('pos', all);
  }

  /* ---------- настройки чтения ---------- */
  const DEFAULTS = { theme: 'auto', font: 'literata', size: 0, spacing: 'normal', align: 'left' };
  const settings = Object.assign({}, DEFAULTS, store.get('settings', {}));
  const form = d.getElementById('settings-form');
  const sizeOut = d.getElementById('size-value');
  const baseSize = () => parseFloat(getComputedStyle(html).getPropertyValue('--fs-base')) || 18;
  const currentSize = () => settings.size || baseSize();
  const darkQuery = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

  function syncThemeColor() {
    const bg = getComputedStyle(body).backgroundColor;
    $$('meta[name="theme-color"]').forEach((m, i) => {
      if (i === 0) { m.removeAttribute('media'); m.content = bg; } else { m.remove(); }
    });
  }
  function applySettings() {
    html.dataset.theme = settings.theme;
    html.dataset.font = settings.font;
    html.dataset.spacing = settings.spacing;
    html.dataset.align = settings.align;
    if (settings.size) html.style.setProperty('--fs', settings.size + 'px');
    else html.style.removeProperty('--fs');
    syncThemeColor();
    if (form) {
      ['theme', 'font', 'spacing', 'align'].forEach((name) => {
        const input = form.querySelector(`input[name="${name}"][value="${settings[name]}"]`);
        if (input) input.checked = true;
      });
    }
    if (sizeOut) sizeOut.textContent = String(Math.round(currentSize()));
  }
  function saveSettings() {
    const diff = {};
    Object.keys(DEFAULTS).forEach((k) => { if (settings[k] !== DEFAULTS[k]) diff[k] = settings[k]; });
    store.set('settings', diff);
  }
  function changeSettings(patch) {
    keepPlace(() => { Object.assign(settings, patch); applySettings(); });
    saveSettings();
  }
  if (form) {
    form.addEventListener('submit', (e) => e.preventDefault());
    form.addEventListener('change', (e) => {
      const t = e.target;
      if (t.name && t.name in DEFAULTS) changeSettings({ [t.name]: t.value });
    });
    form.addEventListener('click', (e) => {
      const step = e.target.closest('[data-size]');
      if (step) {
        const next = Math.min(28, Math.max(14, Math.round(currentSize()) + Number(step.dataset.size)));
        changeSettings({ size: next === baseSize() ? 0 : next });
      }
      if (e.target.closest('[data-reset]')) changeSettings(Object.assign({}, DEFAULTS));
    });
  }
  if (darkQuery && darkQuery.addEventListener) {
    darkQuery.addEventListener('change', () => { if (settings.theme === 'auto') syncThemeColor(); });
  }
  applySettings();

  /* ---------- окна (оглавление, настройки, картинка) и меню ---------- */
  function openDialog(id) {
    const dlg = d.getElementById(id);
    if (!dlg || typeof dlg.showModal !== 'function') return false;
    if (!dlg.open) dlg.showModal();
    dlg.dispatchEvent(new Event('opened'));
    return true;
  }
  d.addEventListener('click', (e) => {
    const opener = e.target.closest('[data-open]');
    if (opener && openDialog(opener.dataset.open)) { e.preventDefault(); return; }
    const closer = e.target.closest('[data-close]');
    if (closer) { const dlg = closer.closest('dialog'); if (dlg) dlg.close(); return; }
    $$('details.menu[open]').forEach((m) => { if (!m.contains(e.target)) m.open = false; });
  });
  $$('dialog').forEach((dlg) => {
    // клик по затемнению вокруг окна закрывает его
    dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg.close(); });
  });
  $$('details.menu').forEach((menu) => {
    menu.addEventListener('toggle', () => {
      if (!menu.open) return;
      $$('details.menu[open]').forEach((other) => { if (other !== menu) other.open = false; });
      // меню открывается вверх, если внизу экрана мало места
      menu.classList.remove('up');
      const pop = menu.querySelector('.menu-pop');
      if (pop && menu.getBoundingClientRect().bottom + pop.offsetHeight + 12 > window.innerHeight) menu.classList.add('up');
    });
  });
  d.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      $$('details.menu[open]').forEach((m) => { m.open = false; m.querySelector('summary').focus(); });
    }
  });

  /* ---------- прочитанные истории ---------- */
  const readSet = () => new Set(store.get('read', []));
  function markRead(root) {
    const read = readSet();
    $$('[data-slug]', root).forEach((el) => {
      const done = read.has(el.dataset.slug);
      el.classList.toggle('is-read', done);
      const link = el.querySelector('a');
      let note = link && link.querySelector('.read-note');
      if (done && link && !note) {
        note = d.createElement('span');
        note.className = 'visually-hidden read-note';
        note.textContent = ', ' + (ui.read_mark || '✓');
        link.append(note);
      } else if (!done && note) note.remove();
    });
  }
  markRead(d);

  /* ---------- оглавление ---------- */
  const toc = d.getElementById('toc');
  if (toc) {
    const filter = d.getElementById('toc-filter');
    const items = $$('.toc-list > li', toc);
    const empty = toc.querySelector('.toc-empty');
    toc.addEventListener('opened', () => {
      markRead(toc);
      const current = toc.querySelector('[aria-current]');
      if (current) current.scrollIntoView({ block: 'center' });
    });
    if (filter) {
      filter.addEventListener('input', () => {
        const q = filter.value.trim().toLowerCase();
        let shown = 0;
        items.forEach((li) => {
          const ok = !q || (/^\d+$/.test(q) ? (li.dataset.n || '').startsWith(q) : (li.dataset.q || '').includes(q));
          li.hidden = !ok;
          if (ok) shown += 1;
        });
        if (empty) empty.hidden = shown > 0;
      });
      filter.addEventListener('keydown', (e) => {
        if (e.key !== 'Enter') return;
        const first = items.find((li) => !li.hidden);
        if (first) window.location.href = first.querySelector('a').href;
      });
    }
  }

  /* ---------- главная: «Продолжить» ---------- */
  const cont = d.getElementById('continue-btn');
  const last = store.get('last', null);
  if (cont && last && last.slug) {
    const list = $$('.story-list > li[data-slug]');
    let i = list.findIndex((li) => li.dataset.slug === String(last.slug));
    if (i >= 0 && readSet().has(String(last.slug))) i += 1; // дочитана — предлагаем следующую
    const li = list[i];
    if (li) {
      cont.href = li.querySelector('a').href;
      cont.querySelector('small').textContent = `${li.querySelector('.n').textContent} · ${li.querySelector('.t').textContent}`;
      cont.hidden = false;
      cont.classList.add('btn-primary');
      const start = d.getElementById('start-btn');
      if (start) start.classList.remove('btn-primary');
    }
  }

  /* ---------- страница истории ---------- */
  if (text && (kind === 'story' || kind === 'epilogue')) {
    const posKey = `${lang}/${slug}`;
    const bar = d.querySelector('.progress span');
    store.set('last', { lang, slug, t: Date.now() });

    let saveTimer = 0;
    let ticking = false;
    const onScroll = () => {
      ticking = false;
      const max = html.scrollHeight - window.innerHeight;
      if (bar) bar.style.transform = `scaleX(${max > 0 ? Math.min(1, window.scrollY / max) : 1})`;
      clearTimeout(saveTimer);
      saveTimer = setTimeout(() => savePos(posKey, readingPos()), 400);
    };
    window.addEventListener('scroll', () => {
      if (!ticking) { ticking = true; requestAnimationFrame(onScroll); }
    }, { passive: true });
    window.addEventListener('pagehide', () => savePos(posKey, readingPos()));
    onScroll();

    // история считается прочитанной, когда её конец побыл на экране
    const end = text.lastElementChild;
    if (end && 'IntersectionObserver' in window) {
      let readTimer = 0;
      new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          clearTimeout(readTimer);
          if (!entry.isIntersecting) return;
          readTimer = setTimeout(() => {
            const read = store.get('read', []);
            if (!read.includes(slug)) { read.push(slug); store.set('read', read); }
            markRead(d);
          }, 1200);
        });
      }).observe(end);
    }

    // вернуть на место, где читатель остановился
    const nav = performance.getEntriesByType ? performance.getEntriesByType('navigation')[0] : null;
    const navType = nav ? nav.type : 'navigate';
    const saved = store.get('pos', {})[posKey];
    if (navType === 'navigate' && !window.location.hash && saved > 0.04 && saved < 0.92) {
      const ready = d.fonts && d.fonts.ready ? d.fonts.ready : Promise.resolve();
      ready.then(() => requestAnimationFrame(() => {
        window.scrollTo(0, posToY(saved));
        toast(ui.resume_note, ui.from_start, () => window.scrollTo({ top: 0, behavior: 'smooth' }));
      }));
    }

    // ← и → на клавиатуре листают истории
    d.addEventListener('keydown', (e) => {
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
      if (d.querySelector('dialog[open]') || (e.target.closest && e.target.closest('input, textarea, select, [contenteditable]'))) return;
      const link = d.querySelector(e.key === 'ArrowLeft' ? 'a[rel="prev"]' : 'a[rel="next"]');
      if (link) { e.preventDefault(); window.location.href = link.href; }
    });

    // при смене языка открыть ту же историю на том же месте
    $$('[data-lang-link]').forEach((a) => {
      a.addEventListener('click', () => {
        const p = readingPos();
        if (p > 0.04 && p < 0.92) savePos(`${a.dataset.langLink}/${slug}`, p);
      });
    });
  }

  /* ---------- выбор языка запоминается ---------- */
  $$('[data-lang-link]').forEach((a) => {
    a.addEventListener('click', () => store.set('lang', a.dataset.langLink));
  });

  /* ---------- предупреждение 18+ ---------- */
  $$('[data-cw-ok]').forEach((btn) => btn.addEventListener('click', () => {
    store.set('cw', 1);
    html.classList.add('cw-ok');
  }));

  /* ---------- поделиться ---------- */
  const canNativeShare = typeof navigator.share === 'function' &&
    window.matchMedia && window.matchMedia('(pointer: coarse)').matches;
  $$('[data-share]').forEach((box) => {
    if (!canNativeShare) return;
    box.querySelector('summary').addEventListener('click', (e) => {
      e.preventDefault();
      navigator.share({ title: box.dataset.title, url: box.dataset.url })
        .then(() => count('share-native'))
        .catch(() => { /* пользователь передумал */ });
    });
  });
  function copyText(value) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(value).catch(() => fallbackCopy(value));
    }
    fallbackCopy(value);
    return Promise.resolve();
  }
  function fallbackCopy(value) {
    const area = d.createElement('textarea');
    area.value = value;
    area.setAttribute('readonly', '');
    area.style.cssText = 'position:fixed;top:0;left:0;opacity:0';
    body.append(area);
    area.select();
    try { d.execCommand('copy'); } catch (e) { /* */ }
    area.remove();
  }
  d.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-copy]');
    if (!btn) return;
    copyText(btn.dataset.copy).then(() => {
      const menu = btn.closest('details');
      if (menu) menu.open = false;
      toast(ui.link_copied);
    });
  });

  /* ---------- иллюстрация во весь экран ---------- */
  const lightbox = d.getElementById('lightbox');
  if (lightbox && typeof lightbox.showModal === 'function') {
    const big = lightbox.querySelector('img');
    $$('[data-lightbox]').forEach((a) => a.addEventListener('click', (e) => {
      e.preventDefault();
      if (big.getAttribute('src') !== a.getAttribute('href')) big.src = a.getAttribute('href');
      lightbox.showModal();
    }));
    lightbox.addEventListener('click', () => lightbox.close());
  }

  /* ---------- верхняя панель прячется при чтении ---------- */
  const topBar = d.getElementById('bar');
  if (topBar) {
    let lastY = window.scrollY;
    let pending = false;
    window.addEventListener('scroll', () => {
      if (pending) return;
      pending = true;
      requestAnimationFrame(() => {
        pending = false;
        const y = window.scrollY;
        if (y < 40) { topBar.classList.remove('is-hidden'); lastY = y; return; }
        if (Math.abs(y - lastY) < 8) return;
        const busy = topBar.querySelector('details[open]') || topBar.contains(d.activeElement);
        topBar.classList.toggle('is-hidden', y > lastY && y > 160 && !busy);
        lastY = y;
      });
    }, { passive: true });
    topBar.addEventListener('focusin', () => topBar.classList.remove('is-hidden'));
  }
})();
