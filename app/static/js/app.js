// Spin Physics: small enhancements on top of the server-rendered pages. No dependencies.
// Everything works without it; this only adds the parrot pause, count-ups, blink delays, confirm dialogs,
// the record form's steppers and the ball burst.
(function () {
  'use strict';

  var reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  // Elements under `root` matching `selector`, `root` included: an htmx outerHTML swap fires on the new element.
  function select(root, selector) {
    var found = Array.prototype.slice.call(root.querySelectorAll(selector));
    if (root.matches && root.matches(selector)) found.unshift(root);
    return found;
  }

  // Parrot pause: `button[data-pause]` swaps every `img[data-still]` in its `[data-pause-scope]` (or the page)
  // between the animated GIF (the img's own src) and the still PNG (its data-still).
  function parrots(scope) {
    return select(scope, 'img[data-still]');
  }

  function setPaused(scope, paused) {
    parrots(scope).forEach(function (img) {
      if (!img.dataset.gif) img.dataset.gif = img.getAttribute('src');
      img.setAttribute('src', paused ? img.dataset.still : img.dataset.gif);
    });
    scope.querySelectorAll('[data-pause]').forEach(function (button) {
      button.setAttribute('aria-pressed', String(paused));
      var label = paused ? button.dataset.labelPlay : button.dataset.labelPause;
      if (label) button.textContent = label;
    });
  }

  function initParrots(root) {
    // Under reduced motion the stills show from the start, until the visitor presses play.
    if (!reduceMotion.matches) return;
    var scopes = new Set();
    parrots(root).forEach(function (img) {
      if (img.dataset.gif) return;
      scopes.add(img.closest('[data-pause-scope]') || document);
    });
    scopes.forEach(function (scope) {
      setPaused(scope, true);
    });
  }

  document.addEventListener('click', function (event) {
    var pause = event.target.closest('[data-pause]');
    if (pause) {
      var scope = pause.closest('[data-pause-scope]') || document;
      setPaused(scope, pause.getAttribute('aria-pressed') !== 'true');
      return;
    }
    // `button[data-confirm="id"]` opens the <dialog id="id">; its own form (method=dialog) closes it.
    var confirm = event.target.closest('button[data-confirm]');
    if (confirm) {
      var dialog = document.getElementById(confirm.dataset.confirm);
      if (dialog && typeof dialog.showModal === 'function') {
        event.preventDefault();
        // `data-validate` first checks the form's own fields (the ones outside any dialog) and shows the
        // browser's message on the first bad one, instead of opening the dialog over an invalid form.
        if (confirm.hasAttribute('data-validate') && confirm.form) {
          var fields = Array.prototype.slice.call(confirm.form.elements);
          for (var i = 0; i < fields.length; i++) {
            if (!fields[i].closest('dialog') && !fields[i].reportValidity()) return;
          }
        }
        dialog.showModal();
      }
    }
  });

  // Count-up: `[data-countup="1262"]` (optionally `data-from`) counts to its number; without JS or with
  // reduced motion the element simply keeps its text.
  function countUp(el) {
    var target = parseFloat(el.dataset.countup);
    if (isNaN(target)) return;
    var from = parseFloat(el.dataset.from);
    if (isNaN(from)) from = 0;
    var duration = parseFloat(el.dataset.duration) || 900;
    var start = null;
    function frame(now) {
      if (start === null) start = now;
      var t = Math.min((now - start) / duration, 1);
      var eased = 1 - Math.pow(1 - t, 3);
      el.textContent = String(Math.round(from + (target - from) * eased));
      if (t < 1) requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  function initCountUps(root) {
    if (reduceMotion.matches) return;
    select(root, '[data-countup]:not([data-counted])').forEach(function (el) {
      el.dataset.counted = '1';
      countUp(el);
    });
  }

  // Blink delays: an avatar without an explicit delay starts blinking at a random moment, so a list
  // of avatars doesn't blink in unison.
  function initBlinks(root) {
    select(root, '.eye:not([data-blink])').forEach(function (eye) {
      eye.dataset.blink = '1';
      var delay = eye.style.animationDelay;
      if (!delay || parseFloat(delay) === 0) {
        eye.style.animationDelay = (Math.random() * 5).toFixed(2) + 's';
      }
    });
  }

  // Steppers: `button[data-step]` (hidden until this script runs) changes the number input beside it by
  // its step, from 0 when empty, and fires `change` so the form's live preview updates.
  function initSteppers(root) {
    select(root, 'button[data-step][hidden]').forEach(function (button) {
      button.hidden = false;
    });
  }

  // Confirm buttons that open a <dialog> are `hidden` until this script runs; without it the page shows only
  // its <noscript> forms.
  function initConfirms(root) {
    select(root, 'button[data-confirm][hidden], button[data-copy][hidden]').forEach(function (button) {
      button.hidden = false;
    });
  }

  // `button[data-copy="id"]` copies the value of the input with that id (the admin's sign-in link).
  document.addEventListener('click', function (event) {
    var button = event.target.closest('button[data-copy]');
    var source = button && document.getElementById(button.dataset.copy);
    if (!source) return;
    source.select();
    if (navigator.clipboard) navigator.clipboard.writeText(source.value);
    else document.execCommand('copy');
    button.textContent = 'Copied';
  });

  document.addEventListener('click', function (event) {
    var button = event.target.closest('button[data-step]');
    if (!button) return;
    var input = button.parentNode.querySelector('input[type="number"]');
    if (!input) return;
    var value = parseInt(input.value, 10);
    var next = (isNaN(value) ? 0 : value) + parseInt(button.dataset.step, 10);
    var max = input.max === '' ? 99 : parseInt(input.max, 10);
    input.value = String(Math.min(Math.max(next, 0), max));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  });

  // The opponent's name above the game columns follows the chosen chip; Enter in the search box doesn't save.
  document.addEventListener('change', function (event) {
    var radio = event.target;
    if (!radio.matches || !radio.matches('input[name="opponent"]')) return;
    var name = radio.closest('label').querySelector('.opp-name');
    document.querySelectorAll('[data-opp-name]').forEach(function (el) {
      if (name) el.textContent = name.textContent;
    });
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' && event.target.matches && event.target.matches('input[type="search"]')) {
      event.preventDefault();
    }
  });

  // Ball burst: `canvas[data-burst]` (the match page right after saving, `?new=1`) throws about 24 orange and
  // white balls under gravity for 1.2 s, then removes itself. Under reduced motion it is removed at once. The
  // address loses `?new=1`, so a reload doesn't play it again.
  function burst(canvas) {
    if (window.history && history.replaceState) {
      var url = new URL(window.location.href);
      if (url.searchParams.has('new')) {
        url.searchParams.delete('new');
        history.replaceState(null, '', url.pathname + url.search + url.hash);
      }
    }
    var ctx = canvas.getContext('2d');
    if (reduceMotion.matches || !ctx) {
      canvas.remove();
      return;
    }
    var dpr = window.devicePixelRatio || 1;
    var width = window.innerWidth;
    var height = window.innerHeight;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.scale(dpr, dpr);
    var balls = [];
    for (var i = 0; i < 24; i++) {
      var angle = -Math.PI / 2 + (Math.random() - 0.5) * 2.2;
      var speed = 380 + Math.random() * 520;
      balls.push({
        x: width / 2,
        y: height * 0.4,
        vx: Math.cos(angle) * speed,
        vy: Math.sin(angle) * speed,
        r: 7 + Math.random() * 6,
        color: i % 2 ? '#ff7a1a' : '#fffdf8'
      });
    }
    var duration = 1200;
    var start = null;
    var last = null;
    function frame(now) {
      if (start === null) start = last = now;
      var dt = Math.min((now - last) / 1000, 0.05);
      last = now;
      var t = (now - start) / duration;
      if (t >= 1) {
        canvas.remove();
        return;
      }
      ctx.clearRect(0, 0, width, height);
      ctx.globalAlpha = t > 0.75 ? 1 - (t - 0.75) / 0.25 : 1;
      balls.forEach(function (b) {
        b.vy += 1600 * dt;
        b.x += b.vx * dt;
        b.y += b.vy * dt;
        ctx.beginPath();
        ctx.arc(b.x, b.y, b.r, 0, Math.PI * 2);
        ctx.fillStyle = b.color;
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#1b2433';
        ctx.stroke();
      });
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  function initBursts(root) {
    select(root, 'canvas[data-burst]:not([data-done])').forEach(function (canvas) {
      canvas.dataset.done = '1';
      burst(canvas);
    });
  }

  function init(root) {
    initSteppers(root);
    initConfirms(root);
    initBursts(root);
    initBlinks(root);
    initParrots(root);
    initCountUps(root);
  }

  init(document);
  // Fragments swapped in by htmx need the same set-up.
  document.addEventListener('htmx:afterSwap', function (event) {
    init(event.target && event.target.querySelectorAll ? event.target : document);
  });
})();
