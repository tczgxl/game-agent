# Karpathy LLM KB Upgrade Digest v2

- url: https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f
- source_kind: github
- trust_level: high
- quality_score: 82
- last_verified: 2026-05-01 00:57:34
- saved_at: 2026-05-01 00:57:34
- source: conversation_note
- category: 工科 / AI与数据工程

# Karpathy LLM KB Upgrade Digest v2

## Included Sources

- Karpathy gist (canonical): https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f
- Lightnote deep dive: https://blog.lightnote.com.cn/karpathy-llm-knowledge-base-deep-dive/

## Implementation-Safe Principles (for this repo)

1. Markdown-first canonical memory: keep knowledge editable, inspectable, and versionable.
2. Pipeline split: ingest / normalize / structure / retrieve / maintain should be independent stages.
3. Continuous maintenance loop: dedupe, stale-check, graph-link repair, summary refresh.
4. Retrieval should be hybrid: lexical + semantic + structure-path (folder/topic/links).
5. Every answer should carry source provenance and confidence hints.

## Immediate Repo Actions

- Keep our Bili upgrade reports as recurring quality checkpoints.
- Add trust-level metadata for each note source (course/blog/official/docs/code).
- Add a health scan job to flag weak notes (too short, no source URL, low keyword density).
