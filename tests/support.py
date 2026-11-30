import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from desk.http import make_desk_server
from playout.http import JsonHandler, PeerUnavailable, make_playout_server, request_json, server_for


def example_lineup():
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


class RelayHandler(JsonHandler):
    def dispatch(self, path, body):
        relay = self.server.relay
        key = body.get('command', body)
        selector = (path, key.get('programme'), key.get('request_id'))
        mode = relay.rules.get(selector)
        if path == '/receive':
            relay.commands[(key['programme'], key['request_id'])] = body
        if mode == 'before':
            raise PeerUnavailable(path)
        result = request_json(relay.destination, path, body)
        if mode == 'after':
            raise PeerUnavailable(path)
        if mode == 'omit_last_receipt' and 'receipts' in result:
            result['receipts'] = result['receipts'][:-1]
        return result


class RunningServer:
    def __init__(self, server):
        self.server = server
        self.url = f'http://127.0.0.1:{server.server_port}'
        self.thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()


class Rig:
    def __enter__(self):
        self.directory = TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.desk_node = self.playout_node = self.relay_node = None
        self.rules = {}
        self.commands = {}
        try:
            self.restart_playout()
            relay = server_for(RelayHandler, '127.0.0.1', 0)
            relay.relay = self
            self.relay_node = RunningServer(relay)
            self.restart_desk()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.stop_desk()
        if self.relay_node is not None:
            self.relay_node.close()
        if self.playout_node is not None:
            self.playout_node.close()
        self.directory.cleanup()

    def stop_desk(self):
        if self.desk_node is not None:
            self.desk_node.close()
            self.desk_node = None

    def restart_desk(self):
        self.stop_desk()
        server = make_desk_server(self.root / 'desk.db', self.relay_node.url)
        self.desk_node = RunningServer(server)

    def restart_playout(self):
        if self.playout_node is not None:
            self.playout_node.close()
            self.playout_node = None
        self.playout_node = RunningServer(make_playout_server(self.root / 'playout.db'))
        self.destination = self.playout_node.url

    def desk(self, path, **body):
        return request_json(self.desk_node.url, path, body)

    def playout(self, path, **body):
        return request_json(self.playout_node.url, path, body)

    def open(self, programme='R', lineup=None):
        return self.desk('/open', programme=programme, lineup=example_lineup() if lineup is None else lineup)

    def register(self, copy_id='notice', text='东桥今晚关闭。'):
        answer = self.desk('/revision', copy_id=copy_id, text=text)
        if answer['state'] != 'registered':
            raise AssertionError(answer)
        return answer['revision']

    def approve(self, draft):
        answer = self.desk('/review', copy_id=draft['copy_id'], revision=draft['revision'],
                           reviewer='周老师', approved=True)
        if answer['state'] != 'reviewed':
            raise AssertionError(answer)
        return answer['review']

    def release(self, draft, prompt_id='P', programme='R'):
        return self.desk('/release', programme=programme, prompt_id=prompt_id,
                         copy_id=draft['copy_id'], revision=draft['revision'])

    def prepare(self, programme='R', prompt_id='P'):
        if self.open(programme)['state'] != 'open':
            raise AssertionError('sample did not open')
        draft = self.register()
        self.approve(draft)
        answer = self.release(draft, prompt_id, programme)
        if answer['state'] != 'released':
            raise AssertionError(answer)
        return answer['copy']

    def admit(self, request_id, beat, prompt_id='P', programme='R'):
        return self.desk('/admit', programme=programme, request_id=request_id, prompt_id=prompt_id, beat=beat)

    def walk(self, start, stop, programme='R'):
        ticks = []
        for beat in range(start, stop + 1):
            result = self.playout('/tick', programme=programme, beat=beat)
            if result['state'] != 'advanced' or result['beat'] != beat:
                raise AssertionError(result)
            ticks.append(result)
        return ticks


def scenario(case_id, given, expected, actual, downstream_expected, downstream_actual, paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id, 'input': given, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': paths, 'oracle': oracle,
    }, ensure_ascii=False, sort_keys=True))
