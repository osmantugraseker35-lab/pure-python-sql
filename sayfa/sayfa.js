import { pack, reads, unpack, untouched } from './gecis.js';
import { keeper } from './kayitlar.js';

const find = (id) => document.getElementById(id);
const [editor, results, status, problem] = ['sql', 'sonuc', 'durum', 'hata'].map(find);
const LAST = 'defter-son';
/** El sürülmemiş örnek veritabanının hâli. */
const SAMPLE = 'defter-ornek';
const QUERIES = {
  tr: [
    'SELECT kitap.ad, odunc.alan, odunc.aldi\nFROM odunc JOIN kitap ON kitap.id = odunc.kitap_id\nWHERE odunc.getirdi IS NULL\nORDER BY odunc.aldi;',
    'SELECT kitap.ad, COUNT(*) AS kez\nFROM odunc JOIN kitap ON kitap.id = odunc.kitap_id\nGROUP BY kitap.id, kitap.ad\nORDER BY kez DESC;',
    'SELECT yazar.ad, COUNT(*) AS kitap\nFROM kitap JOIN yazar ON yazar.id = kitap.yazar_id\nGROUP BY yazar.id, yazar.ad\nORDER BY kitap DESC;',
    'SELECT ad, yil FROM kitap\nWHERE yil < 1950\nORDER BY yil;',
  ],
  en: [
    'SELECT books.title, loans.borrower, loans.taken\nFROM loans JOIN books ON books.id = loans.book_id\nWHERE loans.returned IS NULL\nORDER BY loans.taken;',
    'SELECT books.title, COUNT(*) AS times\nFROM loans JOIN books ON books.id = loans.book_id\nGROUP BY books.id, books.title\nORDER BY times DESC;',
    'SELECT authors.name, COUNT(*) AS books\nFROM books JOIN authors ON authors.id = books.author_id\nGROUP BY authors.id, authors.name\nORDER BY books DESC;',
    'SELECT title, year FROM books\nWHERE year < 1950\nORDER BY year;',
  ],
};
addEventListener('dil', () => {
  const pristine = Boolean(file) && toBase64(file) === localStorage.getItem(SAMPLE);
  if (untouched(pristine, editor.value, Object.values(QUERIES).flat())) return localStorage.removeItem(LAST);
  remember();
  if (ran) pack(sessionStorage, ran);
});

let worker;
let waiting = new Map();
let count = 0;
/** Veritabanı dosyasının son hâli. */
let file = null;
let tables = [];
let chosen = null;
/** Ekrandaki sonucu veren komut ve yanıtı. */
let ran = null;

function make(tag, properties = {}, ...children) {
  const element = Object.assign(document.createElement(tag), properties);
  element.append(...children);
  return element;
}

// İşçi

function start() {
  worker = new Worker('isci.js', { type: 'module' });
  worker.onmessage = ({ data: { id, answer } }) => {
    waiting.get(id)?.(answer);
    waiting.delete(id);
  };
  // İşçinin hata yazıları sayfanın dilinde gelsin.
  void ask('lang', document.documentElement.lang);
  worker.onerror = () => {
    status.textContent = t('Python indirilemedi. Bağlantını kontrol edip sayfayı yenile.');
    busy(false);
    find('calistir').disabled = find('plan').disabled = true;
  };
}

function ask(kind, ...args) {
  const id = ++count;
  return new Promise((resolve) => {
    waiting.set(id, resolve);
    worker.postMessage({ id, kind, args });
  });
}

/** Tabloları değiştirebilen istekler. Yanıtla birlikte dosyanın yeni hâli gelir. */
async function change(kind, ...args) {
  busy(true);
  const answer = await ask(kind, ...args);
  busy(false);
  if (answer.failed) return answer;
  file = answer.file;
  tables = answer.tables;
  if (!tables.some(({ name }) => name === chosen)) chosen = tables[0]?.name ?? null;
  status.textContent = answer.busy ? t('İşlem açık: COMMIT yazana kadar kaydedilmez, ROLLBACK geri alır.') : '';
  drawTables();
  remember();
  return answer;
}

function busy(value) {
  find('calistir').disabled = find('plan').disabled = value;
  clearTimeout(busy.timer);
  if (value) busy.timer = setTimeout(() => (find('durdur').hidden = false), 1000);
  else find('durdur').hidden = true;
}

function toBase64(bytes) {
  let text = '';
  for (let at = 0; at < bytes.length; at += 8192) text += String.fromCharCode(...bytes.subarray(at, at + 8192));
  return btoa(text);
}

const fromBase64 = (text) => Uint8Array.from(atob(text), (letter) => letter.charCodeAt(0));

function remember() {
  try {
    localStorage.setItem(LAST, JSON.stringify({ file: toBase64(file), sql: editor.value }));
  } catch {
    // Yer yetmezse ya da depolama kapalıysa yalnızca elle kaydedilen durur.
    localStorage.removeItem?.(LAST);
  }
}

// Sol taraf

function drawTables() {
  find('tablolar').replaceChildren(
    ...tables.map((table) => {
      const button = make('button', { type: 'button' }, make('strong', { textContent: table.name }), ` ${t('{0} satır', number(table.count) + (table.more ? '+' : ''))}`);
      button.setAttribute('aria-pressed', String(table.name === chosen));
      button.onclick = () => show(table);
      const item = make('li', {}, button);
      if (table.name === chosen) item.append(make('ul', {}, ...table.columns.map(({ name, type, key }) => make('li', {}, name, make('span', { textContent: { INTEGER: t('tam sayı'), REAL: t('sayı'), TEXT: t('yazı') }[type] + (key ? t(', anahtar') : '') })))));
      return item;
    }),
  );
  if (tables.length === 0) find('tablolar').append(make('li', { textContent: t('Henüz tablo yok. CSV aç ya da “Yeni tablo”ya bas.') }));
  const has = (names) => names.every((name) => tables.some((table) => table.name === name));
  const turkish = has(['yazar', 'kitap', 'odunc']);
  find('ornekler').hidden = !turkish && !has(['authors', 'books', 'loans']);
  // Örnek sorular hangi örnek veritabanı açıksa onun tablolarını sorar.
  document.querySelectorAll('#ornekler button').forEach((button, at) => (button.dataset.sql = QUERIES[turkish ? 'tr' : 'en'][at]));
  drawReady();
}

async function show(table) {
  chosen = table.name;
  drawTables();
  await run(`SELECT * FROM ${table.sql};`, table.name);
}

/** Seçili tabloya göre doldurulan komutlar. */
function drawReady() {
  const table = tables.find(({ name }) => name === chosen);
  const ready = [[t('Yeni tablo'), t('CREATE TABLE ogrenci (\n  id INTEGER PRIMARY KEY,\n  ad TEXT NOT NULL,\n  puan REAL\n);')]];
  if (table) {
    const sample = ({ type }) => (type === 'TEXT' ? t("'yazı'") : '0');
    const key = table.columns.find((column) => column.key) ?? table.columns[0];
    const rest = table.columns.filter((column) => !column.key);
    const field = rest.find(({ type }) => type === 'TEXT') ?? rest[0] ?? key;
    ready.push(
      [t('Listele'), `SELECT * FROM ${table.sql}\nORDER BY ${field.sql}\nLIMIT 20;`],
      [t('Ara'), field.type === 'TEXT' ? `SELECT * FROM ${table.sql}\nWHERE ${field.sql} LIKE '%a%';` : `SELECT * FROM ${table.sql}\nWHERE ${field.sql} > 0;`],
      [t('Say'), `SELECT ${field.sql}, COUNT(*) AS ${t('kac_tane')}\nFROM ${table.sql}\nGROUP BY ${field.sql}\nORDER BY ${t('kac_tane')} DESC;`],
      [t('Satır ekle'), `INSERT INTO ${table.sql} (${(rest.length ? rest : [key]).map(({ sql }) => sql).join(', ')})\nVALUES (${(rest.length ? rest : [key]).map(sample).join(', ')});`],
      [t('Değiştir'), `UPDATE ${table.sql}\nSET ${field.sql} = ${sample(field)}\nWHERE ${key.sql} = ${key.type === 'TEXT' ? t("'yazı'") : '1'};`],
      [t('Sil'), `DELETE FROM ${table.sql}\nWHERE ${key.sql} = ${key.type === 'TEXT' ? t("'yazı'") : '1'};`],
    );
  }
  find('hazir').replaceChildren(
    ...ready.map(([text, sql]) => {
      const button = make('button', { type: 'button', textContent: text });
      button.onclick = () => write(sql);
      return button;
    }),
  );
}

function write(sql) {
  editor.value = sql;
  problem.textContent = '';
  editor.focus();
}

// Sonuçlar

const number = (value) => value.toLocaleString(t('tr'));

function drawResult({ columns, rows, total, numeric, changed, plan }, caption) {
  if (plan) return make('pre', { textContent: rows.map(([line]) => line).join('\n') });
  if (columns.length === 0) return make('p', { textContent: changed > 0 ? t('{0} satır değişti.', number(changed)) : t('Yapıldı.') });
  const head = make('tr', {}, make('th', { scope: 'col', ariaLabel: t('Sıra') }), ...columns.map((name, n) => make('th', { scope: 'col', textContent: name, className: numeric[n] ? 'sayi' : '' })));
  const body = rows.map((row, at) =>
    make('tr', {}, make('th', { scope: 'row', textContent: at + 1 }), ...row.map((value, n) => make('td', { textContent: value ?? t('boş'), className: value === null ? 'bos' : numeric[n] ? 'sayi' : '' }))),
  );
  const table = make('table', {}, make('thead', {}, head), make('tbody', {}, ...body));
  const text = total === 0 ? t('Uyan satır yok.') : total > rows.length ? t('{0} satır, ilk {1} tanesi', number(total), number(rows.length)) : t('{0} satır', number(total));
  const box = make('div', { className: 'tablo', tabIndex: 0 }, table);
  box.setAttribute('role', 'region');
  box.setAttribute('aria-label', caption ?? t('Sonuç'));
  return make('div', {}, make('p', { textContent: caption ? `${caption}: ${text}` : text }), total > 0 ? box : '');
}

async function run(sql, caption) {
  problem.textContent = '';
  if (!sql.trim()) {
    problem.textContent = t('Önce bir komut yaz ya da yukarıdan birini seç.');
    return;
  }
  const answer = await change('run', sql);
  ran = { sql, caption, answer: { results: answer.results, error: answer.error, ms: answer.ms } };
  draw(ran, true);
}

/** `live` değilse yanıt saklanandan çizilir: motor o sorguyu çalıştırmadığı için CSV verilemez. */
function draw({ sql, caption, answer: { results: found, error, ms } }, live) {
  const parts = found.map((result) => drawResult(result, caption));
  if (error) {
    const nth = found.length > 0 ? `${t('{0}. komutta durdu, öncekiler yapıldı.', found.length + 1)} ` : '';
    problem.textContent = nth + error.text;
    if (error.at !== null && !caption) {
      const end = /[\s,;()]/.exec(sql.slice(error.at + 1));
      editor.focus();
      editor.setSelectionRange(error.at, end ? error.at + 1 + end.index : sql.length);
    }
  }
  if (live && found.some(({ columns, plan, total }) => columns.length > 0 && !plan && total > 0)) {
    const save = make('button', { type: 'button', textContent: t('Excel için indir (CSV)') });
    save.onclick = async () => download(`${caption ?? t('sonuc')}.csv`, (await ask('csv-out')).text);
    parts.push(make('p', { className: 'hazir' }, save, make('span', { textContent: t('{0} ms sürdü', number(Math.max(1, Math.round(ms)))) })));
  }
  results.replaceChildren(...parts);
  // Telefonda sonuç ekranın altında kalıyor.
  if (!error && navigator.userActivation?.hasBeenActive) results.scrollIntoView({ block: 'nearest' });
}

function download(name, data) {
  const link = make('a', { href: URL.createObjectURL(new Blob([data])), download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

find('calistir').onclick = () => void run(editor.value);
find('plan').onclick = () => {
  const sql = editor.value.trim();
  void run(/^explain\b/i.test(sql) || !sql ? sql : `EXPLAIN ${sql}`, sql ? 'Plan' : undefined);
};
editor.addEventListener('keydown', (event) => {
  if (event.key !== 'Enter' || !(event.ctrlKey || event.metaKey) || find('calistir').disabled) return;
  event.preventDefault();
  void run(editor.value);
});
for (const button of document.querySelectorAll('[data-sql]')) {
  button.onclick = () => {
    write(button.dataset.sql);
    void run(button.dataset.sql);
  };
}
find('durdur').onclick = async () => {
  worker.terminate();
  waiting = new Map();
  start();
  status.textContent = t('Durduruldu, defter son hâline dönüyor.');
  await change('open', file ?? undefined);
};
find('dokum').onclick = async () => download(t('defter.sql'), (await ask('dump')).text);

// Dosyalar

async function text(from) {
  const bytes = await from.arrayBuffer();
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch {
    // Excel'in Türkçe Windows'ta yazdığı CSV
    return new TextDecoder('windows-1254').decode(bytes);
  }
}

async function addCsv(from) {
  const answer = await change('csv', from.name.replace(/\.\w+$/, ''), await text(from));
  problem.textContent = answer.failed ?? '';
  if (!answer.failed) await show(tables.find(({ name }) => name === answer.table));
}

find('csv').onclick = () => find('csv-dosya').click();
find('csv-dosya').onchange = ({ target }) => {
  if (target.files[0]) void addCsv(target.files[0]);
  target.value = '';
};

async function open({ file: saved, script, sql }) {
  results.replaceChildren();
  ran = null;
  const answer = await change('open', saved ? fromBase64(saved) : undefined);
  if (answer.failed) problem.textContent = answer.failed;
  editor.value = sql ?? '';
  if (script) await run(script);
  else if (tables.length > 0) await show(tables[0]);
}

const kept = keeper({
  key: 'defter',
  extension: '.defter',
  accept: '.defter,.sql,.csv,.tsv',
  suggest: globalThis.metin.lang === 'en' ? 'notebook' : 'defter',
  current: () => ({ file: toBase64(file), sql: editor.value }),
  work: ({ file: bytes }) => bytes,
  open,
  toFile: () => file,
  fromFile: async (from) => {
    if (/\.sql$/i.test(from.name)) return { script: await text(from) };
    const bytes = new Uint8Array(await from.arrayBuffer());
    const { failed } = await ask('look', bytes);
    if (failed) throw new Error(failed);
    return { file: toBase64(bytes) };
  },
  aside: (from) => {
    if (!/\.(csv|tsv)$/i.test(from.name)) return false;
    void addCsv(from);
    return true;
  },
});
find('yeni').after(...kept.buttons);
find('yeni').onclick = () =>
  kept.leave(async () => {
    problem.textContent = '';
    await open({});
    kept.forget();
  });

start();
drawReady();
const carried = unpack(sessionStorage);
let last = null;
try {
  last = JSON.parse(localStorage.getItem(LAST));
} catch {
  // Depolama kapalı ya da kayıt bozuk, örnekle açılır.
}
if (last) await open(last);
else {
  await open({ script: await (await fetch(t('ornek.sql'))).text() });
  results.replaceChildren();
  try {
    localStorage.setItem(SAMPLE, toBase64(file));
  } catch {
    // Depolama kapalı.
  }
  editor.value = document.querySelector('[data-sql]').dataset.sql;
  await run(editor.value);
}
if (carried) {
  const sql = editor.value;
  if (reads(carried.sql)) await run(carried.sql, carried.caption);
  else draw((ran = carried), false);
  editor.value = sql;
}
kept.forget();
