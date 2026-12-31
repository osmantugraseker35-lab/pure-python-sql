import { loadPyodide } from './pyodide/pyodide.mjs';

const loading = load();
loading.catch(() => {});

async function load() {
  const here = new URL('.', import.meta.url).href;
  const [python, archive, script] = await Promise.all([
    loadPyodide({ indexURL: `${here}pyodide/` }),
    fetch('defter.zip').then((answer) => answer.arrayBuffer()),
    fetch('calistir.py').then((answer) => answer.text()),
  ]);
  python.unpackArchive(archive, 'zip', { extractDir: '/kutu' });
  python.runPython("import sys; sys.path.insert(0, '/kutu')");
  python.runPython(script);
  return python;
}

addEventListener('message', async ({ data: { id, kind, args } }) => {
  let python;
  try {
    python = await loading;
  } catch (error) {
    // Sayfa bunu `error` olayı olarak görsün.
    setTimeout(() => { throw error; });
    return;
  }
  const answer = JSON.parse(python.globals.get('order')(kind, ...args));
  if (answer.tables && !answer.failed) {
    const proxy = python.globals.get('file_data')();
    answer.file = proxy.toJs();
    proxy.destroy();
  }
  postMessage({ id, answer });
});
