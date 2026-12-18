function selectDefinition(panel, predicate) {
  let inDefinition = false;
  for (const line of panel.querySelectorAll('.source-line')) {
    if (line.dataset.definition === predicate) inDefinition = true;
    line.classList.toggle('definition-selected', inDefinition);
    if (line.textContent.split('%', 1)[0].trimEnd().endsWith('.')) inDefinition = false;
  }
  panel.querySelector('.definition-selected')?.scrollIntoView({ block: 'center', inline: 'nearest' });
}

export function enablePrologRunner(panel) {
  const run = panel.querySelector('[data-run]');
  run.disabled = false;
  const status = panel.querySelector('[data-execution-status]');
  const result = panel.querySelector('[data-output]');
  const checks = panel.querySelectorAll('[data-check]');
  let worker;
  let timer;

  function finish(message, state) {
    clearTimeout(timer);
    worker?.terminate();
    worker = null;
    run.disabled = false;
    status.textContent = message;
    panel.dataset.state = state;
  }

  function onMessage({ data }) {
    if (data.state === 'error') {
      finish(data.message, 'error');
    } else if (data.state === 'executing') {
      clearTimeout(timer);
      status.textContent = 'Running program…';
      timer = setTimeout(() => finish('Execution exceeded five seconds.', 'error'), 5000);
    } else if (data.state === 'complete') {
      for (const button of checks) {
        const value = data[button.dataset.check];
        button.querySelector('strong').textContent = value === null ? 'Skipped' : value ? 'True' : 'False';
        button.disabled = false;
      }
      result.textContent = data.result;
      const matches = data.result === panel.dataset.answer;
      finish(matches ? 'Matches reference' : 'Differs from reference', matches ? 'match' : 'mismatch');
    }
  }

  for (const button of checks) {
    button.addEventListener('click', () => selectDefinition(panel, button.dataset.predicate));
  }
  run.addEventListener('click', () => {
    if (worker) return;
    run.disabled = true;
    result.textContent = '—';
    for (const button of checks) {
      button.querySelector('strong').textContent = '—';
      button.disabled = true;
    }
    status.textContent = 'Loading SWI-Prolog…';
    panel.dataset.state = 'loading';
    try {
      worker = new Worker(new URL('./prolog-worker.js', import.meta.url), { type: 'module' });
      worker.onmessage = onMessage;
      worker.onerror = () => finish('Unable to start SWI-Prolog in this browser.', 'error');
      timer = setTimeout(() => finish('SWI-Prolog took too long to load.', 'error'), 30000);
      worker.postMessage(panel.dataset.program);
    } catch {
      finish('This browser cannot start the program.', 'error');
    }
  });
  window.addEventListener('pagehide', () => {
    if (worker) finish('Run stopped.', 'idle');
  });
}
