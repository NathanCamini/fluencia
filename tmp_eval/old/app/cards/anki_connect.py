"""Envio direto ao Anki aberto, pelo complemento AnkiConnect."""

import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import media
from .notetypes import content, field_names, is_cloze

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
        with opener.open(request, timeout=600) as response:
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


def _create_models(notetypes: list[dict]) -> None:
    existing = set(_invoke("modelNames"))
    for notetype in notetypes:
        if notetype["name"] not in existing:
            templates = [{"Name": t["name"], "Front": t["qfmt"], "Back": t["afmt"]} for t in notetype["tmpls"]]
            _invoke(
                "createModel",
                modelName=notetype["name"],
                inOrderFields=field_names(notetype),
                css=notetype["css"],
                isCloze=is_cloze(notetype),
                cardTemplates=templates,
            )


def _send_media(names: set[str], on_status: Callable[[str], None]) -> None:
    """O Anki copia os arquivos direto da pasta do Fluencia; os que ele já tem ficam como estão."""
    files = [found for name in sorted(names) if (found := media.path_of(name))]
    present = set(_invoke("getMediaFilesNames")) if files else set()
    missing = [file for file in files if file.name not in present]
    for i, file in enumerate(missing):
        if i % 20 == 0:
            on_status(f"Enviando áudios e imagens: {i} de {len(missing)}")
        _invoke("storeMediaFile", filename=file.name, path=str(file))


def deck_names() -> list[str]:
    """Baralhos do Anki aberto, em ordem."""
    return sorted(_invoke("deckNames"), key=lambda name: [part.casefold() for part in name.split("::")])


def fetch(decks: list[str], folder: Path, on_status: Callable[[str, int, int], None]) -> list[Path]:
    """Pede ao Anki um pacote de cada baralho, com progresso e mídia, para ser importado daqui."""
    paths = []
    for i, name in enumerate(decks):
        on_status(f"Recebendo {name} do Anki", i, len(decks))
        path = folder / f"anki-{i}.apkg"
        if not _invoke("exportPackage", deck=name, path=str(path), includeSched=True) or not path.exists():
            raise AnkiConnectError(f"O Anki não conseguiu entregar o baralho {name}.")
        paths.append(path)
    return paths


def send(rows: dict[str, list[dict]], on_status: Callable[[str], None]) -> Result:
    """Cria os baralhos que faltam, adiciona as notas novas e atualiza as que mudaram."""
    result = Result()
    on_status("Conectando ao Anki…")
    _invoke("version")
    decks = {d["id"]: d["name"] for d in rows["decks"]}
    note_deck = {c["note_id"]: decks[c["deck_id"]] for c in reversed(rows["cards"])}
    contents = {note["id"]: content(note, rows["notetypes"]) for note in rows["notes"]}
    types = {notetype["id"]: notetype for notetype, _ in contents.values()}
    _create_models(list(types.values()))
    values = (value for _, fields in contents.values() for value in fields)
    _send_media(media.used_names(types.values(), values), on_status)
    for name in sorted(set(note_deck.values())):
        _invoke("createDeck", deck=name)

    linked = [note for note in rows["notes"] if note["anki_id"]]
    found = _invoke("notesInfo", notes=[note["anki_id"] for note in linked]) if linked else []
    present = {info["noteId"]: info for info in found if info}
    pending = []
    seen: set[tuple[str, str]] = set()
    for note in rows["notes"]:
        notetype, values = contents[note["id"]]
        fields = dict(zip(field_names(notetype), values))
        tags = note["tags"].split()
        info = present.get(note["anki_id"])
        if info is not None:
            seen.add((note_deck[note["id"]].casefold(), values[0]))
        else:
            pending.append((note["id"], note_deck[note["id"]], notetype["name"], fields, tags))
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
        key = (item[1].casefold(), next(iter(item[3].values())))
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
