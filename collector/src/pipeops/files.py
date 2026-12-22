"""Read JSON files, plain or gzipped, that hold one document or many, one after another."""

import gzip
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any


def documents(files: list[Path]) -> Iterator[dict[str, Any]]:
    decoder = json.JSONDecoder()
    for path in files:
        with gzip.open(path, "rt") if path.suffix == ".gz" else path.open() as file:
            text = file.read()
        at = 0
        while (at := _next(text, at)) < len(text):
            try:
                found, at = decoder.raw_decode(text, at)
            except json.JSONDecodeError:
                if text.find("\n", at) == -1:  # The last one, still being written.
                    break
                raise
            yield found


def _next(text: str, at: int) -> int:
    while at < len(text) and text[at].isspace():
        at += 1
    return at
