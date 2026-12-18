import { enableCaseFilters } from './dashboard/explorer.js';
import { enableExampleSwitch } from './dashboard/evidence-example.js';

document.querySelectorAll('[data-switch]').forEach(enableExampleSwitch);

const filters = document.getElementById("case-filters");
if (filters) enableCaseFilters(filters);

// Keep dropdowns keyboard-accessible without loading the editor bundle.
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape') return;
  const menu = event.target.closest('details.dashboard-menu[open]');
  if (menu) {
    menu.open = false;
    menu.querySelector('summary').focus();
  }
});

document.addEventListener('click', event => {
  for (const menu of document.querySelectorAll('details.dashboard-menu[open]')) {
    if (!menu.contains(event.target)) menu.open = false;
  }
});

const program = document.querySelector('[data-program]');
if (program) {
  import('./dashboard/prolog-runner.js').then(({ enablePrologRunner }) => enablePrologRunner(program));
}

const viewer = document.querySelector('.annotation-viewer');
if (viewer) {
  import('./dashboard/annotation-viewer.js').then(({ enableAnnotationViewer }) => enableAnnotationViewer(viewer));
}
