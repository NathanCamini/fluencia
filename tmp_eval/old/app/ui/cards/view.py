"""Mostra um cartão: os do app em texto simples e os importados com o HTML e o CSS do modelo."""

import re
from pathlib import Path

from PySide6.QtCore import QBuffer, QFile, QMimeDatabase, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineUrlRequestJob,
    QWebEngineUrlScheme,
    QWebEngineUrlSchemeHandler,
)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

from ...cards import media
from ...cards.controller import CardsController
from ...cards.markup import to_html
from ...cards.notetypes import IMPORTED, is_cloze
from ..theme import ACCENT, MUTED
from ..widgets import separator

SCHEME = b"fluencia"
BACKGROUND = "#202020"
# As mesmas classes do Anki no modo escuro, para que os modelos se adaptem do mesmo jeito.
PAGE = """<!doctype html>
<html class="night-mode"><head><meta charset="utf-8">
<style>
body {{ margin: 20px; overflow-wrap: break-word; font-family: "Segoe UI", sans-serif; font-size: 20px; }}
body.nightMode {{ background-color: {background}; color: #f3f3f3; }}
.nightMode a {{ color: {accent}; }}
img {{ max-width: 100%; max-height: 95vh; }}
hr {{ background-color: rgba(255, 255, 255, 0.16); border: 0; height: 1px; margin: 1em 0; }}
.replay {{ display: inline-block; vertical-align: middle; margin: 3px; }}
.replay svg {{ width: 36px; height: 36px; }}
.typed {{ border-bottom: 1px solid currentColor; padding: 0 1.2em; }}
::-webkit-scrollbar {{ width: 8px; }}
::-webkit-scrollbar-thumb {{ background: rgba(255, 255, 255, 0.2); border-radius: 4px; }}
</style>
<script>
var pycmd = function () {{}}, bridgeCommand = pycmd;
(function () {{  // arrastar a partir do cartão move a janela, como no resto do app
  var from = null;
  addEventListener("mousedown", function (e) {{
    var busy = e.target.closest("a, button, input, textarea, select, canvas, audio, video, [onclick]");
    var bar = e.clientX > document.documentElement.clientWidth;
    from = e.button === 0 && !busy && !bar ? [e.screenX, e.screenY] : null;
  }}, true);
  addEventListener("mousemove", function (e) {{
    if (!from || !(e.buttons & 1)) return;
    e.preventDefault();
    if (Math.abs(e.screenX - from[0]) + Math.abs(e.screenY - from[1]) > 9) {{
      from = null;
      location.href = "fluencia://drag/";
    }}
  }}, true);
  addEventListener("selectstart", function (e) {{ if (from) e.preventDefault(); }}, true);
}})();
</script>
<style>{css}</style></head>
<body class="card card{number} nightMode night_mode"><div id="qa">{content}</div></body></html>"""
REPLAY = (
    '<a class="replay" href="fluencia://play/{side}/{index}" title="Ouvir"><svg viewBox="0 0 64 64">'
    '<circle cx="32" cy="32" r="29" fill="none" stroke="currentColor" stroke-width="3" opacity="0.5"/>'
    '<path d="M25 19 L47 32 L25 45 Z" fill="currentColor"/></svg></a>'
)


def register_scheme() -> None:
    """Endereço interno dos arquivos dos cartões. Precisa ser chamado antes de criar o QApplication."""
    scheme = QWebEngineUrlScheme(SCHEME)
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    scheme.setFlags(QWebEngineUrlScheme.Flag.SecureScheme | QWebEngineUrlScheme.Flag.CorsEnabled)
    QWebEngineUrlScheme.registerScheme(scheme)


class _Files(QWebEngineUrlSchemeHandler):
    """Entrega a página do cartão e os arquivos da pasta de mídia, e nada fora dela."""

    def __init__(self, parent):
        super().__init__(parent)
        self.page = b""

    def requestStarted(self, job: QWebEngineUrlRequestJob) -> None:
        name = job.requestUrl().path(QUrl.ComponentFormattingOption.FullyDecoded).lstrip("/")
        if name == "":
            buffer = QBuffer(job)
            buffer.setData(self.page)
            job.reply(b"text/html", buffer)
            return
        path = media.path_of(name)
        if path is None:
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        kind = QMimeDatabase().mimeTypeForFile(str(path), QMimeDatabase.MatchMode.MatchExtension).name()
        job.reply(kind.encode(), QFile(str(path), job))


class _Page(QWebEnginePage):
    replay = Signal(str, int)
    dragged = Signal()

    def acceptNavigationRequest(self, url: QUrl, kind, main_frame: bool) -> bool:
        if url.scheme().encode() == SCHEME:
            if url.host() == "play":
                side, index = url.path().strip("/").split("/")
                self.replay.emit(side, int(index))
                return False
            if url.host() == "drag":
                self.dragged.emit()
                return False
            return True
        if kind == QWebEnginePage.NavigationType.NavigationTypeLinkClicked:
            if url.scheme() in ("http", "https"):
                QDesktopServices.openUrl(url)
            return False
        return not main_frame

    def javaScriptConsoleMessage(self, *_args) -> None:
        """Os avisos dos modelos não interessam ao log do app."""


class CardView(QStackedWidget):
    """Frente ou frente e verso de um cartão, com os sons."""

    def __init__(self, cards: CardsController):
        super().__init__()
        self._cards = cards
        self._web = None
        self._files: _Files | None = None
        self._loads = 0
        self.sounds: dict[str, list[str]] = {}  # "q" da frente e "a" do verso
        self.html = ""

        self.front, self.back = QLabel(), QLabel()
        for face in (self.front, self.back):
            face.setObjectName("face")
            face.setTextFormat(Qt.TextFormat.RichText)
            face.setWordWrap(True)
            face.setAlignment(Qt.AlignmentFlag.AlignCenter)
            face.setMaximumWidth(660)
        self._line = separator()
        stage = QWidget()
        stage.setObjectName("stage")
        content = QVBoxLayout(stage)
        content.setContentsMargins(30, 20, 30, 20)
        content.setSpacing(18)
        content.addStretch(1)
        for widget in (self.front, self._line, self.back):
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(widget, 20)
            row.addStretch(1)
            content.addLayout(row)
        content.addStretch(1)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setWidget(stage)
        self.addWidget(self._scroll)

    def show_message(self, title: str, detail: str) -> None:
        self.sounds = {}
        self.front.setText(f'{title}<div style="font-size:14px; color:#b8b8b8">{detail}</div>')
        self._line.hide()
        self.back.hide()
        self.setCurrentWidget(self._scroll)

    def show_card(self, card, answer: bool) -> None:
        if card["note_kind"] == IMPORTED:
            self._show_imported(card, answer)
            return
        self.sounds = {}
        front, back = (card["back"], card["front"]) if card["side"] else (card["front"], card["back"])
        self.front.setText(_face(front))
        self.back.setText(_face(back) or f'<span style="color:{MUTED}">(sem verso)</span>')
        self._line.setVisible(answer)
        self.back.setVisible(answer)
        if not answer:
            self._scroll.verticalScrollBar().setValue(0)
        self.setCurrentWidget(self._scroll)

    # ---------- importados ----------

    def _show_imported(self, card, answer: bool) -> None:
        faces = self._cards.store.faces(card)
        self.sounds = {"q": faces.question_sounds, "a": faces.answer_sounds if answer else []}
        notetype, _ = self._cards.store.content(card["note_id"])
        text = faces.answer if answer else faces.question
        self.html = PAGE.format(
            background=BACKGROUND,
            accent=ACCENT,
            css=faces.css.replace("</style", "<\\/style"),
            number=1 if is_cloze(notetype) else card["side"] + 1,
            content=re.sub(r"\[\[som:(\w):(\d+)\]\]", lambda m: REPLAY.format(side=m[1], index=m[2]), text),
        )
        web = self._browser()
        self._files.page = self.html.encode()
        self._loads += 1
        web.load(QUrl(f"fluencia://media/?{self._loads}"))
        self.setCurrentWidget(web)

    def _browser(self):
        """O motor de páginas só é carregado no primeiro cartão importado."""
        if self._web is None:
            from PySide6.QtWebEngineWidgets import QWebEngineView

            self._web = QWebEngineView(self)
            profile = QWebEngineProfile(self._web)  # sem nome: não grava nada no disco
            self._files = _Files(profile)
            profile.installUrlSchemeHandler(SCHEME, self._files)
            page = _Page(profile, self._web)
            page.setBackgroundColor(QColor(BACKGROUND))
            page.replay.connect(self._replay)
            page.dragged.connect(lambda: self.window().windowHandle().startSystemMove())
            self._web.setPage(page)
            self._web.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            self._web.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # os atalhos do estudo continuam valendo
            self._web.loadFinished.connect(lambda _: self._keep_keyboard())
            self.addWidget(self._web)
            # O Windows recria a janela para receber o motor de páginas, e ela perde o teclado.
            QTimer.singleShot(0, self._reactivate)
        return self._web

    def _keep_keyboard(self) -> None:
        """Clicar no cartão não pode tirar dos atalhos o teclado, que é do estudo."""
        page = self._web.focusProxy()
        if page is not None:
            page.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            if page.hasFocus():
                self.window().setFocus()

    def _reactivate(self) -> None:
        window = self.window()
        if window.isVisible():
            window.raise_()
            window.activateWindow()
            window.setFocus()

    # ---------- som ----------

    @property
    def has_sound(self) -> bool:
        return any(self.sounds.values())

    def play(self, side: str) -> None:
        self._cards.player.play(_existing(self.sounds.get(side, [])))

    def play_all(self) -> None:
        """Os sons do lado que está à vista; no verso sem som, os da frente."""
        self.play("a" if self.sounds.get("a") else "q")

    def _replay(self, side: str, index: int) -> None:
        self._cards.player.play(_existing(self.sounds.get(side, [])[index : index + 1]))


def _existing(names: list[str]) -> list[Path]:
    return [path for name in names if (path := media.path_of(name))]


def _face(text: str) -> str:
    """Frente ou verso, com o texto longo em letra menor."""
    size = 24 if len(text) < 80 else 19 if len(text) < 260 else 16
    marked = to_html(text).replace("<s>", f'<s style="color:{MUTED}">')
    return f'<div style="font-size:{size}px; line-height:135%">{marked}</div>' if text.strip() else ""
