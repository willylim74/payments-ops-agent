"""Chunk the procedure docs (and any MAS PDFs) and upsert them to a Pinecone integrated index.

The index embeds records itself with llama-text-embed-v2: we send raw text only.

Usage: python -m ops_copilot.ingest [--reset]
"""

# In plain English: run this once to load the documents into Pinecone. It cuts the
# documents into chunks and uploads them; Pinecone creates the searchable index.
from __future__ import annotations

import argparse
import os
import time
from collections import Counter

from .config import get_settings
from .retrieval import Chunk, load_corpus

# Pinecone accepts at most 96 records per upload, so we upload in batches.
BATCH = 96  # Pinecone's per-request limit for records with integrated embedding


# The format Pinecone expects for one chunk: an id, the text, and labels (file, section, page).
def to_record(c: Chunk, text_field: str) -> dict:
    return {"_id": c.id, text_field: c.text, "source": c.source, "section": c.section, "page": c.page}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--reset", action="store_true", help="delete existing records in each namespace first")
    args = ap.parse_args()

    s = get_settings()
    r = s.retrieval
    chunks = load_corpus(s)
    by_ns = Counter(c.namespace for c in chunks)
    print(f"Chunked {len(chunks)} records: " + ", ".join(f"{n} in '{ns}'" for ns, n in by_ns.items()))
    if r.backend == "local":
        print("retrieval.backend is 'local': nothing to upload. Set it to 'pinecone' to build the index.")
        return

    from pinecone import Pinecone

    api_key = os.environ.get("PINECONE_API_KEY")
    if not api_key:
        raise SystemExit("PINECONE_API_KEY is not set. Copy .env.example to .env and fill it in.")
    pc = Pinecone(api_key=api_key)

    # First run only: create the index and tell Pinecone which embedding model to use.
    if not pc.has_index(r.index_name):
        print(f"Creating integrated index '{r.index_name}' ({r.embed_model}, {r.cloud} {r.region})...")
        pc.create_index_for_model(
            name=r.index_name, cloud=r.cloud, region=r.region,
            embed={"model": r.embed_model, "field_map": {"text": r.text_field}},
        )
    index = pc.Index(name=r.index_name)

    # Upload each collection (procedures, MAS) into its own namespace. --reset wipes old copies first.
    for ns in by_ns:
        if args.reset:
            try:
                index.delete(delete_all=True, namespace=ns)
                print(f"Cleared namespace '{ns}'")
            except Exception as e:  # namespace may not exist yet
                print(f"(skip clearing '{ns}': {e})")
        records = [to_record(c, r.text_field) for c in chunks if c.namespace == ns]
        for i in range(0, len(records), BATCH):
            index.upsert_records(namespace=ns, records=records[i:i + BATCH])
        print(f"Upserted {len(records)} records to '{ns}'")

    time.sleep(2)  # writes are eventually consistent; give the stats a moment
    print(index.describe_index_stats())


if __name__ == "__main__":
    main()
