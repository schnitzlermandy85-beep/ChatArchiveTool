/* The document and all figures also work offline without JavaScript. */
(() => {
  'use strict';
  document.getElementById('print-report')?.addEventListener('click', () => window.print());

  // One tab stop per calendar. Dates are stored in chronological order, with
  // adjacent days below one another and adjacent weeks from left to right.
  const steps = { ArrowUp: -1, ArrowDown: 1, ArrowLeft: -7, ArrowRight: 7 };
  for (const year of document.querySelectorAll('.calendar-year')) {
    const days = [...year.querySelectorAll('[data-day]')];
    const readout = year.querySelector('output');
    let selected = days[0];
    function inspect(event) {
      const day = event.target.closest('[data-day]');
      if (!day) return;
      readout.textContent = day.getAttribute('aria-label');
      if (event.type !== 'pointerover') {
        selected.setAttribute('tabindex', '-1');
        day.setAttribute('tabindex', '0');
        selected = day;
      }
    }
    for (const type of ['focusin', 'pointerover', 'click']) year.addEventListener(type, inspect);
    year.addEventListener('keydown', event => {
      if (!event.target.hasAttribute('data-day') || event.altKey || event.metaKey || event.ctrlKey) return;
      const delta = steps[event.key];
      if (!delta) return;
      event.preventDefault();
      days[days.indexOf(selected) + delta]?.focus();
    });
  }
})();
