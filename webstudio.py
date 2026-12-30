"""The Resonate studio window: a local web interface over Resonate's sound engine.

Everything is served from 127.0.0.1 to this window only. Requests need a one-time key, so other
programs' web pages can't reach it.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import getpass
import hashlib
import io
import json
import math
import mimetypes
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, quote, unquote, urlsplit
import wave

import numpy as np
import resonate_cli as core
import sound
from mixing import clip_length, mix_command, tempo_filters

WEB = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))/'web'
ROOT = Path.home()/'Music'/'Resonate'
FOLDERS = {'Beats': 'Beat', 'Recordings': 'Recording', 'Samples': 'Audio', 'Exports': 'Audio', 'AI': 'Audio', 'Stems': 'Audio',
           'Projects': 'Project'}
PROJECT = '.resonate.json'
MAX_UPLOAD = 1024**3
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


class Problem(ValueError):
    """Something the person can fix; its text is shown in the window."""


def wav_bytes(samples):
    data = (np.clip(samples, -1, 1)*32767).astype('<i2')
    stream = io.BytesIO()
    with wave.open(stream, 'wb') as out:
        out.setnchannels(1 if data.ndim == 1 else data.shape[1])
        out.setsampwidth(2)
        out.setframerate(sound.RATE)
        out.writeframes(data.tobytes())
    return stream.getvalue()


def free_path(folder, name, ext):
    """A new path in Music/Resonate/<folder>; never one that exists."""
    root = ROOT/folder
    root.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[^\w \-().]', '', name).strip(' .')[:80] or 'Untitled'
    if re.fullmatch(r'(?i)con|prn|aux|nul|com\d|lpt\d', stem):
        stem += ' audio'
    path, n = root/(stem+ext), 2
    while path.exists():
        path, n = root/f'{stem} {n}{ext}', n+1
    return path


def inside(path):
    """Only files in the Resonate folder can be renamed, trashed or opened as projects."""
    file = Path(path).resolve()
    if ROOT.resolve() not in file.parents or not file.is_file():
        raise Problem('That file is no longer in your library.')
    return file


def check_project(data):
    try:
        tracks, clips = data['tracks'], data['clips']
        for t in tracks:
            assert isinstance(t['name'], str) and isinstance(t['mute'], bool) and isinstance(t['solo'], bool)
            assert 0 <= t['volume'] <= 1.5 and -1 <= t['pan'] <= 1
        for c in clips:
            assert isinstance(c['track'], int) and 0 <= c['track'] < len(tracks) and isinstance(c['reverse'], bool)
            numbers = [c[k] for k in ('duration', 'in', 'out', 'offset', 'fade_in', 'fade_out', 'speed')]
            assert all(isinstance(v, (int, float)) and math.isfinite(v) and v >= 0 for v in numbers)
            assert c['in'] < c['out'] <= c['duration']+.05
            tempo_filters(c['speed'])
        if data.get('beat'):
            sound.validate(data['beat'])
    except (AssertionError, KeyError, TypeError, ValueError):
        raise Problem('This project has settings Resonate can\'t read.') from None
    return data


def upgrade(data):
    """Version 1 projects had one clip per row and no track settings."""
    if not isinstance(data, dict) or not isinstance(data.get('clips'), list):
        raise Problem('This is not a Resonate project.')
    for i, clip in enumerate(data['clips']):
        clip.setdefault('speed', 1.); clip.setdefault('reverse', False)
        if data.get('tracks') is None:
            clip['track'] = i
    if data.get('tracks') is None:
        data['tracks'] = [core.new_track(i+1) for i in range(len(data['clips']))]
    return check_project(data)


class Studio:
    def __init__(self, queued=()):
        self.queued = [str(Path(p).resolve()) for p in queued if Path(p).is_file()]
        self.cache = Path(tempfile.mkdtemp(prefix='resonate-'))
        self.durations = {}
        self.lock = threading.Lock()
        self.job = {'state': 'idle'}
        self.proc = None

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
        shutil.rmtree(self.cache, ignore_errors=True)

    # ---- what the window asks for ----
    def state(self, _):
        saved = None
        try:
            saved = upgrade(json.loads((ROOT/'.autosave.json').read_text(encoding='utf-8')))
            saved['clips'] = [c for c in saved['clips'] if os.path.isfile(c['path'])]
        except (OSError, ValueError):
            pass
        queued, self.queued = self.queued, []
        try:
            user = getpass.getuser()
        except Exception:
            user = 'You'
        presets = {name: {'bpm': bpm, 'drums': {d: [int(c == 'x') for c in hits.get(d, '.'*16)] for d in sound.DRUMS}}
                   for name, (bpm, hits) in sound.PRESETS.items()}
        return {'user': user, 'folder': str(ROOT), 'queued': queued, 'autosave': saved, 'presets': presets,
                'pattern': sound.new_pattern(), 'waves': sound.WAVES, 'low': sound.LOW, 'high': sound.HIGH,
                'formats': [f.upper() for f in core.FORMATS]}

    def length(self, path):
        stat = path.stat()
        key = (str(path), stat.st_mtime_ns)
        if key not in self.durations:
            probe = core.run([core.ffmpeg(), '-hide_banner', '-i', str(path)]).stderr.decode(errors='replace')
            found = re.search(r'Duration: (\d+):(\d+):([\d.]+)', probe)
            self.durations[key] = int(found[1])*3600+int(found[2])*60+float(found[3]) if found else None
        return self.durations[key]

    def library(self, _):
        items = []
        for folder, kind in FOLDERS.items():
            root = ROOT/folder
            for path in root.rglob('*') if root.is_dir() else []:
                if not path.is_file() or path.name.startswith('.'):
                    continue
                project = path.name.endswith(PROJECT)
                if not project and path.suffix.lower() not in core.AUDIO:
                    continue
                items.append({'name': path.name[:-len(PROJECT)] if project else path.name, 'path': str(path),
                              'type': 'Project' if project else kind, 'seconds': None if project else self.length(path),
                              'added': path.stat().st_mtime})
        return {'items': sorted(items, key=lambda i: -i['added'])[:1000]}

    def clip(self, data):
        path = core.source(data['path'])
        duration, peaks = core.scan(path)
        return {'path': path, 'name': Path(path).name, 'duration': duration, 'peaks': peaks}

    def save_beat(self, data):
        pattern = sound.validate(data['pattern'])
        path = free_path('Beats', data.get('name') or 'Beat-'+time.strftime('%Y%m%d'), '.wav')
        sound.write_wav(path, sound.render(pattern))
        return self.clip({'path': str(path)})

    def autosave(self, data):
        ROOT.mkdir(parents=True, exist_ok=True)
        with self.lock:
            staging = ROOT/'.autosave.tmp'
            staging.write_text(json.dumps(check_project(data)), encoding='utf-8')
            os.replace(staging, ROOT/'.autosave.json')
        return {}

    def save_project(self, data):
        project = check_project(data['project'])
        path = inside(data['path']) if data.get('path') else free_path('Projects', data.get('name', 'Song'), PROJECT)
        if not path.name.endswith(PROJECT):
            raise Problem('That is not a Resonate project.')
        staging = path.with_name('.'+path.name+'.tmp')
        staging.write_text(json.dumps({**project, 'version': 2}), encoding='utf-8')
        os.replace(staging, path)
        return {'path': str(path), 'name': path.name[:-len(PROJECT)]}

    def open_project(self, data):
        path = inside(data['path'])
        try:
            project = upgrade(json.loads(path.read_text(encoding='utf-8')))
        except json.JSONDecodeError:
            raise Problem('This project file is damaged.') from None
        missing = sorted({Path(c['path']).name for c in project['clips'] if not os.path.isfile(c['path'])})
        project['clips'] = [c for c in project['clips'] if os.path.isfile(c['path'])]
        return {'project': project, 'path': str(path), 'name': path.name[:-len(PROJECT)], 'missing': missing}

    def export(self, data):
        project = check_project(data['project'])
        fmt = str(data['format']).lower()
        if fmt not in core.FORMATS:
            raise Problem('Choose another format.')
        for clip in project['clips']:
            core.source(clip['path'])
        path = free_path('Exports', data.get('name') or 'Song', '.'+fmt)
        core.encode(mix_command(core.ffmpeg(), project['clips'], '{out}', codec=core.FORMATS[fmt], tracks=project['tracks'],
                                master=bool(data.get('master'))), path)
        return {'path': str(path), 'name': path.name}

    def convert(self, data):
        fmt = str(data['format']).lower()
        if fmt not in core.FORMATS:
            raise Problem('Choose another format.')
        path = core.source(data['path'])
        result = free_path('Exports', Path(path).stem, '.'+fmt)
        core.encode([core.ffmpeg(), '-v', 'error', '-nostdin', '-y', '-i', path, '-vn', '-map_metadata', '0',
                     *core.FORMATS[fmt], '{out}'], result)
        return {'path': str(result), 'name': result.name}

    def rename(self, data):
        path = inside(data['path'])
        ext = PROJECT if path.name.endswith(PROJECT) else path.suffix
        name = str(data['name'])
        if name.lower().endswith(ext.lower()):
            name = name[:-len(ext)]
        target = free_path(str(path.parent.relative_to(ROOT.resolve())), name, ext)
        path.rename(target)
        return {'path': str(target)}

    def trash(self, data):
        """Moves to Music/Resonate/Trash, so nothing is lost by a wrong click."""
        path = inside(data['path'])
        ext = PROJECT if path.name.endswith(PROJECT) else path.suffix
        path.rename(free_path('Trash', path.name[:-len(ext)], ext))
        return {}

    def reveal(self, data):
        target = Path(data['path']).resolve() if data.get('path') else ROOT
        if target != ROOT and ROOT.resolve() not in target.parents:
            raise Problem('That file is outside your Resonate folder.')
        ROOT.mkdir(parents=True, exist_ok=True)
        if sys.platform == 'win32':
            subprocess.Popen(['explorer', '/select,', str(target)] if target.is_file() else ['explorer', str(target)])
        else:
            subprocess.Popen(['xdg-open', str(target.parent if target.is_file() else target)])
        return {}

    # ---- AI stem separation, using the optional engine ----
    def stems(self, data):
        from isolation import find_engine
        with self.lock:
            if self.job['state'] == 'running':
                raise Problem('Another separation is still running.')
            python = find_engine('Auto')
            if python is None:
                raise Problem('AI separation needs its engine first. Run setup-isolation.ps1 from the Resonate release page, '
                              'next to the app.')
            clip = dict(data['clip'], offset=0, fade_in=0, fade_out=0, track=0)
            check_project({'tracks': [core.new_track(1)], 'clips': [clip]})
            targets = {'Vocals': 'vocals', 'Instrumental': 'instrumental', 'All stems': 'all', 'Drums': 'drums', 'Bass': 'bass',
                       'Guitar': 'guitar', 'Piano': 'piano', 'Other': 'other'}
            self.job = {'state': 'running', 'text': 'Getting ready. The first use may download the AI model.'}
        threading.Thread(target=self.separate, args=(python, clip, targets[data['target']]), daemon=True).start()
        return self.job

    def separate(self, python, clip, target):
        from isolation_runtime import launch_engine
        try:
            prepared = self.cache/'separate.wav'
            done = core.run(mix_command(core.ffmpeg(), [clip], str(prepared), codec=['-c:a', 'pcm_s16le', '-ar', '44100']))
            if done.returncode:
                raise Problem('This clip could not be read.')
            folder = ROOT/'Stems'/(Path(clip['path']).stem[:60]+time.strftime(' %Y%m%d-%H%M%S'))
            folder.mkdir(parents=True)
            runner = WEB.parent/'isolation_runner.py'
            self.proc = launch_engine(python, [str(runner), str(prepared), str(folder), target, 'Auto'], stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, encoding='utf-8', errors='replace', creationflags=NO_WINDOW)
            paths, last = None, ''
            for line in self.proc.stdout:
                last = line.strip() or last
                if line.startswith('RESONATE:'):
                    self.job = {'state': 'running', 'text': line.split(':', 1)[1].strip()}
                elif line.startswith('STEMS:'):
                    paths = json.loads(line.split(':', 1)[1])
            if self.proc.wait() or not paths:
                raise Problem('Separation stopped: '+last[-200:])
            self.job = {'state': 'done', 'paths': paths}
        except Exception as error:
            self.job = {'state': 'failed', 'text': str(error)}

    def job_status(self, _):
        job = self.job
        if job['state'] in ('done', 'failed'):
            self.job = {'state': 'idle'}
        return job

    # ---- sound for the window to play ----
    def audio(self, path, speed, reverse):
        """A decoded WAV of the whole file, sped up or reversed the same way an export does it."""
        path = core.source(path)
        filters = ['areverse'] if reverse else []
        if speed != 1:
            filters += tempo_filters(speed)
        key = hashlib.sha256(f'{path}|{os.stat(path).st_mtime_ns}|{speed}|{reverse}'.encode()).hexdigest()[:24]
        result = self.cache/(key+'.wav')
        if not result.exists():
            core.encode([core.ffmpeg(), '-v', 'error', '-nostdin', '-y', '-i', path, '-vn', '-ac', '2', '-ar', '44100',
                         *(['-af', ','.join(filters)] if filters else []), '-c:a', 'pcm_s16le', '{out}'], result)
        return result

    def upload(self, name, kind, stream, size):
        if not 0 < size <= MAX_UPLOAD:
            raise Problem('Files must be smaller than 1 GB.')
        handle, staging = tempfile.mkstemp(dir=self.cache)
        with os.fdopen(handle, 'wb') as out:
            while size:
                block = stream.read(min(size, 1 << 20))
                if not block:
                    raise Problem('The file did not finish copying.')
                out.write(block); size -= len(block)
        try:
            if kind == 'recording':
                path = free_path('Recordings', 'Recording-'+time.strftime('%Y%m%d'), '.wav')
                core.encode([core.ffmpeg(), '-v', 'error', '-nostdin', '-y', '-i', staging, '-vn', '-ar', '48000',
                             '-c:a', 'pcm_s16le', '{out}'], path)
            else:
                file = Path(name.replace('\\', '/')).name
                if file.endswith(PROJECT):
                    data = upgrade(json.loads(Path(staging).read_text(encoding='utf-8')))
                    path = free_path('Projects', file[:-len(PROJECT)], PROJECT)
                    path.write_text(json.dumps(data), encoding='utf-8')
                    return {'project': str(path)}
                if Path(file).suffix.lower() not in core.AUDIO:
                    raise Problem(f'{file} is not an audio or video file Resonate can open.')
                try:
                    core.scan(staging)
                except ValueError:
                    raise Problem('No sound could be read from this file.') from None
                path = free_path('Samples', Path(file).stem, Path(file).suffix.lower())
                shutil.copyfile(staging, path)
            return self.clip({'path': str(path)})
        finally:
            os.remove(staging)

    ACTIONS = {'state': state, 'library': library, 'clip': clip, 'save_beat': save_beat, 'autosave': autosave,
               'save_project': save_project, 'open_project': open_project, 'export': export, 'convert': convert,
               'rename': rename, 'trash': trash, 'reveal': reveal, 'stems': stems, 'job': job_status}


def make_server(studio):
    key = secrets.token_urlsafe(32)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *_):
            pass

        def reply(self, code, body=b'', kind='application/json', extra=()):
            self.send_response(code)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "img-src 'self' data:; media-src 'self' blob:; frame-ancestors 'none'")
            for name, value in extra:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def allowed(self):
            host = f'127.0.0.1:{self.server.server_port}'
            origin = self.headers.get('Origin')
            cookie = f'resonate{self.server.server_port}={key}'
            return (self.headers.get('Host') == host and origin in (None, 'http://'+host)
                    and cookie in (self.headers.get('Cookie') or '').split('; '))

        def answer(self, work):
            try:
                work()
            except (Problem, ValueError, KeyError, TypeError) as error:
                text = str(error) if isinstance(error, ValueError) else 'That request was incomplete.'
                self.fail(400, text)
            except (BrokenPipeError, ConnectionError):
                self.close_connection = True
            except Exception as error:
                self.fail(500, f'Something went wrong: {error}')

        def fail(self, code, text):
            self.close_connection = True
            self.reply(code, json.dumps({'error': text}).encode(), extra=[('Connection', 'close')])

        def do_GET(self):
            url = urlsplit(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path == '/' and secrets.compare_digest(query.get('key', ''), key):
                cookie = f'resonate{self.server.server_port}={key}; HttpOnly; SameSite=Strict; Path=/'
                return self.reply(302, extra=[('Set-Cookie', cookie), ('Location', '/')])
            if not self.allowed():
                return self.fail(403, 'Open Resonate from the app.')
            def work():
                if url.path == '/audio':
                    file = studio.audio(query['path'], float(query.get('speed', 1)), query.get('reverse') == '1')
                    return self.reply(200, file.read_bytes(), 'audio/wav')
                if url.path == '/hit':
                    if query.get('drum') in sound.DRUMS:
                        samples = sound.drum(query['drum'])
                    else:
                        note = int(query['note'])
                        if not sound.LOW <= note <= sound.HIGH or query['wave'] not in sound.WAVES:
                            raise Problem('Unknown sound.')
                        samples = sound.tone(note, .3, query['wave'])
                    return self.reply(200, wav_bytes(samples), 'audio/wav')
                file = (WEB/unquote(url.path).lstrip('/')).resolve() if url.path != '/' else WEB/'index.html'
                if WEB.resolve() not in file.resolve().parents or not file.is_file():
                    return self.fail(404, 'Not found')
                kind = {'.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.html': 'text/html; charset=utf-8'}
                self.reply(200, file.read_bytes(), kind.get(file.suffix) or mimetypes.guess_type(file.name)[0] or 'application/octet-stream')
            self.answer(work)

        def do_POST(self):
            if not self.allowed():
                return self.fail(403, 'Open Resonate from the app.')
            url = urlsplit(self.path)
            size = int(self.headers.get('Content-Length') or 0)
            def work():
                if url.path == '/api/upload':
                    query = {k: v[0] for k, v in parse_qs(url.query).items()}
                    return self.reply(200, json.dumps(studio.upload(query.get('name', ''), query.get('kind'), self.rfile, size)).encode())
                if size > 64*1024**2:
                    raise Problem('That request is too large.')
                data = json.loads(self.rfile.read(size) or b'{}')
                if url.path == '/api/render_beat':
                    return self.reply(200, wav_bytes(sound.render(sound.validate(data['pattern']), bars=1)), 'audio/wav')
                action = Studio.ACTIONS.get(url.path.removeprefix('/api/'))
                if action is None:
                    return self.fail(404, 'Not found')
                self.reply(200, json.dumps(action(studio, data)).encode())
            self.answer(work)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    return server, f'http://127.0.0.1:{server.server_port}/?key={quote(key)}'


def main(arguments):
    show = '--no-window' not in arguments
    studio = Studio([a for a in arguments if not a.startswith('--')])
    server, url = make_server(studio)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        if show:
            import webview
            webview.create_window('Resonate', url, width=1280, height=757, min_size=(900, 545), background_color='#04050b')
            webview.start()
        else:
            print(url, flush=True)
            threading.Event().wait()
    finally:
        server.shutdown()
        studio.close()


if __name__ == '__main__':
    main(sys.argv[1:])
