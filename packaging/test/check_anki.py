"""python check_anki.py PASTA -> importa cartoes.apkg e cartoes.csv com o motor oficial do Anki."""

import sys
import tempfile
from pathlib import Path

from anki.collection import (
    Collection,
    ImportAnkiPackageOptions,
    ImportAnkiPackageRequest,
    ImportCsvRequest,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
folder = Path(sys.argv[1]).resolve()


def collection() -> Collection:
    return Collection(str(Path(tempfile.mkdtemp()) / "collection.anki2"))


def show(name: str, col: Collection) -> None:
    decks = [deck.name for deck in col.decks.all_names_and_ids()]
    print(f"{name}: {col.note_count()} notas, {col.card_count()} cartões, baralhos {decks}")
    note = col.get_note(col.find_notes("doce")[0])
    print("  ", note.fields, note.tags)
    assert note.fields[:2] == ['crème &amp; "brûlée"', "<b>doce</b><br>francês"] and note.tags == ["série"]
    assert "Inglês" in decks


package = collection()
options = ImportAnkiPackageOptions(with_scheduling=True, with_deck_configs=True)
package.import_anki_package(ImportAnkiPackageRequest(package_path=str(folder / "cartoes.apkg"), options=options))
show("apkg", package)
assert (package.note_count(), package.card_count()) == (2, 3)
assert package.db.scalar("select count() from revlog") == 1
assert package.db.scalar("select count() from cards where type = 2 and ivl >= 3") == 1

text = collection()
path = str(folder / "cartoes.csv")
text.import_csv(ImportCsvRequest(path=path, metadata=text.get_csv_metadata(path=path, delimiter=None)))
show("csv", text)
assert text.note_count() == 3

again = collection()
again.import_anki_package(ImportAnkiPackageRequest(package_path=str(folder / "importado.apkg"), options=options))
print("de volta:", again.note_count(), "notas,", again.card_count(), "cartões,", again.db.scalar("select count() from revlog"))
assert (again.note_count(), again.card_count(), again.db.scalar("select count() from revlog")) == (7, 8, 1)
names = {model.name for model in again.models.all_names_and_ids()}
files = {path.name for path in Path(again.media.dir()).iterdir()}
assert "Vocabulário com áudio" in names and {"céu azul.png", "sun.mp3", "sun.opus"} <= files, (names, files)
print("OK")
