"""Envio direto ao Anki aberto, pelo complemento AnkiConnect."""

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

from .export import CSS, FIELDS, MODELS
from .markup import to_html

URL = "http://127.0.0.1:8765"
BATCH = 100


class AnkiConnectError(Exception):
    """Erro com mensagem pronta para o usuário."""


@dataclass
class Result:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    links: dict[int, int] = field(default_factory=dict)  # nota do Fluencia -> nota do Anki


def _invoke(action: str, **params):
    body = json.dumps({"action": action, "version": 6, "params": params}).encode()
    request = urllib.request.Request(URL, body, {"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=60) as response:
            reply = json.load(response)
    except urllib.error.HTTPError as exc:
        raise AnkiConnectError(f"O AnkiConnect respondeu com erro {exc.code}.") from exc
    except (OSError, ValueError) as exc:
        raise AnkiConnectError(
            "Abra o Anki neste computador com o complemento AnkiConnect (código 2055492159) e tente de novo."
        ) from exc
    if reply.get("error"):
        raise AnkiConnectError(f"O Anki recusou o envio: {reply['error']}")
    return reply["result"]


def _create_models(kinds: set[str]) -> None:
    existing = set(_invoke("modelNames"))
    for kind in kinds:
        model = MODELS[kind]
        if model["name"] not in existing:
            templates = [{"Name": t["name"], "Front": t["front"], "Back": t["back"]} for t in model["templates"]]
            _invoke(
                "createModel", modelName=model["name"], inOrderFields=list(FIELDS), css=CSS, cardTemplates=templates
            )


def send(rows: dict[str, list[dict]], on_status: Callable[[str], None]) -> Result:
    """Cria os baralhos que faltam, adiciona as notas novas e atualiza as que mudaram."""
    result = Result()
    on_status("Conectando ao Anki…")
    _invoke("version")
    decks = {d["id"]: d["name"] for d in rows["decks"]}
    note_deck = {c["note_id"]: decks[c["deck_id"]] for c in reversed(rows["cards"])}
    _create_models({note["kind"] for note in rows["notes"]})
    for name in sorted(set(note_deck.values())):
        _invoke("createDeck", deck=name)

    linked = [note for note in rows["notes"] if note["anki_id"]]
    found = _invoke("notesInfo", notes=[note["anki_id"] for note in linked]) if linked else []
    present = {info["noteId"]: info for info in found if info}
    pending = []
    seen: set[tuple[str, str]] = set()
    for note in rows["notes"]:
        fields = dict(zip(FIELDS, (to_html(note["front"]), to_html(note["back"]))))
        tags = note["tags"].split()
        info = present.get(note["anki_id"])
        if info is not None:
            seen.add((note_deck[note["id"]].casefold(), fields[FIELDS[0]]))
        else:
            pending.append((note["id"], note_deck[note["id"]], MODELS[note["kind"]]["name"], fields, tags))
            continue
        current = {name: value["value"] for name, value in info["fields"].items()}
        if any(current.get(name) != value for name, value in fields.items()) or set(info["tags"]) != set(tags):
            _invoke("updateNote", note={"id": note["anki_id"], "fields": fields, "tags": tags})
            result.updated += 1
        else:
            result.unchanged += 1

    # O Anki recusa o lote inteiro se houver uma repetição, então elas saem antes.
    unique = []
    for item in pending:
        key = (item[1].casefold(), item[3][FIELDS[0]])
        if key in seen:
            result.unchanged += 1
        else:
            seen.add(key)
            unique.append(item)
    for start in range(0, len(unique), BATCH):
        on_status(f"Enviando ao Anki: {start} de {len(unique)}")
        batch = unique[start : start + BATCH]
        notes = [
            {
                "deckName": deck,
                "modelName": model,
                "fields": fields,
                "tags": tags,
                "options": {"allowDuplicate": False, "duplicateScope": "deck"},
            }
            for _, deck, model, fields, tags in batch
        ]
        allowed = _invoke("canAddNotes", notes=notes)
        accepted = [(item[0], note) for item, note, ok in zip(batch, notes, allowed) if ok]
        result.unchanged += len(batch) - len(accepted)
        if accepted:
            ids = _invoke("addNotes", notes=[note for _, note in accepted])
            result.links.update({local: remote for (local, _), remote in zip(accepted, ids) if remote})
            result.added += len(accepted)
    return result
