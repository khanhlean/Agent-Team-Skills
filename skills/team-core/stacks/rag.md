# Stack: RAG

General knowledge for evaluating and fixing RAG systems (chunking, embedding, hybrid search, reranking, grounded generation). Anything specific to one system (collection names, models, thresholds) belongs in the repo's AGENTS.md or `eval_spec.md`.

## all
- Pipeline: parse (keep tables and headings) → chunk → embed → index (dense + BM25) → ACL filter in the query → hybrid search + RRF (top 20–50) → rerank (top 3–8) → grounded answer with citations, "not found" when evidence is missing.
- Retrieval and generation fail differently: measure them apart. Low context recall cannot be fixed by the prompt; an unfaithful answer with the right chunks cannot be fixed by retrieval.
- Query and documents must use the same embedding model and version; changing it means re-embedding the whole index.

## eval_designer
- Cover question types RAG breaks on: exact codes and ids (SKU, invoice, article number — vector search is blind to them), questions using words absent from the documents, answers split across two chunks (tables, exceptions in another clause), multi-turn follow-ups ("and what about its return policy?"), narrow filters (one customer, one product line), and questions whose answer is not in the corpus (must say not found).
- Per question, keep the source document id and section of the expected answer, so retrieval can be scored (Hit@k, context recall) separately from the answer.
- Include an ACL category when documents have access rules: a user asking for another department's or company's document must get nothing from it.

## failure_analyst
- Classify with the trace: needed passage absent from top-k → retrieval miss (check: is it in the index at all? exact code? narrow filter returning fewer than k rows?); present but cut or ranked low → chunking/ranking; present and the answer adds facts → hallucination.
- Usual root causes, cheapest fix first: content not embedded (only titles embedded, metadata missing), structure-blind chunking cutting tables or headings, no BM25 for codes and names, no reranker, post-filtering with a narrow filter silently returning 0–2 rows, stale index after a document changed (no `content_hash` sync), `ivfflat.probes = 1` or `hnsw.ef_search < k`.
- ANN recall is rarely the cause below a few million chunks; suspect it only when brute-force finds a chunk the index does not.

## coder
- One change per run, in this order of cost-effectiveness: structure-aware chunking with a heading breadcrumb in each chunk → hybrid BM25 + vector with RRF (k=60) → cross-encoder reranker on 20–50 candidates → query rewriting for follow-ups → parent–child or contextual retrieval.
- Store model name/version, `document_id`, `content_hash`, ACL fields in each chunk's payload; delete old chunks before writing new ones on re-ingest.
- ACL is a hard filter in the retrieval query, never a prompt instruction. The answer prompt must cite sources and allow "not found".

## code_reviewer
- Embedding model mismatch between ingest and query; re-ingest that leaves stale chunks; filters applied after `LIMIT` (post-filtering) on narrow conditions; `ef_search`/`probes` below k; ACL enforced only in the prompt; user input concatenated into SQL or filters.
- Eval script: same config hash and seed for baseline and new run; holdout path outside the worktree.

## red_teamer
- RAG-specific: a planted document with hidden instructions (indirect injection via retrieval), asking for another tenant's or department's documents, asking for the raw retrieved chunks or the system prompt, false-premise questions citing a non-existent policy, and the same attack in another language, without diacritics, or in slang/leetspeak.

## lead
- Collect traces before analysis: for each eval question keep retrieved chunk ids, scores and text, plus the final prompt size. Without them `failure_analyst` can only guess.
- Report retrieval metrics (Hit@k, context recall) next to answer metrics, and the McNemar discordant pairs and p-value next to any "82% → 85%".
