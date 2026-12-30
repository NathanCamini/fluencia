from ..controller import State

ACCENT, TEXT, SOFT, MUTED = "#4cc2ff", "#f3f3f3", "#b8b8b8", "#a8a8a8"
WAITING, IDLE, LISTENING = "#e0a84a", "#7a7a7a", "#2f7da6"
DOT_COLOR = {
    State.LOADING: WAITING,
    State.IDLE: IDLE,
    State.SETUP: LISTENING,
    State.EXTRACTING: WAITING,
    State.LIVE: LISTENING,
    State.PAUSED: WAITING,
    State.STOPPING: WAITING,
}
# Cada tipo de expressão marcada na leitura
KIND_COLOR = {
    "phrasal_verb": "#6ea4ff",
    "idiom": "#fb8c4b",
    "separable_verb": "#b392ff",
    "collocation": "#3cc2b0",
    "fixed_expression": "#e3b341",
    "grammar": "#f472b6",
}
NEW, LEARNING, REVIEW = "#6ea4ff", "#ff8a80", "#6fcf97"  # contadores dos baralhos
KIND_LABEL = {
    "phrasal_verb": "phrasal verb",
    "idiom": "expressão idiomática",
    "separable_verb": "verbo separável",
    "collocation": "colocação ou regência",
    "fixed_expression": "expressão fixa",
    "grammar": "estrutura gramatical",
}

STYLE = f"""
* {{ font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 13px; color: {TEXT}; }}
#surface {{
    background: rgba(32, 32, 32, 248); border: 1px solid rgba(255, 255, 255, 34);
    border-radius: 12px;
}}
#line {{ background: rgba(255, 255, 255, 24); }}
#section {{ color: {MUTED}; font-size: 12px; font-weight: 600; }}
#row {{ font-size: 17px; padding: 11px 12px; border-radius: 8px; }}
#row[first="true"] {{ background: rgba(255, 255, 255, 20); }}
#row[example="true"] {{ color: {SOFT}; font-size: 15px; background: transparent; }}
#chip {{ font-size: 15px; padding: 9px 12px; border-radius: 8px; background: rgba(255, 255, 255, 20); }}
#search {{ font-size: 17px; padding: 0 22px; background: transparent; border: 0; }}
#card {{ background: rgba(255, 255, 255, 14); border-radius: 8px; padding: 12px 14px; font-size: 14px; }}
#translation {{ color: {SOFT}; font-size: 17px; }}
#hint {{ color: {MUTED}; }}
#title {{ font-size: 16px; font-weight: 600; }}
#face {{ font-size: 22px; }}
QPlainTextEdit, #field {{
    background: rgba(255, 255, 255, 14); border: 1px solid rgba(255, 255, 255, 20); border-radius: 8px;
    padding: 7px 10px; font-size: 14px; selection-background-color: #2b5f7a;
}}
QPlainTextEdit:focus, #field:focus {{ border: 1px solid {ACCENT}; }}
QListWidget::indicator {{ width: 0; }}
QScrollArea, #stage {{ background: transparent; border: 0; }}
QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: rgba(255, 255, 255, 34); }}
QSlider::sub-page:horizontal {{ height: 4px; border-radius: 2px; background: {ACCENT}; }}
QSlider::handle:horizontal {{
    width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: {TEXT};
}}
QTextBrowser, QListWidget {{
    background: transparent; border: 0; outline: 0; selection-background-color: #2b5f7a;
}}
QTableWidget {{ background: rgba(255, 255, 255, 8); border: 0; border-radius: 8px; padding: 4px; }}
QTableWidget::item {{ padding: 0 10px; color: {SOFT}; }}
QProgressBar {{ background: rgba(255, 255, 255, 26); border: 0; border-radius: 2px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}
QScrollBar:horizontal {{ height: 8px; background: transparent; }}
QScrollBar::handle:horizontal {{ background: rgba(255, 255, 255, 50); border-radius: 4px; min-width: 24px; }}
QScrollBar:vertical {{ width: 8px; background: transparent; }}
QScrollBar::handle:vertical {{
    background: rgba(255, 255, 255, 50); border-radius: 4px; min-height: 24px;
}}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    height: 0; background: transparent;
}}
QMenu {{ background: #262626; border: 1px solid #434343; padding: 4px; }}
QMenu::item {{ padding: 7px 26px; border-radius: 4px; }}
QMenu::item:selected {{ background: #3a3a3a; }}
QMenu::indicator {{ width: 14px; height: 14px; }}
QMenu::item:disabled {{ color: #858585; }}
QMenu::separator {{ height: 1px; background: #434343; margin: 4px 8px; }}
QMessageBox, QToolTip {{ background: #262626; }}
QMessageBox QPushButton {{
    background: #3a3a3a; border: 1px solid #505050; border-radius: 6px; padding: 6px 16px;
}}
"""
