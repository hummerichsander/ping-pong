// Spin Physics: small enhancements on top of the server-rendered pages. No dependencies.
// Everything works without it; this only adds the parrot pause, count-ups, blink delays and confirm dialogs.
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

  function init(root) {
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
