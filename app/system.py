"""O pouco que o app precisa saber do computador."""

import ctypes
import os
import shutil
import subprocess
from pathlib import Path


def memory_gb() -> float:
    """Memória RAM instalada."""
    if os.name != "nt":
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
            (name, ctypes.c_ulonglong) for name in ("total", "free", "a", "b", "c", "d", "e")
        ]

    status = Status(length=ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.total / 2**30


def free_disk(path: Path) -> int:
    """Bytes livres no disco da pasta, mesmo que ela ainda não exista."""
    while not path.exists() and path != path.parent:
        path = path.parent
    return shutil.disk_usage(path).free


def keep_awake(active: bool) -> None:
    """Impede o Windows de suspender o computador; a tela ainda pode apagar. Chamar da thread principal."""
    if os.name == "nt":
        continuous, system_required = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(continuous | (system_required if active else 0))


def leave(code: int) -> None:
    """Encerra o processo na hora: não espera rede, transcrição nem o motor de páginas, que falha ao ser desmontado."""
    if os.name == "nt":
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.TerminateProcess(ctypes.c_void_p(kernel.GetCurrentProcess()), code)
    os._exit(code)


def reveal(path: Path) -> None:
    """Abre a pasta com o arquivo selecionado."""
    if os.name == "nt":
        subprocess.Popen(f'explorer /select,"{path}"')
