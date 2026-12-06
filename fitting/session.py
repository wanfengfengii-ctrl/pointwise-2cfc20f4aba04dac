import json
from dataclasses import dataclass

from fitting.observations import BackMarkReading, MarkReading, reading_from_payload, validate_reading
from fitting.orientation import LocationStatus, locate
from plates.edition import get_edition


@dataclass(frozen=True)
class FitRecord:
    fit_id: int
    edition_id: int
    readings: tuple[MarkReading | BackMarkReading, ...]
    location: LocationStatus

    def payload(self):
        return {
            'fit_id': self.fit_id,
            'edition_id': self.edition_id,
            'readings': [reading.payload() for reading in self.readings],
            'state': self.location.state,
            'candidates': [option.value for option in self.location.candidates],
        }


def create_fit_tables(db):
    db.execute('''CREATE TABLE IF NOT EXISTS fits (
        id INTEGER PRIMARY KEY,
        edition_id INTEGER NOT NULL REFERENCES editions(id),
        sample_key TEXT UNIQUE
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS fit_readings (
        id INTEGER PRIMARY KEY,
        fit_id INTEGER NOT NULL REFERENCES fits(id),
        observation TEXT NOT NULL
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS readings_for_fit ON fit_readings(fit_id, id)')


def list_fits(db):
    return db.execute('SELECT id, edition_id, sample_key FROM fits ORDER BY id').fetchall()


def get_sample_fit(db, sample_key):
    row = db.execute('SELECT id FROM fits WHERE sample_key = ?', (sample_key,)).fetchone()
    return None if row is None else get_fit_record(db, row[0])


def get_fit_record(db, fit_id):
    row = db.execute('SELECT edition_id FROM fits WHERE id = ?', (fit_id,)).fetchone()
    if row is None:
        raise KeyError(f'未知试装 {fit_id}')
    edition = get_edition(db, row[0])
    observations = db.execute('SELECT observation FROM fit_readings WHERE fit_id = ? ORDER BY id', (fit_id,))
    readings = tuple(reading_from_payload(json.loads(item[0])) for item in observations)
    return FitRecord(fit_id, edition.edition_id, readings, locate(edition, readings))


def _store_reading(db, fit_id, reading):
    db.execute('INSERT INTO fit_readings(fit_id, observation) VALUES (?, ?)',
               (fit_id, json.dumps(reading.payload(), ensure_ascii=False)))


def open_fit(db, edition_id, *, sample_key=None, initial_readings=()):
    edition = get_edition(db, edition_id)
    readings = tuple(validate_reading(edition.frame, reading) for reading in initial_readings)
    with db:
        cursor = db.execute('''INSERT INTO fits(edition_id, sample_key) VALUES (?, ?)
            ON CONFLICT(sample_key) DO NOTHING''', (edition_id, sample_key))
        if cursor.rowcount == 0:
            return get_sample_fit(db, sample_key)
        fit_id = cursor.lastrowid
        for reading in readings:
            _store_reading(db, fit_id, reading)
        return FitRecord(fit_id, edition_id, readings, locate(edition, readings))


def read_marks(db, fit_id, reading):
    with db:
        db.execute('BEGIN IMMEDIATE')
        fit = get_fit_record(db, fit_id)
        edition = get_edition(db, fit.edition_id)
        validate_reading(edition.frame, reading)
        _store_reading(db, fit_id, reading)
        readings = (*fit.readings, reading)
        return FitRecord(fit_id, fit.edition_id, readings, locate(edition, readings))
