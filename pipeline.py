from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any, Iterable

import config
import db


class Extractor:

    @staticmethod
    def extract_pdf(path: str) -> list[tuple[str, int]]:
        import fitz
        pages: list[tuple[str, int]] = []
        with fitz.open(path) as doc:
            for i, page in enumerate(doc, start=1):
                txt = page.get_text("text") or ""
                pages.append((txt, i))
        return pages

    @staticmethod
    def extract_docx(path: str) -> list[tuple[str, int]]:
        import docx
        d = docx.Document(path)
        full = "\n".join(p.text for p in d.paragraphs if p.text.strip())
        return [(full, 1)] if full.strip() else []

    @staticmethod
    def extract_txt(path: str) -> list[tuple[str, int]]:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            txt = f.read()
        return [(txt, 1)] if txt.strip() else []

    @classmethod
    def extract(cls, path: str, ext: str) -> list[tuple[str, int]]:
        ext = ext.lower()
        if ext == ".pdf":
            return cls.extract_pdf(path)
        if ext == ".docx":
            return cls.extract_docx(path)
        if ext in (".txt", ".md"):
            return cls.extract_txt(path)
        raise ValueError(f"Unsupported extension: {ext}")


class Chunker:

    _SENT_SPLIT = re.compile(r"(?<=[.!?\u061f\u3002\n])\s+")

    @classmethod
    def _split_sentences(cls, text: str) -> list[str]:
        paras = [p.strip() for p in text.split("\n\n") if p.strip()]
        out: list[str] = []
        for p in paras:
            for s in cls._SENT_SPLIT.split(p):
                s = s.strip()
                while len(s) > config.CHUNK_SIZE:
                    cut = s.rfind(" ", 0, config.CHUNK_SIZE)
                    if cut < config.CHUNK_SIZE // 2:
                        cut = config.CHUNK_SIZE
                    out.append(s[:cut].strip())
                    s = s[cut:].strip()
                if s:
                    out.append(s)
        return out

    @classmethod
    def split_pages(
        cls, pages: list[tuple[str, int]]
    ) -> list[dict[str, Any]]:
        chunks: list[dict[str, Any]] = []
        current = ""
        current_page: int | None = None
        idx = 0

        def flush():
            nonlocal current, current_page, idx
            text = current.strip()
            if len(text) >= config.MIN_CHUNK_LEN:
                chunk_id = str(uuid.uuid5(
                    uuid.NAMESPACE_DNS, f"{current_page}:{idx}:{text[:40]}"
                ))
                chunks.append({
                    "id": chunk_id,
                    "text": text,
                    "page": current_page,
                    "index": idx,
                })
                idx += 1
            current = ""

        for text, page_num in pages:
            if not text or not text.strip():
                continue
            if current_page is None:
                current_page = page_num
            for sent in cls._split_sentences(text):
                if len(current) + len(sent) + 1 > config.CHUNK_SIZE and current:
                    prev = current.strip()
                    flush()
                    current = (prev[-config.CHUNK_OVERLAP:] + " ") \
                        if len(prev) > config.CHUNK_OVERLAP else ""
                    current_page = page_num
                if not current:
                    current_page = page_num
                current += (sent + " ") if current else (sent + " ")
        flush()
        return chunks


class Embedder:

    def __init__(self, model_path: str):
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(model_path, device="cpu")
        import torch
        torch.set_num_threads(config.CPU_THREADS)

    def encode_passages(self, texts: list[str]) -> list[list[float]]:
        prefixed = [config.PASSAGE_PREFIX + t for t in texts]
        vecs = self.model.encode(
            prefixed,
            batch_size=config.EMBED_BATCH,
            show_progress_bar=False,
            convert_to_numpy=True,
            normalize_embeddings=False,
        )
        return [v.tolist() for v in vecs]

    def encode_query(self, text: str) -> list[float]:
        prefixed = [config.QUERY_PREFIX + text]
        vec = self.model.encode(
            prefixed, show_progress_bar=False, convert_to_numpy=True
        )
        return vec[0].tolist()


class VectorStore:

    def __init__(self, path: str, collection: str, dim: int):
        from qdrant_client import QdrantClient
        from qdrant_client import models
        self._models = models
        self.client = QdrantClient(path=path)
        self.collection = collection
        self.dim = dim
        self._ensure_collection()

    def _ensure_collection(self) -> None:
        from qdrant_client import models
        cols = self.client.get_collections().collections
        if not any(c.name == self.collection for c in cols):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=models.VectorParams(
                    size=self.dim, distance=models.Distance.COSINE
                ),
            )
            self.client.create_payload_index(
                collection_name=self.collection,
                field_name="doc_id",
                field_schema=models.PayloadSchemaType.KEYWORD,
            )

    def upsert(self, points: list[dict]) -> None:
        from qdrant_client import models
        batch = [
            models.PointStruct(
                id=p["id"], vector=p["vector"], payload=p["payload"]
            ) for p in points
        ]
        self.client.upsert(collection_name=self.collection, points=batch)

    def search(self, query_vec: list[float], doc_id: str,
               top_k: int = None) -> list[dict]:
        from qdrant_client import models
        if top_k is None:
            top_k = config.TOP_K_SEARCH
        res = self.client.query_points(
            collection_name=self.collection,
            query=query_vec,
            query_filter=models.Filter(
                must=[models.FieldCondition(
                    key="doc_id",
                    match=models.MatchValue(value=doc_id),
                )]
            ),
            limit=top_k,
            with_payload=True,
        )
        return [{"id": h.id, "score": h.score, "payload": h.payload}
                for h in res.points]

    def delete_by_doc(self, doc_id: str) -> None:
        from qdrant_client import models
        self.client.delete(
            collection_name=self.collection,
            points_selector=models.Filter(
                must=[models.FieldCondition(
                    key="doc_id",
                    match=models.MatchValue(value=doc_id),
                )]
            ),
        )


class LLM:

    def __init__(self, model_path: str):
        from llama_cpp import Llama
        self.llm = Llama(
            model_path=model_path,
            n_gpu_layers=config.LLM_N_GPU_LAYERS,
            n_ctx=config.LLM_N_CTX,
            n_threads=config.CPU_THREADS,
            n_batch=config.LLM_N_BATCH,
            verbose=False,
        )

    def ask_json(self, system_prompt: str, user_prompt: str,
                 max_tokens: int = None,
                 temperature: float = None) -> str | None:
        mt = max_tokens or config.LLM_MAX_TOKENS
        tp = temperature if temperature is not None else config.LLM_TEMP
        msgs = [
            {"role": "system", "content": system_prompt},
            {"role": "user",   "content": user_prompt},
        ]
        for extra in ({"response_format": {"type": "json_object"}}, {}):
            try:
                resp = self.llm.create_chat_completion(
                    messages=msgs, max_tokens=mt, temperature=tp, **extra
                )
                return resp["choices"][0]["message"]["content"]
            except ValueError:
                return None
            except Exception:
                continue
        return None


ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F]")
TATWEEL = "\u0640"


def detect_language(text: str) -> str:
    sample = text[:5000]
    arabic = len(ARABIC_RE.findall(sample))
    return "ar" if arabic > 10 else "en"


def normalize_text(text: str) -> str:
    import unicodedata
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = text.replace(TATWEEL, "")
    text = re.sub(r"[\u200B-\u200F\u202A-\u202E]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.lower()


def evidence_in_chunk(evidence: str, chunk_text: str) -> bool:
    if not evidence or not chunk_text:
        return False
    return normalize_text(evidence) in normalize_text(chunk_text)


def run_ingest(job_id: str, embedder: Embedder,
               vector_store: VectorStore) -> None:
    job = db.get_job(job_id)
    if job is None:
        return
    if db.job_cancelled(job_id):
        return

    db.update_job(job_id, status="running", stage="starting")
    doc = db.get_document(job["document_id"])
    if doc is None:
        db.update_job(job_id, status="failed", error="document not found",
                      finished_at=db.now())
        return

    db.update_job(job_id, stage="extracting", progress=0)
    db.update_document(doc["id"], status="processing")
    try:
        pages = Extractor.extract(doc["stored_path"], doc["ext"])
    except Exception as e:
        _fail(job_id, doc["id"], f"Extraction failed: {e}")
        return

    full_text = " ".join(t for t, _ in pages)
    if len(full_text.strip()) < config.MIN_EXTRACT_LEN:
        _fail(job_id, doc["id"], "No extractable text (scanned file?)")
        return

    db.update_job(job_id, stage="extracted", progress=10,
                  total_units=len(pages))
    db.update_document(doc["id"], pages=len(pages),
                       language=detect_language(full_text))

    db.update_job(job_id, stage="chunking", progress=12)
    chunks = Chunker.split_pages(pages)
    if not chunks:
        _fail(job_id, doc["id"], "No valid chunks produced")
        return
    db.update_job(job_id, stage="chunked", progress=15,
                  total_units=len(chunks))

    db.update_job(job_id, stage="embedding", progress=15)
    n = len(chunks)
    total_done = 0
    for i in range(0, n, config.EMBED_BATCH):
        if db.job_cancelled(job_id):
            db.update_job(job_id, stage="cancelled", finished_at=db.now())
            return
        batch = chunks[i:i + config.EMBED_BATCH]
        texts = [c["text"] for c in batch]
        vecs = embedder.encode_passages(texts)
        points = [{
            "id": c["id"],
            "vector": vecs[j],
            "payload": {
                "doc_id": doc["id"],
                "chunk_index": c["index"],
                "page": c["page"],
                "text": c["text"],
            },
        } for j, c in enumerate(batch)]
        vector_store.upsert(points)
        total_done += len(batch)
        pct = 15 + int(75 * total_done / n)
        db.update_job(job_id, progress=pct, done_units=total_done)

    db.update_job(job_id, stage="finalizing", progress=95)
    db.update_document(doc["id"], status="ready", chunk_count=n)
    db.update_job(job_id, status="done", stage="done", progress=100,
                  done_units=n, total_units=n, finished_at=db.now())


def _fail(job_id: str, doc_id: str, error: str) -> None:
    db.update_job(job_id, status="failed", error=error,
                  stage="failed", finished_at=db.now())
    db.update_document(doc_id, status="failed", error=error)


def run_generate(job_id: str, embedder: Embedder,
                  vector_store: VectorStore, llm: LLM) -> None:
    job = db.get_job(job_id)
    if job is None:
        return
    if db.job_cancelled(job_id):
        return

    run = db.get_run(job["run_id"]) if job["run_id"] else None
    if run is None:
        db.update_job(job_id, status="failed",
                      error="run not found", finished_at=db.now())
        return

    import json as _json
    topics = _json.loads(run["topics"])
    types = _json.loads(run["types"])
    per = run["per_combo"]
    language = run["language"]
    doc_id = run["document_id"]
    doc = db.get_document(doc_id)
    if doc is None or doc["status"] != "ready":
        db.update_job(job_id, status="failed",
                      error="document not ready", finished_at=db.now())
        db.update_run(run["id"], status="failed")
        return

    if language == "auto":
        language = doc["language"] or "en"

    units = []
    for t in topics:
        for ty in types:
            for k in range(per):
                units.append((t, ty, k))
    total = len(units)
    db.update_job(job_id, status="running", stage="generating",
                  progress=0, done_units=0, total_units=total)
    db.update_run(run["id"], status="running")

    done = 0
    skipped = 0

    topic_hits: dict[str, list[dict]] = {}
    for t in topics:
        if db.job_cancelled(job_id):
            break
        qvec = embedder.encode_query(t)
        hits = vector_store.search(qvec, doc_id, config.TOP_K_SEARCH)
        topic_hits[t] = hits if hits else []

    for i, (topic, qtype, k) in enumerate(units):
        if db.job_cancelled(job_id):
            break

        hits = topic_hits.get(topic, [])
        if not hits:
            skipped += 1
            done += 1
            _update_progress(job_id, run["id"], done, skipped, total)
            continue

        hit = hits[k % len(hits)]
        chunk_text = hit["payload"].get("text", "")[:config.LLM_CONTEXT_CHARS]
        chunk_id = hit["payload"].get("chunk_index", "")
        page = hit["payload"].get("page", 0)

        result = None
        for attempt in range(config.LLM_RETRY + 1):
            sys_prompt = _build_system_prompt(language)
            user_prompt = _build_user_prompt(topic, qtype, chunk_text, language)
            raw = llm.ask_json(
                sys_prompt, user_prompt,
                max_tokens=config.LLM_MAX_TOKENS_BY_TYPE.get(
                    qtype, config.LLM_MAX_TOKENS),
                temperature=config.LLM_TEMP if attempt == 0 else 0.7,
            )
            result = _parse_json(raw)
            if result is not None:
                break
        if result is None:
            skipped += 1
            done += 1
            _update_progress(job_id, run["id"], done, skipped, total)
            continue

        evidence = result.get("evidence", "") or ""
        grounded = 1 if evidence_in_chunk(evidence, chunk_text) else 0

        options = None
        answer = ""
        if qtype == "mcq":
            opts = result.get("options", [])
            if not isinstance(opts, list) or len(opts) < 2:
                skipped += 1
                done += 1
                _update_progress(job_id, run["id"], done, skipped, total)
                continue
            while len(opts) < 4:
                opts.append("")
            options = opts[:4]
            answer = (result.get("answer", "") or "").strip().upper()
            if answer not in ("A", "B", "C", "D"):
                try:
                    answer = "ABCD"[int(answer) - 1]
                except (ValueError, IndexError):
                    answer = "A"
        elif qtype == "true_false":
            ans = result.get("answer")
            if isinstance(ans, bool):
                answer = "true" if ans else "false"
            else:
                answer = str(ans).strip().lower()
                if answer not in ("true", "false"):
                    skipped += 1
                    done += 1
                    _update_progress(job_id, run["id"], done, skipped, total)
                    continue
        elif qtype == "fill_blank":
            answer = str(result.get("answer", "")).strip()
        else:
            answer = str(result.get("answer", "")).strip()

        question_text = (result.get("question", "") or "").strip()
        if not question_text:
            skipped += 1
            done += 1
            _update_progress(job_id, run["id"], done, skipped, total)
            continue

        db.insert_question(
            run_id=run["id"], topic=topic, qtype=qtype,
            question=question_text, options=options, answer=answer,
            evidence=evidence, grounded=grounded,
            source_chunk_id=str(chunk_id), source_page=page,
        )
        done += 1
        _update_progress(job_id, run["id"], done, skipped, total)

    final_status = "cancelled" if db.job_cancelled(job_id) else "done"
    db.update_run(run["id"], status=final_status,
                  done=done - skipped, skipped=skipped)
    db.update_job(job_id, status=final_status, stage="done",
                  progress=100, done_units=done, total_units=total,
                  finished_at=db.now())


def _update_progress(job_id: str, run_id: str, done: int,
                     skipped: int, total: int) -> None:
    pct = int(100 * done / total) if total else 100
    db.update_job(job_id, progress=pct, done_units=done)
    db.update_run(run_id, done=done - skipped, skipped=skipped)


def _build_system_prompt(language: str) -> str:
    lang_name = "Arabic" if language == "ar" else "English"
    return (
        f"You write exam questions ONLY from the given CONTEXT. "
        f"Reply with a single JSON object only - no prose, no markdown. "
        f"The 'evidence' field MUST be ONE short sentence (under 200 characters) copied verbatim from the CONTEXT. "
        f"Write the question, options, and answer in {lang_name}. "
        f"Use exactly the JSON schema requested for the given TYPE."
    )


def _build_user_prompt(topic: str, qtype: str, chunk_text: str,
                       language: str) -> str:
    schema = _schema_for(qtype)
    return (
        f"TOPIC: {topic}\n"
        f"TYPE: {qtype}\n"
        f"LANGUAGE: {language}\n"
        f"CONTEXT:\n{chunk_text}\n\n"
        f"Reply with JSON matching this schema:\n{schema}\n"
    )


def _schema_for(qtype: str) -> str:
    if qtype == "mcq":
        return ('{"question": str, "options": [str,str,str,str], '
                '"answer": "A"|"B"|"C"|"D", "evidence": str}')
    if qtype == "true_false":
        return '{"question": str, "answer": true|false, "evidence": str}'
    if qtype == "short_answer":
        return '{"question": str, "answer": str, "evidence": str}'
    if qtype == "essay":
        return ('{"question": str, "answer": str (model answer key points), '
                '"evidence": str}')
    if qtype == "fill_blank":
        return ('{"question": str (contains "____"), "answer": str, '
                '"evidence": str}')
    return "{}"


def _parse_json(raw: str | None) -> dict | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{[\s\S]*\}", raw)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    return None


def run_delete(doc_id: str, vector_store: VectorStore) -> None:
    import shutil
    db.update_document(doc_id, status="deleting")
    try:
        vector_store.delete_by_doc(doc_id)
    except Exception:
        pass
    doc = db.get_document(doc_id)
    if doc:
        up_dir = config.UPLOADS_DIR / doc_id
        if up_dir.exists():
            shutil.rmtree(up_dir, ignore_errors=True)
    db.delete_document_row(doc_id)
