import { startUnitEditor } from './unit-editor.js';
import { startCodeEditors } from './code-editor.js';

const unitEditorDataElement = document.getElementById('unit-editor-data');
if (unitEditorDataElement) {
  startUnitEditor(JSON.parse(unitEditorDataElement.textContent));
}

const codeEditorDataElement = document.getElementById('unit-code-data');
if (codeEditorDataElement) {
  startCodeEditors(JSON.parse(codeEditorDataElement.textContent));
}
