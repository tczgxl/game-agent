# Karpathy LLM Knowledge Base Upgrade Digest

- url: https://blog.lightnote.com.cn/karpathy-llm-knowledge-base-deep-dive/
- source_kind: webpage_import
- trust_level: medium
- quality_score: 85
- last_verified: 2026-05-01 00:54:50
- saved_at: 2026-05-01 00:54:50
- source: webpage_import
- category: 工科 / AI与数据工程

# Karpathy LLM Knowledge Base - Upgrade Notes

## Sources

- 放弃 RAG：Karpathy 的 LLM 知识库架构深度拆解与范式转移
  - https://blog.lightnote.com.cn/karpathy-llm-knowledge-base-deep-dive/

## High-Value Takeaways For Our Knowledge Base

1. Keep knowledge in editable plain-text source-of-truth (Markdown-first), avoid opaque storage.
2. Separate ingestion, indexing, retrieval, and maintenance into explicit pipeline stages with logs.
3. Add continuous maintenance tasks: stale-link checks, duplicate merge, summary refresh, and quality scoring.
4. Prefer structure-aware retrieval (section / topic / graph relation) over only embedding similarity.
5. Preserve citations and provenance for every generated answer to reduce hallucination risk.
6. Track knowledge evolution over time (diff + metadata), so model context can use latest stable state.

## Concrete Next Steps In This Repo

- Add periodic maintenance job for library health (broken links, duplicates, outdated notes).
- Introduce node-level metadata schema: source, trust level, last verified, related topics.
- Extend retrieval path to blend keyword, structure path, and semantic similarity.
- Build report snapshots so each upgrade run has measurable quality delta.
