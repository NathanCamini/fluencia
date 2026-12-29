# pyinstaller packaging/fluencia.spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH).parent
datas, binaries, hidden = [(str(root / ".env.example"), ".")], [], []
for package in ("faster_whisper", "ctranslate2", "pysilero_vad", "sounddevice", "_sounddevice_data"):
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
exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name="Fluencia",
    icon=str(root / "packaging" / "fluencia.ico"),
    console=False,
    upx=False,
)
COLLECT(exe, analysis.binaries, analysis.datas, name="Fluencia", upx=False)
