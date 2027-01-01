// Dil değişince sayfa yeniden yüklenir; burada saklananlar geri konur.
const KEY = 'defter-gecis';

/** El sürülmemiş örnek yeni dilde baştan açılır. Veritabanı ya da kutudaki yazı değiştiyse ikisi de kalır. */
export const untouched = (pristine, sql, samples) => pristine && samples.includes(sql);

/** Yeniden çalıştırmak veritabanını değiştirmez. Emin olunamayan her şeye hayır der. */
export const reads = (sql) => {
  const statements = sql.split(';').map((statement) => statement.replace(/^(\s|--[^\n]*(\n|$))+/, '')).filter(Boolean);
  return statements.length > 0 && statements.every((statement) => /^(select|explain)\b/i.test(statement));
};

export function pack(storage, ran) {
  try {
    storage.setItem(KEY, JSON.stringify(ran));
  } catch {
    // Sığmazsa yalnız sonuç düşer.
  }
}

export function unpack(storage) {
  try {
    const ran = JSON.parse(storage.getItem(KEY));
    storage.removeItem(KEY);
    return ran;
  } catch {
    return null;
  }
}
