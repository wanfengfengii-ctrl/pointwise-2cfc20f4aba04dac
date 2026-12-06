import json
from dataclasses import dataclass
from pathlib import Path

from fitting.observations import MarkReading
from fitting.session import get_sample_fit, open_fit
from plates.edition import freeze, get_sample_edition, parse_layout
from plates.templates import ensure_sample_template


@dataclass(frozen=True)
class SampleKeys:
    daily_edition: int
    daily_fit: int
    ambiguous_edition: int
    ambiguous_fit: int


def _initialize_sample(db, key, sample):
    template = ensure_sample_template(db, sample['name'], *parse_layout(sample))
    edition = get_sample_edition(db, key)
    if edition is None:
        edition = freeze(db, template.frame, template.layers, template.marks, sample_key=key)
    fit = get_sample_fit(db, key)
    if fit is None:
        readings = tuple(MarkReading(mark.cell, mark.code) for mark in edition.marks)
        fit = open_fit(db, edition.edition_id, sample_key=key, initial_readings=readings)
    return edition.edition_id, fit.fit_id


def initialize_samples(db):
    source = Path(__file__).resolve().parents[1] / 'data' / 'samples.json'
    samples = json.loads(source.read_text(encoding='utf-8'))
    daily = _initialize_sample(db, 'daily', samples['daily'])
    ambiguous = _initialize_sample(db, 'ambiguous', samples['ambiguous'])
    return SampleKeys(*daily, *ambiguous)
