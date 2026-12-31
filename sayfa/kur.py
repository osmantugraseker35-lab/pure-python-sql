"""Deneme sayfasını ``dist-sayfa`` klasörüne kurar: ``uv run python sayfa/kur.py``"""

import shutil
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent / "src" / "defter"
TARGET = HERE.parent / "dist-sayfa"
MODULES = HERE / "node_modules"
PYODIDE = ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")
FONTS = (("overpass", 400), ("overpass", 700), ("overpass-mono", 400))

shutil.rmtree(TARGET, ignore_errors=True)
(TARGET / "pyodide").mkdir(parents=True)
for name in (
    "index.html",
    "sayfa.css",
    "sayfa.js",
    "metin.js",
    "kayitlar.js",
    "isci.js",
    "calistir.py",
    "ornek.sql",
    "ornek.en.sql",
):
    shutil.copy(HERE / name, TARGET)
for name in PYODIDE:
    shutil.copy(MODULES / "pyodide" / name, TARGET / "pyodide")
for font, weight in FONTS:
    for part in ("latin", "latin-ext"):
        shutil.copy(MODULES / "@fontsource" / font / "files" / f"{font}-{part}-{weight}-normal.woff2", TARGET)

with zipfile.ZipFile(TARGET / "defter.zip", "w", zipfile.ZIP_DEFLATED) as archive:
    for path in sorted(PACKAGE.glob("*.py")):
        archive.write(path, path.relative_to(PACKAGE.parent).as_posix())
    archive.write(HERE / "ingilizce.py", "ingilizce.py")
print(TARGET)
