import SWIPL from 'swipl-wasm/dist/swipl/swipl-web.js';
import wasmURL from 'swipl-wasm/dist/swipl/swipl-web.wasm?url';
import dataURL from 'swipl-wasm/dist/swipl/swipl-web.data?url';
import { runDecision, verifySource } from './program-checks.js';

async function execute(caseIdentifier) {
  if (typeof caseIdentifier !== 'string' || !/^uscis_[0-9a-f]{8}$/.test(caseIdentifier)) {
    throw new Error('Invalid published case.');
  }
  const manifest = await fetch('/downloads/program-hashes.json');
  if (!manifest.ok) throw new Error('The release checksums could not be loaded.');
  const checksums = await manifest.json();
  if (!Object.hasOwn(checksums, caseIdentifier)) throw new Error('Unknown published case.');
  const response = await fetch('/cases/' + caseIdentifier + '/program.pl');
  if (!response.ok) throw new Error('The program could not be loaded.');
  const source = await verifySource(caseIdentifier, await response.arrayBuffer(), checksums);
  const errors = [];
  const runtime = await SWIPL({
    arguments: ['-q'],
    locateFile: path => new URL(path.endsWith('.data') ? dataURL : wasmURL, self.location.href).href,
    printErr: message => {
      if (message.includes('ERROR:')) errors.push(message);
    }
  });
  self.postMessage({ state: 'executing' });
  runtime.FS.writeFile('/reference.pl', source);
  const loaded = runtime.prolog.query("consult('/reference.pl').").once();
  if (!loaded.success || errors.length) throw new Error('SWI-Prolog could not load this program.');
  const decision = runDecision(runtime.prolog);
  if (errors.length) throw new Error('SWI-Prolog reported an execution error.');
  self.postMessage({ state: 'complete', ...decision });
}

self.onmessage = event => {
  self.onmessage = null;
  execute(event.data).catch(error => self.postMessage({ state: 'error', message: error.message }));
};
