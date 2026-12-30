import ctypes
import logging
import sys
import threading

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)

MODIFIERS = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "win": 0x8}
KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "insert": 0x2D, "home": 0x24, "end": 0x23}
KEYS |= {f"f{n}": 0x6F + n for n in range(1, 25)}
NO_REPEAT, WM_HOTKEY = 0x4000, 0x0312


def parse(text: str) -> tuple[int, int] | None:
    """"ctrl+alt+space" -> (modificadores, tecla)"""
    *names, key = [part.strip() for part in text.lower().split("+")]
    code = KEYS.get(key) or (ord(key.upper()) if len(key) == 1 and key.isascii() and key.isalnum() else 0)
    if not code or not names or any(name not in MODIFIERS for name in names):
        return None
    return sum({MODIFIERS[name] for name in names}), code


def display(text: str) -> str:
    return " ".join(part.strip().capitalize() for part in text.split("+"))


class GlobalHotkey(QObject):
    """Atalho que funciona com qualquer programa em foco."""

    pressed = Signal()
    failed = Signal(str)

    def start(self, text: str) -> None:
        if not text or sys.platform != "win32":
            return
        combination = parse(text)
        if combination is None:
            self.failed.emit(f"O atalho “{text}” não é válido. Corrija HOTKEY em Configurações.")
            return
        threading.Thread(target=self._listen, args=(text, *combination), daemon=True).start()

    def _listen(self, text: str, modifiers: int, key: int) -> None:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        if not user32.RegisterHotKey(None, 1, modifiers | NO_REPEAT, key):
            log.warning("RegisterHotKey falhou: %s", ctypes.get_last_error())
            self.failed.emit(
                f"O atalho {display(text)} já é usado por outro programa. Troque HOTKEY em Configurações."
            )
            return
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == WM_HOTKEY:
                self.pressed.emit()
