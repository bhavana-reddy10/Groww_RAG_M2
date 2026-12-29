"""Show the embedding stored for each chunk: python -m src.ingestion.show_embeddings

Reads the built index only; it does not load the model or change anything.
"""

import argparse
import csv
import sys
from pathlib import Path

from src.config import load_settings
from src.vector_store import IndexUnavailableError, VectorStore


def main() -> int:
    parser = argparse.ArgumentParser(description="Show the embedding of each chunk.")
    parser.add_argument("--scheme", help="only this scheme ID, such as hdfc-small-cap")
    parser.add_argument("--topic", help="only this topic, such as exit_load")
    parser.add_argument("--full", action="store_true", help="print every number, not just 8")
    parser.add_argument("--csv", type=Path, help="save to this CSV file instead of printing")
    arguments = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # the chunks contain ₹

    try:
        store = VectorStore.load(load_settings().embedding_model)
    except IndexUnavailableError as error:
        print(error, file=sys.stderr)
        return 1

    rows = [
        (chunk, vector)
        for chunk, vector in zip(store.chunks, store.vectors, strict=True)
        if arguments.scheme in (None, chunk.scheme_id) and arguments.topic in (None, chunk.topic)
    ]
    if not rows:
        print("No chunks match that scheme and topic.", file=sys.stderr)
        return 1

    if arguments.csv:
        # utf-8-sig lets Excel display ₹ correctly.
        with arguments.csv.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file)
            writer.writerow(
                ["chunk_id", "text", *(f"d{i}" for i in range(store.manifest.dimensions))]
            )
            writer.writerows([chunk.chunk_id, chunk.text, *vector] for chunk, vector in rows)
        print(f"Saved {len(rows)} embeddings to {arguments.csv}")
        return 0

    print(f"{len(rows)} chunks, {store.manifest.dimensions} numbers each")
    for chunk, vector in rows:
        shown = vector if arguments.full else vector[:8]
        numbers = ", ".join(f"{value:.4f}" for value in shown)
        print(f"\n{chunk.chunk_id}\n  {chunk.text}")
        print(f"  [{numbers}{'' if arguments.full else ', ...'}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
