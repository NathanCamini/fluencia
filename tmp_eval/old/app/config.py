import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from .system import memory_gb

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "Fluencia"
SAMPLE_RATE = 16_000

# No programa instalado, a configuração fica junto do histórico e sobrevive às atualizações.
ENV_FILE = (DATA_DIR if getattr(sys, "frozen", False) else ROOT) / ".env"

REALTIME_MODELS = {
    "ollama": "gemma4:e2b-it-qat",
    "gemini": "gemini-3.5-flash-lite",
    "anthropic": "claude-haiku-5-5",
    "openai": "gpt-5.6-luna",
}
REVIEW_MODELS = {
    "claude_code": "haiku",
    "ollama": "gemma4:e2b-it-qat",
    "gemini": "gemini-3.8-flash",
    "anthropic": "claude-opus-5-6",
    "openai": "gpt-5.6-terra",
}
# Tradução do livro no próprio computador: o melhor modelo que cabe na memória RAM, em GB
BOOK_MODELS = ((22, "gemma4:26b-a4b-it-qat"), (14, "gemma4:e4b-it-qat"), (0, "gemma4:e2b-it-qat"))
KEY_NAMES = {
    "gemini": "GEMINI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
}


# Comentário das versões até a 1.1, que descrevia outro padrão
OLD_BOOK_COMMENT = (
    "# Vazio = a mesma IA das sugestoes. Com dois modelos locais, o Ollama precisa troca-los na memoria"
)
NEW_BOOK_COMMENT = "# Modelo vazio = o melhor que cabe na memoria deste computador"


def _device(value: str) -> int | str | None:
    if not value:
        return None
    return int(value) if value.isdigit() else value


@dataclass(frozen=True)
class Config:
    realtime_provider: str
    realtime_model: str
    review_provider: str
    review_model: str
    book_provider: str
    book_model: str
    api_keys: dict[str, str]
    ollama_url: str
    native_code: str
    native_name: str
    whisper_model: str
    live_model: str  # vazio desliga a prévia
    whisper_device: str
    pause_ms: int
    input_device: int | str | None
    hotkey: str

    def problem(self) -> str:
        """Descreve o primeiro erro de configuração, ou retorna vazio."""
        for name, value, valid in (
            ("REALTIME_PROVIDER", self.realtime_provider, REALTIME_MODELS),
            ("REVIEW_PROVIDER", self.review_provider, REVIEW_MODELS),
            ("BOOK_PROVIDER", self.book_provider, REALTIME_MODELS),
        ):
            if value not in valid:
                return f"{name}={value} é inválido no arquivo .env. Use: {', '.join(valid)}."
            if value in KEY_NAMES and not self.api_keys[value]:
                return f"Preencha {KEY_NAMES[value]} no arquivo .env ou escolha outro {name}."
        return ""


def _update_env_file() -> None:
    """Cria o arquivo de configuração ou acrescenta as opções que surgiram em versões novas."""
    example = ROOT / ".env.example"
    if not example.exists():
        return
    if not ENV_FILE.exists():
        ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(example, ENV_FILE)
        return

    def keys(text: str) -> set[str]:
        lines = (line for line in text.splitlines() if "=" in line and not line.startswith("#"))
        return {line.split("=", 1)[0].strip() for line in lines}

    current = ENV_FILE.read_text(encoding="utf-8-sig")
    blocks = example.read_text(encoding="utf-8").strip().split("\n\n")
    if OLD_BOOK_COMMENT in current:
        current = current.replace(OLD_BOOK_COMMENT, NEW_BOOK_COMMENT)
        ENV_FILE.write_text(current, encoding="utf-8")
    missing = [block for block in blocks if keys(block) and not keys(block) & keys(current)]
    if missing:
        ENV_FILE.write_text("\n\n".join([current.rstrip(), *missing]) + "\n", encoding="utf-8")


def load_config() -> Config:
    _update_env_file()
    load_dotenv(ENV_FILE, encoding="utf-8-sig")

    def env(name: str, default: str = "") -> str:
        return (os.environ.get(name) or default).strip()

    realtime = env("REALTIME_PROVIDER", "ollama").lower()
    realtime_model = env("REALTIME_MODEL", REALTIME_MODELS.get(realtime, ""))
    review = env("REVIEW_PROVIDER", "ollama").lower()
    book = env("BOOK_PROVIDER", realtime).lower()
    if book == "ollama":
        memory = memory_gb()
        book_default = next(model for minimum, model in BOOK_MODELS if memory >= minimum)
    else:
        book_default = realtime_model if book == realtime else REALTIME_MODELS.get(book, "")
    return Config(
        realtime_provider=realtime,
        realtime_model=realtime_model,
        review_provider=review,
        review_model=env("REVIEW_MODEL", REVIEW_MODELS.get(review, "")),
        book_provider=book,
        book_model=env("BOOK_MODEL", book_default),
        api_keys={provider: env(name) for provider, name in KEY_NAMES.items()},
        # 127.0.0.1 evita a tentativa em IPv6, que atrasa cada chamada no Windows
        ollama_url=env("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/"),
        native_code=env("NATIVE_LANGUAGE_CODE", "pt"),
        native_name=env("NATIVE_LANGUAGE_NAME", "português brasileiro"),
        whisper_model=env("WHISPER_MODEL", "small"),
        live_model=os.environ.get("LIVE_MODEL", "base").strip(),
        whisper_device=env("WHISPER_DEVICE", "cpu").lower(),
        pause_ms=int(env("PAUSE_MS", "600")),
        input_device=_device(env("INPUT_DEVICE")),
        hotkey=os.environ.get("HOTKEY", "ctrl+alt+space").strip().lower(),
    )
