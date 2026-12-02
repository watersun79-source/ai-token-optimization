import hashlib
import json
import os
import re
import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestSharedMemoryAudit(unittest.TestCase):
    def test_hot_budget_and_tone(self):
        hot_path = ROOT / "HOT.md"
        self.assertTrue(hot_path.exists(), "HOT.md missing")
        raw = hot_path.read_bytes()
        self.assertLessEqual(len(raw), 2048, f"HOT.md exceeded 2048B: {len(raw)}B")
        first_line = raw.decode("utf-8").splitlines()[0]
        self.assertTrue(first_line.startswith("USER TONE:"), "HOT.md missing USER TONE header")

    def test_manifest_sha256_integrity(self):
        manifest_path = ROOT / "MANIFEST.json"
        self.assertTrue(manifest_path.exists(), "MANIFEST.json missing")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = manifest.get("files", {})
        self.assertGreaterEqual(len(files), 5)
        verified = 0
        for fname, info in files.items():
            p = ROOT / fname
            if not p.exists():
                continue
            actual = hashlib.sha256(p.read_bytes()).hexdigest()
            self.assertEqual(actual, info.get("sha256"), f"SHA-256 mismatch for {fname}")
            verified += 1
        self.assertGreaterEqual(verified, 5)

    def test_warm_fts5_bm25_index(self):
        warm_path = ROOT / "WARM.md"
        self.assertTrue(warm_path.exists(), "WARM.md missing")
        warm_lines = [
            ln for ln in warm_path.read_text(encoding="utf-8").splitlines()
            if re.match(r"^[A-Z]-\d{4}\|", ln)
        ]
        self.assertGreater(len(warm_lines), 10)
        db = sqlite3.connect(":memory:")
        db.execute(
            "CREATE VIRTUAL TABLE docs USING fts5("
            "id UNINDEXED, body, tokenize='porter unicode61 remove_diacritics 2')"
        )
        rows = [(ln.split("|")[0], ln.split("|")[3]) for ln in warm_lines if ln.count("|") >= 4]
        db.executemany("INSERT INTO docs(id, body) VALUES (?, ?)", rows)
        hits = db.execute(
            "SELECT id, round(bm25(docs), 3) FROM docs WHERE docs MATCH '\"공용\" OR \"최적화\"' ORDER BY bm25(docs) LIMIT 5"
        ).fetchall()
        self.assertGreaterEqual(len(hits), 1)
        print(f"[audit] cores={os.cpu_count()} warm={len(warm_lines)} hits={len(hits)}")


if __name__ == "__main__":
    unittest.main()
