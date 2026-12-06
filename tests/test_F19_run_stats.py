# tests/test_F19_run_stats.py
# CORE_FEATURE: F19
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: run_stats persistence from token metadata + cascade on delete
"""tokens_captured_from_ollama_metadata + run_stats_persisted + run_stats_cascade_on_delete:
AskResult token metadata flows into run_stats; deleting the run removes the stats row
with it (FR-32)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/run_stats.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import documents as documents_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from database.queries import stats as stats_queries  # noqa: E402
from services.ai.clients import AskResult, MockClient  # noqa: E402

# 1) the AskResult contract carries Ollama token metadata (FR-30)
mock_result = MockClient().ask_json("sys", "user", 64, 0.5)
assert isinstance(mock_result, AskResult)
assert mock_result.tokens_generated > 0 and mock_result.tokens_per_sec > 0

doc_id = documents_queries.documents_insert("stats.txt", ".txt", 3, "sha_stats1", "/tmp/s.txt", "en")
run_id = runs_queries.runs_insert(doc_id, "lfm3:1.7b", [], ["mcq"], 1, "auto", 5)

# 2) persistence: upsert -> read -> overwrite
stats_queries.stats_upsert(run_id, tokens_generated=1234, tokens_per_sec_avg=42.5,
                           duration_seconds=30, questions_generated=4, questions_skipped=1)
row = stats_queries.stats_get_by_run(run_id)
assert row is not None, "run_stats row missing after upsert"
assert row["tokens_generated"] == 1234 and row["questions_skipped"] == 1
stats_queries.stats_upsert(run_id, 2000, 50.0, 60, 5, 0)
row = stats_queries.stats_get_by_run(run_id)
assert row["tokens_generated"] == 2000, "the upsert must overwrite"

# 3) historical listing includes the run for the Stats tab
listing = stats_queries.stats_list()
assert listing["total"] >= 1 and listing["items"][0]["model"] == "lfm3:1.7b"

# 4) cascade: deleting the run removes its stats row too (FR-32)
assert runs_queries.runs_delete(run_id)
assert stats_queries.stats_get_by_run(run_id) is None, "run_stats must cascade with the run"

# 5) the OllamaClient metadata math: eval_count/eval_duration -> tokens_per_sec (FR-30)
from services.ai.clients import metadata_to_stats  # noqa: E402

tokens, per_sec = metadata_to_stats(512, 2_000_000_000)   # 512 tokens in 2.0 s -> 256 tok/s
assert tokens == 512 and per_sec == 256.0, f"metadata math wrong: {tokens}, {per_sec}"
tokens, per_sec = metadata_to_stats(0, 1_000_000_000)
assert tokens == 0 and per_sec == 0.0, "zero-token metadata must not divide by zero"
tokens, per_sec = metadata_to_stats(100, 0)
assert per_sec == 0.0, "missing duration must yield 0.0, never a crash"
print("PASS tokens_captured_from_ollama_metadata / run_stats_persisted / run_stats_cascade_on_delete")
