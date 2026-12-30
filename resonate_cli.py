# /// script
# requires-python = ">=3.10"
# dependencies = ["numpy>=1.26", "imageio-ffmpeg>=0.5", "mcp>=2.4,<3"]
# ///
"""Resonate from the command line, and as an MCP server for Claude, ChatGPT and Codex.

  uv run --script resonate_cli.py beat --preset Dancehall --bars 4
  uv run --script resonate_cli.py mix beat.wav vocals.mp3 --master --format mp3
  uv run --script resonate_cli.py convert song.wav --format mp3
  uv run --script resonate_cli.py mcp

Everything is made on this computer and saved in Music/Resonate/AI. Existing files are
never overwritten or changed.
"""
import argparse
import functools
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Literal, TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np
import sound
from mixing import clip_length, mix_command, new_track

FORMATS = {'mp3': ['-c:a', 'libmp3lame', '-b:a', '320k'], 'wav': ['-c:a', 'pcm_s16le'], 'flac': ['-c:a', 'flac'],
           'm4a': ['-c:a', 'aac', '-b:a', '256k'], 'ogg': ['-c:a', 'libvorbis', '-q:a', '7']}
AUDIO = {'.mp3', '.wav', '.flac', '.m4a', '.aac', '.ogg', '.opus', '.wma', '.aiff', '.aif', '.mp4', '.mkv', '.mov', '.avi', '.webm'}
MAX_SECONDS = 3600
Format = Literal['mp3', 'wav', 'flac', 'm4a', 'ogg']


class Note(TypedDict):
    step: int
    note: str
    length: int


class _ClipBase(TypedDict):
    path: str


class Clip(_ClipBase, total=False):
    start: float
    volume: float
    pan: float
    fade_in: float
    fade_out: float
    speed: float
    reverse: bool
    trim_from: float
    trim_to: float


def ffmpeg():
    bundled = Path(getattr(sys, '_MEIPASS', ''), 'ffmpeg.exe')
    if getattr(sys, 'frozen', False) and bundled.is_file():
        return str(bundled)
    found = shutil.which('ffmpeg')
    if found:
        return found
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run(command, **options):
    # stdin stays closed: in MCP mode it carries the protocol.
    return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=900, **options)


def output(name, ext):
    folder = Path.home()/'Music'/'Resonate'/'AI'
    folder.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r'[^\w \-]', '', name).strip()[:60] or 'Untitled'
    if re.fullmatch(r'(?i)con|prn|aux|nul|com\d|lpt\d', stem):
        stem += ' audio'
    path, n = folder/f'{stem}.{ext}', 2
    while path.exists():
        path, n = folder/f'{stem} {n}.{ext}', n+1
    return path


def source(path):
    file = Path(path).expanduser().resolve()
    if file.suffix.lower() not in AUDIO:
        raise ValueError(f'Not a supported audio or video file: {file.name}')
    if not file.is_file():
        raise ValueError(f'File not found: {file}')
    return str(file)


def number(value, low, high, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label} must be between {low} and {high}')
    return float(value)


def scan(path):
    """Duration and waveform peaks, decoded in small chunks."""
    probe = run([ffmpeg(), '-hide_banner', '-i', path]).stderr.decode(errors='replace')
    found = re.search(r'Duration: (\d+):(\d+):([\d.]+)', probe)
    guess = int(found[1])*3600+int(found[2])*60+float(found[3]) if found else 60
    block = max(256, math.ceil(guess*8000/900))*2
    peaks, count = [], 0
    with subprocess.Popen([ffmpeg(), '-v', 'error', '-i', path, '-vn', '-ac', '1', '-ar', '8000', '-f', 's16le', '-'],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as proc:
        while data := proc.stdout.read(block):
            values = np.frombuffer(data[:len(data)//2*2], dtype='<i2').astype(np.int32)
            count += len(values)
            peaks.append(round(float(np.abs(values).max(initial=0))/32768, 4))
    if not count:
        raise ValueError(f'No audio found in {Path(path).name}')
    return count/8000, peaks


def save_project(audio, clips, tracks, beat=None):
    path = audio.with_name(audio.stem+'.resonate.json')
    if path.exists():
        path = output(audio.stem, 'resonate.json')
    path.write_text(json.dumps({'version': 2, 'clips': clips, 'tracks': tracks, 'beat': beat}), encoding='utf-8')
    return str(path)


def placed(path, duration, peaks, track=0, start=0.):
    return {'path': path, 'duration': duration, 'in': 0., 'out': duration, 'offset': start, 'track': track,
            'speed': 1., 'reverse': False, 'fade_in': 0., 'fade_out': 0., 'peaks': peaks}


def midi(name):
    match = re.fullmatch(r'([A-Ga-g])([#b]?)(\d)', str(name).strip())
    if not match:
        raise ValueError(f'Unknown note "{name}". Use names like C4, F#3 or Bb4')
    value = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}[match[1].upper()]
    value += {'#': 1, 'b': -1, '': 0}[match[2]]+(int(match[3])+1)*12
    if not sound.LOW <= value <= sound.HIGH:
        raise ValueError(f'{name} is out of range. Use C3 to C5')
    return value


def create_beat(name='Beat', preset=None, bpm=None, bars=4, drums=None, notes=None, synth='Saw',
                reverb=0., echo=0., muffle=0.):
    pattern = sound.new_pattern()
    grid = {}
    if preset:
        names = {k.lower(): k for k in sound.PRESETS}
        if preset.lower() not in names:
            raise ValueError('Unknown preset. Choose: '+', '.join(sound.PRESETS))
        pattern['bpm'], grid = sound.PRESETS[names[preset.lower()]]
    known = {d.lower(): d for d in sound.DRUMS}
    rows = dict(grid)
    for drum, steps in (drums or {}).items():
        if drum.lower() not in known:
            raise ValueError(f'Unknown drum "{drum}". Choose: '+', '.join(sound.DRUMS))
        steps = steps.replace('|', '').replace(' ', '').lower()
        if not re.fullmatch(r'[x.\-]{16}', steps):
            raise ValueError(f'{drum} needs exactly 16 steps of x (hit) and . (rest), but got {len(steps)}: "{steps}"')
        rows[known[drum.lower()]] = steps
    for drum, steps in rows.items():
        pattern['drums'][drum] = [int(c == 'x') for c in steps]
    for note in notes or []:
        step, length = int(note['step']), int(note.get('length', 1))
        if not 0 <= step < 16 or not 1 <= length <= 16-step:
            raise ValueError(f'Note {note["note"]}: step must be 0 to 15 and step + length at most 16')
        pattern['notes'].append([step, midi(note['note']), length])
    if bpm is not None:
        pattern['bpm'] = int(number(bpm, 40, 240, 'bpm'))
    if bars not in (1, 2, 4, 8):
        raise ValueError('bars must be 1, 2, 4 or 8')
    if synth.capitalize() not in sound.WAVES:
        raise ValueError('synth must be one of: '+', '.join(sound.WAVES))
    pattern.update(bars=bars, wave=synth.capitalize(), reverb=number(reverb, 0, 1, 'reverb'),
                   echo=number(echo, 0, 1, 'echo'), filter=number(muffle, 0, 1, 'muffle'))
    if not pattern['notes'] and not any(any(r) for r in pattern['drums'].values()):
        raise ValueError('The beat is empty. Add drums, notes or a preset')
    sound.validate(pattern)
    path = output(name, 'wav')
    sound.write_wav(path, sound.render(pattern))
    duration, peaks = scan(str(path))
    track = new_track(1); track['name'] = path.stem
    project = save_project(path, [placed(str(path), duration, peaks)], [track], pattern)
    return {'file': str(path), 'project': project, 'seconds': round(duration, 2), 'bpm': pattern['bpm'],
            'seconds_per_bar': round(240/pattern['bpm'], 4)}


def create_mix(clips, name='Mix', format='mp3', master=False):
    if format not in FORMATS:
        raise ValueError('format must be one of: '+', '.join(FORMATS))
    if not 1 <= len(clips) <= 64:
        raise ValueError('Use between 1 and 64 clips')
    scans, ready, tracks = {}, [], []
    for i, item in enumerate(clips):
        path = source(item['path'])
        if path not in scans:
            scans[path] = scan(path)
        duration, peaks = scans[path]
        clip = placed(path, duration, peaks, i, number(item.get('start', 0), 0, MAX_SECONDS, 'start'))
        clip['in'] = number(item.get('trim_from', 0), 0, duration, 'trim_from')
        clip['out'] = number(item.get('trim_to', duration), 0, duration+.05, 'trim_to')
        clip['out'] = min(clip['out'], duration)
        if clip['out'] <= clip['in']:
            raise ValueError('trim_to must be after trim_from')
        clip['speed'] = number(item.get('speed', 1), .25, 4, 'speed')
        clip['reverse'] = bool(item.get('reverse', False))
        for key in ('fade_in', 'fade_out'):
            clip[key] = min(number(item.get(key, 0), 0, MAX_SECONDS, key), clip_length(clip))
        track = new_track(i+1)
        track.update(name=Path(path).stem[:40], volume=number(item.get('volume', 1), 0, 1.5, 'volume'),
                     pan=number(item.get('pan', 0), -1, 1, 'pan'))
        tracks.append(track); ready.append(clip)
    path = output(name, format)
    encode(mix_command(ffmpeg(), ready, '{out}', codec=FORMATS[format], tracks=tracks, master=master), path)
    return {'file': str(path), 'project': save_project(path, ready, tracks),
            'seconds': round(max(c['offset']+clip_length(c) for c in ready), 2)}


def encode(command, path):
    """Render to a temporary file, so a failure never leaves a broken one behind."""
    handle, staging = tempfile.mkstemp(prefix='.resonate-', suffix=path.suffix, dir=path.parent)
    os.close(handle)
    try:
        done = run([staging if part == '{out}' else part for part in command])
        if done.returncode:
            raise ValueError('FFmpeg could not make the file: '+done.stderr.decode(errors='replace')[-300:])
        os.replace(staging, path)
    finally:
        if os.path.exists(staging):
            os.remove(staging)


def convert(path, format='mp3', name=None):
    if format not in FORMATS:
        raise ValueError('format must be one of: '+', '.join(FORMATS))
    path = source(path)
    result = output(name or Path(path).stem, format)
    encode([ffmpeg(), '-v', 'error', '-nostdin', '-y', '-i', path, '-vn', '-map_metadata', '0', *FORMATS[format], '{out}'], result)
    return {'file': str(result)}


def info(path):
    path = source(path)
    duration, peaks = scan(path)
    return {'file': path, 'seconds': round(duration, 2), 'peak': max(peaks), 'megabytes': round(os.path.getsize(path)/1e6, 2)}


def files():
    root = Path.home()/'Music'/'Resonate'
    found = [p for p in root.rglob('*') if p.is_file() and p.suffix.lower() in AUDIO and not p.name.startswith('.')] if root.is_dir() else []
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return {'folder': str(root), 'files': [str(p) for p in found[:100]]}


def serve():
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp.types import ToolAnnotations
    server = MCPServer('resonate', title='Resonate', log_level='WARNING', instructions=(
        'Make and edit audio on the user\'s computer. For a song: make several beats at one bpm (for example drums, '
        'then a melody), then arrange them with mix_audio, using seconds_per_bar to line up start times. Every result '
        'includes a project file the user can open in Resonate with Studio > File > Open project. You cannot hear the '
        'result, so say what you made rather than how good it sounds.'))
    make = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
    look = ToolAnnotations(read_only_hint=True, open_world_hint=False)

    def tool(annotations):
        """Register a tool that tells the assistant what went wrong, so it can fix its request."""
        def register(action):
            @functools.wraps(action)
            def safe(*args, **kwargs):
                try:
                    return action(*args, **kwargs)
                except (ValueError, OSError, subprocess.SubprocessError) as error:
                    raise ToolError(str(error)) from error
            return server.tool(annotations=annotations)(safe)
        return register

    @tool(make)
    def make_beat(name: str = 'Beat', preset: str | None = None, bpm: int | None = None, bars: Literal[1, 2, 4, 8] = 4,
                  drums: dict[str, str] | None = None, notes: list[Note] | None = None,
                  synth: Literal['Saw', 'Square', 'Triangle', 'Sine'] = 'Saw',
                  reverb: float = 0, echo: float = 0, muffle: float = 0) -> dict:
        """Make a beat, melody or both as a seamless WAV loop. One bar is 16 steps, repeated for `bars`.

        preset: Hip hop, Trap, Dancehall, Reggae one drop, House or Rock. Rows given in `drums` replace the preset's.
        drums: 16 characters per drum, x is a hit and . is a rest, e.g. {"Kick": "x...x...x...x..."}.
          Drums: Kick, Snare, Clap, Closed hat, Open hat, Tom.
        notes: [{"step": 0-15, "note": "C3" to "C5", "length": steps}]. Notes on the same step make a chord.
        reverb, echo, muffle: 0 to 1."""
        return create_beat(name, preset, bpm, bars, drums, notes, synth, reverb, echo, muffle)

    @tool(make)
    def mix_audio(clips: list[Clip], name: str = 'Mix', format: Format = 'mp3', master: bool = True) -> dict:
        """Arrange audio files into one track. Each clip needs a `path`; the rest is optional.

        start: seconds into the song. volume: 0 to 1.5. pan: -1 left to 1 right. fade_in, fade_out: seconds.
        speed: 0.25 to 4, keeping pitch. trim_from, trim_to: seconds within the source file. reverse: play backwards.
        Repeat a clip with different start times to loop it. master evens out the loudness for streaming."""
        return create_mix(clips, name, format, master)

    @tool(make)
    def convert_audio(path: str, format: Format = 'mp3', name: str | None = None) -> dict:
        """Convert an audio file, or extract the sound from a video, into a new file."""
        return convert(path, format, name)

    @tool(look)
    def audio_info(path: str) -> dict:
        """Length, peak level (0 to 1) and size of an audio file."""
        return info(path)

    @tool(look)
    def list_audio() -> dict:
        """The newest audio files in the user's Resonate folder."""
        return files()

    server.run('stdio')


def main():
    parser = argparse.ArgumentParser(prog='resonate', description='Make beats, mix and convert audio.')
    commands = parser.add_subparsers(dest='command', required=True)
    beat = commands.add_parser('beat', help='make a beat')
    beat.add_argument('--name', default='Beat')
    beat.add_argument('--preset', help=', '.join(sound.PRESETS))
    beat.add_argument('--bpm', type=int)
    beat.add_argument('--bars', type=int, default=4)
    beat.add_argument('--drum', action='append', default=[], metavar='Kick=x...x...x...x...')
    beat.add_argument('--note', action='append', default=[], metavar='STEP:NOTE:LENGTH', help='for example 0:C4:4')
    beat.add_argument('--synth', default='Saw', help=', '.join(sound.WAVES))
    for effect in ('reverb', 'echo', 'muffle'):
        beat.add_argument('--'+effect, type=float, default=0)
    mix = commands.add_parser('mix', help='mix files together')
    mix.add_argument('files', nargs='+', metavar='FILE[@START]', help='add @8 to start a file 8 seconds in')
    mix.add_argument('--name', default='Mix')
    mix.add_argument('--format', default='mp3', choices=FORMATS)
    mix.add_argument('--master', action='store_true')
    change = commands.add_parser('convert', help='convert a file')
    change.add_argument('file')
    change.add_argument('--format', default='mp3', choices=FORMATS)
    about = commands.add_parser('info', help='show length and level')
    about.add_argument('file')
    commands.add_parser('list', help='list your Resonate audio')
    commands.add_parser('mcp', help='run as an MCP server for Claude, ChatGPT or Codex')
    args = parser.parse_args()
    try:
        if args.command == 'mcp':
            return serve()
        if args.command == 'beat':
            drums = dict(d.split('=', 1) if '=' in d else (d, '') for d in args.drum)
            notes = []
            for item in args.note:
                parts = item.split(':')
                if len(parts) != 3 or not parts[0].isdigit() or not parts[2].isdigit():
                    raise ValueError(f'Write notes as STEP:NOTE:LENGTH, not "{item}"')
                notes.append({'step': int(parts[0]), 'note': parts[1], 'length': int(parts[2])})
            result = create_beat(args.name, args.preset, args.bpm, args.bars, drums, notes, args.synth,
                                 args.reverb, args.echo, args.muffle)
        elif args.command == 'mix':
            clips = []
            for item in args.files:
                at = re.fullmatch(r'(.+)@(\d+(?:\.\d+)?)', item)
                clips.append({'path': at[1], 'start': float(at[2])} if at and not os.path.exists(item) else {'path': item})
            result = create_mix(clips, args.name, args.format, args.master)
        else:
            result = {'convert': lambda: convert(args.file, args.format), 'info': lambda: info(args.file), 'list': files}[args.command]()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f'Error: {error}')
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
