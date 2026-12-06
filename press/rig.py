import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass


class PressUnavailable(RuntimeError):
    "The device could not answer. A pulse may have taken effect."


class StaleChannel(RuntimeError):
    "The supplied channel cannot accept a new pulse."


@dataclass(frozen=True)
class PressReading:
    channel: int
    counter: int
    marks: frozenset[str]


class PressRig:
    "The press port for one mounted paper and its witness strip."

    def __init__(self, path):
        self._path = str(path)
        with self._transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS dial ("
                       "channel INTEGER, counter INTEGER, linked INTEGER, "
                       "locked INTEGER, fault TEXT)")
            if db.execute("SELECT 1 FROM dial").fetchone() is None:
                db.execute("INSERT INTO dial VALUES (1, 0, 1, 0, NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS strokes ("
                       "seq INTEGER PRIMARY KEY, x INTEGER, y INTEGER, layer TEXT, mark TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS delayed ("
                       "seq INTEGER PRIMARY KEY, channel INTEGER, x INTEGER, y INTEGER, layer TEXT, mark TEXT)")

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self._path, uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _dial(db):
        return db.execute("SELECT channel, counter, linked, locked, fault FROM dial").fetchone()

    @staticmethod
    def _check_link(linked):
        if not linked:
            raise PressUnavailable("压台不可联系")

    @staticmethod
    def _strike(db, x, y, layer, mark):
        db.execute("INSERT INTO strokes (x, y, layer, mark) VALUES (?, ?, ?, ?)", (x, y, layer, mark))
        db.execute("UPDATE dial SET counter = counter + 1")

    def _read(self, db):
        channel, counter, _, _, _ = self._dial(db)
        marks = db.execute("SELECT DISTINCT mark FROM strokes WHERE mark IS NOT NULL")
        return PressReading(channel, counter, frozenset(mark for mark, in marks))

    def read(self):
        with self._transaction() as db:
            self._check_link(self._dial(db)[2])
            return self._read(db)

    def interlock(self, locked):
        with self._transaction() as db:
            self._check_link(self._dial(db)[2])
            db.execute("UPDATE dial SET locked = ?", (int(locked),))

    def pulse(self, channel, x, y, layer, *, mark=None):
        with self._transaction() as db:
            live, _, linked, _, fault = self._dial(db)
            self._check_link(linked)
            if channel != live:
                raise StaleChannel("该指令通道已失效")
            if fault is None or fault == "after":
                self._strike(db, x, y, layer, mark)
            elif fault == "delay":
                db.execute("INSERT INTO delayed (channel, x, y, layer, mark) VALUES (?, ?, ?, ?, ?)",
                           (channel, x, y, layer, mark))
            if fault is None:
                return self._read(db)
            db.execute("UPDATE dial SET fault = NULL, linked = 0")
        raise PressUnavailable("压台失答")

    def isolate(self, channel):
        with self._transaction() as db:
            live, _, linked, _, _ = self._dial(db)
            self._check_link(linked)
            if channel > live:
                raise StaleChannel("未知指令通道")
            if channel == live:
                db.execute("DELETE FROM delayed WHERE channel = ?", (channel,))
                live += 1
                db.execute("UPDATE dial SET channel = ?", (live,))
            return live


class RigControls(PressRig):
    "The fixture operator controls and physical observations used in trials."

    def fault_next(self, mode):
        if mode not in {"after", "drop", "delay"}:
            raise ValueError("未知压台演练故障")
        with self._transaction() as db:
            db.execute("UPDATE dial SET fault = ?", (mode,))

    def restore(self):
        with self._transaction() as db:
            db.execute("UPDATE dial SET linked = 1")

    def idle_step(self):
        with self._transaction() as db:
            if self._dial(db)[3]:
                return False
            db.execute("UPDATE dial SET counter = counter + 1")
            return True

    def release(self, channel):
        with self._transaction() as db:
            if channel != self._dial(db)[0]:
                return 0
            rows = db.execute("SELECT x, y, layer, mark FROM delayed WHERE channel = ? ORDER BY seq",
                              (channel,)).fetchall()
            for row in rows:
                self._strike(db, *row)
            db.execute("DELETE FROM delayed WHERE channel = ?", (channel,))
            return len(rows)

    def physical_strokes(self):
        with self._transaction() as db:
            return tuple(db.execute("SELECT x, y, layer, mark FROM strokes ORDER BY seq"))
