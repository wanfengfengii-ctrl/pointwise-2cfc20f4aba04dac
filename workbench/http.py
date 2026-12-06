import argparse
import json
import sqlite3
from contextlib import closing
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from fitting.observations import reading_from_payload
from fitting.session import create_fit_tables, get_fit_record, list_fits, open_fit, read_marks
from plates.edition import create_edition_tables, freeze, get_edition, parse_layout
from plates.layout import Cell, InvalidLayout
from plates.templates import create_template_tables, get_template, save_template
from press.ledger import create_press_tables
from press.receipt import get_receipt
from press.rig import PressRig
from press.strike import StrikeConflict
from review.archive import get_review_packet
from review.signoff import ReviewRejected, accept_impression, create_signoff_tables
from workbench.choices import Choice
from workbench.confirmation import confirm
from workbench.forms import create_form_tables, parse_choice_form, parse_confirmation_form, positive_identifier, single_fields
from workbench.paper import (confirm_paper, create_paper_tables, edition_fit_id,
                             get_paper_for_fit, get_paper_signoff, guard_legacy_review, paper_panel,
                             register_paper, review_paper)
from workbench.samples import initialize_samples
from workbench.view import page, preview, render_preview


def connect_database(path):
    db = sqlite3.connect(path)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_database(db):
    with db:
        db.execute('BEGIN IMMEDIATE')
        create_template_tables(db)
        create_edition_tables(db)
        create_fit_tables(db)
        create_form_tables(db)
        create_press_tables(db)
        create_signoff_tables(db)
        create_paper_tables(db)


def _required(value, description):
    if value is None:
        raise KeyError(description)
    return value


class WorkbenchHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send(self, status, content, media_type):
        data = content.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', f'{media_type}; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status, payload):
        self._send(status, json.dumps(payload, ensure_ascii=False), 'application/json')

    def _html(self, content):
        self._send(200, content, 'text/html')

    def _html_status(self, status, content):
        self._send(status, content, 'text/html')

    def _rig(self):
        return PressRig(f'{self.server.database_path}.press')

    def _empty_form(self):
        body = self._body('application/x-www-form-urlencoded')
        fields = single_fields(body)
        if fields:
            raise InvalidLayout('该表单不接受字段')

    def _body(self, media_type):
        if self.headers.get_content_type() != media_type:
            raise InvalidLayout(f'请求须使用 {media_type}')
        length = self.headers.get('Content-Length', '0')
        if not length.isascii() or not length.isdecimal() or len(length) > 6 or int(length) > 65536:
            raise InvalidLayout('请求长度无效')
        raw = self.rfile.read(int(length))
        return raw.decode('utf-8')

    def _object(self):
        data = json.loads(self._body('application/json'))
        if not isinstance(data, dict):
            raise InvalidLayout('JSON 须为对象')
        return data

    def do_GET(self):
        self._dispatch(self._get)

    def do_POST(self):
        self._dispatch(self._post)

    def _dispatch(self, route):
        try:
            url = urlsplit(self.path)
            path = url.path.strip('/').split('/')
            with closing(connect_database(self.server.database_path)) as db:
                route(db, path, url.query)
        except KeyError as error:
            self._json(404, {'error': str(error.args[0])})
        except StrikeConflict as error:
            self._json(409, {'error': str(error)})
        except ReviewRejected as error:
            self._json(422, {'error': str(error)})
        except ValueError as error:
            self._json(400, {'error': str(error)})
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            self._json(503, {'error': '工作台暂忙，可以重送原请求'})

    def _get(self, db, path, query):
        match path:
            case ['']:
                links = []
                for fit_id, edition_id, sample in list_fits(db):
                    label = {'daily': '日常试装', 'ambiguous': '同形标记试装'}.get(sample, '试装')
                    links.append(f'<li><a href="/workbench?fit_id={fit_id}">{label} {fit_id} · 冻结版 {edition_id}</a></li>')
                listing = '<ul>' + ''.join(links) + '</ul>' if links else '<p>暂无试装。请先准备校样并开试装。</p>'
                self._html(page('套色定位工作台', '<main><h1>套色定位工作台</h1>' + listing + '</main>'))
            case ['templates']:
                name = single_fields(query).get('name')
                self._json(200, get_template(db, name).payload())
            case ['editions', edition_id]:
                self._json(200, get_edition(db, positive_identifier(edition_id, '版号')).payload())
            case ['fits', fit_id]:
                self._json(200, get_fit_record(db, positive_identifier(fit_id, '试装号')).payload())
            case ['workbench']:
                fields = single_fields(query)
                fit_id = positive_identifier(fields.get('fit_id'), '试装号')
                choice = parse_choice_form(fields) if {'x', 'y', 'layer'} & fields.keys() else None
                self._html(render_preview(preview(db, fit_id, choice), panel=paper_panel(db, fit_id)))
            case ['receipts', press_id]:
                item = get_receipt(db, positive_identifier(press_id, '压印号'))
                self._json(200, _required(item, '无正式回执').payload())
            case ['reviews', signoff_id]:
                item = get_review_packet(db, positive_identifier(signoff_id, '核收号'))
                self._json(200, _required(item, '无签存核收件').payload())
            case ['paper-reviews', signoff_id]:
                item = get_paper_signoff(db, positive_identifier(signoff_id, '签件号'))
                self._json(200, _required(item, '无整纸签件'))
            case _:
                raise KeyError('未知工作台入口')

    def _post(self, db, path, query):
        match path:
            case ['templates']:
                data = self._object()
                self._json(200, save_template(db, data.get('name'), *parse_layout(data)).payload())
            case ['freeze']:
                data = self._object()
                if 'template' in data:
                    if len(data) != 1:
                        raise InvalidLayout('选择工作版或提交完整校样字段')
                    draft = get_template(db, data['template'])
                    layout = draft.frame, draft.layers, draft.marks
                else:
                    layout = parse_layout(data)
                self._json(201, freeze(db, *layout).payload())
            case ['fits']:
                edition_id = positive_identifier(self._object().get('edition_id'), '版号')
                self._json(201, open_fit(db, edition_id).payload())
            case ['fits', fit_id, 'readings']:
                fit_id = positive_identifier(fit_id, '试装号')
                if get_paper_for_fit(db, fit_id) is not None:
                    raise StrikeConflict('外接压台纸登记后固定版和放向，拒收追加实读')
                self._json(201, read_marks(db, fit_id, reading_from_payload(self._object())).payload())
            case ['fits', fit_id, 'press-paper']:
                fit_id = positive_identifier(fit_id, '试装号')
                self._empty_form()
                registered = register_paper(db, fit_id, self._rig())
                content = page('外接压台纸已登记', f'''<main data-state="registered"><h1>外接压台纸已登记</h1>
<p>试装 {registered.fit_id} · 放向 {registered.orientation.value}</p>
<p><a href="/workbench?fit_id={registered.fit_id}">回到该试装工作页</a></p></main>''')
                self._html_status(201, content)
            case ['fits', fit_id, 'paper-review']:
                fit_id = positive_identifier(fit_id, '试装号')
                self._empty_form()
                result = review_paper(db, fit_id)
                if result.state == 'pending':
                    content = page('整纸核收待查', '<main data-state="inquiry"><h1>尚有待查指令</h1>'
                                   f'<p>试装 {fit_id} 仍有待查实压，暂不能签存。</p>'
                                   f'<p><a href="/workbench?fit_id={fit_id}">回到该试装工作页</a></p></main>')
                    self._html_status(202, content)
                    return
                payload = result.payload
                content = page('整纸签存完成', f'''<main data-state="signed"><h1>整纸签存完成</h1>
<p>签件号 <span id="signoff-id">{payload['signoff_id']}</span></p>
<p><a href="/paper-reviews/{payload['signoff_id']}">查阅整纸签件</a></p></main>''')
                self._html_status(201, content)
            case ['confirm']:
                fields = single_fields(self._body('application/x-www-form-urlencoded'))
                form = parse_confirmation_form(fields)
                if get_paper_for_fit(db, form.fit_id) is not None:
                    self._answer_paper_confirm(db, form)
                    return
                result = confirm(db, form)
                if result.receipt is None:
                    self._html(render_preview(result.preview, review_required=result.state == 'review'))
                    return
                result_ink = result.receipt.impression
                cell = result_ink.paper_cell
                self._html(page('压印成功', f'''<main data-state="accepted"><h1>压印成功</h1>
<p>压印号 <span id="press-id">{result_ink.press_id}</span></p>
<p>纸面 ({cell.x}, {cell.y}) · {escape(result_ink.layer)}</p>
<p><a href="/receipts/{result_ink.press_id}">读取正式回执</a></p></main>'''))
            case ['reviews']:
                data = self._object()
                edition_id = positive_identifier(data.get('edition_id'), '版号')
                press_id = positive_identifier(data.get('press_id'), '压印号')
                impression = db.execute('SELECT fit_id FROM impressions WHERE press_id = ?', (press_id,)).fetchone()
                if impression is None:
                    guard_legacy_review(db, edition_fit_id(db, edition_id))
                else:
                    guard_legacy_review(db, impression[0])
                self._json(201, accept_impression(db, edition_id, press_id).payload())
            case _:
                raise KeyError('未知工作台入口')

    def _answer_paper_confirm(self, db, form):
        result = confirm_paper(db, form, self._rig())
        if result.state == 'accepted':
            result_ink = result.receipt.impression
            cell = result_ink.paper_cell
            self._html(page('压印成功', f'''<main data-state="accepted"><h1>压印成功</h1>
<p>压印号 <span id="press-id">{result_ink.press_id}</span></p>
<p>纸面 ({cell.x}, {cell.y}) · {escape(result_ink.layer)}</p>
<p><a href="/receipts/{result_ink.press_id}">读取正式回执</a></p></main>'''))
            return
        inquiry = result.state == 'inquiry'
        content = render_preview(result.preview, review_required=result.state == 'review',
                                 inquiry=inquiry, panel=paper_panel(db, form.fit_id))
        if inquiry:
            self._html_status(202, content)
        else:
            self._html(content)


class WorkbenchServer(ThreadingHTTPServer):
    def __init__(self, address, db_path):
        self.database_path = db_path
        super().__init__(address, WorkbenchHandler)


def make_server(db_path, host='127.0.0.1', port=8000):
    with closing(connect_database(db_path)) as db:
        initialize_database(db)
    return WorkbenchServer((host, port), db_path)


def serve(db_path, host='127.0.0.1', port=8000):
    with make_server(db_path, host, port) as server:
        print(f'套色定位工作台 http://{host}:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


def _demo(db):
    keys = initialize_samples(db)
    current = preview(db, keys.daily_fit, Choice(Cell(0, 0), 'red'))
    result = confirm(db, current.form)
    if result.receipt is None:
        raise RuntimeError('日常样例未成功确认')
    first = result.receipt
    retrieved = get_receipt(db, first.press_id)
    signoff = accept_impression(db, keys.daily_edition, first.press_id)
    packet = get_review_packet(db, signoff.signoff_id)
    actual = [hit.payload() for hit in retrieved.impression.ink_hits]
    expected = [{'cell': [0, 0], 'layer': 'red'}]
    downstream = packet.signoff.report.payload()
    expected_review = {'is_match': False, 'layers': [
        {'layer': 'blue', 'missing': [[0, 0]], 'extra': []},
        {'layer': 'red', 'missing': [], 'extra': []},
    ]}
    if actual != expected or downstream != expected_review or first != retrieved or packet.receipt != first:
        raise RuntimeError('实压或逐层核收与日常样例不符')
    print(f'压印号 {first.press_id}，纸面左上红层已着色。核收号 {signoff.signoff_id}，纸面左上缺蓝层。')
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'n7', 'input': {'edition': packet.edition.payload(), 'table_cell': [0, 0], 'layer': 'red'},
        'expected': expected, 'actual': actual, 'downstream_expected': expected_review,
        'downstream_actual': downstream,
        'code_paths': ['workbench/confirmation.py', 'press/overprint.py', 'press/receipt.py',
                       'review/comparison.py', 'review/signoff.py', 'review/archive.py'],
        'oracle': '样例的非对称标记只支持正放。两层都在左上有格，单压红层后逐层手减应只缺蓝层左上。',
    }, ensure_ascii=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description='榆桥社区版画工坊套色工作台')
    commands = parser.add_subparsers(dest='command', required=True)
    initialize = commands.add_parser('init')
    initialize.add_argument('--db', type=Path, default=Path('workshop.sqlite3'))
    start = commands.add_parser('serve')
    start.add_argument('--db', type=Path, default=Path('workshop.sqlite3'))
    start.add_argument('--host', default='127.0.0.1')
    start.add_argument('--port', type=int, default=8000)
    commands.add_parser('demo')
    args = parser.parse_args(argv)
    if args.command == 'serve':
        serve(args.db, args.host, args.port)
    elif args.command == 'init':
        with closing(connect_database(args.db)) as db:
            initialize_database(db)
            keys = initialize_samples(db)
            print(f'日常试装 {keys.daily_fit}，同形标记试装 {keys.ambiguous_fit}')
    else:
        with TemporaryDirectory() as directory, closing(connect_database(Path(directory) / 'demo.sqlite3')) as db:
            initialize_database(db)
            _demo(db)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
