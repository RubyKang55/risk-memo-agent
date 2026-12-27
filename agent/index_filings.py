"""Week 1, step 2: split 10-K sections into chunks and index them for search.

    python -m agent.index_filings

Uses ChromaDB (local, free). Its default embedding model downloads once
(~80 MB) on first run. Every chunk keeps a citation id like
"AAPL 10-K 2025 · Item 1A · #12" so the agent can cite it.
"""
import json
import re

from config import CHROMA, FILINGS

SECTION_LABEL = {"item_1a_risk_factors": "Item 1A", "item_7_mdna": "Item 7"}


def _tail(text: str, n: int) -> str:
    """Last ~n characters, starting at a word boundary (no half words)."""
    if len(text) <= n:
        return text
    t = text[-n:]
    cut = re.search(r"\s", t)
    return t[cut.end():] if cut else t


def _split_long(p: str, size: int, overlap: int) -> tuple[str, str]:
    """Split a too-long paragraph at the last space before `size`."""
    cut = p.rfind(" ", size // 2, size)
    cut = cut if cut > 0 else size
    head = p[:cut]
    return head, (_tail(head, overlap) + " " + p[cut:].lstrip())


def chunk_text(text: str, size: int = 1200, overlap: int = 200) -> list[str]:
    """Paragraph-aware chunks of about `size` characters with some overlap,
    always cut at word boundaries."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, cur = [], ""
    for p in paras:
        while len(p) > size:                      # very long paragraph: split at a space
            head, p = _split_long(p, size, overlap)
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(head)
        if len(cur) + len(p) + 2 > size and cur:
            chunks.append(cur)
            cur = _tail(cur, overlap) + "\n\n" + p
        else:
            cur = (cur + "\n\n" + p) if cur else p
    if cur:
        chunks.append(cur)
    return chunks


def iter_chunks():
    """Yield (id, text, metadata) for every chunk of every downloaded filing."""
    for folder in sorted(p for p in FILINGS.iterdir() if p.is_dir()):
        meta_path = folder / "meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        for fname, label in SECTION_LABEL.items():
            path = folder / f"{fname}.txt"
            if not path.exists():
                continue
            for i, ch in enumerate(chunk_text(path.read_text(encoding="utf-8"))):
                cite = f"{meta['ticker']} 10-K {meta['filed'][:4]} · {label} · #{i}"
                yield cite, ch, {"ticker": meta["ticker"], "section": label,
                                 "filed": meta["filed"], "accession": meta["accession"], "cite": cite}


def main():
    import chromadb
    client = chromadb.PersistentClient(path=str(CHROMA))
    try:
        client.delete_collection("filings")       # rebuild from scratch each time
    except Exception:
        pass
    col = client.create_collection("filings")
    batch = {"ids": [], "documents": [], "metadatas": []}
    n = 0
    for cid, text, meta in iter_chunks():
        batch["ids"].append(cid)
        batch["documents"].append(text)
        batch["metadatas"].append(meta)
        if len(batch["ids"]) == 200:
            col.add(**batch)
            n += 200
            batch = {"ids": [], "documents": [], "metadatas": []}
            if n % 1000 == 0:
                print(f"  {n} chunks indexed... (now on {meta['ticker']})", flush=True)
    if batch["ids"]:
        col.add(**batch)
        n += len(batch["ids"])
    print(f"Indexed {n} chunks into {CHROMA}")


if __name__ == "__main__":
    main()
