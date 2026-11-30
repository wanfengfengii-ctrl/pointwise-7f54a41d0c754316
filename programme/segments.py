from dataclasses import dataclass


def is_beat(value):
    return type(value) is int and -(2**63) <= value < 2**63


@dataclass(frozen=True)
class ProgrammeSegment:
    start: int
    end: int
    title: str


def validate_segments(raw, first, last):
    if not isinstance(raw, list):
        raise ValueError('segments must be an array')
    segments = []
    for item in raw:
        if not isinstance(item, dict) or set(item) != {'start', 'end', 'title'}:
            raise ValueError('each segment requires start, end and title')
        start, end, title = item['start'], item['end'], item['title']
        if not is_beat(start) or not is_beat(end) or not first <= start <= end <= last:
            raise ValueError('segment bounds must lie in the programme')
        if not isinstance(title, str) or not title.strip():
            raise ValueError('segment title must be nonempty')
        segments.append(ProgrammeSegment(start, end, title))
    ordered = sorted(segments, key=lambda segment: segment.start)
    for left, right in zip(ordered, ordered[1:]):
        if left.end >= right.start:
            raise ValueError('segments overlap at an inclusive beat')
    return tuple(segments)
