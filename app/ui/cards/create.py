"""Janelas para criar cartões: em branco, a partir da leitura e a partir de uma conversa."""

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QStackedWidget,
    QWidget,
)

from ...cards.controller import CardsController
from ...cards.markup import corrections, plain
from ...llm import Correction
from ..theme import SOFT, TEXT
from ..widgets import ActionButton, ElidedLabel, ItemDelegate, TabButton, label
from ..window import Dialog
from .fields import CardFields


@dataclass
class Draft:
    """Conteúdo pronto para virar cartão."""

    name: str
    front: str
    back: str


class Choice(QWidget):
    """Opções lado a lado, com uma sempre escolhida."""

    def __init__(self, names: list[str], on_change: Callable[[], None]):
        super().__init__()
        self._group = QButtonGroup(self)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        for i, name in enumerate(names):
            button = TabButton(name, "")
            button.setAutoDefault(False)
            self._group.addButton(button, i)
            layout.addWidget(button)
        layout.addStretch(1)
        self._group.button(0).setChecked(True)
        self._group.idClicked.connect(lambda _: on_change())

    @property
    def index(self) -> int:
        return self._group.checkedId()

    def select(self, index: int) -> None:
        self._group.button(index).setChecked(True)

    def button(self, index: int) -> TabButton:
        return self._group.button(index)


class CreateDialog(Dialog):
    """Base: campos do cartão, baralho lembrado por idioma, aviso de repetição e rodapé."""

    def __init__(self, parent: QWidget, cards: CardsController, title: str, language: str, tags: str = ""):
        super().__init__(parent, title)
        self.cards, self.language = cards, language
        self.added = 0
        self._requests: dict[int, str] = {}
        self._repeated = ""  # frente repetida que a pessoa já foi avisada
        self.fields = CardFields(cards)
        self.fields.deck.set_name(cards.preferred_deck(language))
        self.fields.tags.setText(tags)
        self.fields.edited.connect(self._refresh)
        self.status = ElidedLabel(Qt.TextElideMode.ElideRight, 13)
        self.add_button = ActionButton("Adicionar", "Ctrl Enter", strong=True)
        self.add_button.clicked.connect(self.add)
        self.close_button = ActionButton("Cancelar", "Esc")
        self.close_button.clicked.connect(self.reject)
        self.footer = QHBoxLayout()
        self.footer.setSpacing(4)
        self.footer.addWidget(self.status, 1)
        self.footer.addWidget(self.add_button)
        self.footer.addWidget(self.close_button)
        for button in (self.add_button, self.close_button):
            button.setAutoDefault(False)
        for keys in ("Ctrl+Return", "Ctrl+Enter"):
            QShortcut(QKeySequence(keys), self, activated=self.add)
        cards.answered.connect(self._on_answer)
        self.finished.connect(self._leave)

    def _leave(self) -> None:
        self.cards.answered.disconnect(self._on_answer)
        self.cards.cancel()

    def say(self, message: str, important: bool = False) -> None:
        self.status.show_text(message, TEXT if important else SOFT)

    def _refresh(self) -> None:
        self.add_button.setEnabled(bool(self.fields.front.toPlainText().strip()))

    def _on_answer(self, request: int, result, error: str) -> None:
        text = self._requests.pop(request, None)
        if text is not None:
            self.receive(text, result, error)

    def receive(self, text: str, result, error: str) -> None:
        """Resposta da IA para um texto."""

    def drafts(self) -> list[Draft]:
        front, back = self.fields.front.toPlainText().strip(), self.fields.back.toPlainText().strip()
        return [Draft("", front, back)] if front else []

    def add(self) -> None:
        if not self.add_button.isEnabled():
            return
        store, drafts = self.cards.store, self.drafts()
        deck_id = store.deck_named(self.fields.deck.name)
        fresh = [draft for draft in drafts if not store.has_front(deck_id, draft.front)]
        if len(drafts) == 1 and not fresh and self._repeated != drafts[0].front:
            self._repeated = drafts[0].front
            self.say("Este baralho já tem um cartão com essa frente. Adicione de novo para repetir.", True)
            return
        for draft in fresh if len(drafts) > 1 else drafts:
            store.add_note(deck_id, draft.front, draft.back, self.fields.tag_list, self.fields.kind)
            self.added += 1
        self.cards.remember_deck(self.language, self.fields.deck.name)
        self.cards.changed.emit()
        self.done_adding(len(drafts) - len(fresh) if len(drafts) > 1 else 0)

    def done_adding(self, repeated: int) -> None:
        self.message = f"{_count(self.added)} em {self.fields.deck.name}"
        if repeated:
            self.message += f"; {repeated} já existia{'m' if repeated > 1 else ''}"
        self.accept()

    @classmethod
    def ask(cls, *args, **options) -> str:
        """Abre a janela e devolve o que foi feito, ou vazio se a pessoa cancelar."""
        dialog = cls(*args, **options)
        return dialog.message if dialog.exec() else ""


def _count(n: int) -> str:
    return "Cartão adicionado" if n == 1 else f"{n} cartões adicionados"


class CardDialog(CreateDialog):
    """Um cartão, com variantes já preenchidas quando vem da leitura."""

    def __init__(
        self,
        parent: QWidget,
        cards: CardsController,
        language: str = "",
        variants: list[Draft] | None = None,
        tags: str = "",
        repeat: bool = False,
    ):
        """repeat mantém a janela aberta para adicionar vários em seguida."""
        super().__init__(parent, cards, "Novo cartão", language, tags)
        self._variants = variants or []
        self._repeat = repeat
        self._choice = Choice([v.name for v in self._variants], self._show) if len(self._variants) > 1 else None
        if self._choice:
            self.body.addWidget(self._choice)
            self.body.addSpacing(8)
        self.fields.setMinimumSize(540, 340)
        self.body.addWidget(self.fields, 1)
        self.body.addSpacing(10)
        self.body.addLayout(self.footer)
        self.generate = ActionButton("Gerar verso com IA", "Ctrl G")
        self.generate.setAutoDefault(False)
        self.generate.clicked.connect(self._generate)
        self.footer.insertWidget(1, self.generate)
        QShortcut(QKeySequence("Ctrl+G"), self, activated=self._generate)
        if repeat:
            self.close_button.set_action("Fechar", "Esc")
        self._show()
        self.fields.front.setFocus()

    def select(self, index: int) -> None:
        if self._choice:
            self._choice.select(index)
            self._show()

    def _show(self) -> None:
        if self._variants:
            draft = self._variants[self._choice.index if self._choice else 0]
            self.fields.fill(draft.front, draft.back)
            if not draft.back and draft.front:
                self._generate()
        self._refresh()

    def _refresh(self) -> None:
        super()._refresh()
        self.generate.setEnabled(self.add_button.isEnabled() and not self._requests)

    def _generate(self) -> None:
        text = self.fields.front.toPlainText().strip()
        if text and not self._requests:
            self._requests[self.cards.explain(plain(text), self.language)] = text
            self.say("Escrevendo o verso…")
            self._refresh()

    def receive(self, text: str, result, error: str) -> None:
        if error:
            self.say(error, True)
        elif self.fields.front.toPlainText().strip() == text:
            back = "\n\n".join(filter(None, (result.translation.strip(), result.notes.strip())))
            self.fields.fill(self.fields.front.toPlainText(), back)
            self.say("")
        self._refresh()

    def done_adding(self, repeated: int) -> None:
        if not self._repeat:
            super().done_adding(repeated)
            return
        self.say(f"Cartão adicionado em {self.fields.deck.name}.")
        self._repeated = ""
        self.fields.fill("", "")
        self._refresh()
        self.fields.front.setFocus()


PASSAGE, SESSION, REVIEWED = range(3)
SPOKEN, CORRECTED, COMPARED = range(3)


class SpeechDialog(CreateDialog):
    """Cartões de uma conversa: escolhe de onde vem o texto e o que vai em cada lado."""

    def __init__(self, parent: QWidget, cards: CardsController, language: str, transcript: str, feedback: str):
        super().__init__(parent, cards, "Criar cartões desta conversa", language, "conversa")
        self._transcript = transcript
        self._answers: dict[str, Correction] = {}
        self._from_review = {}
        for original, back in corrections(feedback):
            corrected, _, explanation = back.partition("\n\n")
            self._from_review[original] = (corrected, explanation)
        self._errors: dict[str, str] = {}
        self._touched = False  # a pessoa editou os campos

        scopes = ["Trecho", "Sessão inteira"] + (["Correções da avaliação"] if self._from_review else [])
        self.scope = Choice(scopes, self._on_scope)
        self.content = Choice(["Como falei", "Versão corrigida", "Comparar as duas"], self._on_content)
        self.content.select(cards.speech_content)
        self.split = Choice(["Um cartão só", "Um por frase"], self._on_scope)
        for index, hint in enumerate(
            (
                "Frente: sua fala exata. Verso: tradução",
                "Frente: versão natural da IA. Verso: tradução",
                "Frente: sua fala. Verso: correção e explicação",
            )
        ):
            self.content.button(index).setToolTip(hint)
        self._hint = label(name="hint")

        self.passage = QPlainTextEdit(transcript)
        self.passage.setReadOnly(True)
        self.passage.setAccessibleName("Transcrição")
        self.passage.setFixedHeight(112)
        self._selecting = QTimer(self, singleShot=True, interval=500)
        self._selecting.timeout.connect(self._update)
        self.passage.selectionChanged.connect(self._selecting.start)

        self.list = QListWidget()
        self.list.setItemDelegate(ItemDelegate(self.list))
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.list.setMouseTracking(True)
        self.list.itemClicked.connect(self._toggle_item)
        self._views = QStackedWidget()
        self._views.addWidget(self.fields)
        self._views.setMinimumSize(620, 320)
        self._views.addWidget(self.list)
        self.fields.edited.connect(self._mark_touched)

        for widget in (self.scope, self.passage, self.split):
            self.body.addWidget(widget)
            self.body.addSpacing(8)
        self.body.addWidget(label("O que vai no cartão", "section"))
        self.body.addSpacing(4)
        self.body.addWidget(self.content)
        self.body.addWidget(self._hint)
        self.body.addSpacing(10)
        self.body.addWidget(self._views, 1)
        self.body.addSpacing(10)
        self.body.addLayout(self.footer)
        self.passage.setFocus()
        self._on_scope()

    # ---------- escolhas ----------

    def _mark_touched(self) -> None:
        self._touched = True

    @property
    def _multiple(self) -> bool:
        return self.scope.index == REVIEWED or (self.scope.index == SESSION and self.split.index == 1)

    def _on_scope(self) -> None:
        self.passage.setVisible(self.scope.index == PASSAGE)
        self.split.setVisible(self.scope.index == SESSION)
        self._touched = False
        self._views.setCurrentWidget(self.list if self._multiple else self.fields)
        self._update()

    def _on_content(self) -> None:
        self.cards.speech_content = self.content.index
        self._touched = False
        self._update()

    def _texts(self) -> list[str]:
        """Trechos escolhidos, cada um para um cartão."""
        if self.scope.index == PASSAGE:
            # O Qt separa os parágrafos de uma seleção com este caractere.
            text = self.passage.textCursor().selectedText().replace("\u2029", "\n").strip()
            return [text] if text else []
        if self.scope.index == REVIEWED:
            return list(self._from_review)
        if self.split.index == 1:
            return list(dict.fromkeys(line.strip() for line in self._transcript.splitlines() if line.strip()))
        return [self._transcript.strip()]

    def _compose(self, text: str) -> Draft | None:
        """Frente e verso de um trecho, ou None enquanto faltar a resposta da IA."""
        content = self.content.index
        if content == COMPARED and self.scope.index == REVIEWED:
            corrected, explanation = self._from_review[text]
            return Draft("", text, "\n\n".join(filter(None, (corrected, explanation))))
        answer = self._answers.get(text)
        if answer is None:
            return None
        if content == COMPARED:
            lines = "\n".join(f"**{line}**" if line.strip() else line for line in answer.corrected.splitlines())
            return Draft("", text, f"{lines}\n\n{answer.explanation}")
        return Draft("", text if content == SPOKEN else answer.corrected, answer.translation)

    # ---------- montagem ----------

    def _update(self) -> None:
        self._hint.setText(self.content.button(self.content.index).toolTip())
        texts = self._texts()
        running = self.cards.cancel()  # só o pedido em andamento ainda vai responder
        self._requests = {number: text for number, text in self._requests.items() if number == running}
        self._errors.clear()
        if self._multiple:
            self._fill_list(texts)
        for text in texts:
            if self._compose(text) is None and text not in self._requests.values():
                self._requests[self.cards.correct(text, self.language)] = text
        self._render()

    def _fill_list(self, texts: list[str]) -> None:
        """Um item por cartão. Trocar só o conteúdo mantém o que foi desmarcado."""
        items = [self.list.item(i) for i in range(self.list.count())]
        if [item.data(Qt.ItemDataRole.UserRole) for item in items] == texts:
            return
        self.list.clear()
        for text in texts:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, text)
            item.setData(ItemDelegate.CHECKED, True)
            self.list.addItem(item)

    def _toggle_item(self, item: QListWidgetItem) -> None:
        item.setData(ItemDelegate.CHECKED, not item.data(ItemDelegate.CHECKED))
        self._render()

    def receive(self, text: str, result, error: str) -> None:
        if error:
            self._errors[text] = error
        else:
            self._answers[text] = result
        self._render()

    def _chosen(self) -> list[str]:
        items = [self.list.item(i) for i in range(self.list.count())]
        return [i.data(Qt.ItemDataRole.UserRole) for i in items if i.data(ItemDelegate.CHECKED)]

    def _render(self) -> None:
        texts = self._chosen() if self._multiple else self._texts()
        missing = [text for text in texts if self._compose(text) is None]
        error = next((self._errors[text] for text in missing if text in self._errors), "")
        if self._multiple:
            for row in range(self.list.count()):
                item = self.list.item(row)
                text = item.data(Qt.ItemDataRole.UserRole)
                draft = self._compose(text)
                item.setText(plain(draft.front if draft else text))
                item.setData(ItemDelegate.SUBTITLE, plain(draft.back) if draft else self._errors.get(text, "…"))
            ready = len(texts) - len(missing)
            self.add_button.setEnabled(bool(texts) and not missing)
            self.add_button.set_action(f"Adicionar {len(texts)}" if len(texts) > 1 else "Adicionar", "Ctrl Enter")
            pending = f"Preparando {ready + 1} de {len(texts)}…" if missing else "Clique para tirar ou incluir um cartão."
            self.say(error or pending, bool(error))
            return
        self.add_button.set_action("Adicionar", "Ctrl Enter")
        if not texts:
            self.fields.fill("", "")
            self.say("Selecione com o mouse o trecho que vai para o cartão.")
        elif not self._touched:
            draft = self._compose(texts[0])
            front = "" if self.content.index == CORRECTED else texts[0]
            self.fields.fill(draft.front if draft else front, draft.back if draft else "")
            self.say(error or ("Corrigindo com a IA…" if missing else ""), bool(error))
        elif not missing:
            self.say("")
        self._refresh()

    def drafts(self) -> list[Draft]:
        return [self._compose(text) for text in self._chosen()] if self._multiple else super().drafts()

    def _refresh(self) -> None:
        if not self._multiple:
            super()._refresh()
