"""Exercise failure paths without building or fetching a model."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"tools"))
from output_guard import capacity_budget, check_space, staged_weights, MIB, RESERVE


class StorageTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.out = Path(scratch.name)/"trial.gguf"
        self.temp = self.out.with_suffix(".gguf.partial")
        free = patch("output_guard.shutil.disk_usage",return_value=SimpleNamespace(free=RESERVE+MIB))
        self.disk = free.start()
        self.addCleanup(free.stop)

    def test_default_cannot_start_capacity_writes(self):
        for count in (4,8,32,224):
            with self.assertRaises(ValueError):
                capacity_budget(count,256)
        self.assertGreater(capacity_budget(224,35000),36_226_049_696)

    def test_low_space_and_shrinking_reserve(self):
        with self.assertRaises(OSError):
            with staged_weights(self.out,MIB+1): self.fail()
        self.assertFalse(self.temp.exists())
        with self.assertRaises(OSError):
            with staged_weights(self.out,MIB) as stage:
                stage.write(b"data")
                self.disk.return_value.free=RESERVE
                check_space(stage.path.parent,MIB-4)
        self.assertFalse(self.temp.exists())
        self.assertFalse(self.out.exists())

    def test_publish_once(self):
        with staged_weights(self.out,8) as stage:
            stage.write(b"example")
        self.assertEqual(self.out.read_bytes(),b"example")
        self.assertFalse(self.temp.exists())
        with self.assertRaises(FileExistsError):
            with staged_weights(self.out,8): self.fail()
        self.assertEqual(self.out.read_bytes(),b"example")

    def test_preserve_existing_names(self):
        for name in (self.out.with_suffix(".json"),self.temp):
            name.write_bytes(b"original")
            with self.assertRaises(FileExistsError):
                with staged_weights(self.out,8): self.fail()
            self.assertEqual(name.read_bytes(),b"original")
            name.unlink()
        self.temp.symlink_to(self.out)
        with self.assertRaises(FileExistsError):
            with staged_weights(self.out,8): self.fail()
        self.assertTrue(self.temp.is_symlink())

    def test_failure_cannot_overwrite_another_writer(self):
        with self.assertRaises(FileExistsError):
            with staged_weights(self.out,8) as stage:
                stage.write(b"example")
                self.out.write_bytes(b"original")
        self.assertEqual(self.out.read_bytes(),b"original")
        self.assertFalse(self.temp.exists())

    def test_preserve_replacement_partial(self):
        with self.assertRaises(RuntimeError):
            with staged_weights(self.out,8) as stage:
                stage.path.rename(self.out.with_suffix(".saved"))
                stage.path.write_bytes(b"other")
                stage.write(b"new")
        self.assertEqual(self.temp.read_bytes(),b"other")
        self.assertFalse(self.out.exists())

    def test_late_replacement_never_redirects_buffered_data(self):
        moved=self.out.with_suffix(".moved")
        with self.assertRaises(RuntimeError):
            with staged_weights(self.out,32) as stage:
                stage.write(b"first")
                stage.path.rename(moved)
                stage.path.write_bytes(b"someone else's file")
                stage.write(b"second")
        self.assertEqual(moved.read_bytes(),b"first")
        self.assertEqual(self.temp.read_bytes(),b"someone else's file")
        self.assertFalse(self.out.exists())

    def test_refuse_added_link(self):
        other=self.out.with_suffix(".second")
        with self.assertRaises(RuntimeError):
            with staged_weights(self.out,8) as stage:
                stage.write(b"first")
                os.link(stage.path,other)
                stage.write(b"new")
        self.assertFalse(self.temp.exists())
        self.assertFalse(self.out.exists())
        self.assertEqual(other.read_bytes(),b"first")

    def test_refuse_late_receipt(self):
        receipt=self.out.with_suffix(".json")
        with self.assertRaises(FileExistsError):
            with staged_weights(self.out,32) as stage:
                stage.write(b"new")
                receipt.write_bytes(b"original")
        self.assertEqual(receipt.read_bytes(),b"original")
        self.assertFalse(self.temp.exists())
        self.assertFalse(self.out.exists())

    def test_overflow_refused_before_write(self):
        import hashlib
        with staged_weights(self.out,4) as stage:
            stage.write(b"123")
            with self.assertRaises(OSError):stage.write(b"45")
            self.assertEqual(stage.tell(),3)
            self.assertEqual(stage.digest(),hashlib.sha256(b"123").hexdigest())
            stage.write(b"4")
        self.assertEqual(self.out.read_bytes(),b"1234")

    def test_oversize_cleans_staging(self):
        with self.assertRaises(OSError):
            with staged_weights(self.out,2) as stage:
                stage.write(b"oversize")
        self.assertFalse(self.temp.exists())


if __name__=="__main__":
    unittest.main()
