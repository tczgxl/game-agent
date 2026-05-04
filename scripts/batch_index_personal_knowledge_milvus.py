from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from pymilvus import DataType, MilvusClient


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ADAPTER_DIR = PROJECT_ROOT / "adapters" / "personal_knowledge"
LIBRARY_DIR = ADAPTER_DIR / "library"
RUNTIME_DIR = ADAPTER_DIR / "runtime"
REPORT_DIR = RUNTIME_DIR / "milvus_reports"

COLLECTION_NAME = "personal_knowledge_chunks_v1"
EMBED_DIM = 384
CHUNK_TARGET_CHARS = 1200
CHUNK_OVERLAP_CHARS = 120
VARCHAR_LIMIT = 8192

HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")
META_RE = re.compile(r"^\s*-\s*([^:]+):\s*(.*?)\s*$")
SPACE_RE = re.compile(r"\s+")
TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,24}|[A-Za-z0-9_./:+-]{2,48}")


@dataclass
class ChunkRecord:
    doc_key: str
    source_path: str
    title: str
    section_path: str
    chunk_index: int
    source_kind: str
    trust_level: str
    quality_score: int
    chunk_text: str
    char_count: int


def _clean(text: Any) -> str:
    return SPACE_RE.sub(" ", str(text or "").replace("\r", " ").replace("\n", " ")).strip()


def _read_text(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "utf-16"):
        try:
            return path.read_text(encoding=encoding)
        except Exception:
            continue
    return ""


def _parse_metadata(text: str) -> dict[str, str]:
    metadata: dict[str, str] = {}
    for line in str(text or "").splitlines()[:24]:
        match = META_RE.match(line.strip())
        if not match:
            if line.strip() and not line.strip().startswith("#"):
                break
            continue
        key = _clean(match.group(1)).lower()
        value = str(match.group(2) or "").strip()
        if key:
            metadata[key] = value
    return metadata


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except Exception:
        return default


def _tokenize(text: str) -> list[str]:
    clean = _clean(text).lower()
    if not clean:
        return []
    tokens: list[str] = []
    for match in TOKEN_RE.finditer(clean):
        token = match.group(0)
        tokens.append(token)
        if "\u4e00" <= token[0] <= "\u9fff":
            tokens.extend(list(token))
    return [token for token in tokens if token]


def _embed_text(text: str) -> list[float]:
    vector = np.zeros(EMBED_DIM, dtype=np.float32)
    tokens = _tokenize(text)
    if not tokens:
        return vector.tolist()

    counts = Counter(tokens)
    for token, count in counts.items():
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        raw = int.from_bytes(digest, "big", signed=False)
        index = raw % EMBED_DIM
        sign = 1.0 if (raw >> 1) & 1 else -1.0
        weight = (1.0 + min(len(token), 12) / 12.0) * math.log1p(count)
        vector[index] += sign * weight

    norm = float(np.linalg.norm(vector))
    if norm > 0:
        vector /= norm
    return vector.astype(np.float32).tolist()


def _extract_section_path(headings: list[str]) -> str:
    cleaned = [_clean(item) for item in headings if _clean(item)]
    return " / ".join(cleaned)


def _split_markdown_into_chunks(text: str, *, max_chars: int = CHUNK_TARGET_CHARS) -> list[tuple[str, str]]:
    lines = str(text or "").splitlines()
    headings: list[str] = []
    blocks: list[tuple[str, str]] = []
    buffer: list[str] = []

    def flush_buffer() -> None:
        nonlocal buffer
        body = "\n".join(buffer).strip()
        if body:
            blocks.append((_extract_section_path(headings), body))
        buffer = []

    for line in lines:
        heading = HEADING_RE.match(line.rstrip())
        if heading:
            flush_buffer()
            level = len(heading.group(1))
            text_value = _clean(heading.group(2))
            while len(headings) >= level:
                headings.pop()
            if text_value:
                headings.append(text_value)
            continue

        if not line.strip():
            if buffer and buffer[-1] != "":
                buffer.append("")
            continue

        buffer.append(line.rstrip())
        current = "\n".join(buffer)
        if len(current) >= max_chars:
            flush_buffer()

    flush_buffer()
    if not blocks and str(text or "").strip():
        blocks.append(("", str(text).strip()))

    chunks: list[tuple[str, str]] = []
    for section_path, body in blocks:
        body = body.strip()
        if not body:
            continue
        if len(body) <= max_chars:
            chunks.append((section_path, body))
            continue

        start = 0
        while start < len(body):
            end = min(start + max_chars, len(body))
            slice_text = body[start:end].strip()
            if slice_text:
                chunks.append((section_path, slice_text))
            if end >= len(body):
                break
            start = max(0, end - CHUNK_OVERLAP_CHARS)

    return chunks


def _build_records() -> list[ChunkRecord]:
    records: list[ChunkRecord] = []
    md_files = sorted(LIBRARY_DIR.rglob("*.md"))
    for file_path in md_files:
        raw_text = _read_text(file_path)
        if not raw_text.strip():
            continue
        metadata = _parse_metadata(raw_text)
        title = _clean(str(file_path.stem))
        source_kind = _clean(metadata.get("source_kind", "")) or "manual_note"
        trust_level = _clean(metadata.get("trust_level", "")) or "medium"
        quality_score = _safe_int(metadata.get("quality_score", 0), 0)
        sections = _split_markdown_into_chunks(raw_text)
        if not sections:
            continue
        for chunk_index, (section_path, chunk_text) in enumerate(sections):
            records.append(
                ChunkRecord(
                    doc_key=str(file_path.relative_to(LIBRARY_DIR)).replace("\\", "/"),
                    source_path=str(file_path),
                    title=title,
                    section_path=section_path,
                    chunk_index=chunk_index,
                    source_kind=source_kind,
                    trust_level=trust_level,
                    quality_score=quality_score,
                    chunk_text=chunk_text[:VARCHAR_LIMIT],
                    char_count=len(_clean(chunk_text)),
                )
            )
    return records


def _collection_exists(client: MilvusClient, name: str) -> bool:
    try:
        return bool(client.has_collection(name))
    except Exception:
        return False


def _create_collection(client: MilvusClient, collection_name: str) -> None:
    schema = MilvusClient.create_schema(auto_id=True, enable_dynamic_field=False)
    schema.add_field(field_name="id", datatype=DataType.INT64, is_primary=True)
    schema.add_field(field_name="doc_key", datatype=DataType.VARCHAR, max_length=512)
    schema.add_field(field_name="source_path", datatype=DataType.VARCHAR, max_length=1024)
    schema.add_field(field_name="title", datatype=DataType.VARCHAR, max_length=512)
    schema.add_field(field_name="section_path", datatype=DataType.VARCHAR, max_length=512)
    schema.add_field(field_name="chunk_index", datatype=DataType.INT64)
    schema.add_field(field_name="source_kind", datatype=DataType.VARCHAR, max_length=64)
    schema.add_field(field_name="trust_level", datatype=DataType.VARCHAR, max_length=16)
    schema.add_field(field_name="quality_score", datatype=DataType.INT64)
    schema.add_field(field_name="char_count", datatype=DataType.INT64)
    schema.add_field(field_name="chunk_text", datatype=DataType.VARCHAR, max_length=VARCHAR_LIMIT)
    schema.add_field(field_name="embedding", datatype=DataType.FLOAT_VECTOR, dim=EMBED_DIM)

    index_params = client.prepare_index_params()
    index_params.add_index(
        field_name="embedding",
        index_type="FLAT",
        metric_type="IP",
        index_name="embedding_flat_idx",
    )

    client.create_collection(
        collection_name=collection_name,
        schema=schema,
        index_params=index_params,
        auto_id=True,
        metric_type="IP",
    )


def _ensure_collection(client: MilvusClient, collection_name: str, *, drop_existing: bool = False) -> None:
    if _collection_exists(client, collection_name):
        if drop_existing:
            client.drop_collection(collection_name)
        else:
            return
    _create_collection(client, collection_name)


def _insert_records(client: MilvusClient, collection_name: str, records: list[ChunkRecord], *, batch_size: int = 64) -> dict[str, Any]:
    inserted = 0
    batches = 0
    for offset in range(0, len(records), batch_size):
        batch = records[offset : offset + batch_size]
        payload = []
        for item in batch:
            text_for_vector = "\n".join(
                part
                for part in (
                    item.title,
                    item.section_path,
                    item.chunk_text,
                    f"source_kind={item.source_kind}",
                    f"trust_level={item.trust_level}",
                )
                if part
            )
            payload.append(
                {
                    "doc_key": item.doc_key,
                    "source_path": item.source_path,
                    "title": item.title,
                    "section_path": item.section_path,
                    "chunk_index": item.chunk_index,
                    "source_kind": item.source_kind,
                    "trust_level": item.trust_level,
                    "quality_score": item.quality_score,
                    "char_count": item.char_count,
                    "chunk_text": item.chunk_text[:VARCHAR_LIMIT],
                    "embedding": _embed_text(text_for_vector),
                }
            )
        result = client.insert(collection_name=collection_name, data=payload)
        inserted += len(batch)
        batches += 1
    return {"inserted": inserted, "batches": batches}


def main() -> None:
    parser = argparse.ArgumentParser(description="Batch index the personal knowledge library into Milvus.")
    parser.add_argument("--uri", default="http://127.0.0.1:19530")
    parser.add_argument("--collection", default=COLLECTION_NAME)
    parser.add_argument("--drop-existing", action="store_true", default=True)
    parser.add_argument("--keep-existing", action="store_false", dest="drop_existing")
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument(
        "--skip-post-actions",
        action="store_true",
        help="Skip flush/load/stats after inserting. Useful when the local Milvus instance is slow or unstable.",
    )
    parser.add_argument("--report-dir", default=str(REPORT_DIR))
    args = parser.parse_args()

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    client = MilvusClient(uri=args.uri)
    _ensure_collection(client, args.collection, drop_existing=args.drop_existing)

    records = _build_records()
    if not records:
        raise RuntimeError(f"No markdown records found in {LIBRARY_DIR}")

    stats = _insert_records(client, args.collection, records, batch_size=max(1, args.batch_size))

    if not args.skip_post_actions:
        try:
            client.flush(args.collection)
        except Exception:
            pass
        try:
            client.load_collection(args.collection)
        except Exception:
            pass

    collection_stats = {
        "row_count": None,
    }
    if not args.skip_post_actions:
        try:
            collection_stats["row_count"] = client.get_collection_stats(args.collection).get("row_count")
        except Exception:
            pass

    report = {
        "status": "ok",
        "collection": args.collection,
        "uri": args.uri,
        "library_dir": str(LIBRARY_DIR),
        "file_count": len({item.source_path for item in records}),
        "chunk_count": len(records),
        "inserted": stats["inserted"],
        "batches": stats["batches"],
        "collection_stats": collection_stats,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
    }
    report_path = Path(args.report_dir).resolve() / f"milvus_batch_index_report_{time.strftime('%Y%m%d_%H%M%S')}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({**report, "report_path": str(report_path)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
