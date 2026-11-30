import argparse
import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

from playout.clock import initialize_clock, read_clock, tick
from playout.flex import FlexCommand, FlexInbox
from playout.inbox import CommandInbox, PlayCommand
from playout.receipts import ReceiptLedger
from programme.lineup import LineupStore
from programme.opening import open_programme
from programme.segments import is_beat
from programme.shift import get_shift


class BadInput(ValueError):
    pass


class PeerUnavailable(Exception):
    pass


@contextmanager
def database(path):
    with closing(sqlite3.connect(path, timeout=5)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys = ON')
        yield connection


@contextmanager
def transaction(connection, *, write=True):
    connection.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    with connection:
        yield


def decode(body, *names):
    if not isinstance(body, dict) or set(body) != set(names):
        raise BadInput(f'expected fields: {", ".join(names)}')
    for name, value in body.items():
        if name in {'lineup', 'command'}:
            continue
        if name == 'approved':
            if type(value) is not bool:
                raise BadInput('approved must be a boolean')
        elif name in {'beat', 'revision', 'early_beat', 'late_beat'}:
            if not is_beat(value) or (name == 'revision' and value < 1):
                raise BadInput(f'invalid {name}')
        elif not isinstance(value, str) or not value.strip():
            raise BadInput(f'{name} must be a nonempty string')
        else:
            try:
                value.encode('utf-8')
            except UnicodeEncodeError as error:
                raise BadInput(f'{name} must be valid Unicode') from error
    return body


def request_json(url, path, body):
    request = Request(
        url.rstrip('/') + path, json.dumps(body).encode('utf-8'),
        {'Content-Type': 'application/json'}, method='POST',
    )
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(request, timeout=3) as response:
            result = json.load(response)
    except (URLError, OSError, ValueError) as error:
        raise PeerUnavailable(path) from error
    if not isinstance(result, dict) or not isinstance(result.get('state'), str):
        raise PeerUnavailable(path)
    return result


class JsonHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 1024 * 1024:
                raise BadInput('invalid body length')
            body = json.loads(self.rfile.read(length).decode('utf-8'))
            if not isinstance(body, dict):
                raise BadInput('JSON object required')
        except (ValueError, UnicodeError) as error:
            self.write_json(400, {'state': 'bad_input', 'detail': str(error)})
            return
        try:
            result = self.dispatch(self.path, body)
        except BadInput as error:
            self.write_json(400, {'state': 'bad_input', 'detail': str(error)})
        except PeerUnavailable:
            self.write_json(503, {'state': 'unavailable'})
        else:
            if result is None:
                self.write_json(404, {'state': 'not_found'})
            else:
                self.write_json(200, result)

    def write_json(self, status, value):
        data = json.dumps(value, ensure_ascii=True).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            return

    def log_message(self, format, *args):
        return


def server_for(handler, host, port):
    return ThreadingHTTPServer((host, port), handler)


class PlayoutHandler(JsonHandler):
    def dispatch(self, path, body):
        with database(self.server.db_path) as connection:
            write = path in {'/open', '/tick', '/receive', '/withdraw-known', '/flex-receive'}
            with transaction(connection, write=write):
                return self.handle_playout(connection, path, body)

    def handle_playout(self, connection, path, body):
        lineups = LineupStore(connection)
        receipts = ReceiptLedger(connection)
        inbox = CommandInbox(connection)
        if path == '/open':
            params = decode(body, 'programme', 'lineup')
            return open_programme(lineups, params['programme'], params['lineup'])
        if path == '/tick':
            body = dict(body)
            preference = body.pop('preference', None)
            if preference is not None and preference not in {'early', 'late'}:
                raise BadInput('preference must be early or late')
            return tick(connection, lineups, inbox, receipts,
                        **decode(body, 'programme', 'beat'), preference=preference)
        if path == '/receive':
            source = decode(body, 'command')['command']
            command = PlayCommand(**decode(source, *PlayCommand.__dataclass_fields__))
            lineup = lineups.get(command.programme)
            current = read_clock(connection, command.programme)
            return inbox.receive(command, lineup, current)
        if path == '/flex-receive':
            source = decode(body, 'command')['command']
            command = FlexCommand(**decode(source, *FlexCommand.__dataclass_fields__))
            lineup = lineups.get(command.programme)
            current = read_clock(connection, command.programme)
            return FlexInbox(connection).receive(command, lineup, current)
        if path in {'/lookup', '/withdraw-known'}:
            params = decode(body, 'programme', 'request_id')
            if path == '/withdraw-known':
                return inbox.withdraw_known(**params)
            return inbox.outcome(inbox.get(**params))
        if path == '/flex-lookup':
            params = decode(body, 'programme', 'request_id')
            return FlexInbox(connection).outcome(FlexInbox(connection).get(**params))
        if path in {'/lineup', '/evidence'}:
            programme = decode(body, 'programme')['programme']
            shift = get_shift(lineups, programme)
            if shift['state'] == 'not_found':
                return shift
            shift['current'] = read_clock(connection, programme)
            if path == '/evidence' and shift['state'] == 'finished':
                shift['receipts'] = [asdict(receipt) for receipt in receipts.list_aired(programme)]
            return shift
        return None


def make_playout_server(db_path, host='127.0.0.1', port=0):
    with database(db_path) as connection, transaction(connection):
        LineupStore(connection).initialize()
        initialize_clock(connection)
        CommandInbox(connection).initialize()
        FlexInbox(connection).initialize()
        ReceiptLedger(connection).initialize()
    server = server_for(PlayoutHandler, host, port)
    server.db_path = db_path
    return server


def serve_playout(db_path, host='127.0.0.1', port=8761):
    with make_playout_server(db_path, host, port) as server:
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description='Community radio playout service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8761)
    args = parser.parse_args()
    serve_playout(args.db, port=args.port)


if __name__ == '__main__':
    main()
