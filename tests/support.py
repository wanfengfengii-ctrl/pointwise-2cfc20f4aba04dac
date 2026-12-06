import json
import unittest
from contextlib import closing, contextmanager
from html.parser import HTMLParser
from http.client import HTTPConnection
from threading import Thread
from urllib.parse import urlencode

from fitting.observations import MarkReading
from fitting.session import open_fit, read_marks
from plates.edition import freeze, parse_layout
from plates.layout import Cell
from workbench.http import connect_database, initialize_database, make_server


def daily_layout():
    return {'size': 3, 'layers': {'red': [[0, 0]], 'blue': [[0, 0]]}, 'marks': [
        {'cell': [0, 0], 'code': '梨'}, {'cell': [2, 2], 'code': '月'},
    ]}


def ambiguous_layout():
    return {'size': 3, 'layers': {'red': [[0, 0], [1, 1], [2, 2]], 'blue': [[1, 1], [0, 2]]}, 'marks': [
        {'cell': [0, 0], 'code': '梅'}, {'cell': [2, 2], 'code': '梅'},
    ]}


class WorkshopCase(unittest.TestCase):
    def setUp(self):
        self.db = connect_database(':memory:')
        self.addCleanup(self.db.close)
        initialize_database(self.db)

    def setup_fit(self, layout=None, *, observe=True):
        edition = freeze(self.db, *parse_layout(daily_layout() if layout is None else layout))
        fit = open_fit(self.db, edition.edition_id)
        if observe:
            mark = edition.marks[0]
            fit = read_marks(self.db, fit.fit_id, MarkReading(Cell(0, 0), mark.code))
        return edition, fit


class _ConfirmFields(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_form = False
        self.fields = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'form':
            self.in_form = attrs.get('id') == 'confirm' and attrs.get('action') == '/confirm'
        if tag == 'input' and self.in_form and attrs.get('type') == 'hidden':
            self.fields[attrs['name']] = attrs['value']

    def handle_endtag(self, tag):
        if tag == 'form':
            self.in_form = False


def confirmation_fields(html):
    parser = _ConfirmFields()
    parser.feed(html)
    if set(parser.fields) != {'action_id', 'fit_id', 'x', 'y', 'layer'}:
        raise AssertionError(f'不完整的工作页确认表单 {parser.fields}')
    return parser.fields


class Browser:
    def __init__(self, port):
        self.connection = HTTPConnection('127.0.0.1', port, timeout=5)

    def close(self):
        self.connection.close()

    def request(self, method, path, body=None, content_type=None):
        headers = {'Content-Type': content_type} if content_type else {}
        self.connection.request(method, path, body=body, headers=headers)
        response = self.connection.getresponse()
        content = response.read().decode('utf-8')
        if response.headers.get_content_type() == 'application/json':
            content = json.loads(content)
        return response.status, content

    def get(self, path):
        return self.request('GET', path)

    def post(self, path, data):
        return self.request('POST', path, json.dumps(data).encode('utf-8'), 'application/json')

    def submit(self, fields):
        return self.request('POST', '/confirm', urlencode(fields).encode('ascii'), 'application/x-www-form-urlencoded')

    def submit_empty(self, path):
        return self.request('POST', path, b'', 'application/x-www-form-urlencoded')


@contextmanager
def running_workbench(path):
    with make_server(path, port=0) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        thread.start()
        try:
            with closing(Browser(server.server_port)) as learner, closing(Browser(server.server_port)) as assistant:
                yield learner, assistant
        finally:
            server.shutdown()
            thread.join()


def scenario(case_id, input_data, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id, 'input': input_data, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': code_paths, 'oracle': oracle,
    }, ensure_ascii=False))
