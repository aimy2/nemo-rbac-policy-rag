"""Section-aware chunking: never mixes text across headings, records page + section per chunk."""
import bisect
from dataclasses import dataclass
from itertools import groupby
from typing import List, Optional

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.services.parsing import Block

MIN_CHUNK_CHARS = 20


@dataclass
class Chunk:
    index: int
    text: str
    page: Optional[int]
    section_path: str


def chunk_blocks(blocks: List[Block], chunk_size: int = 1000, overlap: int = 150) -> List[Chunk]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
        add_start_index=True,
    )
    chunks: List[Chunk] = []
    for path, group in groupby(blocks, key=lambda b: b.heading_path):
        group = list(group)
        starts, pages, parts, pos = [], [], [], 0
        for b in group:
            starts.append(pos)
            pages.append(b.page)
            parts.append(b.text)
            pos += len(b.text) + 2  # "\n\n" joiner
        text = "\n\n".join(parts)
        section = " > ".join(path)
        for doc in splitter.create_documents([text]):
            piece = doc.page_content.strip()
            if len(piece) < MIN_CHUNK_CHARS:
                continue
            bi = bisect.bisect_right(starts, doc.metadata.get("start_index", 0)) - 1
            chunks.append(Chunk(index=len(chunks), text=piece, page=pages[max(bi, 0)], section_path=section))
    return chunks
