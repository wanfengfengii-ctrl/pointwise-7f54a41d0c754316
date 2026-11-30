"""Demonstrate double-candidate (flex) short-prompt requests end to end.

Each programme opens the sample 1..20 line-up, freezes a school notice, and
then exercises one of the four comparison groups described in FLEX.md:

* ``early``: a flex order with no ordinary blocker airs at the early beat.
* ``late``: the same order with a ``late`` preference airs at the late beat.
* ``both``: two flex orders fixed on the two beats (only one per programme is
  allowed, so they run in separate programmes) show the ordinary conflict.
* ``pair``: two ordinary orders exactly five beats apart are both accepted.

The script requests both services over HTTP and prints the selected beat,
first airing receipt and the sealed handover report.
"""
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from desk.http import make_desk_server
from playout.http import make_playout_server, request_json


@contextmanager
def running(server):
    with server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01})
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


def require(result, state):
    if result['state'] != state:
        raise RuntimeError(f'expected {state}: {result}')
    return result


def lineup():
    return {
        'first': 1, 'last': 20,
        'entries': [
            {'beat': 1, 'title': '开场'}, {'beat': 10, 'title': '街坊连线'},
            {'beat': 20, 'title': '交班音乐'},
        ],
        'segments': [
            {'start': 1, 'end': 9, 'title': '当班开场'},
            {'start': 10, 'end': 20, 'title': '社区节目'},
        ],
    }


def freeze(desk, programme, name, text):
    copy_id = f'{programme}-{name}'
    draft = require(desk('/revision', copy_id=copy_id, text=text), 'registered')
    identity = {'copy_id': copy_id, 'revision': draft['revision']['revision']}
    require(desk('/review', **identity, reviewer='陈老师', approved=True), 'reviewed')
    frozen = require(desk('/release', **identity, programme=programme, prompt_id=copy_id), 'released')
    return frozen['copy']


def walk(playout_url, programme, first, last, preferences=None):
    preferences = preferences or {}
    ticks = []
    for beat in range(first, last + 1):
        body = {'programme': programme, 'beat': beat}
        if beat in preferences:
            body['preference'] = preferences[beat]
        ticks.append(require(request_json(playout_url, '/tick', body), 'advanced'))
    return ticks


def aired_by_beat(ticks):
    return [(tick['beat'], [receipt['request_id'] for receipt in tick['aired']])
            for tick in ticks if tick['aired']]


def run_group(desk, playout_url, programme, preference):
    require(desk('/open', programme=programme, lineup=lineup()), 'open')
    school = freeze(desk, programme, 'school', '校门改从北口进。')
    frozen = require(desk('/admit-flex', programme=programme, request_id='F',
                          prompt_id=school['prompt_id'], early_beat=10, late_beat=20), 'accepted')
    ticks = walk(playout_url, programme, 1, 20, {10: preference} if preference else None)
    status = require(desk('/flex-status', programme=programme, request_id='F'), 'aired')
    sealed = require(desk('/seal', programme=programme, report_id=programme), 'sealed')
    return {
        'programme': programme, 'frozen': frozen, 'preference': preference,
        'aired': aired_by_beat(ticks), 'selected_beat': status['selected_beat'],
        'receipt': status['receipt'], 'report': sealed['report']['airings'],
    }


def run_conflict_group(desk, playout_url):
    """One flex order and a later ordinary order that would block its last beat."""
    programme = 'conflict'
    require(desk('/open', programme=programme, lineup=lineup()), 'open')
    school = freeze(desk, programme, 'school', '校门改从北口进。')
    road = freeze(desk, programme, 'road', '施工车辆已让行。')
    require(desk('/admit', programme=programme, request_id='C',
                 prompt_id=road['prompt_id'], beat=13), 'accepted')
    flexed = require(desk('/admit-flex', programme=programme, request_id='F',
                          prompt_id=school['prompt_id'], early_beat=10, late_beat=20), 'accepted')
    refused = desk('/admit', programme=programme, request_id='D',
                   prompt_id=road['prompt_id'], beat=18)
    ticks = walk(playout_url, programme, 1, 20)
    status = require(desk('/flex-status', programme=programme, request_id='F'), 'aired')
    sealed = require(desk('/seal', programme=programme, report_id=programme), 'sealed')
    return {
        'programme': programme, 'frozen': flexed, 'preference': None,
        'blocked_ordinary': refused, 'aired': aired_by_beat(ticks),
        'selected_beat': status['selected_beat'], 'receipt': status['receipt'],
        'report': sealed['report']['airings'],
    }


def run_pair_group(desk, playout_url):
    """Two ordinary orders exactly five beats apart both fit and air."""
    programme = 'pair'
    require(desk('/open', programme=programme, lineup=lineup()), 'open')
    road = freeze(desk, programme, 'road', '施工车辆已让行。')
    first = require(desk('/admit', programme=programme, request_id='C',
                         prompt_id=road['prompt_id'], beat=13), 'accepted')
    second = require(desk('/admit', programme=programme, request_id='D',
                          prompt_id=road['prompt_id'], beat=18), 'accepted')
    ticks = walk(playout_url, programme, 1, 20)
    sealed = require(desk('/seal', programme=programme, report_id=programme), 'sealed')
    return {
        'programme': programme, 'decisions': [first['state'], second['state']],
        'aired': aired_by_beat(ticks), 'report': sealed['report']['airings'],
    }


def run_flex_demo():
    """Return the four-group flex comparison, exercising both services."""
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        with running(make_playout_server(directory / 'playout.db')) as playout_url:
            with running(make_desk_server(directory / 'desk.db', playout_url)) as desk_url:
                def desk(path, **body):
                    return request_json(desk_url, path, body)

                return {
                    'early': run_group(desk, playout_url, 'early', 'early'),
                    'late': run_group(desk, playout_url, 'late', 'late'),
                    'conflict': run_conflict_group(desk, playout_url),
                    'pair': run_pair_group(desk, playout_url),
                }


def main():
    print(json.dumps(run_flex_demo(), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
