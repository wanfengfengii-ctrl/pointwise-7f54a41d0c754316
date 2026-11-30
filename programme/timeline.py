from collections.abc import Mapping
from dataclasses import asdict, dataclass
from types import MappingProxyType

from programme.segments import ProgrammeSegment, is_beat, validate_segments


@dataclass(frozen=True)
class ProgrammeTimeline:
    first: int
    last: int
    entries: Mapping[int, str]
    segments: tuple[ProgrammeSegment, ...]

    def contains(self, beat):
        return is_beat(beat) and self.first <= beat <= self.last

    def next_beat(self, current):
        if current is None:
            return self.first
        if current < self.last:
            return current + 1
        return None

    def entry_at(self, beat):
        return self.entries.get(beat)

    def segment_at(self, beat):
        for segment in self.segments:
            if segment.start <= beat <= segment.end:
                return segment.title
        return None

    def source(self):
        return {
            'first': self.first,
            'last': self.last,
            'entries': [{'beat': beat, 'title': title} for beat, title in self.entries.items()],
            'segments': [asdict(segment) for segment in self.segments],
        }


def compile_timeline(source):
    required = {'first', 'last', 'entries'}
    if not isinstance(source, dict) or not required <= set(source) <= required | {'segments'}:
        raise ValueError('lineup requires first, last and entries')
    first, last = source['first'], source['last']
    if not is_beat(first) or not is_beat(last) or first > last:
        raise ValueError('invalid programme bounds')
    raw_entries = source['entries']
    if not isinstance(raw_entries, list) or not raw_entries:
        raise ValueError('entries must be a nonempty array')
    entries = {}
    for item in raw_entries:
        if not isinstance(item, dict) or set(item) != {'beat', 'title'}:
            raise ValueError('each entry requires beat and title')
        beat, title = item['beat'], item['title']
        if not is_beat(beat) or not first <= beat <= last:
            raise ValueError('entry beat must lie in the programme')
        if beat in entries:
            raise ValueError(f'duplicate beat {beat}')
        if not isinstance(title, str) or not title.strip():
            raise ValueError('entry title must be nonempty')
        entries[beat] = title
    segments = validate_segments(source.get('segments', []), first, last)
    return ProgrammeTimeline(first, last, MappingProxyType(entries), segments)
