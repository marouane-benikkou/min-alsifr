"""اختبارات قاعدة بيانات مفتاح/قيمة: الكتابة والقراءة والحذف، وإعادة الفتح،
والعودة إلى الحالة نفسها بعد كتابة انقطعت في منتصفها.

    python3 test_store.py
"""
import json
import os
import tempfile
import unittest

from store import KVStore


class KVStoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "store.log")

    def tearDown(self):
        self.dir.cleanup()

    # ---------- السلوك الأساسي ----------
    def test_set_get_delete(self):
        db = KVStore(self.path)
        db.set("a", 1)
        db.set("b", {"x": [1, 2]})
        self.assertEqual(db.get("a"), 1)
        self.assertEqual(db.get("b"), {"x": [1, 2]})
        self.assertTrue(db.delete("a"))
        self.assertIsNone(db.get("a"))
        self.assertFalse(db.delete("a"))
        self.assertEqual(db.keys(), ["b"])

    def test_overwrite_keeps_last_value(self):
        db = KVStore(self.path)
        db.set("counter", 41)
        db.set("counter", 42)
        self.assertEqual(db.get("counter"), 42)

    def test_reopen_returns_same_state(self):
        db = KVStore(self.path)
        db.set("user:1", {"name": "مروان", "city": "فاس"})
        db.set("user:2", "سلمى")
        db.delete("user:2")
        db.set("counter", 42)
        before = dict(db.data)

        again = KVStore(self.path)
        self.assertEqual(again.data, before)
        self.assertEqual(again.get("user:1"), {"name": "مروان", "city": "فاس"})
        self.assertIsNone(again.get("user:2"))
        self.assertEqual(again.read_ops, db.written_ops)

    # ---------- الانقطاع في نهاية السجل ----------
    def test_incomplete_final_record_is_dropped(self):
        db = KVStore(self.path)
        db.set("a", 1)
        db.set("b", 2)
        good = os.path.getsize(self.path)

        with open(self.path, "ab") as f:
            f.write(b'{"op": "set", "key": "c", "val')     # كتابة انقطعت في منتصفها

        again = KVStore(self.path)
        self.assertEqual(again.keys(), ["a", "b"])
        self.assertEqual(again.get("a"), 1)
        self.assertEqual(os.path.getsize(self.path), good, "لم يُقصّ السجل المقطوع من الملف")

    def test_incomplete_utf8_tail_does_not_corrupt_next_record(self):
        db = KVStore(self.path)
        db.set("a", "قيمة")
        with open(self.path, "rb") as f:
            good = f.read()
        with open(self.path, "ab") as f:
            f.write(b'{"op": "set", "key": "b", "value": "\xd9')   # حرف عربي مقطوع

        again = KVStore(self.path)
        self.assertEqual(again.keys(), ["a"])
        self.assertEqual(again.get("a"), "قيمة")
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), good)
        again.set("c", 3)                                  # الكتابة الجديدة تُضاف في سطرها

        third = KVStore(self.path)
        self.assertEqual(third.keys(), ["a", "c"])
        self.assertEqual(third.get("c"), 3)

    def test_incomplete_first_record_is_dropped_before_append(self):
        with open(self.path, "wb") as f:
            f.write(b'{"op": "set", "key": "a", "value":')
        db = KVStore(self.path)
        self.assertEqual(db.keys(), [])
        self.assertEqual(db.read_ops, 0)
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), b"")

        db.set("b", 2)
        again = KVStore(self.path)
        self.assertEqual(again.keys(), ["b"])
        self.assertEqual(again.get("b"), 2)
        self.assertEqual(again.read_ops, 1)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual([json.loads(line) for line in f], [
                {"op": "set", "key": "b", "value": 2},
            ])

    def test_recovery_is_repeatable(self):
        db = KVStore(self.path)
        db.set("a", 1)
        with open(self.path, "ab") as f:
            f.write(b'{"op": "se')
        KVStore(self.path)
        KVStore(self.path)                                 # لا خطأ في المرة الثانية
        self.assertEqual(KVStore(self.path).keys(), ["a"])

    # ---------- سجل كامل بلا سطر جديد، وسجل تالف في الوسط ----------
    def test_complete_record_without_trailing_newline_is_kept(self):
        with open(self.path, "wb") as f:
            f.write(b'{"op": "set", "key": "a", "value": 1}')
        db = KVStore(self.path)
        self.assertEqual(db.keys(), ["a"])
        db.set("b", 2)
        self.assertEqual(KVStore(self.path).keys(), ["a", "b"])

    def test_corrupt_record_in_the_middle_raises(self):
        with open(self.path, "wb") as f:
            f.write(b'{"op": "set", "key": "a", "value": 1}\n')
            f.write(b'{"op": "set", "key": "b\n')          # سطر تالف في الوسط
            f.write(b'{"op": "set", "key": "c", "value": 3}\n')
        with self.assertRaises(ValueError):
            KVStore(self.path)

    def test_corrupt_middle_with_incomplete_tail_keeps_log(self):
        good = b'{"op": "set", "key": "a", "value": 1}\n'
        corrupt = b'{"op": "set", "key": "b\n'
        tail = b'{"op": "set", "key": "c", "value":'
        original = good + corrupt + tail
        with open(self.path, "wb") as f:
            f.write(original)

        with self.assertRaises(ValueError):
            KVStore(self.path)
        with open(self.path, "rb") as f:
            self.assertEqual(f.read(), original)

    def test_empty_and_blank_file(self):
        open(self.path, "wb").close()
        self.assertEqual(KVStore(self.path).keys(), [])
        with open(self.path, "wb") as f:
            f.write(b"\n\n")
        self.assertEqual(KVStore(self.path).keys(), [])

    # ---------- compaction ----------
    def test_compact_keeps_state(self):
        db = KVStore(self.path)
        for i in range(5):
            db.set("k", i)
        db.set("other", "x")
        before, after = db.compact()
        self.assertLess(after, before)
        again = KVStore(self.path)
        self.assertEqual(again.get("k"), 4)
        self.assertEqual(again.get("other"), "x")


if __name__ == "__main__":
    unittest.main(verbosity=2)
