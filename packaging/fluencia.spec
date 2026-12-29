# pyinstaller packaging/fluencia.spec
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

root = Path(SPECPATH).parent
datas, binaries, hidden = [(str(root / ".env.example"), ".")], [], []
packages = (
    "faster_whisper", "ctranslate2", "pysilero_vad", "sounddevice", "_sounddevice_data", "pypdfium2", "pypdfium2_raw",
)  # fmt: skip
for package in packages:
    more_datas, more_binaries, more_hidden = collect_all(package)
    datas += more_datas
    binaries += more_binaries
    hidden += more_hidden

analysis = Analysis(
    [str(root / "main.py")],
    pathex=[str(root)],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "torch", "tensorflow", "transformers"],
)
# O motor de páginas traz os textos de todos os idiomas e as ferramentas de desenvolvedor, que o app não usa.
unused = ("qtwebengine_devtools_resources", "/translations/", "/qml/")
languages = ("qtwebengine_locales/pt-BR.pak", "qtwebengine_locales/en-US.pak")
analysis.datas = [
    entry
    for entry in analysis.datas
    if not any(part in entry[0].replace("\\", "/") for part in unused)
    or entry[0].replace("\\", "/").endswith(languages)
]
# Metadados que o Windows mostra em Propriedades e no Gerenciador de Tarefas
sys.path.insert(0, str(root))
from app.version import VERSION  # noqa: E402

numbers = tuple(int(n) for n in f"{VERSION}.0".split("."))[:4]
strings = {
    "CompanyName": "Nathan Camini",
    "FileDescription": "Fluencia",
    "FileVersion": VERSION,
    "InternalName": "Fluencia",
    "OriginalFilename": "Fluencia.exe",
    "ProductName": "Fluencia",
    "ProductVersion": VERSION,
}
metadata = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable("041604B0", [StringStruct(k, v) for k, v in strings.items()])]),
        VarFileInfo([VarStruct("Translation", [0x0416, 1200])]),
    ],
)
exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name="Fluencia",
    version=metadata,
    icon=str(root / "packaging" / "fluencia.ico"),
    console=False,
    upx=False,
)
COLLECT(exe, analysis.binaries, analysis.datas, name="Fluencia", upx=False)
