// MeshFix Web: the texts of the interface. English is the key; each text
// has a Ukrainian translation. tr("Open {n}", { n: 3 }).

const UK = {
  "MeshFix Web": "MeshFix Web",
  "Open": "Відкрити",
  "Open a mesh: STL, 3MF, OBJ, PLY, OFF, glTF, or a ZIP archive with mesh files.": "Відкрийте сітку: STL, 3MF, OBJ, PLY, OFF, glTF або архів ZIP з файлами сіток.",
  "Repair": "Полагодити",
  "Undo": "Скасувати",
  "Save": "Зберегти",
  "Share": "Поділитися",
  "Units": "Одиниці",
  "Method": "Метод",
  "meshfix (12 steps)": "meshfix (12 кроків)",
  "Alpha wrap": "Обгортка alpha wrap",
  "Volume rebuild": "Обʼємна перебудова",
  "Format": "Формат",
  "Bodies": "Тіла",
  "Problems": "Проблеми",
  "Log": "Журнал",
  "Triangles": "Трикутники",
  "Open edges": "Відкриті ребра",
  "Non-manifold edges": "Non-manifold ребра",
  "Flipped edges": "Вивернуті ребра",
  "Degenerate faces": "Вироджені грані",
  "Separate parts": "Окремі частини",
  "Inside-out parts": "Вивернуті частини",
  "Holes": "Дірки",
  "Size": "Розмір",
  "Volume": "Обʼєм",
  "Closed": "Закрита",
  "yes": "так",
  "no": "ні",
  "The mesh is clean.": "Сітка чиста.",
  "The mesh has problems.": "Сітка має проблеми.",
  "Reading {name}…": "Читаю {name}…",
  "Checking…": "Перевіряю…",
  "Repairing {name}: {step}": "Ремонтую {name}: {step}",
  "Opened {name}: {n} triangles": "Відкрито {name}: {n} трикутників",
  "ZIP: {n} mesh files opened": "ZIP: відкрито файлів сітки: {n}",
  "ZIP: {n} other files skipped: {names}": "ZIP: пропущено інших файлів ({n}): {names}",
  "ZIP: not read: {file}": "ZIP: не прочитано: {file}",
  "Repaired in {s} s: {before} → {after} triangles": "Відремонтовано за {s} с: {before} → {after} трикутників",
  "The repair used the fallback: {name}": "Ремонт використав запасний метод: {name}",
  "Failed: {message}": "Помилка: {message}",
  "Saved {name}": "Збережено {name}",
  "Undo: the model before the repair": "Скасовано: модель до ремонту",
  "The repair stopped with an error. The model is as before.": "Ремонт зупинився з помилкою. Модель така, як була.",
  "Works offline. Your files stay on this device.": "Працює без інтернету. Файли лишаються на цьому пристрої.",
  "Install": "Встановити",
  "A new version is ready. Reload?": "Готова нова версія. Перезавантажити?",
  "Reload": "Перезавантажити",
  "Units guessed from the size {span}: {unit}": "Одиниці вгадано за розміром {span}: {unit}",
  "The file gives the unit: {unit}": "Файл задає одиниці: {unit}",
  "Drop mesh files or a ZIP archive here": "Перетягніть сюди файли сіток або архів ZIP",
  "Show": "Показати",
  "body {i}": "тіло {i}",
  "Language": "Мова",
  "{n} files": "{n} файлів",
  "Stitch seams": "Зшити шви",
  "Fill tiny holes": "Закрити дрібні дірки",
  "Remove duplicates": "Прибрати дублі",
  "Fix orientation": "Узгодити орієнтацію",
  "Fill tiny holes (2)": "Закрити дрібні дірки (2)",
  "Stitch seams (2)": "Зшити шви (2)",
  "Fix orientation (2)": "Узгодити орієнтацію (2)",
  "Fill holes": "Закрити дірки",
  "Merge bodies": "Обʼєднати тіла",
  "Fix degenerate faces": "Виправити вироджені грані",
  "Remove tiny shells": "Прибрати крихітні оболонки",
  "Split T-junctions": "Розрізати T-зʼєднання",
  "STL-safe output": "Вихід, безпечний для STL",
  "Starting…": "Починаю…",
};

const LANGS = { en: null, uk: UK };
let lang = (localStorage.getItem("lang") || navigator.language || "en").slice(0, 2) === "uk" ? "uk" : "en";

export function language() {
  return lang;
}

export function setLanguage(l) {
  lang = LANGS[l] !== undefined ? l : "en";
  localStorage.setItem("lang", lang);
  document.documentElement.lang = lang;
}

export function tr(text, args = {}) {
  const table = LANGS[lang];
  let s = (table && table[text]) || text;
  for (const [k, v] of Object.entries(args)) s = s.split("{" + k + "}").join(String(v));
  return s;
}

// The number format of the language: «1,234» or «1 234».
export function num(n, digits = 0) {
  return new Intl.NumberFormat(lang === "uk" ? "uk-UA" : "en-US", { maximumFractionDigits: digits }).format(n);
}

// Translate the static texts of the page: elements with data-tr.
export function translatePage(root = document) {
  for (const el of root.querySelectorAll("[data-tr]")) el.textContent = tr(el.dataset.tr);
  for (const el of root.querySelectorAll("[data-tr-title]")) el.title = tr(el.dataset.trTitle);
}

export const UK_TABLE = UK;
