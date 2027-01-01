"""Regression tests for persistent vault_vectors.sqlite, FEC parity, multi-shard GGUFs & siglip2 onboarding."""
from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from okv import DEFAULT_DB_NAME, DEFAULT_VECTOR_DB_NAME
from okv.database import build_database
from okv.onboarding import inspect_dependencies, install_selected_dependencies
from okv.parity import generate_okvpar, repair_okvpar, verify_okvpar
from okv.pirateface import resolve_pirateface_entry
from okv.vector_db import (
    default_vector_db_path,
    index_vault_vectors,
    maybe_auto_reindex_vectors,
    vector_db_status,
    vector_search_multimodal,
)

ROOT = Path(__file__).resolve().parents[1]


class TestPersistentVectorsParityAndShards(unittest.TestCase):
    def test_vectors_persist_across_vault_db_rebuild(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            (vp / "books").mkdir(parents=True)
            (vp / "books" / "water-purification-guide.md").write_text(
                "# Water Purification\nBoiling and slow sand filtration remove pathogens offline.",
                encoding="utf-8",
            )
            cat = ROOT / "catalog.yaml"
            # 1. Build vault.db (indexes local_documents)
            st1 = build_database(vp / DEFAULT_DB_NAME, catalog_file=cat, vault_dirs=[vp])
            self.assertGreaterEqual(st1["local_docs"], 1)

            # 2. Build persistent vector DB (default path => vault_vectors.sqlite)
            vdb = default_vector_db_path(vp)
            self.assertEqual(vdb.name, DEFAULT_VECTOR_DB_NAME)
            idx = index_vault_vectors(vp, catalog_file=cat, max_images=500, max_texts=2000)
            self.assertEqual(Path(idx["db_path"]).name, DEFAULT_VECTOR_DB_NAME)
            self.assertGreater(idx["text_vectors"], 0)

            # Verify local_documents (NOT broken `local_docs` name) was indexed into vault_text_vec
            con = sqlite3.connect(str(vdb))
            ld_cnt = con.execute("SELECT COUNT(*) FROM vault_text_vec WHERE source_kind='local_doc'").fetchone()[0]
            con.close()
            self.assertGreaterEqual(ld_cnt, 1)

            # 3. Rebuild vault.db atomically (simulates `okv watch`) — vault_vectors.sqlite MUST survive untouched
            before_cnt = vector_db_status(vp)["text_vectors"]
            build_database(vp / DEFAULT_DB_NAME, catalog_file=cat, vault_dirs=[vp])
            after_cnt = vector_db_status(vp)["text_vectors"]
            self.assertEqual(before_cnt, after_cnt)
            res = vector_search_multimodal("slow sand filtration water", vault_dir=vp, live_kiwix_fallback=False)
            self.assertGreaterEqual(len(res["texts"]), 1)

    def test_legacy_vector_migration_from_vault_db(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            cat = ROOT / "catalog.yaml"
            legacy_db = vp / DEFAULT_DB_NAME
            index_vault_vectors(vp, db_path=legacy_db, catalog_file=cat, max_images=200, max_texts=1000)
            self.assertFalse((vp / DEFAULT_VECTOR_DB_NAME).exists())

            # Calling default_vector_db_path triggers one-time copy into vault_vectors.sqlite
            migrated = default_vector_db_path(vp)
            self.assertTrue(migrated.exists())
            self.assertGreater(vector_db_status(vp)["text_vectors"], 0)

    def test_build_database_carries_over_legacy_vector_tables(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            cat = ROOT / "catalog.yaml"
            dbp = vp / DEFAULT_DB_NAME
            build_database(dbp, catalog_file=cat, vault_dirs=[vp])
            index_vault_vectors(vp, db_path=dbp, catalog_file=cat, max_images=100, max_texts=500)
            before = vector_db_status(vp, db_path=dbp)["text_vectors"]
            self.assertGreater(before, 0)
            build_database(dbp, catalog_file=cat, vault_dirs=[vp])
            after = vector_db_status(vp, db_path=dbp)["text_vectors"]
            self.assertEqual(before, after)

    def test_okvpar_detects_and_repairs_bitrot(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            src_dir = vp / "medical"
            src_dir.mkdir(parents=True)
            data_file = src_dir / "essential-handbook.bin"
            original = os.urandom(300 * 1024 + 137)
            data_file.write_bytes(original)

            gen = generate_okvpar(data_file, vp, redundancy=0.10)
            self.assertTrue(gen["ok"])
            meta_p = Path(gen["meta_path"])
            self.assertTrue(verify_okvpar(meta_p, vp)["ok"])

            # Corrupt 2 separate shards (within 10% parity budget of k=20 -> m=2)
            corrupted = bytearray(data_file.read_bytes())
            corrupted[10] ^= 0xFF
            corrupted[120000] ^= 0xAA
            corrupted[120001] ^= 0x55
            data_file.write_bytes(corrupted)

            vr = verify_okvpar(meta_p, vp)
            self.assertFalse(vr["ok"])
            self.assertTrue(vr["recoverable"])
            self.assertGreaterEqual(vr["corrupt_data_shards"], 2)

            rr = repair_okvpar(meta_p, vp)
            self.assertTrue(rr["ok"])
            self.assertGreaterEqual(rr["repaired_shards"], 2)
            self.assertEqual(data_file.read_bytes(), original)
            self.assertTrue(verify_okvpar(meta_p, vp)["ok"])

    def test_pirateface_propagates_split_parts(self) -> None:
        fake_hf = {
            "latest": "2026-12-01 (abc123def456)",
            "date": "2026-12-01",
            "size": 22000000000,
            "url": "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/resolve/main/shard1.gguf",
            "file_name": "shard1.gguf",
            "model_url": "https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF",
            "sha256": "a" * 64,
            "is_split": True,
            "total_split_size": 44000000000,
            "split_parts": [
                {"path": "UD-Q4_K_M/m-00001-of-00002.gguf", "size": 22000000000, "sha256": "a" * 64, "url": "https://example.com/1"},
                {"path": "UD-Q4_K_M/m-00002-of-00002.gguf", "size": 22000000000, "sha256": "b" * 64, "url": "https://example.com/2"},
            ],
        }
        with mock.patch("okv.pirateface._fetch_json", return_value={"items": []}), \
             mock.patch("okv.pirateface.resolve_hf_gguf_metadata", return_value=fake_hf):
            out = resolve_pirateface_entry({"repo": "unsloth/Qwen4-35B-A3B-GGUF", "track": "stock"})
        self.assertTrue(out["is_split"])
        self.assertEqual(len(out["split_parts"]), 2)
        self.assertEqual(out["total_split_size"], 44000000000)

    def test_auto_reindex_respects_disable_env(self) -> None:
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"OKV_DISABLE_AUTO_REINDEX": "1"}):
            self.assertIsNone(maybe_auto_reindex_vectors(Path(td)))

    def test_onboarding_siglip2_wheels_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vp = Path(td)
            (vp / "tech" / "pypi-dev-vault" / "wheels").mkdir(parents=True)
            insp = inspect_dependencies(ROOT, vp)
            ids = {d["id"] for d in insp["dependencies"]}
            self.assertIn("siglip2_wheels", ids)
            res = install_selected_dependencies(ROOT, vp, ["siglip2_wheels"], dry_run=True)
            self.assertEqual(res["results"][0]["status"], "dry_run")
            self.assertIn("--no-index", res["results"][0]["command"])


if __name__ == "__main__":
    unittest.main()
