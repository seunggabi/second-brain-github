import hashlib
import json
import tempfile
import tracemalloc
import unittest
from pathlib import Path
from unittest.mock import patch

import backup_lines
import portability
import readers
import store


def notes(number):
    return sorted((dict(store.new_entry(f"made-up note {n} 한글\u2028 " + "word " * 300, "work"), id=hashlib.sha256(str(n).encode()).hexdigest()[:32])
                   for n in range(number)), key=lambda r: r["id"])


def backup(rows, **header):
    head = dict(dict(format=portability.KIND, version=1, count=len(rows), sha256=hashlib.sha256(portability.canonical(rows)).hexdigest(),
                     reader=readers.manifest(rows)), **header)
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in [head, *rows]).encode()


class BackupLinesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "notes.jsonl"

    def files(self):
        rows = notes(6)
        secret = [dict(rows[0], text="key ghp_" + "a1B2" * 9), *rows[1:]]
        odd = [dict(rows[0], status="strange"), dict(rows[1], id=rows[0]["id"]), "text", *rows[2:4], dict(rows[4], links=5), dict(rows[5], approved="a" * 64)]
        whole = backup(rows)
        last = whole[:-20]
        yield "whole", whole
        yield "refused by the filter", backup(secret)
        yield "broken notes and a repeated ID", backup(sorted(odd, key=portability.note_order))
        yield "a second note with the ID of a good one", backup(sorted([*rows, rows[2]], key=portability.note_order))
        yield "another order", backup(rows[::-1])
        yield "the last line is cut off", last
        yield "no text at the end", last + b"\xff\n"
        yield "two bad lines", whole.replace(b'"tags"', b'tags', 1)[:-20]
        yield "one note less", b"\n".join(whole.split(b"\n")[:-2])
        yield "a changed word", whole.replace(b"made-up", b"made-in", 1)
        yield "a mark at the start and empty lines", b"\xef\xbb\xbf" + whole.replace(b"\n", b"\n\n")
        yield "a newer format", backup(rows, version=9)
        yield "a header without a reader", backup(rows, reader=None)
        yield "no notes", backup([])

    def test_a_second_note_with_the_id_of_a_good_one_is_refused_and_the_rest_can_be_restored(self):
        rows = notes(3)
        self.file.write_bytes(backup([*rows, rows[2]]))
        found = readers.check_backup(self.file)
        self.assertEqual((found["result"], found["can_restore"], len(found["refused"])), ("can be restored", 2, 1))

    def test_the_same_result_as_with_the_file_in_memory(self):
        def answer(call):
            try:
                return json.dumps(call(), ensure_ascii=False)
            except ValueError as error:
                return f"refused: {error}"
        results = set()
        for name, data in self.files():
            with self.subTest(name):
                self.file.write_bytes(data)
                for call in (lambda: readers.check_backup(self.file), lambda: portability.read(self.file), lambda: portability.read(data)):
                    now = answer(call)
                    with patch("backup_lines.header", return_value=None):
                        self.assertEqual(now, answer(call))
                results.add(json.loads(answer(lambda: readers.check_backup(self.file)))["result"])
        self.assertEqual(results, {"can be restored", "damaged", "needs a newer version"})

    def test_the_memory_of_a_check_does_not_grow_with_the_notes(self):
        def peak(number):
            self.file.write_bytes(backup(notes(number)))
            readers.check_backup(self.file)
            tracemalloc.start()
            try:
                self.assertEqual(readers.check_backup(self.file)["can_restore"], number)
                return tracemalloc.get_traced_memory()[1], self.file.stat().st_size
            finally:
                tracemalloc.stop()
        (small, _), (large, size) = peak(100), peak(1000)
        # Ten times the notes add only their IDs.
        self.assertLess(large - small, size / 4)
