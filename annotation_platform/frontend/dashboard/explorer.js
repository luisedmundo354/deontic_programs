export function enableCaseFilters(form) {
  form.addEventListener('change', event => {
    if (event.target instanceof HTMLSelectElement) form.requestSubmit();
  });
  form.addEventListener('formdata', event => {
    for (const [name, value] of Array.from(event.formData)) {
      if (!value) event.formData.delete(name);
    }
  });
}
