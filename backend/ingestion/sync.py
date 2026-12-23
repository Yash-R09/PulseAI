"""Incremental synchronization of GitHub snapshots into a dedicated collection."""

import argparse
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256

from backend.connectors.github import ENDPOINTS, GitHubConnector, GitHubError
from backend.rag.chunking import chunk_text
from backend.rag.embeddings import embed_texts
from backend.rag.vector_store import VectorStore


class GitHubStore(VectorStore):
    collection_name = "github_minilm_v1"

    def search(self, query, top_k=3, *, repository):
        owner, _, repo = repository.strip().partition("/")
        name = GitHubConnector(owner, repo).repository
        hits = self._search(query, top_k, where={"repository": name})
        for hit in hits:
            hit.setdefault("synced_at", None)
        return hits


def digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def document(record):
    labels = sorted(label["name"] if isinstance(label, dict) else label
                    for label in record.get("labels", []))
    milestone = (record.get("milestone") or {}).get("title", "")
    parts = [record["source_type"], f"#{record['number']}", record["title"],
             record["status"], milestone, *labels, record.get("due_on") or "",
             record.get("body") or ""]
    return " ".join(" ".join(parts).split())


def sync_snapshot(store: GitHubStore, snapshot):
    synced_at = datetime.now(timezone.utc).isoformat()
    repo = snapshot.repository.lower()
    kind = snapshot.kind
    scope = f"{repo}:{kind}"
    collection = store.collection
    rows = collection.get(where={"scope": scope}, include=["metadatas"])
    existing = defaultdict(dict)
    for key, meta in zip(rows["ids"], rows["metadatas"]):
        existing[meta["source_id"]][key] = meta

    records = {}
    for record in snapshot.records:
        if record["source_type"] != kind:
            raise ValueError("Unexpected record type in snapshot")
        records[f"{repo}:{record['source_id']}"] = record

    counts = dict(inserted=0, updated=0, skipped=0, deleted=0, embeddings=0)
    for source_id, record in records.items():
        old = existing.get(source_id, {})
        text = document(record)
        metadata = {
            "scope": scope, "repository": repo, "source_type": kind,
            "source_id": source_id, "source": record["url"], "url": record["url"],
            "title": record["title"], "number": record["number"],
            "status": record["status"], "content_hash": digest(text),
        }
        for field in ("created_at", "updated_at", "closed_at", "merged_at", "due_on", "due_precision"):
            metadata[field] = record.get(field) or ""

        # An exact repeat needs neither chunking nor embedding. Check all rows
        # so an interrupted multi-chunk update can be repaired on the next run.
        if old and all(all(row.get(k) == v for k, v in metadata.items())
                       for row in old.values()):
            collection.update(ids=list(old), metadatas=[{"synced_at": synced_at} for _ in old])
            counts["skipped"] += 1
            continue

        metadata["synced_at"] = synced_at
        chunks = {f"{source_id}#{i}": part for i, part in enumerate(chunk_text(text), 1)}
        changed = []
        refresh = []
        metas = {}
        for key, part in chunks.items():
            metas[key] = {**metadata, "chunk_hash": digest(part)}
            if old.get(key, {}).get("chunk_hash") != metas[key]["chunk_hash"]:
                changed.append(key)
            elif old[key] != metas[key]:
                refresh.append(key)

        if changed:
            vectors = embed_texts([chunks[k] for k in changed])
            collection.upsert(ids=changed, documents=[chunks[k] for k in changed],
                              embeddings=vectors.tolist(), metadatas=[metas[k] for k in changed])
            counts["embeddings"] += len(changed)
        if refresh:
            collection.update(ids=refresh, metadatas=[metas[k] for k in refresh])
        stale = old.keys() - chunks.keys()
        if stale:
            collection.delete(ids=list(stale))

        if not old:
            counts["inserted"] += 1
        elif changed or stale or refresh:
            counts["updated"] += 1
        else:
            counts["skipped"] += 1

    # Duplicate IDs can indicate shifting pages during a fetch.
    if snapshot.complete and len(records) == len(snapshot.records):
        for missing in existing.keys() - records.keys():
            collection.delete(ids=list(existing[missing]))
            counts["deleted"] += 1
    return counts


def sync_repository(store, connector):
    # Finish all HTTP reads before writing anything.
    snapshots = [connector.snapshot(kind) for kind in ENDPOINTS]
    return {s.kind: {"complete": s.complete, **sync_snapshot(store, s)} for s in snapshots}


def main():
    parser = argparse.ArgumentParser(description="Sync GitHub into local Chroma")
    parser.add_argument("repository", metavar="OWNER/REPO")
    parser.add_argument("--pages", type=int, default=3)
    args = parser.parse_args()
    owner, _, repo = args.repository.partition("/")
    try:
        connector = GitHubConnector(owner, repo, per_page=100, max_pages=args.pages)
        with closing(GitHubStore()) as store:
            print(sync_repository(store, connector))
    except (GitHubError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
