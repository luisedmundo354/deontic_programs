export function enableExampleSwitch(container) {
  const options = container.querySelectorAll('[data-option]');
  const panels = container.querySelectorAll('[data-panel]');
  for (const option of options) {
    option.addEventListener('click', () => {
      for (const button of options) button.setAttribute('aria-pressed', String(button === option));
      for (const panel of panels) panel.hidden = panel.dataset.panel !== option.dataset.option;
    });
  }

  for (const button of container.querySelectorAll('[data-reveal]')) {
    button.addEventListener('click', () => {
      const suggestions = document.getElementById(button.getAttribute('aria-controls'));
      suggestions.hidden = !suggestions.hidden;
      button.setAttribute('aria-expanded', String(!suggestions.hidden));
      button.textContent = suggestions.hidden ? 'Find evidence' : 'Hide suggestions';
    });
  }
}
