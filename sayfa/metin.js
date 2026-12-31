// Sayfanın İngilizce yazıları. Anahtar, yazının Türkçesidir; yeni yazı eklenince buraya da eklenir.
(() => {
  const KEY = 'pure-python-sql:language';
  const EN = {
    "Henüz tablo yok. CSV aç ya da “Yeni tablo”ya bas.": "No tables yet. Open a CSV or select New table.",
    "Yeni tablo": "New table",
    "Satır ekle": "Add row",
    "Değiştir": "Edit",
    "Uyan satır yok.": "No matching rows.",
    "Sonuç": "Result",
    "Önce bir komut yaz ya da yukarıdan birini seç.": "Enter a command or select one above.",
    "defter: tarayıcıda SQL veritabanı": "Pure Python SQL",
    "defter": "Pure Python SQL",
    "Tablolarını burada tut, istediğini SQL ile sor. Her şey bu sekmede çalışır, yazdıkların bilgisayarından çıkmaz.": "Create tables and query them with SQL. Your data stays in this tab.",
    "Kaynak kodu": "Source code",
    "VS Code ve Visual Studio’da kullan": "Use with VS Code and Visual Studio",
    "Bir .sql dosyası aç. Her çalıştırmada boş bir veritabanı kurulur. Sonuçlar terminale yazılır. Node.js 24+ ve Python 3.12+ gerekir.": "Open a .sql file. Each run starts with an empty database and prints results in the terminal. Requires Node.js 24+ and Python 3.12+.",
    "VS Code’da sağ tıkla ve “Defter: SQL dosyasını bellekte çalıştır” komutunu seç. Visual Studio’da Araçlar → Harici Araçlar menüsüne Defter komutunu ekle.": "Right-click in VS Code and select “Defter: SQL dosyasını bellekte çalıştır”. In Visual Studio, add Defter under Tools → External Tools.",
    "Kurulum": "Installation",
    "Yeni defter": "New database",
    "CSV'den tablo yap": "Import CSV",
    "SQL olarak indir": "Download SQL",
    "Tablolar": "Tables",
    "Veritabanı tarayıcıda çalıştığı için JavaScript gerekiyor.": "Enable JavaScript to run the database in your browser.",
    "Hazırlanıyor. İlk açılışta 5 MB kadar iner.": "Preparing the database. The first download is about 5 MB.",
    "Sor": "Query",
    "Çalıştır": "Run",
    "Nasıl arar?": "Explain query plan",
    "Durdur": "Stop",
    "Örnek sorular": "Sample queries",
    "Hangi kitaplar geri gelmedi?": "Which books have not been returned?",
    "En çok ne okunuyor?": "Most popular books",
    "Kimin kaç kitabı var?": "How many books does each author have?",
    "1950'den eski kitaplar": "Books published before 1950",
    "Hazır komutlar": "Saved commands",
    "Koyu tema": "Dark theme",
    "Açık tema": "Light theme",
    "Tarayıcı kaydedemedi. Dosya olarak indirebilirsin.": "Your browser could not save this item. You can download it as a file.",
    "Kaydedildi": "Saved",
    "Kaydet": "Save",
    "Bu adda bir kayıt var, onun yerine geçer.": "Saving will overwrite the existing item with this name.",
    "Adı ": "Name ",
    "Vazgeç": "Cancel",
    "Dosya olarak indir": "Download as a file",
    "Bu tarayıcıda saklanır, hiçbir yere gönderilmez.": "Saved in this browser only. Nothing is uploaded.",
    "Yazdığını kaydedelim mi?": "Save changes?",
    "Kaydetmezsen geri gelmez.": "Unsaved changes will be lost.",
    "Kaydetme": "Discard changes",
    "Dosya açılamadı": "Could not open file",
    "Kapat": "Close",
    "Sil": "Delete",
    "Silinsin mi?": "Confirm deletion",
    "Aç": "Open",
    "Daha kaydettiğin bir şey yok. “Kaydet” ile sakladıkların burada durur.": "No saved items yet. Select Save to keep your work here.",
    "Bilgisayardan dosya aç": "Open a local file",
    "Tarayıcıda çalışan küçük bir SQL veritabanı. Tablo aç, CSV yükle, SQL ile sor.": "A small SQL database that runs in the browser. Create tables, import CSV and query with SQL.",
    "tr": "en",
    "ornek.sql": "ornek.en.sql",
    "defter.sql": "database.sql",
    "sonuc": "result",
    "Python indirilemedi. Bağlantını kontrol edip sayfayı yenile.": "Python could not be downloaded. Check your connection and reload the page.",
    "İşlem açık: COMMIT yazana kadar kaydedilmez, ROLLBACK geri alır.": "Transaction open: nothing is saved until you run COMMIT; ROLLBACK undoes it.",
    "{0} satır": (n) => (n === "1" ? "1 row" : `${n} rows`),
    "tam sayı": "integer",
    "sayı": "number",
    "yazı": "text",
    ", anahtar": ", key",
    "'yazı'": "'text'",
    "CREATE TABLE ogrenci (\n  id INTEGER PRIMARY KEY,\n  ad TEXT NOT NULL,\n  puan REAL\n);": "CREATE TABLE students (\n  id INTEGER PRIMARY KEY,\n  name TEXT NOT NULL,\n  score REAL\n);",
    "Listele": "List",
    "Ara": "Search",
    "Say": "Count",
    "kac_tane": "how_many",
    "{0} satır değişti.": (n) => (n === "1" ? "1 row changed." : `${n} rows changed.`),
    "Yapıldı.": "Done.",
    "Sıra": "Row number",
    "boş": "null",
    "{0} satır, ilk {1} tanesi": "{0} rows, showing the first {1}",
    "{0}. komutta durdu, öncekiler yapıldı.": "Stopped at statement {0}; the earlier ones ran.",
    "Excel için indir (CSV)": "Download for Excel (CSV)",
    "{0} ms sürdü": "took {0} ms",
    "Durduruldu, defter son hâline dönüyor.": "Stopped. Restoring the database to its last state.",
  };
  // Bağlantıdaki ?lang, sonra kullanıcının seçimi, o da yoksa İngilizce. Sayfa çizilmeden uygulanır.
  let lang = new URL(location.href).searchParams.get('lang');
  try {
    if (lang === 'tr' || lang === 'en') localStorage.setItem(KEY, lang);
    else lang = localStorage.getItem(KEY);
  } catch {}
  lang = lang === 'tr' ? 'tr' : 'en';
  document.documentElement.lang = lang;

  const t = (tr, ...args) => {
    const found = lang === 'en' && Object.hasOwn(EN, tr) ? EN[tr] : tr;
    return typeof found === 'function' ? found(...args) : found.replace(/\{(\d)\}/g, (_, at) => args[at]);
  };
  globalThis.t = t;
  globalThis.metin = { lang, EN };

  if (lang === 'en') {
    const translate = (value) => {
      const text = value.trim();
      return Object.hasOwn(EN, text) ? value.replace(text, () => EN[text]) : value;
    };
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (!node.parentElement.closest('script,style,pre,code,textarea,[contenteditable]')) node.data = translate(node.data);
    }
    for (const name of ['aria-label', 'title', 'placeholder']) {
      for (const element of document.querySelectorAll(`[${name}]`)) element.setAttribute(name, translate(element.getAttribute(name)));
    }
    document.title = translate(document.title);
    const description = document.querySelector('meta[name=description]');
    if (description) description.content = translate(description.content);
  }

  const theme = document.querySelector('#tema');
  if (!theme) return;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = theme.classList.contains('plain') ? 'plain' : 'language-switch';
  button.textContent = lang === 'en' ? 'Türkçe' : 'English';
  button.lang = lang === 'en' ? 'tr' : 'en';
  button.onclick = () => {
    const url = new URL(location.href);
    url.searchParams.set('lang', button.lang);
    // Sayfa, kaybolmaması gereken işi bu olayda saklar.
    dispatchEvent(new Event('dil'));
    location.assign(url.href);
  };
  theme.before(button);
})();
