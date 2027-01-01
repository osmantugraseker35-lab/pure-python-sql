import assert from 'node:assert/strict';
import test from 'node:test';

import { pack, reads, unpack, untouched } from './gecis.js';

test('yazılan SQL örnek veritabanında da kalır', () => {
  assert.equal(untouched(true, 'SELECT 1;', ['SELECT 1;']), true);
  assert.equal(untouched(true, 'SELECT benim', ['SELECT 1;']), false);
  assert.equal(untouched(false, 'SELECT 1;', ['SELECT 1;']), false);
});

test('yalnız okuyan komut yeniden çalıştırılır', () => {
  assert.equal(reads('SELECT 1;\n-- not\nexplain select 2;'), true);
  for (const sql of ['', 'INSERT INTO t VALUES (1)', 'SELECT 1; DELETE FROM t', "SELECT ';x'"]) assert.equal(reads(sql), false, sql);
});

test('sonuç bir kez geri verilir', () => {
  const map = new Map();
  const storage = { getItem: (key) => map.get(key) ?? null, setItem: (key, value) => map.set(key, value), removeItem: (key) => map.delete(key) };
  pack(storage, { sql: 'SELECT 1' });
  assert.deepEqual([unpack(storage), unpack(storage)], [{ sql: 'SELECT 1' }, null]);
});
