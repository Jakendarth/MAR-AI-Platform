"""Search the evidence collections used by the MAR(AI) demo."""

from collections import defaultdict
from pathlib import Path

import chromadb
import numpy as np
import ollama


NARRATIONS = "narrations_qwen3_4096"
FIGURE_CAPTIONS = "figure_captions_qwen3_4096"
EVIDENCE_COLLECTIONS = (FIGURE_CAPTIONS, NARRATIONS, "testimonials_timed", "pdf_documents")


def open_evidence_index():
    """Open the existing SafeProcess corpus without indexing or modifying records."""
    path = Path(__file__).resolve().parents[2] / "assets/conf"
    if not (path / "chroma.sqlite3").is_file():
        raise FileNotFoundError(f"Evidence index missing at {path}")
    client = chromadb.PersistentClient(path=str(path))
    available = {collection.name for collection in client.list_collections()}
    collections = {
        name: client.get_collection(name, embedding_function=None)
        for name in EVIDENCE_COLLECTIONS if name in available
    }
    if not any(collection.count() for collection in collections.values()):
        raise ValueError(f"No indexed evidence in {path}")
    return collections


def embed_query(text):
    vectors = ollama.embed(model="qwen3-embedding", input=[text])["embeddings"]
    if np.shape(vectors) != (1, 4096) or not np.isfinite(vectors).all():
        raise ValueError("Expected one finite 4096-dimensional query embedding")
    return vectors[0]


def diverse_selection(candidates, K=5, beta=0.5):
    """Maximize weighted relevance plus a reward for each represented collection."""

    if K < 0:
        raise ValueError("K must be non-negative")

    if not 0 <= beta <= 1:
        raise ValueError("beta must be between 0 and 1")

    groups = defaultdict(list)

    for item in candidates:
        groups[item["collection"]].append(item)

    for name in groups:
        groups[name].sort(
            key=lambda x: (
                -x["similarity"],
                str(x["document_id"])
            )
        )

    # dp[n] = (objective value, selected evidence)
    dp = {0: (0.0, [])}

    for name in sorted(groups):

        items = groups[name][:K]

        cumulative = np.concatenate([
            [0.0],
            np.cumsum([x["similarity"] for x in items])
        ])

        new_dp = {}

        for n, (score, selected) in dp.items():

            for m in range(min(K - n, len(items)) + 1):

                diversity_reward = int(m > 0)

                objective = (
                    score
                    + (1 - beta) * diversity_reward
                    + beta * cumulative[m]
                )

                total = n + m

                if (
                    total not in new_dp
                    or objective > new_dp[total][0]
                ):
                    new_dp[total] = (
                        objective,
                        selected + items[:m]
                    )

        dp = new_dp

    # Select optimal solution among all cardinalities <= K
    best = max(
        dp.values(),
        key=lambda x: x[0]
    )

    return best[1]

def retrieve_candidates(embedding, collections, tau, limit, where=None):
    candidates = []
    for name, collection in collections.items():
        count = collection.count()
        if count == 0:
            continue
        results = collection.query(
            query_embeddings=[embedding],
            n_results=min(limit, count),
            where=where,
            include=["documents", "metadatas", "distances"],
        )
        space = collection.configuration["hnsw"]["space"]
        if space not in {"cosine", "l2"}:
            raise ValueError(f"Unsupported distance metric: {space}")
        # Ollama vectors are unit-normalized. Chroma l2 is squared distance.
        distance_scale = 2 if space == "l2" else 1
        for doc_id, text, metadata, distance in zip(
            results["ids"][0], results["documents"][0],
            results["metadatas"][0], results["distances"][0],
        ):
            similarity = 1.0 - float(distance) / distance_scale
            if similarity >= tau:
                candidates.append({
                    "collection": name,
                    "document_id": doc_id,
                    "text": text,
                    "metadata": metadata or {},
                    "similarity": similarity,
                })
    return candidates


def regulatory_search_instruction(metadata):
    scenario = metadata.get("traffic_scenario")
    role_pairs = [
        (metadata.get(f"{key.removesuffix('_traffic_role')}_encounter_role"), value)
        for key, value in metadata.items() if key.endswith("_traffic_role")
    ]
    if not scenario or not role_pairs:
        return None
    roles = ", ".join(sorted({
        role.replace("_", "-") for _, role in role_pairs
    }))
    assignments = " ".join(sorted(
        f"The {encounter.replace('_', '-')} vessel is {role.replace('_', '-')}."
        for encounter, role in role_pairs if encounter
    ))
    encounter, separator, modifiers = scenario.partition(" with ")
    setting = f"{encounter} encounter on {modifiers}" if separator else f"{scenario} encounter"
    return (
        f"Find regulations for an {setting}. {assignments} "
        f"Retrieve COLREG provisions on {encounter} and action by {roles.replace(', ', ' and ')} vessels."
    )


def retrieve_evidence(query, K=5, tau=0.5, beta=1.0, candidates_per_collection=20,
                      role_guided_regulations=False, *, collections=None):
    """Pool direct and optional role-guided hits, deduplicate, then select diverse evidence."""
    if collections is None:
        collections = open_evidence_index()
    candidates = retrieve_candidates(
        embed_query(query), collections, tau, candidates_per_collection
    )
    if role_guided_regulations and "pdf_documents" in collections:
        replay = max(
            (item for item in candidates if item["collection"] == NARRATIONS
             and item["metadata"].get("traffic_scenario")),
            key=lambda item: item["similarity"],
            default=None,
        )
        instruction = regulatory_search_instruction(replay["metadata"]) if replay else None
        if instruction:
            regulatory_embedding = embed_query(f"Instruct: {instruction}\nQuery: {query}")
            candidates.extend(retrieve_candidates(
                regulatory_embedding, {"pdf_documents": collections["pdf_documents"]},
                tau, candidates_per_collection,
                where={"source": "COLREG-Consolidated-2018.pdf"},
            ))

    best_by_id = {}
    for item in candidates:
        key = (item["collection"], item["document_id"])
        if key not in best_by_id or item["similarity"] > best_by_id[key]["similarity"]:
            best_by_id[key] = item

    selected = diverse_selection(best_by_id.values(), K=K, beta=beta)
    return sorted(selected, key=lambda item: item["similarity"], reverse=True)


def retrieve_project_evidence(query, collections=None):
    """Search the demo corpus using the grounded chat settings."""
    return retrieve_evidence(query, K=10, tau=0.57, beta=0.4,
                             role_guided_regulations=True, collections=collections)
