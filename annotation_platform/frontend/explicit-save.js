// Shared explicit-save behavior. Inputs remain untouched after errors/conflicts.
export function explicitEditor(form) {
  const status = form.querySelector('[data-editor-status]');
  let dirty = false;
  let sending = false;

  function message(text, state = '') {
    status.textContent = text;
    status.dataset.state = state;
  }

  function changed() {
    dirty = true;
    message('Unsaved changes', 'dirty');
  }

  window.addEventListener('beforeunload', event => {
    if (dirty || sending) {
      event.preventDefault();
      event.returnValue = '';
    }
  });

  async function save(url, payload, onSaved) {
    if (sending) return;
    sending = true;
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    message('Saving…');
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 20000);
    try {
      const response = await fetch(url, {
        method: 'PUT', credentials: 'same-origin', signal: controller.signal,
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content
        },
        body: JSON.stringify(payload)
      });
      const result = response.headers.get('content-type')?.includes('application/json')
        ? await response.json() : {};
      if (!response.ok || response.redirected) {
        throw new Error(result.message || 'Your session needs refreshing. Copy your edits before signing in again.');
      }
      dirty = !onSaved(result);
      message(dirty ? 'Saved · newer changes are still unsaved' : 'Saved', dirty ? 'dirty' : 'saved');
    } catch (error) {
      dirty = true;
      message(error.name === 'AbortError'
        ? 'Save timed out. Your edits are still here. Check your connection and retry.'
        : error.message, 'error');
    } finally {
      clearTimeout(timeout);
      sending = false;
      button.disabled = false;
    }
  }

  return {changed, message, save};
}
