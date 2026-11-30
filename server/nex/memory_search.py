"""Rank eligible facts from the lexical index, legacy vectors and the local semantic index."""

import array
import hashlib
import heapq
import math
import re

from .store import normalized, query_terms

VECTOR_DIM = 128
HASH_MODEL = "bilingual-char3-v1"
ELIGIBLE = "f.active=1 AND (f.expires_at IS NULL OR f.expires_at>?)"
FACT_ROWS = """SELECT f.id, f.display_key, f.category, f.content, f.updated, v.model, v.vector, s.model AS semantic_model
               FROM memory_facts f LEFT JOIN memory_vectors v ON v.fact_id=f.id
               LEFT JOIN memory_semantic_vectors s ON s.fact_id=f.id"""


def normalize(values):
    norm = math.sqrt(sum(v * v for v in values))
    return [v / norm for v in values] if norm > 1e-12 else [0.0] * len(values)


def pack_vector(values):
    return array.array('f', normalize(values)).tobytes()


def bilingual_hash_vector(text, dim=VECTOR_DIM):
    vec = [0.0] * dim
    for token in re.findall(r"[a-z0-9]+", normalized(text or "")):
        features = []
        if len(token) >= 2:
            features.append(("w", token, 2.0))
        if len(token) >= 5:
            features.append(("s", token[:5], 1.5))
        padded = f"^{token}$"
        features.extend(("g", padded[i:i + 3], 1.0) for i in range(len(padded) - 2))
        for kind, feature, weight in features:
            digest = hashlib.blake2b(f"{kind}:{feature}".encode(), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "little") % dim
            vec[bucket] += (1 if digest[4] & 1 else -1) * weight
    return normalize(vec)


def lexical_matches(db, query, anchor, count):
    terms = query_terms(query)[:10]
    if not terms:
        return {}
    expr = ' OR '.join(f'"{term}"*' for term in terms)
    rows = db.execute(f"""SELECT f.id FROM memory_facts_fts JOIN memory_facts f ON f.rowid=memory_facts_fts.rowid
                          WHERE memory_facts_fts MATCH ? AND {ELIGIBLE}
                          ORDER BY bm25(memory_facts_fts), f.rowid LIMIT ?""", (expr, anchor, count))
    return {row[0]: 1 / (1 + 0.15 * rank) for rank, row in enumerate(rows)}


def semantic_matches(db, model, query_vec, anchor, count):
    import numpy as np

    needle = np.asarray(query_vec, dtype=np.float32)
    rows = db.execute(f"""SELECT f.id, f.content, s.vector FROM memory_semantic_vectors s JOIN memory_facts f ON f.id=s.fact_id
                          WHERE s.model=? AND {ELIGIBLE} AND length(s.vector)=?""", (model, anchor, needle.nbytes))
    best = {}
    while batch := rows.fetchmany(256):
        matrix = np.frombuffer(b''.join(row['vector'] for row in batch), dtype=np.float32).reshape(len(batch), -1)
        scores = matrix @ needle
        # Repeated imports of the same fact can otherwise occupy the entire nearest-neighbour budget.
        for score, row in zip(scores, batch):
            candidate = (float(score), row["id"])
            content = row["content"]
            if content not in best or candidate > best[content]:
                best[content] = candidate
        best = dict(heapq.nlargest(count, best.items(), key=lambda item: item[1]))
    return {fact: score for score, fact in best.values()}


def top_results(ranked, limit, diversify):
    if not diversify:
        return heapq.nlargest(limit, ranked, key=lambda item: item[0])
    distinct, repeats, seen = [], [], set()
    for item in sorted(ranked, key=lambda item: item[0], reverse=True):
        content = item[1]["content"]
        if content in seen:
            repeats.append(item)
        else:
            distinct.append(item)
            seen.add(content)
            if len(distinct) == limit:
                break
    return (distinct + repeats)[:limit]


def rank_facts(db, query, anchor, limit, legacy, semantic):
    if not query.strip():
        rows = db.execute(f"""SELECT f.display_key AS key, f.category, f.content, f.updated FROM memory_facts f
                              WHERE {ELIGIBLE} ORDER BY f.updated DESC, f.rowid DESC LIMIT ?""", (anchor, limit))
        return [dict(row) for row in rows]
    query_key = normalized(query.strip())
    count = max(24, limit)
    lexical = lexical_matches(db, query, anchor, count)
    exact = db.execute(f"SELECT f.id FROM memory_facts f WHERE f.fact_key=? AND {ELIGIBLE}",
                       (query_key, anchor)).fetchone()
    if exact:
        lexical[exact["id"]] = 1.0
    neural = semantic_matches(db, *semantic, anchor, count) if semantic else {}
    recent = db.execute(f"{FACT_ROWS} WHERE {ELIGIBLE} ORDER BY f.updated DESC, f.rowid DESC LIMIT 600", (anchor,))
    candidates = {row['id']: row for row in recent}
    missing = (lexical.keys() | neural.keys()) - candidates.keys()
    if missing:
        slots = ','.join('?' for _ in missing)
        for row in db.execute(f"{FACT_ROWS} WHERE f.id IN ({slots})", tuple(missing)):
            candidates[row['id']] = row

    model, query_vec = legacy
    hash_vec = query_vec if model == HASH_MODEL else bilingual_hash_vector(query)
    ranked = []
    for i, (key, row) in enumerate(candidates.items()):
        vec = query_vec if row['model'] == model else hash_vec if row['model'] == HASH_MODEL else ()
        similarity = 0.0
        if vec and row['vector'] and len(row['vector']) == len(vec) * 4:
            similarity = max(0.0, sum(a * b for a, b in zip(vec, array.array('f', row['vector']))))
        term_score = lexical.get(key, 0.0)
        freshness = 0.12 / (1 + 0.08 * i)
        score = 0.55 * term_score + 0.45 * similarity + freshness
        if semantic and row['semantic_model'] == semantic[0]:
            cosine = max(0.0, neural.get(key, 0.0))
            score = cosine + 0.04 * term_score + 0.01 * similarity + 0.01 * freshness
        if exact and key == exact["id"]:
            score += 1.0
        if term_score or similarity >= 0.08 or neural.get(key, 0) >= 0.20:
            ranked.append((score, row))
    return [{"key": row['display_key'], "category": row['category'], "content": row['content'], "updated": row['updated']}
            for _, row in top_results(ranked, limit, bool(semantic))]
