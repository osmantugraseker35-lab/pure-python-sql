// Sayfanın Python tarafını, yayımlanacak dosyalarla Node'da çalıştırır: node sayfa/dene.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { loadPyodide } from './node_modules/pyodide/pyodide.mjs';

const built = (name) => readFileSync(new URL(`../dist-sayfa/${name}`, import.meta.url));
const python = await loadPyodide();
python.unpackArchive(new Uint8Array(built('defter.zip')), 'zip', { extractDir: '/kutu' });
python.runPython("import sys; sys.path.insert(0, '/kutu')");
python.runPython(built('calistir.py').toString());
const order = (...args) => JSON.parse(python.globals.get('order')(...args));
const file = () => python.globals.get('file_data')().toJs();

const sample = order('run', built('ornek.sql').toString());
assert.equal(sample.error, null);
assert.deepEqual(sample.tables.map(({ name, count }) => [name, count]), [['yazar', 6], ['kitap', 12], ['odunc', 8]]);

// Sayfadaki örnek sorular
for (const [, sql] of built('index.html').toString().matchAll(/data-sql="([^"]+)"/g)) {
  const { results, error } = order('run', sql.replaceAll('&#10;', '\n').replaceAll('&lt;', '<'));
  assert.equal(error, null, sql);
  assert.ok(results[0].total > 0, sql);
}

assert.deepEqual(order('run', 'SELECT 1 FROM kitap;\nSELECT x FROM kitap').error, { text: 'x adında sütun yok.', at: 28 });
assert.deepEqual(order('run', "SELECT 9007199254740993 AS n FROM yazar WHERE id = 1").results[0].rows, [['9007199254740993']]);

const saved = file();
const { table, tables } = order('csv', 'Öğrenci notları', '\ufeffAd;Telefon;Not;Boy\r\nAyşe;0532;85;1.234,5\r\n"Ali; Can";0533;;2\r\n');
assert.equal(table, 'Öğrenci_notları');
assert.deepEqual(tables.at(-1).columns.map(({ name, type }) => [name, type]), [['Ad', 'TEXT'], ['Telefon', 'TEXT'], ['Not', 'INTEGER'], ['Boy', 'REAL']]);
order('run', 'SELECT * FROM "Öğrenci_notları"');
assert.equal(order('csv-out').text, '\ufeffAd;Telefon;Not;Boy\r\nAyşe;0532;85;1234,5\r\n"Ali; Can";0533;;2,0\r\n');

const { text } = order('dump');
order('open');
assert.equal(order('run', text).error, null);
assert.equal(order('dump').text, text);

assert.equal(order('open', saved).tables.length, 3);
assert.match(order('open', new TextEncoder().encode(`SQLite format 3\0${'x'.repeat(5000)}`)).failed, /SQLite/);
assert.ok(order('open', new Uint8Array(9000).fill(7)).failed);
console.log('tamam');
process.exit(0);
