import argparse
from dataclasses import asdict
from threading import Lock

from desk.admission import admit
from desk.flex import FlexLedger, admit_flex, flex_status
from desk.status import RequestLedger, request_status
from desk.withdrawal import withdraw
from handover.history import ReportHistory, read_report
from handover.seal import seal
from materials.archive import FrozenCopyStore
from materials.drafts import create_revision, initialize_drafts, read_revision
from materials.preview import make_preview
from materials.release import release_copy
from materials.review import initialize_reviews, record_review
from playout.http import JsonHandler, PeerUnavailable, database, decode, request_json, server_for, transaction


class PlayoutClient:
    def __init__(self, url):
        self.url = url.rstrip('/')

    def call(self, path, **body):
        try:
            return request_json(self.url, path, body)
        except PeerUnavailable:
            return None

    def lineup(self, programme):
        return self.call('/lineup', programme=programme)

    def receive(self, command):
        return self.call('/receive', command=command)

    def lookup(self, programme, request_id):
        return self.call('/lookup', programme=programme, request_id=request_id)

    def withdraw_known(self, programme, request_id):
        return self.call('/withdraw-known', programme=programme, request_id=request_id)

    def flex_receive(self, command):
        return self.call('/flex-receive', command=command)

    def flex_lookup(self, programme, request_id):
        return self.call('/flex-lookup', programme=programme, request_id=request_id)

    def evidence(self, programme):
        return self.call('/evidence', programme=programme)


class DeskHandler(JsonHandler):
    def dispatch(self, path, body):
        if path == '/open':
            response = self.server.peer.call('/open', **decode(body, 'programme', 'lineup'))
            return response if response is not None else {'state': 'pending', 'reason': 'playout_unavailable'}
        if path == '/lineup':
            response = self.server.peer.lineup(**decode(body, 'programme'))
            return response if response is not None else {'state': 'pending', 'reason': 'playout_unavailable'}
        with database(self.server.db_path) as connection:
            return self.handle_desk(connection, path, body)

    def handle_desk(self, connection, path, body):
        archive = FrozenCopyStore(connection)
        peer = self.server.peer
        if path == '/revision':
            params = decode(body, 'copy_id', 'text')
            with transaction(connection):
                revision = create_revision(connection, **params)
            return {'state': 'registered', 'revision': asdict(revision)}
        if path == '/get_revision':
            revision = read_revision(connection, **decode(body, 'copy_id', 'revision'))
            if revision is None:
                return {'state': 'not_found'}
            return {'state': 'found', 'revision': asdict(revision)}
        if path == '/review':
            params = decode(body, 'copy_id', 'revision', 'reviewer', 'approved')
            with transaction(connection):
                state, decision = record_review(connection, **params)
            result = {'state': state}
            if decision is not None:
                result['review'] = asdict(decision)
            return result
        if path == '/preview':
            state, preview = make_preview(connection, **decode(body, 'copy_id', 'revision'))
            return {'state': state} if preview is None else {'state': state, 'preview': asdict(preview)}
        if path == '/release':
            params = decode(body, 'programme', 'copy_id', 'revision', 'prompt_id')
            return release_copy(archive, peer.lineup, **params)
        if path == '/frozen':
            copy = archive.get(**decode(body, 'prompt_id'))
            return {'state': 'not_found'} if copy is None else {'state': 'found', 'copy': asdict(copy)}
        if path in {'/admit', '/withdraw', '/status'}:
            return self.handle_request(RequestLedger(connection), archive, path, body)
        if path in {'/admit-flex', '/flex-status'}:
            return self.handle_flex(RequestLedger(connection), archive, path, body)
        if path == '/seal':
            params = decode(body, 'programme', 'report_id')
            return seal(ReportHistory(connection), archive, peer.evidence, **params)
        if path == '/read_report':
            return read_report(ReportHistory(connection), **decode(body, 'report_id'))
        return None

    def handle_request(self, ledger, archive, path, body):
        names = ('programme', 'request_id')
        if path == '/admit':
            names += ('prompt_id', 'beat')
        params = decode(body, *names)
        with self.server.gate_guard:
            gate = self.server.programme_gates.setdefault(params['programme'], Lock())
        peer = self.server.peer
        with gate:
            if path == '/admit':
                return admit(ledger, archive, peer, **params)
            if path == '/withdraw':
                return withdraw(ledger, peer.withdraw_known, **params)
            return request_status(ledger, peer.lookup, **params)

    def handle_flex(self, ledger, archive, path, body):
        names = ('programme', 'request_id')
        if path == '/admit-flex':
            names += ('prompt_id', 'early_beat', 'late_beat')
        params = decode(body, *names)
        with self.server.gate_guard:
            gate = self.server.programme_gates.setdefault(params['programme'], Lock())
        flex_ledger = FlexLedger(ledger.connection)
        peer = self.server.peer
        with gate:
            if path == '/admit-flex':
                return admit_flex(ledger, flex_ledger, archive, peer, **params)
            return flex_status(flex_ledger, peer, **params)


def make_desk_server(db_path, playout_url, host='127.0.0.1', port=0):
    with database(db_path) as connection, transaction(connection):
        initialize_drafts(connection)
        initialize_reviews(connection)
        FrozenCopyStore(connection).initialize()
        RequestLedger(connection).initialize()
        FlexLedger(connection).initialize()
        ReportHistory(connection).initialize()
    server = server_for(DeskHandler, host, port)
    server.db_path = db_path
    server.peer = PlayoutClient(playout_url)
    server.gate_guard = Lock()
    server.programme_gates = {}
    return server


def serve_desk(db_path, playout_url, host='127.0.0.1', port=8760):
    with make_desk_server(db_path, playout_url, host, port) as server:
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description='Community radio desk service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--playout', required=True)
    parser.add_argument('--port', type=int, default=8760)
    args = parser.parse_args()
    serve_desk(args.db, args.playout, port=args.port)


if __name__ == '__main__':
    main()
