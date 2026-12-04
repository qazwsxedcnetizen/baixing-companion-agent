import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from memory import Memory


class MemoryTests(unittest.TestCase):
    def test_profiles_threads_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)
            first, second = Memory(p/"first.db"), Memory(p/"second.db")
            with ThreadPoolExecutor(4) as pool:
                list(pool.map(lambda n: first.add("user", str(n)), range(24)))
            self.assertEqual(first.count(), 24)
            note = first.remember("我喜欢手冲咖啡")
            self.assertEqual(first.recall("咖啡怎么冲"), ["我喜欢手冲咖啡"])
            self.assertEqual(second.notes(), [])
            first.close()
            first = Memory(p/"first.db")
            self.assertEqual(first.count(), 24)
            self.assertTrue(first.forget(note))
            self.assertEqual(first.recall("咖啡"), [])
            first.close()
            second.close()


if __name__ == "__main__":
    unittest.main()
