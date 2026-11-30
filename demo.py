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


def run_day(sample, directory, playout_url):
    programme = sample['programme']
    with running(make_desk_server(directory / 'desk.db', playout_url)) as desk_url:
        def desk(path, **body):
            return request_json(desk_url, path, body)

        require(desk('/open', programme=programme, lineup=sample['lineup']), 'open')
        for item in sample['drafts']:
            draft = require(desk('/revision', copy_id=item['copy_id'], text=item['text']), 'registered')
            identity = {'copy_id': item['copy_id'], 'revision': draft['revision']['revision']}
            require(desk('/review', **identity, reviewer=item['reviewer'], approved=True), 'reviewed')
            preview = require(desk('/preview', **identity), 'previewed')['preview']
            frozen = require(desk('/release', **identity, programme=programme, prompt_id=item['prompt_id']), 'released')
            if frozen['copy']['text'] != preview['text']:
                raise RuntimeError('frozen text differs from the approved preview')

        first, too_close, later, extra = sample['requests']
        decisions = [require(desk('/admit', programme=programme, **first), 'accepted')]
        require(desk('/seal', programme=programme, report_id=sample['report_id']), 'pending')
        for beat in range(sample['lineup']['first'], first['beat'] + 1):
            result = require(request_json(playout_url, '/tick', {'programme': programme, 'beat': beat}), 'advanced')
        if len(result['aired']) != 1:
            raise RuntimeError('first cue did not air exactly once at its beat')
        receipt = result['aired'][0]
        known = require(desk('/status', programme=programme, request_id=first['request_id']), 'aired')
        if known['receipt'] != receipt:
            raise RuntimeError('status did not preserve the first receipt')
        blocked = require(desk('/admit', programme=programme, **too_close), 'rejected')
        if blocked.get('reason') != 'window_conflict' or blocked.get('conflicts') != [10]:
            raise RuntimeError('unexpected reason for denial at beat 12')
        decisions.append(blocked)
        for item in (later, extra):
            decisions.append(require(desk('/admit', programme=programme, **item), 'accepted'))
        withdrawn = require(desk('/withdraw', programme=programme, request_id=extra['request_id']), 'withdrawn')
        for beat in range(first['beat'] + 1, sample['lineup']['last'] + 1):
            require(request_json(playout_url, '/tick', {'programme': programme, 'beat': beat}), 'advanced')
        sealed = require(desk('/seal', programme=programme, report_id=sample['report_id']), 'sealed')

    with running(make_desk_server(directory / 'desk.db', playout_url)) as restarted:
        replay = require(request_json(restarted, '/read_report', {'report_id': sample['report_id']}), 'sealed')
    rows = replay['report']['airings']
    if replay != sealed or [row['beat'] for row in rows] != [10, 15] or rows[0]['receipt'] != receipt:
        raise RuntimeError('sealed report does not match the observed day')
    return {'decisions': decisions, 'withdrawal': withdrawn, 'report': replay['report']}


def main():
    sample_path = Path(__file__).resolve().parent / 'sample' / 'day.json'
    sample = json.loads(sample_path.read_text(encoding='utf-8'))
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        with running(make_playout_server(directory / 'playout.db')) as playout_url:
            day = run_day(sample, directory, playout_url)
    from flex_example import run_flex_demo
    print(json.dumps({'day': day, 'flex': run_flex_demo()}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
