import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from .config import DATA_DIR
from .version import VERSION

log = logging.getLogger(__name__)

RELEASE_API = "https://api.github.com/repos/NathanCamini/fluencia/releases/latest"
INSTALLER = "Fluencia-Instalador.exe"
FOLDER = DATA_DIR / "update"
CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000


class UpdateError(Exception):
    """Erro com mensagem pronta para o usuário."""


def _number(version: str) -> tuple[int, ...]:
    match = re.fullmatch(r"v?(\d+(?:\.\d+)*)", version.strip())
    return tuple(int(part) for part in match[1].split(".")) if match else ()


class Updater(QObject):
    """Procura, baixa e executa o instalador mais recente publicado no GitHub."""

    found = Signal(str)  # há versão nova
    current = Signal()  # já está na mais recente
    progress = Signal(str)
    downloaded = Signal()
    failed = Signal(str)

    _checked = Signal(object, str, bool)
    _finished = Signal(str, str)

    def __init__(self, api: str = RELEASE_API):
        super().__init__()
        self.version = ""  # versão disponível, se houver
        self.busy = False
        self._api = api
        self._asset: dict = {}
        self._installer: Path | None = None
        queued = Qt.ConnectionType.QueuedConnection
        self._checked.connect(self._on_checked, queued)
        self._finished.connect(self._on_finished, queued)
        self._timer = QTimer(self, interval=CHECK_INTERVAL_MS)
        self._timer.timeout.connect(self.check)

    @staticmethod
    def supported() -> bool:
        """Só o programa instalado se atualiza sozinho."""
        return getattr(sys, "frozen", False) and sys.platform == "win32"

    def start(self) -> None:
        shutil.rmtree(FOLDER, ignore_errors=True)
        self.check()
        self._timer.start()

    def check(self, asked: bool = False) -> None:
        """asked: o usuário pediu, então o resultado negativo também é informado."""
        if self.busy or self.version:
            return

        def work():
            try:
                request = urllib.request.Request(
                    self._api, headers={"Accept": "application/vnd.github+json", "User-Agent": "Fluencia"}
                )
                with urllib.request.urlopen(request, timeout=20) as response:
                    self._checked.emit(json.load(response), "", asked)
            except Exception as exc:
                log.warning("Não foi possível procurar atualização: %s", exc)
                self._checked.emit({}, "Não foi possível procurar atualização. Verifique a internet.", asked)

        threading.Thread(target=work, daemon=True).start()

    def _on_checked(self, release: dict, error: str, asked: bool) -> None:
        if error:
            if asked:
                self.failed.emit(error)
            return
        tag = str(release.get("tag_name", ""))
        asset = next((a for a in release.get("assets", []) if a.get("name") == INSTALLER), None)
        if asset and _number(tag) > _number(VERSION):
            self._asset, self.version = asset, tag.removeprefix("v")
            self.found.emit(self.version)
        elif asked:
            self.current.emit()

    def download(self) -> None:
        if self.busy or not self.version:
            return
        if self._installer is not None:
            self.downloaded.emit()
            return
        self.busy = True
        asset = self._asset

        def work():
            try:
                self._finished.emit(str(self._fetch(asset)), "")
            except UpdateError as exc:
                self._finished.emit("", str(exc))
            except Exception:
                log.exception("Falha ao baixar a atualização")
                self._finished.emit("", "Não foi possível baixar a atualização. Tente de novo.")

        threading.Thread(target=work, daemon=True).start()

    def _fetch(self, asset: dict) -> Path:
        FOLDER.mkdir(parents=True, exist_ok=True)
        partial, target = FOLDER / f"{INSTALLER}.part", FOLDER / INSTALLER
        total, done, shown = int(asset["size"]), 0, -1
        checksum = hashlib.sha256()
        request = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "Fluencia"})
        with urllib.request.urlopen(request, timeout=60) as response, open(partial, "wb") as file:
            while block := response.read(1 << 18):
                file.write(block)
                checksum.update(block)
                done += len(block)
                if (percent := done * 100 // total) != shown:
                    shown = percent
                    self.progress.emit(f"Baixando a versão {self.version}: {percent}%")
        expected = asset.get("digest") or ""
        if done != total or (expected and expected != f"sha256:{checksum.hexdigest()}"):
            partial.unlink(missing_ok=True)
            raise UpdateError("O arquivo da atualização chegou incompleto. Tente de novo.")
        partial.replace(target)
        return target

    def _on_finished(self, path: str, error: str) -> None:
        self.busy = False
        if error:
            self.failed.emit(error)
        else:
            self._installer = Path(path)
            self.downloaded.emit()

    def install(self) -> None:
        """Abre o instalador, que substitui os arquivos e reabre o programa. Quem chama deve encerrar o app."""
        # Sem esta variável, o programa reaberto herdaria o ambiente interno do atual.
        environment = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        subprocess.Popen(
            [str(self._installer), "/SILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1", f"/LOG={FOLDER / 'instalacao.log'}"],
            cwd=FOLDER,
            env=environment,
        )
