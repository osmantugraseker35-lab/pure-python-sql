CREATE TABLE authors (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  born INTEGER
);
INSERT INTO authors VALUES
  (1, 'Yaşar Kemal', 1923), (2, 'Sabahattin Ali', 1907), (3, 'Oğuz Atay', 1934),
  (4, 'Halide Edib Adıvar', 1884), (5, 'Sait Faik Abasıyanık', 1906), (6, 'Adalet Ağaoğlu', 1929);

CREATE TABLE books (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  author_id INTEGER,
  year INTEGER
);
INSERT INTO books VALUES
  (1, 'İnce Memed', 1, 1955), (2, 'Yer Demir Gök Bakır', 1, 1963), (3, 'Orta Direk', 1, 1960),
  (4, 'Kürk Mantolu Madonna', 2, 1943), (5, 'Kuyucaklı Yusuf', 2, 1937), (6, 'İçimizdeki Şeytan', 2, 1940),
  (7, 'Tutunamayanlar', 3, 1972), (8, 'Tehlikeli Oyunlar', 3, 1973), (9, 'Sinekli Bakkal', 4, 1936),
  (10, 'Semaver', 5, 1936), (11, 'Son Kuşlar', 5, 1952), (12, 'Ölmeye Yatmak', 6, 1973);

CREATE TABLE loans (
  id INTEGER PRIMARY KEY,
  book_id INTEGER,
  borrower TEXT NOT NULL,
  taken TEXT NOT NULL,
  returned TEXT
);
INSERT INTO loans (book_id, borrower, taken, returned) VALUES
  (1, 'Elif', '2026-10-02', '2026-10-20'), (4, 'Mert', '2026-10-05', NULL), (7, 'Zeynep', '2026-10-11', '2026-11-30'),
  (4, 'Elif', '2026-09-01', '2026-09-14'), (1, 'Can', '2026-11-03', NULL), (10, 'Mert', '2026-11-08', '2026-11-15'),
  (1, 'Zeynep', '2026-12-01', NULL), (5, 'Can', '2026-12-04', NULL);
