import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

from pydantic import BaseModel, ValidationError

from .config import DATA_DIR, Config

REALTIME_TIMEOUT = 15
LOCAL_TIMEOUT = 90  # inclui carregar o modelo na placa de vídeo
REVIEW_TIMEOUT = 600
INCOMPLETE = "A avaliação veio incompleta e não foi salva. Tente novamente."


class AIError(Exception):
    """Erro com mensagem pronta para o usuário."""


def _parse(text: str, schema: type[BaseModel]) -> BaseModel:
    start, end = text.find("{"), text.rfind("}")
    try:
        return schema.model_validate_json(text[start : end + 1])
    except ValidationError as exc:
        raise AIError("A IA respondeu em um formato inesperado.") from exc


class Ollama:
    def __init__(self, url: str, model: str):
        self._url = url
        self.model = model
        self._http = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def _open(self, path: str, body: dict | None, timeout: float):
        request = urllib.request.Request(
            self._url + path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            return self._http.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise AIError(f"Modelo não baixado. Execute: ollama pull {self.model}") from exc
            detail = exc.read().decode(errors="replace")[:200]
            raise AIError(f"O Ollama respondeu com erro {exc.code}: {detail}") from exc
        except TimeoutError as exc:
            raise AIError("O Ollama demorou demais para responder.") from exc
        except OSError as exc:
            raise AIError("O Ollama não está aberto. Abra o Ollama e tente de novo.") from exc

    def _events(self, path: str, body: dict, timeout: float) -> Iterator[dict]:
        with self._open(path, body, timeout) as response:
            try:
                for line in response:
                    event = json.loads(line)
                    if "error" in event:
                        raise AIError(f"Erro do Ollama: {event['error']}")
                    yield event
            except TimeoutError as exc:
                raise AIError("O Ollama demorou demais para responder.") from exc

    def _body(self, messages: list[dict], **options) -> dict:
        return {
            "model": self.model,
            "messages": messages,
            "think": False,
            "keep_alive": "10m",  # libera a memória da placa depois de ociosa
            "options": options,
        }

    def warm_up(self) -> None:
        """Carrega o modelo na memória sem gerar texto."""
        for _ in self._events("/api/chat", self._body([], num_ctx=8192), LOCAL_TIMEOUT):
            pass

    def json(self, system: str, user: str, schema: type[BaseModel], temperature: float) -> BaseModel:
        shape = schema.model_json_schema()
        system += f"\n\nResponda somente com JSON neste esquema: {json.dumps(shape)}"
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        body = self._body(messages, num_ctx=8192, num_predict=300, temperature=temperature)
        parts = self._events("/api/chat", {**body, "format": shape}, LOCAL_TIMEOUT)
        return _parse("".join(p["message"]["content"] for p in parts if "message" in p), schema)

    def text(self, system: str, user: str, on_delta: Callable[[str], None]) -> str:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        needed = (len(system) + len(user)) // 3 + 3000
        # 8192 é o contexto das sugestões: repeti-lo evita recarregar o modelo
        context = next((size for size in (8192, 16384) if needed <= size), 32768)
        body = self._body(messages, num_ctx=context, num_predict=3000, temperature=0.3)
        parts, reason = [], ""
        for event in self._events("/api/chat", body, REVIEW_TIMEOUT):
            piece = event.get("message", {}).get("content", "")
            if piece:
                parts.append(piece)
                on_delta(piece)
            reason = event.get("done_reason", reason)
        text = "".join(parts).strip()
        if reason != "stop" or not text:
            raise AIError(INCOMPLETE)
        return text

    def _installed(self) -> bool:
        with self._open("/api/tags", None, 5) as response:
            names = {m.get("name") for m in json.load(response).get("models", [])}
        return bool(names & {self.model, f"{self.model}:latest"})

    @staticmethod
    def _launch() -> None:
        programs = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama"
        app, command = programs / "ollama app.exe", shutil.which("ollama")
        if app.exists():
            subprocess.Popen([str(app)])
        elif command:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(
                [command, "serve"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=flags,
            )
        else:
            raise AIError("Falta instalar o Ollama. Baixe em ollama.com/download e tente de novo.")

    def prepare(self, on_status: Callable[[str], None]) -> None:
        """Abre o Ollama se preciso e baixa o modelo na primeira vez."""
        try:
            installed = self._installed()
        except AIError:
            on_status("Abrindo o Ollama…")
            self._launch()
            deadline = time.monotonic() + 40
            while True:
                time.sleep(1)
                try:
                    installed = self._installed()
                    break
                except AIError:
                    if time.monotonic() > deadline:
                        raise
        if installed:
            return
        on_status("Baixando a IA, só nesta primeira vez…")
        for _, done, total in self.pull():
            if total:
                on_status(f"Baixando a IA, só nesta primeira vez: {done * 100 // total}%")

    def pull(self) -> Iterator[tuple[str, int, int]]:
        """Baixa o modelo; se já existir, apenas confere."""
        for event in self._events("/api/pull", {"model": self.model}, REVIEW_TIMEOUT):
            yield event.get("status", ""), event.get("completed", 0), event.get("total", 0)

    def gpu_share(self) -> float | None:
        """Fração do modelo carregada na placa de vídeo."""
        with self._open("/api/ps", None, 5) as response:
            for model in json.load(response).get("models", []):
                if model.get("name") == self.model and model.get("size"):
                    return model.get("size_vram", 0) / model["size"]
        return None


class Gemini:
    URL = "https://generativelanguage.googleapis.com/v1beta/models"

    def __init__(self, api_key: str, model: str):
        self._key = api_key
        self.model = model

    def _generate(self, system: str, user: str, config: dict, timeout: float) -> str:
        request = urllib.request.Request(
            f"{self.URL}/{self.model}:generateContent",
            data=json.dumps(
                {
                    "systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"text": user}]}],
                    "generationConfig": config,
                }
            ).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": self._key},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise AIError("Cota gratuita do Gemini esgotada por enquanto.") from exc
            if exc.code in (400, 401, 403):
                raise AIError("O Gemini recusou o pedido. Verifique GEMINI_API_KEY e o modelo.") from exc
            raise AIError(f"O Gemini respondeu com erro {exc.code}.") from exc
        except OSError as exc:
            raise AIError("Sem conexão com o Gemini.") from exc
        candidate = (data.get("candidates") or [{}])[0]
        parts = candidate.get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
        if candidate.get("finishReason") != "STOP" or not text:
            raise AIError("O Gemini não concluiu a resposta. Tente novamente.")
        return text

    def warm_up(self) -> None:
        pass

    def json(self, system: str, user: str, schema: type[BaseModel], temperature: float) -> BaseModel:
        shape = {"text": {"mimeType": "application/json", "schema": schema.model_json_schema()}}
        config = {"responseFormat": shape, "temperature": temperature}
        return _parse(self._generate(system, user, config, REALTIME_TIMEOUT), schema)

    def text(self, system: str, user: str, on_delta: Callable[[str], None]) -> str:
        text = self._generate(system, user, {}, REVIEW_TIMEOUT)
        on_delta(text)
        return text


class Anthropic:
    def __init__(self, api_key: str, model: str):
        import anthropic  # carregado só quando este provedor é usado

        self._sdk = anthropic
        self._client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def _error(self, exc: Exception) -> AIError:
        sdk = self._sdk
        if isinstance(exc, (sdk.AuthenticationError, sdk.PermissionDeniedError)):
            return AIError("Chave recusada. Verifique ANTHROPIC_API_KEY no arquivo .env.")
        if isinstance(exc, sdk.RateLimitError):
            return AIError("Limite de uso da API atingido. Aguarde um pouco.")
        if isinstance(exc, sdk.APIConnectionError):
            return AIError("Sem conexão com a Anthropic.")
        return AIError(f"Falha na API da Anthropic ({type(exc).__name__}).")

    def warm_up(self) -> None:
        pass

    def json(self, system: str, user: str, schema: type[BaseModel], temperature: float) -> BaseModel:
        client = self._client.with_options(timeout=REALTIME_TIMEOUT, max_retries=1)
        try:
            response = client.messages.parse(
                model=self.model,
                max_tokens=400,
                thinking={"type": "disabled"},  # menor latência
                system=system,
                messages=[{"role": "user", "content": user}],
                output_format=schema,
            )
        except self._sdk.AnthropicError as exc:
            raise self._error(exc) from exc
        if response.parsed_output is None:
            raise AIError("A IA não respondeu.")
        return response.parsed_output

    def text(self, system: str, user: str, on_delta: Callable[[str], None]) -> str:
        try:
            with self._client.messages.stream(
                model=self.model,
                max_tokens=16_000,
                system=system,
                messages=[{"role": "user", "content": user}],
            ) as stream:
                for piece in stream.text_stream:
                    on_delta(piece)
                message = stream.get_final_message()
        except self._sdk.AnthropicError as exc:
            raise self._error(exc) from exc
        text = "".join(b.text for b in message.content if b.type == "text").strip()
        if message.stop_reason != "end_turn" or not text:
            raise AIError(INCOMPLETE)
        return text


class ClaudeCode:
    """Usa o comando `claude -p`, que consome os limites da assinatura do usuário."""

    # Estas variáveis trocariam o login da assinatura por uma chave paga ou por outro servidor.
    API_VARIABLES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")

    def __init__(self, model: str):
        self.model = model

    def _run_options(self) -> dict:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        env = {k: v for k, v in os.environ.items() if k.upper() not in self.API_VARIABLES}
        env["CLAUDE_CODE_MAX_RETRIES"] = "2"  # sem conexão, falha logo em vez de insistir por minutos
        return {
            "env": env,
            "cwd": DATA_DIR,
            "encoding": "utf-8",
            "errors": "replace",
            "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
        }

    @staticmethod
    def _executable() -> str:
        installed = Path.home() / ".local/bin" / ("claude.exe" if os.name == "nt" else "claude")
        path = shutil.which("claude") or (str(installed) if installed.exists() else None)
        if path is None:
            raise AIError("Claude Code não encontrado. Execute: winget install Anthropic.ClaudeCode")
        return path

    def check_login(self) -> None:
        status = subprocess.run(
            [self._executable(), "auth", "status"], capture_output=True, timeout=60, **self._run_options()
        )
        if status.returncode != 0:
            raise AIError("Claude Code sem login. Execute: claude auth login")

    def text(self, system: str, user: str, on_delta: Callable[[str], None]) -> str:
        executable = self._executable()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            prompt = Path(folder) / "system.txt"
            prompt.write_text(system, encoding="utf-8")
            command = [
                executable, "-p",
                "--model", self.model,
                "--system-prompt-file", str(prompt),
                "--tools", "",
                "--strict-mcp-config",
                "--safe-mode",
                "--no-session-persistence",
                "--output-format", "stream-json",
                "--include-partial-messages",
                "--verbose",
            ]  # fmt: skip
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                **self._run_options(),
            )
            timer = threading.Timer(REVIEW_TIMEOUT, process.kill)
            timer.start()
            try:
                with process:
                    try:
                        process.stdin.write(user)
                        process.stdin.close()
                    except OSError:
                        pass  # o processo saiu antes de ler; a causa está na saída
                    return self._read(process.stdout, on_delta)
            finally:
                timer.cancel()

    @staticmethod
    def _read(lines, on_delta: Callable[[str], None]) -> str:
        result: dict = {}
        noise = ""
        for line in lines:
            try:
                event = json.loads(line)
            except ValueError:
                noise += line
                continue
            if event.get("type") == "result":
                result = event
            elif event.get("type") == "stream_event":
                delta = event["event"].get("delta", {})
                if delta.get("type") == "text_delta":
                    on_delta(delta["text"])
        text = (result.get("result") or "").strip()
        if result.get("subtype") == "success" and not result.get("is_error") and text:
            return text
        detail = text or noise.strip() or "sem resposta"
        if "login" in detail.lower() or "authenticat" in detail.lower():
            raise AIError("Claude Code sem login. No PowerShell, execute: claude auth login")
        if "econn" in detail.lower() or "connection" in detail.lower():
            raise AIError(
                "O Claude Code não conseguiu se conectar. Verifique o firewall, o antivírus ou o proxy, "
                "ou use REVIEW_PROVIDER=ollama no arquivo .env."
            )
        raise AIError(f"O Claude Code não concluiu a avaliação: {detail[:300]}")


def create(provider: str, model: str, cfg: Config):
    match provider:
        case "ollama":
            return Ollama(cfg.ollama_url, model)
        case "gemini":
            return Gemini(cfg.api_keys["gemini"], model)
        case "anthropic":
            return Anthropic(cfg.api_keys["anthropic"], model)
        case "claude_code":
            return ClaudeCode(model)
    raise ValueError(provider)
