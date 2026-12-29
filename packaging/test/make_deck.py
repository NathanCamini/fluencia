"""python make_deck.py PASTA -> baralho.apkg, feito pelo motor oficial do Anki com modelos, lacunas, som e imagem."""

import io
import sys
import tempfile
from pathlib import Path

import av
import numpy as np
from anki.collection import Collection, ExportAnkiPackageOptions
from PIL import Image, ImageDraw

RATE = 48000
CODECS = {"mp3": "mp3", "ogg": "vorbis", "opus": "libopus", "flac": "flac", "m4a": "aac", "wav": "pcm_s16le"}


def tone(suffix: str) -> bytes:
    """Meio segundo de lá (440 Hz)."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"tom.{suffix}"
        with av.open(str(path), "w") as container:
            stream = container.add_stream(CODECS[suffix], rate=RATE, options={"strict": "experimental"})
            layout = "stereo" if suffix == "ogg" else "mono"
            stream.codec_context.layout = layout
            size = stream.codec_context.frame_size or 1024
            resampler = av.AudioResampler(format=stream.codec_context.format or "s16", layout=layout, rate=RATE)
            wave = (np.sin(np.arange(RATE // 2) * 2 * np.pi * 440 / RATE) * 0.3).astype(np.float32)
            for start in range(0, len(wave), size):
                block = wave[start : start + size]
                frame = av.AudioFrame.from_ndarray(np.pad(block, (0, size - len(block)))[None], "fltp", "mono")
                frame.sample_rate, frame.pts = RATE, start
                for ready in resampler.resample(frame):
                    container.mux(stream.encode(ready))
            container.mux(stream.encode(None))
        return path.read_bytes()


folder = Path(sys.argv[1]).resolve()
col = Collection(str(Path(tempfile.mkdtemp()) / "collection.anki2"))
picture = Image.new("RGB", (320, 180), "#3b82c4")
draw = ImageDraw.Draw(picture)
draw.ellipse((110, 40, 210, 140), fill="#ffd166")
draw.rectangle((0, 150, 320, 180), fill="#3f8f4f")
data = io.BytesIO()
picture.save(data, "PNG")
col.media.write_data("céu azul.png", data.getvalue())
for suffix in CODECS:
    col.media.write_data(f"sun.{suffix}", tone(suffix))

models = col.models
word = models.new("Vocabulário com áudio")
for name in ("Palavra", "Som", "Imagem", "Tradução"):
    models.add_field(word, models.new_field(name))
template = models.new_template("Reconhecer")
template["qfmt"] = "<div class=word>{{Palavra}}</div>{{Som}}"
template["afmt"] = "{{FrontSide}}<hr id=answer><div class=tr>{{Tradução}}</div>{{Imagem}}"
models.add_template(word, template)
word["css"] = (
    ".card { font: 22px Georgia, serif; text-align: center; color: black; background-color: white; }\n"
    ".word { font-size: 40px; font-weight: bold; }\n.nightMode .tr { color: #90cdf4; }\n"
    "img { width: 260px; border-radius: 12px; }"
)
models.add(word)


def add(notetype: str, deck: str, fields: list[str], tags: list[str]) -> None:
    note = col.new_note(models.by_name(notetype))
    note.fields[: len(fields)] = fields
    note.tags = tags
    col.add_note(note, col.decks.id(deck))


for suffix in CODECS:
    fields = [f"sun {suffix}", f"[sound:sun.{suffix}]", '<img src="céu azul.png">', "sol"]
    add("Vocabulário com áudio", "Importado::Natureza", fields, ["natureza"])
add("Cloze", "Importado::Lacunas", ["The {{c1::sun::astro}} rises in the {{c2::east}}.", "Leste."], ["cloze"])
options = ExportAnkiPackageOptions(with_scheduling=True, with_media=True, legacy=False)
col.export_anki_package(out_path=str(folder / "baralho.apkg"), options=options, limit=None)
print("baralho.apkg:", (folder / "baralho.apkg").stat().st_size, "bytes")
