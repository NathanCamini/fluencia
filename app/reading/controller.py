import logging
import threading
import time
from collections import deque
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from ..ai import AI
from ..db import Database
from ..languages import detect, language_name
from ..llm import Analysis, describe_error
from ..providers import AIUnavailable, Ollama
from ..system import keep_awake
from . import phrasal
from .pdf import PdfError, extract
from .segment import Token, joiner, locate, split_sentences, words

log = logging.getLogger(__name__)

SETTLE_MS = 180  # evita dezenas de pedidos ao arrastar a barra de progresso
RETRY_MS = 60_000
QUIET_MS = 180_000  # sem mexer no leitor por este tempo, a tradução do livro volta a andar


@dataclass
class Sentence:
    paragraph: int
    position: int
    text: str
    translation: str | None
    draft: bool = False  # tradução do modelo rápido, a ser refeita


@dataclass(frozen=True)
class Job:
    book_id: int
    language: str
    sentence: Sentence | None  # tradução de uma frase
    text: str  # texto a analisar, quando não há frase
    before: str = ""
    after: str = ""
    translation: str = ""
    draft: bool = False

    @property
    def key(self) -> tuple:
        if self.sentence is not None:
            return self.book_id, self.sentence.paragraph, self.sentence.position
        return self.book_id, self.text


@dataclass(frozen=True)
class Mark:
    """Expressão localizada na frase aberta."""

    words: list[int]
    text: str
    kind: str
    meaning: str


class ReadingController(QObject):
    """Biblioteca, posição de leitura e fila de pedidos à IA: a frase aberta vem antes do livro."""

    library_changed = Signal()
    import_status = Signal(str)
    imported = Signal(int, str)  # id do livro, erro
    unit_changed = Signal()  # outra frase, outro livro ou nenhum
    content_changed = Signal()  # tradução, dicas ou aviso da frase aberta

    _extracted = Signal(str, str, list, str)
    _done = Signal(object, object, str, bool)

    def __init__(self, ai: AI, db: Database):
        super().__init__()
        self._ai, self._db = ai, db
        self.book = None  # livro aberto
        self.importing = False
        self.index = 0
        self._place = (0, 0)  # parágrafo e frase, preservados ao trocar o modo
        self.error = ""  # último problema da frase aberta
        self.tokens: list[Token] = []
        self.analysis: dict | None = None
        self._sentences: list[Sentence] = []
        self._units: list[list[Sentence]] = []  # cada unidade é uma frase ou um parágrafo inteiro
        self._running: Job | None = None
        self._failed: set[tuple] = set()
        self._backlog: deque[Job] = deque()  # frases a traduzir em segundo plano
        self._backlog_book: int | None = None
        self._pace = 0.0  # segundos por frase da tradução do livro
        self._in_background = False  # o pedido anterior também era do livro: o modelo já está carregado
        self.translator_message = ""  # download ou problema do modelo do livro

        queued = Qt.ConnectionType.QueuedConnection
        self._extracted.connect(self._on_extracted, queued)
        self._done.connect(self._on_done, queued)
        self._settle = QTimer(self, singleShot=True, interval=SETTLE_MS)
        self._settle.timeout.connect(self._pump)
        self._retry = QTimer(self, singleShot=True, interval=RETRY_MS)
        self._retry.timeout.connect(self._try_again)
        self._quiet = QTimer(self, singleShot=True, interval=QUIET_MS)
        self._quiet.timeout.connect(self._pump)
        self._interrupted = False  # a frase em tradução foi cortada para dar a vez a outra tarefa
        ai.prepared.connect(self._on_prepared)
        ai.translator_status.connect(self._on_translator_status, queued)
        ai.status.connect(lambda _: self.content_changed.emit(), queued)
        ai.reserved_changed.connect(self._on_reserved)

    # ---------- biblioteca ----------

    def books(self) -> list:
        return self._db.books()

    def import_pdf(self, path: Path, language: str = "", skipped: Collection[int] = ()) -> None:
        """language vazio: identifica pelo texto. skipped são as páginas que ficam de fora, a partir de 0."""
        if self.importing:
            return
        self.importing = True
        self.import_status.emit("Abrindo o PDF…")

        def work():
            try:
                title, paragraphs = extract(
                    path, lambda n, total: self.import_status.emit(f"Lendo a página {n} de {total}"), skipped
                )
                code = language or detect(" ".join(paragraphs[:80]))
                sentences = [split_sentences(p, code) for p in paragraphs]
                self._extracted.emit(title, code, [s for s in sentences if s], "")
            except PdfError as exc:
                self._extracted.emit("", "", [], str(exc))
            except Exception:
                log.exception("Falha ao importar %s", path.name)
                self._extracted.emit("", "", [], "Não foi possível ler este PDF.")

        threading.Thread(target=work, daemon=True).start()

    def _on_extracted(self, title: str, code: str, paragraphs: list, error: str) -> None:
        self.importing = False
        if error:
            self.imported.emit(0, error)
            return
        # Com IA paga, traduzir o livro inteiro só começa quando o usuário pede.
        local = isinstance(self._ai.llm.translator, Ollama)
        model = self._ai.llm.translator.model
        book_id = self._db.add_book(title, code, paragraphs, translating=local, model=model)
        self.library_changed.emit()
        self.imported.emit(book_id, "")
        self._refill()

    def set_translating(self, book_id: int, active: bool) -> None:
        self._db.set_translating(book_id, active)
        self._restart(book_id)

    def can_improve(self, book) -> bool:
        """O livro foi traduzido por uma IA diferente da atual."""
        return book["translated"] == book["total"] and book["model"] != self._ai.llm.translator.model

    def improve(self, book_id: int) -> None:
        """Traduz de novo, com a IA atual, um livro que já estava pronto."""
        self._db.restart_translation(book_id, self._ai.llm.translator.model)
        self._restart(book_id)

    def _restart(self, book_id: int) -> None:
        self._retry.stop()
        self._quiet.stop()
        self._failed = {key for key in self._failed if key[0] != book_id}
        self.library_changed.emit()
        self._refill()

    def remaining(self, book) -> float:
        """Segundos estimados para terminar o livro que está sendo traduzido, ou 0 sem estimativa."""
        return self._pace * (book["total"] - book["translated"]) if book["id"] == self._backlog_book else 0

    def delete(self, book_id: int) -> None:
        self._db.delete_book(book_id)
        self.library_changed.emit()
        self._refill()

    # ---------- leitura ----------

    def open(self, book_id: int) -> None:
        self.book = self._db.book(book_id)
        self._sentences = [Sentence(*row) for row in self._db.sentences(book_id)]
        self._group(self.by_paragraph, self.book["paragraph"], self.book["position"])
        self._refill()

    def close_book(self) -> None:
        self.book, self._sentences, self._units = None, [], []
        self._quiet.stop()
        self.unit_changed.emit()
        self.library_changed.emit()

    @property
    def by_paragraph(self) -> bool:
        return bool(self.book["by_paragraph"])

    @property
    def count(self) -> int:
        return len(self._units)

    @property
    def unit(self) -> list[Sentence]:
        return self._units[self.index]

    @property
    def text(self) -> str:
        return self._text(self.unit)

    @property
    def spans(self) -> list[tuple[int, int]]:
        """Início e fim de cada frase dentro do texto aberto."""
        spans, start, space = [], 0, len(joiner(self.book["language_code"]))
        for sentence in self.unit:
            spans.append((start, start + len(sentence.text)))
            start += len(sentence.text) + space
        return spans

    @property
    def translation(self) -> str:
        """Tradução da unidade, ou vazio enquanto faltar alguma frase."""
        parts = [s.translation for s in self.unit]
        return " ".join(parts) if all(parts) else ""

    @property
    def message(self) -> str:
        """O que o usuário precisa saber enquanto a frase não está completa."""
        if self.error:
            return self.error
        if self.translation and self.analysis:
            return ""
        if not self._ai.ready:
            return self._ai.error or "Preparando a IA…"
        return "Preparando as dicas…" if self.translation else "Traduzindo…"

    def marks(self) -> list[Mark]:
        """Expressões apontadas pela IA, mais as que o próprio app reconhece e ela não citou."""
        found = self.analysis["expressions"] if self.analysis else []
        marks: list[Mark] = []
        for item in [*found, *self._local_expressions()]:
            indices = locate(item["words"], self.tokens)
            if indices and not any(set(indices) <= set(mark.words) for mark in marks):
                text = " … ".join(self._runs(indices))
                marks.append(Mark(indices, text, item["kind"], item["meaning"]))
        return marks

    def go(self, index: int) -> None:
        index = max(0, min(index, self.count - 1))
        if self.book is not None and index != self.index:
            self._show(index)

    def step(self, amount: int) -> None:
        self.go(self.index + amount)

    def set_by_paragraph(self, by_paragraph: bool) -> None:
        if self.book is not None and by_paragraph != self.by_paragraph:
            self._group(by_paragraph, *self._place)

    def _group(self, by_paragraph: bool, paragraph: int, position: int) -> None:
        """Divide o livro em unidades e abre a que contém a posição."""
        if by_paragraph:
            groups: dict[int, list[Sentence]] = {}
            for sentence in self._sentences:
                groups.setdefault(sentence.paragraph, []).append(sentence)
            self._units = list(groups.values())
        else:
            self._units = [[sentence] for sentence in self._sentences]
        self._db.save_reading(self.book["id"], by_paragraph, paragraph, position)
        self.book = self._db.book(self.book["id"])
        last = [(u[-1].paragraph, u[-1].position) for u in self._units]
        index = next((i for i, end in enumerate(last) if end >= (paragraph, position)), len(last) - 1)
        self._show(index, (paragraph, position))

    def _show(self, index: int, place: tuple[int, int] | None = None) -> None:
        self.index = index
        self._place = place or (self.unit[0].paragraph, self.unit[0].position)
        text = self.text
        self.error = ""
        self.tokens = words(text)
        self.analysis = self._db.analysis(self.book["id"], text)
        # Voltar a uma frase que falhou é um pedido para tentar de novo.
        self._failed.discard((self.book["id"], text))
        self._failed -= {(self.book["id"], s.paragraph, s.position) for s in self.unit}
        self._db.save_reading(self.book["id"], self.by_paragraph, *self._place)
        self.unit_changed.emit()
        self._hold()
        if self._ai.error:
            self._ai.prepare()
        self._settle.start()

    def _text(self, unit: list[Sentence]) -> str:
        return joiner(self.book["language_code"]).join(s.text for s in unit)

    def _runs(self, indices: list[int]) -> list[str]:
        """Trechos contínuos do texto cobertos pelas palavras."""
        text, runs = self.text, []
        start = previous = indices[0]
        for index in [*indices[1:], None]:
            if index is None or index != previous + 1:
                runs.append(text[self.tokens[start].start : self.tokens[previous].end])
                start = index
            previous = index
        return runs

    def _local_expressions(self) -> list[dict]:
        if self._ai.cfg.native_code != "pt":  # os significados embutidos estão em português
            return []
        return phrasal.detect(self.text, self.tokens, self.book["language_code"])

    # ---------- pedidos à IA ----------

    def _refill(self) -> None:
        """Monta a fila do livro a traduzir: o aberto tem preferência, a partir da posição atual."""
        self._backlog.clear()
        self._backlog_book = None
        books = [b for b in self._db.books() if b["translating"] and b["translated"] < b["total"]]
        books.sort(key=lambda b: self.book is None or b["id"] != self.book["id"])
        for book in books:
            mine = self.book is not None and self.book["id"] == book["id"]
            sentences = self._sentences if mine else [Sentence(*r) for r in self._db.sentences(book["id"])]
            here = (book["paragraph"], book["position"])
            jobs = [
                self._translation_job(book["id"], book["language_code"], sentences, i)
                for i, s in enumerate(sentences)
                if not s.translation or s.draft
            ]
            jobs = [job for job in jobs if job.key not in self._failed]
            if jobs:
                jobs.sort(key=lambda j: (j.sentence.paragraph, j.sentence.position) < here)
                self._backlog.extend(jobs)
                self._backlog_book = book["id"]
                break
        self._settle.start()

    @staticmethod
    def _translation_job(
        book_id: int, code: str, sentences: list[Sentence], index: int, draft: bool = False
    ) -> Job:
        return Job(
            book_id,
            language_name(code),
            sentences[index],
            "",
            before=" ".join(s.text for s in sentences[max(0, index - 2) : index]),
            after=sentences[index + 1].text if index + 1 < len(sentences) else "",
            draft=draft,
        )

    def _unit_job(self, index: int) -> Job | None:
        """Próximo pedido que falta para uma unidade: primeiro a tradução, depois as dicas."""
        if self.book is None or index >= self.count:
            return None
        unit, book_id, code = self._units[index], self.book["id"], self.book["language_code"]
        for sentence in unit:
            if not sentence.translation:
                start = self._sentences.index(sentence)
                heavy = self._ai.llm.heavy_translator
                job = self._translation_job(book_id, code, self._sentences, start, draft=heavy)
                return None if job.key in self._failed else job
        text = self._text(unit)
        if (book_id, text) in self._failed or self._db.analysis(book_id, text):
            return None
        translation = " ".join(s.translation for s in unit)
        return Job(book_id, language_name(code), None, text, translation=translation)

    def _next_job(self) -> Job | None:
        if job := self._unit_job(self.index):
            return job
        if self._ai.reserved or self._retry.isActive():
            return None
        if job := self._unit_job(self.index + 1):
            return job
        if not self._backlog or self._quiet.isActive():
            return None
        if not self._ai.translator_ready:
            self._ai.prepare_translator()
            return None
        while self._backlog:
            job = self._backlog.popleft()
            if (not job.sentence.translation or job.sentence.draft) and job.key not in self._failed:
                return job
        return None

    def _pump(self) -> None:
        """Um pedido por vez, sempre escolhendo o mais urgente."""
        if self._running is not None or not self._ai.ready:
            return
        finished_book = self._backlog_book
        job = self._next_job()
        background = job is not None and job.sentence is not None and not job.draft
        steady, self._in_background = background and self._in_background, background
        # Deixar o livro traduzindo não funciona com o computador suspenso.
        keep_awake(background or self._ai.preparing_translator)
        if job is None:
            if finished_book is not None and not self._backlog and not self._ai.reserved:
                self._backlog_book = None
                self.library_changed.emit()
                if not self._retry.isActive():
                    self._continue_library(finished_book)
            return
        self._running = job
        llm = self._ai.llm
        started = time.monotonic()

        def work():
            try:
                if job.sentence is not None:
                    result = llm.translate(
                        job.sentence.text, job.language, job.before, job.after, job.draft
                    )
                else:
                    result = llm.analyze(job.text, job.language, job.translation)
                self._done.emit(job, result, "", False)
                if steady:
                    seconds = time.monotonic() - started
                    self._pace = 0.9 * self._pace + 0.1 * seconds if self._pace else seconds
            except Exception as exc:
                log.warning("Leitura: %s", exc)
                self._done.emit(job, None, describe_error(exc), isinstance(exc, AIUnavailable))

        threading.Thread(target=work, daemon=True).start()

    def _continue_library(self, finished: int) -> None:
        """Passa ao próximo livro; o que terminou deixa de constar como em tradução."""
        book = next((b for b in self._db.books() if b["id"] == finished), None)
        if book is not None and book["translated"] == book["total"]:
            self._db.set_translating(finished, False)
            self.library_changed.emit()
        self._refill()

    def _on_done(self, job: Job, result, error: str, unavailable: bool) -> None:
        self._running = None
        interrupted, self._interrupted = self._interrupted, False
        current = self.book is not None and self.book["id"] == job.book_id
        if error and interrupted:
            self._backlog.appendleft(job)
        elif error:
            self._on_failure(job, error, unavailable, current)
        elif job.sentence is not None:
            sentence = job.sentence
            sentence.translation, sentence.draft = result, job.draft
            self._db.save_translation(job.book_id, sentence.paragraph, sentence.position, result, job.draft)
            if current and self._sentences and sentence in self.unit:
                self.content_changed.emit()
            self.library_changed.emit()
        else:
            self._save_analysis(job, result, current)
        self._pump()

    def _save_analysis(self, job: Job, result: Analysis, current: bool) -> None:
        self._db.save_analysis(job.book_id, job.text, result.model_dump())
        if current and job.text == self.text:
            self.analysis = result.model_dump()
            self.content_changed.emit()

    def _on_failure(self, job: Job, error: str, unavailable: bool, current: bool) -> None:
        self._failed.add(job.key)
        if unavailable:  # a fila de fundo espera; a frase aberta tenta de novo ao ser reaberta
            self._retry.start()
            if job.sentence is not None and not job.draft:
                self._failed.discard(job.key)
                self._backlog.appendleft(job)
        if current and job.key in self._keys(self.unit):
            self.error = error
            if unavailable:
                self._failed.add(job.key)
            self.content_changed.emit()

    def _keys(self, unit: list[Sentence]) -> set[tuple]:
        book_id = self.book["id"]
        return {(book_id, self._text(unit)), *((book_id, s.paragraph, s.position) for s in unit)}

    def _try_again(self) -> None:
        """Depois de uma queda: reabre o Ollama, se for o caso, e repete o que falhou."""
        if self.book is not None:
            self.error = ""
            self._failed -= self._keys(self.unit)
        self._ai.prepare()

    def _hold(self) -> None:
        """Alternar o modelo grande com o rápido custa caro: durante o uso, só o rápido trabalha."""
        if self._ai.llm.heavy_translator:
            if not self._quiet.isActive():
                self._release()
            self._quiet.start()

    def _release(self) -> None:
        """Libera na hora o processador e a memória que o modelo grande ocupa."""
        if not self._ai.translator_ready:  # não corta o download dele
            return
        job = self._running
        self._interrupted = job is not None and job.sentence is not None and not job.draft
        threading.Thread(target=self._ai.llm.translator.release, daemon=True).start()

    def _on_reserved(self) -> None:
        if self._ai.llm.heavy_translator:
            if self._ai.reserved:
                self._release()
            else:
                self._quiet.start()
        self._settle.start()

    def _on_translator_status(self, message: str) -> None:
        self.translator_message = message
        self.library_changed.emit()
        if self._ai.translator_ready:
            self._pump()
        elif not self._ai.preparing_translator:
            self._retry.start()

    def _on_prepared(self, error: str) -> None:
        self.content_changed.emit()
        if not error:
            self._pump()
