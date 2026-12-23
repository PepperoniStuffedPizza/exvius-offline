"""Exvius effect viewer: browse and play every attack effect of the game in your browser.

    python source/effect_viewer/viewer.py --packs "D:/exvius packs"

The folder holds the game data packs, either as the downloaded .zip files or extracted. The packs
are only read. Everything runs on this computer; nothing is uploaded or downloaded.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
REPOSITORY = HERE.parents[1]
LIBRARY = 'lib/arm64-v8a/libgame.so'
PAGE_FILES = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
              '/style.css': ('style.css', 'text/css; charset=utf-8')}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != 'nt'        # on Windows this would let two viewers share the port


def newest_apk():
    found = []
    for path in (REPOSITORY / 'release').glob('*.apk'):
        match = re.search(r'v(\d+)\.(\d+)\.(\d+)', path.name)
        if match:
            found.append((tuple(map(int, match.groups())), path))
    return max(found)[1] if found else None


def game_library(apk):
    try:
        with zipfile.ZipFile(apk) as z:
            return z.read(LIBRARY)
    except zipfile.BadZipFile:
        raise SystemExit('%s is not a complete APK. If you use Git LFS or a partial download, fetch it again.' % apk)
    except KeyError:
        raise SystemExit('%s has no %s inside.' % (apk, LIBRARY))


def handler(packs, player, listing):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *_):
            pass

        def _send(self, body, kind, status=200, cache='no-store'):
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', cache)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urlsplit(self.path)
            try:
                if url.path in PAGE_FILES:
                    name, kind = PAGE_FILES[url.path]
                    self._send((HERE / 'web' / name).read_bytes(), kind)
                elif url.path == '/api/list':
                    self._send(listing, 'application/json')
                elif url.path == '/api/texture':
                    data = packs.read(parse_qs(url.query).get('name', [''])[0])
                    if data is None:
                        self._send(b'', 'text/plain', 404)
                    else:
                        self._send(data, 'image/png', cache='max-age=86400')
                elif url.path == '/api/play':
                    index = int(parse_qs(url.query).get('id', ['-1'])[0])
                    if not 0 <= index < len(player.catalog.entries):
                        self._send(b'', 'text/plain', 404)
                    else:
                        self._stream(player.play(index))
                else:
                    self._send(b'', 'text/plain', 404)
            except (ConnectionError, TimeoutError):
                self.close_connection = True             # the browser moved on to another effect
            except ValueError as error:
                self._send(str(error).encode(), 'text/plain; charset=utf-8', 400)

        def _stream(self, records):
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            try:
                for data in records:
                    self.wfile.write(b'%x\r\n' % len(data) + data + b'\r\n')
                self.wfile.write(b'0\r\n\r\n')
            finally:
                records.close()

    return Handler


def main():
    parser = argparse.ArgumentParser(description='Browse and play every battle effect of the game.')
    parser.add_argument('--packs', required=True, help='folder with the game data packs (.zip files or extracted)')
    parser.add_argument('--apk', type=Path, help='game APK to take the effect engine from (default: newest in release/)')
    parser.add_argument('--port', type=int, default=8377)
    parser.add_argument('--no-browser', action='store_true', help='only print the address')
    options = parser.parse_args()
    try:
        import unicorn  # noqa: F401
    except ImportError:
        raise SystemExit('One package is missing. Install it with:\n\n    "%s" -m pip install unicorn\n' % sys.executable)
    from catalog import Catalog
    from packs import PackError, Packs
    from player import Player

    apk = options.apk or newest_apk()
    if apk is None or not apk.is_file():
        raise SystemExit('No game APK was found. Pass one with --apk.')
    started = time.time()
    print('Reading the packs in %s ...' % options.packs, flush=True)
    try:
        packs = Packs(options.packs)
        catalog = Catalog(packs)
        player = Player(packs, catalog, game_library(apk))
    except PackError as error:
        raise SystemExit(str(error))
    for problem in packs.problems:
        print('Note: ' + problem)
    if not any('clauses' in entry for entry in catalog.entries):
        print('Note: the skill tables were not found, so only single effects are listed. '
              'They are in the exvius-content packs.')
    listing = json.dumps(catalog.listing(), ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    try:
        server = Server(('127.0.0.1', options.port), handler(packs, player, listing))
    except OSError:
        raise SystemExit('Port %d is in use. Is the viewer already open? Otherwise pass --port.' % options.port)
    address = 'http://127.0.0.1:%d/' % options.port
    print('%d effects ready in %.0f seconds: %s\nPress Ctrl+C to stop.'
          % (len(catalog.entries), time.time() - started, address), flush=True)
    if not options.no_browser:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
