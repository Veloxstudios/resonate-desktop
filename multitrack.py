"""Same-window, non-destructive multi-clip audio composition."""
import copy
import ctypes
import json
import math
import os
import queue
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from tkinter import filedialog

import customtkinter as ctk
import studio
from mixing import audible_clips, clip_length, mix_command, new_track, tempo_filters
from dropdowns import ResonateDropdown
import numpy as np


class Timeline(ctk.CTkFrame):
    ROW = 94
    LEFT = 196
    BAR = (64, 182)   # x range of the volume and pan bars in a track header

    def __init__(self, app, api):
        super().__init__(app, fg_color=api.BG, corner_radius=0)
        self.app, self.api = app, api
        self.clips = copy.deepcopy(getattr(app, 'timeline_project', []))
        self.tracks = copy.deepcopy(getattr(app, 'timeline_tracks', []))
        self.selected = None
        self.zoom = 1.0
        self.view = 0.0
        self.position = 0.0
        self.messages = queue.Queue()
        self.closed = False
        self.proc = None
        self.busy = False
        self.cancelled = False
        self.preview = None
        self.alias = f'resonate_mix_{id(self)}'
        self.playing = False
        self.history = []
        self.future = []
        self.shown = None
        self.guide = None
        self.job = None
        self.zoom_job = None
        self.zoom_target = 1.0
        self.precise_timer=False
        self.region = self.bar = None
        self.animating = False
        self.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.lift()
        app.active_editor = self
        app.activity_wave.animate(False)
        def bar(parent=self, **pack):
            frame = ctk.CTkFrame(parent, fg_color='transparent')
            frame.pack(**{'fill': 'x', 'padx': 22, 'pady': 4, **pack})
            return frame
        header = bar(pady=(16, 6))
        self.button(header, '← Back', lambda: None if self.recording else self.destroy(), 75).pack(side='left')
        ctk.CTkLabel(header, text='Studio', font=api.font(24), text_color=api.TEXT).pack(side='left', padx=14)
        self.menu(header, 'File', [('Open project', self.open_project), ('Save project', self.save_project),
                                   ('Settings', app.toggle_settings)], 80).pack(side='right')
        self.menu(header, '+ Add', [('Audio files', self.add_audio), ('Files from converter', self.add_queued),
                                    ('Empty track', self.add_track)], 90).pack(side='right', padx=4)
        self.button(header, 'Make a beat', self.open_beats, 100).pack(side='right')

        tools = bar()
        self.button(tools, '⏮', self.rewind, 36).pack(side='left')
        self.play_btn = self.button(tools, '▶ Play', self.play, 75)
        self.play_btn.pack(side='left', padx=2)
        self.record_btn = self.button(tools, '● Record', self.toggle_record, 85)
        self.record_btn.pack(side='left', padx=2)
        self.time_label = ctk.CTkLabel(tools, text='', text_color=api.TEXT, width=112)
        self.time_label.pack(side='left', padx=6)
        self.click_on = ctk.BooleanVar(value=False)
        self.click_btn = self.button(tools, 'Metronome: off', self.toggle_click, 118)
        self.click_btn.pack(side='left', padx=2)
        for text, action, width in [('Fit', self.fit, 38), ('+', lambda: self.set_zoom(self.zoom_target*1.5), 32),
                                    ('−', lambda: self.set_zoom(self.zoom_target/1.5), 32),
                                    ('Redo', self.redo, 52), ('Undo', self.undo, 52)]:
            self.button(tools, text, action, width).pack(side='right', padx=1)

        # Bottom rows are packed first so a short window shrinks the timeline, not the controls.
        footer = bar(side='bottom', pady=(4, 14))
        self.status = ctk.CTkLabel(footer, text='', text_color=api.MUTED, wraplength=300, width=200, anchor='w', justify='left')
        self.status.pack(side='left', fill='x', expand=True)
        self.format = ctk.StringVar(value=app.format_var.get())
        self.button(footer, 'Export song', self.export, 105).pack(side='right')
        ResonateDropdown(footer, variable=self.format, values=list(api.FORMATS), width=85).pack(side='right', padx=4)
        self.mastering = False
        self.master_btn = self.button(footer, 'Auto-master: off', self.toggle_master, 125)
        self.master_btn.pack(side='right')
        self.cancel_btn = self.button(footer, 'Cancel', self.cancel, 70)
        self.build_inspector(bar)

        area=ctk.CTkFrame(self,fg_color='transparent')
        area.pack(fill='both',expand=True,padx=22,pady=(6,0))
        self.scrollbar = ctk.CTkScrollbar(area, orientation='horizontal', command=self.pan)
        self.scrollbar.pack(side='bottom', fill='x')
        self.canvas = tk.Canvas(area, bg='#0b0b0e', highlightthickness=0, height=100)
        self.vertical = ctk.CTkScrollbar(area, command=self.canvas.yview)
        self.vertical.pack(side='right',fill='y')
        self.canvas.pack(side='left',fill='both', expand=True)
        self.canvas.configure(yscrollcommand=self.vertical.set)
        for event, action in [('<Configure>', lambda e: self.paint()), ('<Button-1>', self.press),
                              ('<B1-Motion>', self.drag), ('<ButtonRelease-1>', self.release),
                              ('<Double-Button-1>', self.double), ('<MouseWheel>', self.wheel),
                              ('<Motion>', self.hover)]:
            self.canvas.bind(event, action)
        for key, action in [('<Delete>', self.remove), ('<BackSpace>', self.remove), ('<space>', self.play),
                            ('<Control-z>', self.undo), ('<Control-y>', self.redo), ('<Control-d>', self.duplicate),
                            ('<Control-s>', self.save_project), ('<s>', self.split), ('<Home>', self.rewind)]:
            self.canvas.bind(key, lambda e, run=action: run())
        self.build_welcome(area)
        self.canvas.focus_set()
        self.drag_mode = None
        self.recording = None
        self.poll()
        self.paint()

    def button(self, parent, text, command, width):
        return self.api.MotionButton(parent, text=text, command=command, width=width, height=32)

    def menu(self, parent, title, items, width):
        """A dropdown that runs an action and keeps its own title."""
        title_var = ctk.StringVar(value=title)
        actions = dict(items)
        def chosen(name):
            title_var.set(title)
            self.after(1, actions[name])
        return ResonateDropdown(parent, variable=title_var, values=list(actions), width=width, command=chosen)

    def build_welcome(self, area):
        self.welcome = ctk.CTkFrame(area, fg_color='#0b0b0e', corner_radius=0)
        ctk.CTkLabel(self.welcome, text='How do you want to start?', font=self.api.font(20), text_color='#f2f2f2').pack(pady=(0, 14))
        for text, detail, action in [('Make a beat', 'Drums and melodies, with starter beats', self.open_beats),
                                     ('Record', 'Sing, rap or play into your microphone', self.toggle_record),
                                     ('Add audio files', 'Songs, loops or sounds you already have', self.add_audio)]:
            row = ctk.CTkFrame(self.welcome, fg_color='transparent')
            row.pack(fill='x', pady=3)
            self.button(row, text, action, 140).pack(side='left')
            ctk.CTkLabel(row, text=detail, text_color='#999999').pack(side='left', padx=12)

    HEIGHTS = {False: 128, True: 190}

    def build_inspector(self, bar):
        """Everything about the selected clip. Slides away when nothing is selected."""
        api = self.api
        self.inspector = ctk.CTkFrame(self, fg_color=api.CARD, corner_radius=12, height=1)
        self.inspector.pack_propagate(False)
        self.inspector_job = None
        self.inspector_height = 0
        self.exact = False
        def label(parent, text):
            ctk.CTkLabel(parent, text=text, text_color=api.MUTED).pack(side='left', padx=(10, 4))
        top = bar(self.inspector, padx=10, pady=(8, 2))
        self.clip_name = ctk.CTkLabel(top, text='', text_color=api.TEXT, anchor='w')
        self.clip_name.pack(side='left', padx=(10, 4))
        for text, action, width in [('Delete', self.remove, 65), ('Duplicate', self.duplicate, 85), ('Split at red line', self.split, 125)]:
            self.button(top, text, action, width).pack(side='right', padx=2)
        middle = bar(self.inspector, padx=10, pady=2)
        label(middle, 'Speed')
        self.speed_var=ctk.StringVar(value='1×')
        ResonateDropdown(middle,variable=self.speed_var,values=['0.25×','0.5×','0.75×','1×','1.25×','1.5×','2×','3×','4×'],width=83,command=lambda value:self.change_speed(float(value[:-1]))).pack(side='left')
        self.fades = {}
        for key, text in [('fade_in', 'Fade in'), ('fade_out', 'Fade out')]:
            label(middle, text)
            self.fades[key] = ctk.StringVar(value='Off')
            ResonateDropdown(middle, variable=self.fades[key], values=['Off', '0.5s', '1s', '2s', '3s', '5s'], width=78,
                             command=lambda value, k=key: self.set_fade(k, 0 if value == 'Off' else float(value[:-1]))).pack(side='left')
        self.reverse_btn=self.button(middle,'Reverse: off',self.toggle_reverse,105)
        self.reverse_btn.pack(side='left', padx=8)
        lower = bar(self.inspector, padx=10, pady=2)
        label(lower, 'Pull out')
        self.isolation_mode=ctk.StringVar(value='Vocals / voice')
        ResonateDropdown(lower,variable=self.isolation_mode,values=['Vocals / voice','Instrumental','All 6 stems','Drums','Bass','Guitar','Piano','Other'],width=130).pack(side='left')
        self.button(lower,'Separate with AI',self.isolate,125).pack(side='left',padx=4)
        self.exact_btn = self.button(lower, 'Exact times ▾', self.toggle_exact, 110)
        self.exact_btn.pack(side='right')
        times = bar(self.inspector, padx=10, pady=(4, 6))
        self.values = {}
        for name, text in [('offset', 'Starts at'), ('in', 'Trim from'), ('out', 'Trim to'), ('fade_in', 'Fade in'), ('fade_out', 'Fade out')]:
            group = ctk.CTkFrame(times, fg_color='transparent')
            group.pack(side='left', padx=(10, 0))
            ctk.CTkLabel(group, text=text+' (s)', text_color=api.MUTED, font=api.font(11), height=16).pack(anchor='w')
            self.values[name] = ctk.StringVar(value='0')
            entry = ctk.CTkEntry(group, width=82, height=28, textvariable=self.values[name])
            entry.pack()
            entry.bind('<Return>', lambda e: self.apply_values())
        self.button(times, 'Apply', self.apply_values, 60).pack(side='left', padx=10, pady=(14, 0))

    def toggle_exact(self):
        self.exact = not self.exact
        self.exact_btn.configure(text='Exact times '+('▴' if self.exact else '▾'))
        self.slide_inspector()

    def slide_inspector(self):
        target = self.HEIGHTS[self.exact] if self.selected is not None else 0
        if self.inspector_job is not None:
            self.after_cancel(self.inspector_job); self.inspector_job = None
        if target == self.inspector_height: return
        if not self.inspector.winfo_manager():
            self.inspector.pack(side='bottom', fill='x', padx=22, pady=(6, 0))
        origin, begin = self.inspector_height, time.perf_counter()
        def tick():
            self.inspector_job = None
            t = min(1, (time.perf_counter()-begin)/.18); ease = t*t*(3-2*t)
            self.inspector_height = round(origin+(target-origin)*ease)
            self.inspector.configure(height=max(1, self.inspector_height))
            if t < 1: self.inspector_job = self.after(16, tick)
            elif not target: self.inspector.pack_forget()
        tick()

    HINTS = {'empty': '',
             'clips': 'Click a clip to edit it. Drag clips to move them. Space plays.',
             'selected': 'Drag the clip edges to trim and the round corners to fade.'}

    def sync_controls(self):
        """Keep buttons matching what the studio is doing; only touches what changed."""
        empty = not self.clips and not self.busy and not self.recording
        state = (self.playing, self.busy and not self.recording, bool(self.recording), empty)
        if state != self.shown:
            self.shown = state
            self.play_btn.configure(text='■ Stop' if self.playing else '▶ Play')
            self.record_btn.configure(text='■ Finish' if self.recording else '● Record')
            if state[1]: self.cancel_btn.pack(side='right')
            else: self.cancel_btn.pack_forget()
            if empty: self.welcome.place(relx=.5, rely=.46, anchor='center')
            else: self.welcome.place_forget()
        def clock(seconds): return f'{int(seconds//60)}:{seconds%60:04.1f}'
        if self.recording: text = '● '+clock(time.perf_counter()-self.record_began)
        else: text = clock(self.position)+' / '+clock(self.end())
        if text != self.time_label.cget('text'): self.time_label.configure(text=text)

    def end(self):
        return max([c['offset']+clip_length(c) for c in self.clips]+[0])

    def rewind(self):
        if self.recording: return
        self.stop(); self.position = 0.; self.view = 0.; self.paint()

    def duplicate(self):
        if self.selected is None or self.busy: return
        self.snapshot(); other = copy.deepcopy(self.clips[self.selected])
        other['offset'] += clip_length(other)
        self.clips.append(other); self.select(len(self.clips)-1)
        self.status.configure(text='Copied right after the original. Press again to keep looping it.')

    def rename_track(self, i):
        entry = ctk.CTkEntry(self.canvas, width=88, height=24)
        entry.insert(0, self.tracks[i]['name']); entry.select_range(0, 'end')
        window = self.canvas.create_window(8, 34+i*self.ROW+14, window=entry, anchor='w')
        done = []
        def finish(keep):
            if done: return
            done.append(1); name = entry.get().strip()[:40]
            self.canvas.delete(window); entry.destroy(); self.renaming = False
            if keep and name and i < len(self.tracks) and name != self.tracks[i]['name']:
                self.snapshot(); self.tracks[i]['name'] = name
            self.canvas.focus_set(); self.paint()
        self.renaming = True
        entry.bind('<Return>', lambda e: finish(True)); entry.bind('<Escape>', lambda e: finish(False))
        entry.bind('<FocusOut>', lambda e: finish(True)); entry.focus_set()

    renaming = False

    def snapshot(self):
        self.stop(); self.future = []
        self.history.append(copy.deepcopy((self.clips, self.tracks)))
        self.history = self.history[-30:]

    def add_track(self):
        if self.busy: return
        self.snapshot(); self.tracks.append(new_track(len(self.tracks)+1)); self.paint()

    def free_track(self):
        used = {c['track'] for c in self.clips}
        for i in range(len(self.tracks)):
            if i not in used: return i
        self.tracks.append(new_track(len(self.tracks)+1))
        return len(self.tracks)-1

    def place_clip(self, clip):
        clip['track'] = i = self.free_track()
        if self.tracks[i]['name'] == f'Track {i+1}':
            stem = os.path.splitext(os.path.basename(clip['path']))[0]
            kind = stem.split('-20')[0]   # Beat-2026… and Recording-2026… become Beat, Recording
            self.tracks[i]['name'] = kind[:40]

    def open_beats(self):
        if self.busy or self.recording: return
        self.stop(); studio.BeatMaker(self)

    def toggle_master(self):
        self.mastering = not self.mastering
        self.master_btn.configure(text='Auto-master: '+('on' if self.mastering else 'off'))

    def toggle_click(self):
        if self.recording: return
        self.click_on.set(not self.click_on.get())
        self.click_btn.configure(text='Metronome: '+('on' if self.click_on.get() else 'off'))

    def toggle_record(self):
        if self.recording: self.finish_record(); return
        if self.busy: return
        self.stop()
        alias = f'resonate_rec_{id(self)}'
        if self.mci(f'open new type waveaudio alias {alias}') != 0:
            self.status.configure(text='No microphone found. Plug one in, or allow it in Windows Settings > Privacy > Microphone.'); return
        self.mci(f'set {alias} time format ms bitspersample 16 channels 1 samplespersec 44100 bytespersec 88200 alignment 2')
        click = None
        if self.click_on.get():
            handle, click = tempfile.mkstemp(prefix='resonate-click-', suffix='.wav'); os.close(handle)
            studio.write_wav(click, studio.click_track((getattr(self.app, 'beat_pattern', None) or studio.new_pattern())['bpm']))
        if self.mci(f'record {alias}') != 0:
            self.mci(f'close {alias}')
            self.status.configure(text='Recording could not start. Check your microphone.'); return
        if click: studio.play_loop(click)
        self.recording = (alias, self.position, click)
        self.busy = True
        self.record_began = time.perf_counter()
        self.status.configure(text='Recording… press Finish when you are done.'+(' Wear headphones so the click is not recorded.' if click else ''))

    def finish_record(self, keep=True):
        alias, offset, click = self.recording
        self.recording = None; self.busy = False
        if click:
            studio.stop_loop()
            try: os.remove(click)
            except OSError: pass
        self.mci(f'stop {alias}')
        path = studio.library('Recordings') if keep else None
        saved = keep and self.mci(f'save {alias} "{path}"') == 0
        self.mci(f'close {alias}')
        if not keep: return
        if saved: self.load([path], offset=offset)
        else: self.status.configure(text='The recording could not be saved.')

    def total(self):
        return max([c['offset']+clip_length(c) for c in self.clips]+[10])

    def scale(self):
        return max(1, self.canvas.winfo_width()-self.LEFT)/max(.05, self.total()/self.zoom)

    def x(self, seconds):
        return self.LEFT+(seconds-self.view)*self.scale()

    def at(self, x):
        return max(0, self.view+(x-self.LEFT)/self.scale())

    def add_audio(self):
        self.load(filedialog.askopenfilenames(parent=self.app, title='Add clips to timeline', filetypes=self.api.INPUT_TYPES))

    def add_queued(self):
        self.load([row.path for row in self.app.rows])

    def load(self, paths, offset=0):
        if self.busy:
            self.status.configure(text='Wait for the current task or cancel it first.'); return
        if not paths:
            if not self.clips: self.status.configure(text='No files added yet.')
            return
        self.snapshot(); self.busy = True; self.cancelled = False
        self.status.configure(text='Reading audio clips…')
        def worker():
            for path in paths:
                if self.closed or self.cancelled: break
                try:
                    duration = self.api.get_duration(self.app.ffmpeg, path)
                    if duration <= 0: raise ValueError('No audio duration found')
                    # Read bounded chunks; never retain a full recording in memory.
                    proc = subprocess.Popen([self.app.ffmpeg, '-v', 'error', '-i', path, '-vn', '-ac', '1', '-ar', '8000', '-f', 's16le', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=self.api.NO_WINDOW)
                    self.proc = proc
                    peaks = []
                    block = max(256, math.ceil(duration*8000/900))*2
                    while True:
                        data = proc.stdout.read(block)
                        if not data: break
                        values = np.frombuffer(data[:len(data)//2*2], dtype='<i2').astype(np.int32)
                        peaks.append(float(np.abs(values).max(initial=0))/32768)
                    if proc.wait() != 0: raise ValueError('Audio decoding failed or was cancelled')
                    self.messages.put(('clip', {'path': os.path.abspath(path), 'duration': duration, 'in': 0., 'out': duration, 'offset': offset, 'speed':1., 'reverse':False, 'fade_in': 0., 'fade_out': 0., 'peaks': peaks}))
                except Exception as error: self.messages.put(('notice', os.path.basename(path)+': '+str(error)))
            self.messages.put(('loaded', None))
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):
        if self.closed: return
        try:
            while True:
                kind, value = self.messages.get_nowait()
                if kind == 'clip': self.place_clip(value); self.clips.append(value); self.select(len(self.clips)-1); self.fit()
                elif kind == 'stems':
                    self.busy=False;self.proc=None
                    paths,offset=value;self.load(paths,offset=offset)
                elif kind == 'loaded': self.busy = False; self.proc = None; self.status.configure(text=self.HINTS['selected' if self.selected is not None else 'clips'])
                elif kind == 'notice': self.status.configure(text=value)
                elif kind == 'finished': self.busy = False; self.proc = None; self.status.configure(text=value)
                elif kind == 'preview':
                    self.busy = False; self.proc = None
                    if self.mci(f'open "{value}" type waveaudio alias {self.alias}') == 0:
                        self.mci(f'set {self.alias} time format milliseconds'); self.mci(f'play {self.alias}')
                        self.playing = True; self.play_origin = self.position
                    self.status.configure(text='Playing. Any edit stops playback.')
        except queue.Empty: pass
        if self.playing:
            buffer = ctypes.create_unicode_buffer(64)
            if self.mci(f'status {self.alias} position', buffer) == 0 and buffer.value.isdigit():
                self.position = self.play_origin+int(buffer.value)/1000
                self.paint()
            self.mci(f'status {self.alias} mode', buffer)
            if buffer.value != 'playing': self.playing = False
        self.sync_controls()
        self.job = self.after(30, self.poll)

    def select(self, index):
        changed = index != self.selected
        self.selected = index
        if index is not None:
            clip = self.clips[index]
            name = os.path.basename(clip['path'])
            self.clip_name.configure(text=name if len(name) < 30 else name[:27]+'…')
            self.speed_var.set(f"{clip.get('speed',1.):g}×")
            self.reverse_btn.configure(text='Reverse: '+('on' if clip.get('reverse') else 'off'))
            for key, var in self.values.items(): var.set(f'{clip.get(key, 0):.3f}')
            for key, var in self.fades.items(): var.set(f'{clip[key]:.3g}s' if clip.get(key) else 'Off')
        if changed and not self.busy:
            self.status.configure(text=self.HINTS['selected' if index is not None else 'clips' if self.clips else 'empty'])
        self.slide_inspector()
        self.paint()

    def paint(self):
        if not self.winfo_exists() or self.renaming: return
        self.canvas.delete('all')
        width = max(1, self.canvas.winfo_width())
        height = max(self.canvas.winfo_height(), 38+len(self.tracks)*self.ROW)
        # CTk scrollbars redraw synchronously (~3 ms each), so only touch them on change.
        if self.region != (width, height):
            self.region = (width, height); self.canvas.configure(scrollregion=(0, 0, width, height))
        if not self.tracks: return   # the welcome screen covers an empty studio
        step = next((v for v in [.01, .05, .1, .25, .5, 1, 2, 5, 10, 30, 60, 120, 300, 600, 1800, 3600] if v*self.scale() >= 80), 3600)
        for n in range(math.floor(self.view/step), math.ceil((self.view+(width-self.LEFT)/self.scale())/step)+1):
            x = self.x(n*step)
            self.canvas.create_line(x, 0, x, height, fill='#222229')
            self.canvas.create_text(x+4, 13, text=(f'{int(n*step//60)}:{n*step%60:02.0f}' if step >= 1 else f'{n*step:.2f}s'), fill='#9999a6', anchor='w', font=('Segoe UI', 9))
        for i, clip in enumerate(self.clips):
            y = 34+clip['track']*self.ROW; a = self.x(clip['offset']); b = self.x(clip['offset']+clip_length(clip))
            if b < self.LEFT or a > width: continue
            left, right = max(self.LEFT, a), min(width, b)
            self.canvas.create_rectangle(left, y, right, y+76, fill='#172340' if i==self.selected else '#141925', outline='#b2a0ff' if i==self.selected else '#354665', width=2)
            self.canvas.create_text(left+9, y+13, text=(os.path.basename(clip['path'])+(f"  · {clip['speed']:g}×" if clip.get('speed',1)!=1 else '')+('  · REVERSE' if clip.get('reverse') else ''))[:85], anchor='w', fill='#eeeeff', font=('Segoe UI', 9))
            peaks = clip.get('peaks', [])
            if peaks:
                top=[];bottom=[];scale=self.scale()
                for pixel in range(int(left)+2,int(right),2):
                    source=(clip['out']-(pixel-a)/scale*clip.get('speed',1.)) if clip.get('reverse') else (clip['in']+(pixel-a)/scale*clip.get('speed',1.))
                    index=min(len(peaks)-1,max(0,int(source/clip['duration']*len(peaks))))
                    amp=max(1,peaks[index]*22)
                    top.extend((pixel,y+48-amp));bottom.append((pixel,y+48+amp))
                if top:self.canvas.create_polygon(*(top+[v for pair in reversed(bottom) for v in pair]),fill='#91acff',outline='')
            if i==self.selected:
                for edge in (a,b):
                    if self.LEFT<=edge<=width:self.canvas.create_rectangle(edge-3,y+24,edge+3,y+61,fill='#b2a0ff',outline='')
            for side, length in [('in', clip.get('fade_in', 0)), ('out', clip.get('fade_out', 0))]:
                if length:
                    x1, x2 = (a, a+length*self.scale()) if side=='in' else (b-length*self.scale(), b)
                    x1, x2 = max(self.LEFT, x1), min(width, x2)
                    self.canvas.create_line(x1, y+72 if side=='in' else y+26, x2, y+26 if side=='in' else y+72, fill='#f5d4ff', width=2)
            if i==self.selected:
                for knob in (a+clip.get('fade_in',0)*self.scale(), b-clip.get('fade_out',0)*self.scale()):
                    if self.LEFT<=knob<=width:self.canvas.create_oval(knob-5,y-1,knob+5,y+9,fill='#f5d4ff',outline='#0b0b0e')
        if self.guide is not None:
            self.canvas.create_line(self.x(self.guide),30,self.x(self.guide),height,fill='#b2a0ff',dash=(4,3))
        self.paint_headers(width)
        self.canvas.create_rectangle(0, 0, self.LEFT-1, 30, fill='#0b0b0e', outline='')
        head = self.x(self.position)
        if self.clips and self.LEFT-1 <= head <= width:
            self.canvas.create_line(head, 0, head, height, fill='#ff727e', width=2)
            self.canvas.create_polygon(head-6, 0, head+6, 0, head, 10, fill='#ff727e', outline='')
        span = self.total()/self.zoom
        bar = (round(self.view/self.total(), 4), round(min(1, (self.view+span)/self.total()), 4))
        if bar != self.bar and not self.animating:
            self.bar = bar; self.scrollbar.set(*bar)

    TOGGLES = [('mute', 'Mute', 98, 134), ('solo', 'Solo', 138, 172)]

    def paint_headers(self, width):
        self.canvas.create_rectangle(0, 30, self.LEFT-1, 38+len(self.tracks)*self.ROW, fill='#0b0b0e', outline='')
        heard = audible_clips([{'track': i} for i in range(len(self.tracks))], self.tracks)
        heard = {c['track'] for c in heard}
        used = {c['track'] for c in self.clips}
        for i, track in enumerate(self.tracks):
            y = 34+i*self.ROW
            self.canvas.create_line(0, y+81, width, y+81, fill='#1b1b22')
            self.canvas.create_rectangle(4, y, self.LEFT-6, y+76, fill='#101014', outline='#24242c')
            name = track['name'] if len(track['name']) <= 12 else track['name'][:11]+'…'
            self.canvas.create_text(12, y+14, text=name, anchor='w', font=('Segoe UI', 9),
                                    fill='#eeeeff' if i in heard else '#5c5c68')
            for key, letter, x, end in self.TOGGLES:
                on = track[key]
                self.canvas.create_rectangle(x, y+5, end, y+23, fill='#f2f2f2' if on else '#000000', outline='#3a3a44')
                self.canvas.create_text((x+end)/2, y+14, text=letter, fill='#0a0a0a' if on else '#f2f2f2', font=('Segoe UI', 8, 'bold'))
            if i not in used:
                self.canvas.create_text(181, y+14, text='×', fill='#999999', font=('Segoe UI', 12))
            start, end = self.BAR
            pan = track['pan']
            rows = [('Volume', y+40, track['volume']/1.5, 0, f"{track['volume']*100:.0f}%"),
                    ('Pan', y+61, (pan+1)/2, .5, 'C' if not pan else f"{'L' if pan < 0 else 'R'}{abs(pan)*100:.0f}")]
            for label, row, value, origin, shown in rows:
                self.canvas.create_text(12, row, text=label, anchor='w', fill='#8e8e9b', font=('Segoe UI', 8))
                self.canvas.create_rectangle(start, row-3, end, row+3, fill='#24242c', outline='')
                a, b = sorted((start+(end-start)*origin, start+(end-start)*value))
                self.canvas.create_rectangle(a, row-3, b, row+3, fill='#91acff', outline='')
                knob = start+(end-start)*value
                self.canvas.create_oval(knob-5, row-5, knob+5, row+5, fill='#f2f2f2', outline='')
                self.canvas.create_text((start+end)/2, row+9, text=shown, fill='#777784', font=('Segoe UI', 7))

    def set_bar(self, x):
        start, end = self.BAR
        value = max(0, min(1, (x-start)/(end-start)))
        key, i = self.drag_mode, self.drag_track
        if key == 'volume':
            level = value*1.5
            self.tracks[i][key] = 1.0 if abs(level-1) < .04 else round(level, 2)
        else:
            pan = value*2-1
            self.tracks[i][key] = 0.0 if abs(pan) < .08 else round(pan, 2)
        self.paint()

    def header_press(self, x, y):
        i = int((y-34)//self.ROW)
        if not 0 <= i < len(self.tracks): return
        inside = y-34-i*self.ROW
        if 5 <= inside <= 23:
            for key, _, left, right in self.TOGGLES:
                if left <= x <= right:
                    self.snapshot(); self.tracks[i][key] = not self.tracks[i][key]; self.paint(); return
            if x > 174 and all(c['track'] != i for c in self.clips):
                self.snapshot(); self.tracks.pop(i)
                for clip in self.clips:
                    if clip['track'] > i: clip['track'] -= 1
                self.paint()
            return
        key = 'volume' if 31 <= inside <= 50 else 'pan' if 52 <= inside <= 72 else None
        if key and self.BAR[0]-6 <= x <= self.BAR[1]+6:
            self.snapshot(); self.drag_mode = key; self.drag_track = i
            self.canvas.grab_set(); self.set_bar(x)

    def double(self, event):
        """Double-click: rename a track, or reset its volume or pan."""
        if self.busy or event.x >= self.LEFT: return
        y = self.canvas.canvasy(event.y)
        i = int((y-34)//self.ROW)
        if not 0 <= i < len(self.tracks): return
        inside = y-34-i*self.ROW
        self.drag_mode = None
        if inside <= 27 and event.x < 96: self.rename_track(i); return
        if 31 <= inside <= 50: self.tracks[i]['volume'] = 1.0
        elif 52 <= inside <= 72: self.tracks[i]['pan'] = 0.0
        self.paint()

    def find(self, event):
        """(clip index, part) under the mouse; part is fade_in, fade_out, in, out or move."""
        y = self.canvas.canvasy(event.y)
        if y < 30 or event.x < self.LEFT: return None, None
        row = int((y-34)//self.ROW); inside = y-34-row*self.ROW
        order = list(range(len(self.clips)))
        if self.selected is not None: order.remove(self.selected); order.append(self.selected)
        for index in reversed(order):   # the selected clip first, then the topmost
            clip = self.clips[index]
            a = self.x(clip['offset']); b = self.x(clip['offset']+clip_length(clip))
            if clip['track'] != row or not a-7 <= event.x <= b+7 or inside > 80: continue
            if index == self.selected and inside <= 13:
                for key, x in [('fade_in', a+clip.get('fade_in',0)*self.scale()), ('fade_out', b-clip.get('fade_out',0)*self.scale())]:
                    if abs(event.x-x) <= 8: return index, key
            return index, 'in' if abs(event.x-a) < 9 else 'out' if abs(event.x-b) < 9 else 'move'
        return None, None

    def hover(self, event):
        if self.drag_mode: return
        index, part = self.find(event)
        y = self.canvas.canvasy(event.y)
        if index is not None: cursor = {'move': 'fleur', 'in': 'sb_h_double_arrow', 'out': 'sb_h_double_arrow'}.get(part, 'hand2')
        elif event.x < self.LEFT and 34 <= y < 34+len(self.tracks)*self.ROW: cursor = 'hand2'
        else: cursor = ''
        if self.canvas.cget('cursor') != cursor: self.canvas.configure(cursor=cursor)

    def press(self, event):
        self.canvas.focus_set()
        if self.busy: return
        self.stop(); self.moved = False
        y = self.canvas.canvasy(event.y)
        if y >= 30 and event.x < self.LEFT:
            self.header_press(event.x, y); return
        index, part = self.find(event)
        self.canvas.grab_set()
        if index is None:
            self.drag_mode = 'scrub'
            self.position = max(0, min(self.total(), self.at(event.x)))
            if y >= 30: self.select(None)
            else: self.paint()
            return
        self.select(index)
        self.drag_mode = part
        self.drag_x = event.x; self.drag_scale = self.scale(); self.original = copy.deepcopy(self.clips[index])

    def snap(self, clip, offset, event):
        """Pull either end of a moving clip onto nearby edges, the red line or zero. Alt turns it off."""
        self.guide = None
        if event.state & 0x20000: return offset
        length = clip_length(clip); best = 8/self.drag_scale
        points = [0., self.position]
        for other in self.clips:
            if other is not clip: points += [other['offset'], other['offset']+clip_length(other)]
        result = offset
        for point in points:
            for start in (point, point-length):
                if start >= 0 and abs(start-offset) < best:
                    best = abs(start-offset); result = start; self.guide = point
        return result

    def drag(self, event):
        if self.drag_mode == 'scrub':
            self.position = max(0, min(self.total(), self.at(event.x))); self.paint(); return
        if self.drag_mode in ('volume', 'pan'): self.set_bar(event.x); return
        if not self.drag_mode or self.selected is None or self.busy: return
        clip = self.clips[self.selected]; old = self.original
        row = max(0, min(len(self.tracks)-1, int((self.canvas.canvasy(event.y)-34)//self.ROW)))
        if not self.moved:   # a plain click only selects; it never adds an undo step
            if abs(event.x-self.drag_x) < 4 and (self.drag_mode != 'move' or row == old['track']): return
            self.moved = True; self.snapshot()
        delta = (event.x-self.drag_x)/self.drag_scale
        speed = old.get('speed', 1.); length = clip_length(old)
        if self.drag_mode == 'move':
            clip['offset'] = self.snap(clip, max(0, old['offset']+delta), event)
            clip['track'] = row
        elif self.drag_mode == 'fade_in':
            clip['fade_in'] = max(0, min(length-old.get('fade_out', 0), old.get('fade_in', 0)+delta))
        elif self.drag_mode == 'fade_out':
            clip['fade_out'] = max(0, min(length-old.get('fade_in', 0), old.get('fade_out', 0)-delta))
        elif self.drag_mode == 'in':
            available = (old['duration']-old['out'])/speed if old.get('reverse') else old['in']/speed
            delta = max(-min(available, old['offset']), min(delta, length-.01))
            if old.get('reverse'): clip['out'] = old['out']-delta*speed
            else: clip['in'] = old['in']+delta*speed
            clip['offset'] = old['offset']+delta
        else:
            length = max(.01, length+delta)
            if old.get('reverse'): clip['in'] = max(0, old['out']-length*speed)
            else: clip['out'] = min(old['duration'], old['in']+length*speed)
        self.select(self.selected)

    def release(self,event):
        if self.drag_mode=='scrub':self.position=max(0,min(self.total(),self.at(event.x)))
        self.drag_mode=None; self.guide=None
        try:self.canvas.grab_release()
        except tk.TclError:pass
        self.paint()

    def apply_values(self):
        if self.selected is None or self.busy: return
        clip = self.clips[self.selected]
        try:
            values = {k: float(v.get()) for k, v in self.values.items()}
            if not all(math.isfinite(v) for v in values.values()) or not (values['offset']>=0 and 0<=values['in']<values['out']<=clip['duration'] and values['fade_in']>=0 and values['fade_out']>=0): raise ValueError()
        except ValueError: self.status.configure(text='Those times do not fit this clip. Check that Trim to is after Trim from.'); return
        self.snapshot(); clip.update(values); self.select(self.selected)

    def change_speed(self,speed):
        if self.selected is None or self.busy:return
        self.snapshot();self.clips[self.selected]['speed']=max(.25,min(4,speed));self.select(self.selected)

    def toggle_reverse(self):
        if self.selected is None or self.busy:return
        self.snapshot();clip=self.clips[self.selected];clip['reverse']=not clip.get('reverse',False);self.select(self.selected)

    def isolate(self):
        if self.selected is None or self.busy:return
        from isolation import start_isolation
        start_isolation(self)

    def set_fade(self, key, length):
        if self.selected is None or self.busy: return
        self.snapshot(); clip = self.clips[self.selected]
        clip[key] = min(length, clip_length(clip)); self.select(self.selected)

    def split(self):
        if self.selected is None or self.busy: return
        clip = self.clips[self.selected]; local = self.position-clip['offset']
        if not .001 < local < clip_length(clip)-.001:
            self.status.configure(text='Move the red line over this clip first: click the ruler where you want the cut.'); return
        self.snapshot(); other = copy.deepcopy(clip)
        if clip.get('reverse'):
            cut=clip['out']-local*clip.get('speed',1.)
            clip['in']=cut;other['out']=cut
        else:
            cut=clip['in']+local*clip.get('speed',1.)
            clip['out']=cut;other['in']=cut
        clip['fade_out']=0
        other['offset']=self.position;other['fade_in']=0
        self.clips.insert(self.selected+1, other); self.select(self.selected+1)

    def remove(self):
        if self.selected is None or self.busy: return
        self.snapshot(); self.clips.pop(self.selected); self.select(None)

    def step_history(self, source, other):
        if source and not self.busy:
            self.stop(); other.append(copy.deepcopy((self.clips, self.tracks)))
            self.clips, self.tracks = source.pop(); self.select(None)

    def undo(self): self.step_history(self.history, self.future)

    def redo(self): self.step_history(self.future, self.history)

    def fit(self):
        if self.zoom_job is not None:self.after_cancel(self.zoom_job);self.zoom_job=None
        self.precision_timer(False)
        self.animating = False
        self.zoom = self.zoom_target = 1.; self.view = 0; self.paint()

    def precision_timer(self,active):
        if active==self.precise_timer:return
        if active:self.precise_timer=ctypes.windll.winmm.timeBeginPeriod(1)==0
        else:ctypes.windll.winmm.timeEndPeriod(1);self.precise_timer=False

    def set_zoom(self, value):
        if self.zoom_job is not None: self.after_cancel(self.zoom_job)
        self.zoom_target = max(1, min(value, self.total()/.1))
        self.precision_timer(True)
        original = self.zoom; begin = time.perf_counter(); next_frame=begin; anchor = self.view+self.total()/self.zoom/2
        def tick():
            nonlocal next_frame
            self.zoom_job = None
            t = min(1, (time.perf_counter()-begin)/.2); ease = t*t*(3-2*t)
            self.zoom = math.exp(math.log(original)+(math.log(self.zoom_target)-math.log(original))*ease)
            self.view = max(0, min(self.total()-self.total()/self.zoom, anchor-self.total()/self.zoom/2))
            self.animating = t<1; self.paint()
            if t<1:
                next_frame+=1/60;now=time.perf_counter()
                if next_frame<now:next_frame=now+1/60
                self.zoom_job=self.after(max(1,int((next_frame-now)*1000)),tick)
            else:self.precision_timer(False)
        tick()

    def pan(self, *args):
        span = self.total()/self.zoom
        value = float(args[1])*self.total() if args[0]=='moveto' else self.view+int(args[1])*span*.1
        self.view = max(0, min(self.total()-span, value)); self.paint()

    def wheel(self, event):
        if event.state&4: self.set_zoom(self.zoom_target*(1.2 if event.delta>0 else 1/1.2))
        elif event.state&1: self.pan('scroll', -1 if event.delta>0 else 1, 'units')
        else: self.canvas.yview_scroll(-1 if event.delta>0 else 1, 'units')
        return 'break'

    def mci(self, command, buffer=None):
        return ctypes.windll.winmm.mciSendStringW(command, buffer, len(buffer) if buffer is not None else 0, None)

    def stop(self):
        self.mci(f'close {self.alias}'); self.playing = False
        if self.preview:
            try: os.remove(self.preview)
            except OSError: pass
            self.preview = None

    def play(self):
        if self.playing: self.stop(); return
        if self.busy: return
        if not self.clips: self.status.configure(text='Nothing to play yet. Make a beat, record or add audio first.'); return
        end=max(c['offset']+clip_length(c) for c in self.clips)
        if self.position>=end:self.position=0
        handle, self.preview = tempfile.mkstemp(prefix='resonate-mix-', suffix='.wav'); os.close(handle)
        self.render(self.preview, preview=True)

    def export(self):
        if self.busy: return
        if not self.clips: self.status.configure(text='Nothing to export yet.'); return
        ext = self.api.FORMATS[self.format.get()][0]
        path = filedialog.asksaveasfilename(parent=self.app, title='Export song', defaultextension='.'+ext, filetypes=[(self.format.get(), '*.'+ext)])
        if not path: return
        if any(os.path.normcase(os.path.abspath(path))==os.path.normcase(c['path']) for c in self.clips):
            self.status.configure(text='Choose a new output file to keep your original audio safe.'); return
        self.render(path)

    def render(self, path, preview=False):
        self.busy = True; self.cancelled = False
        self.status.configure(text='Getting ready to play…' if preview else 'Exporting your song…')
        clips = copy.deepcopy(self.clips)
        fmt = self.format.get()
        settings = {'format': fmt, 'bitrate': self.app.bitrate_var.get(), 'rate': self.app.rate_var.get(), 'channels': self.app.channels_var.get()}
        codec = None if preview else self.api.FORMATS[fmt][1]+self.app.encode_args(settings, self.api.FORMATS[fmt][2])
        staging = path
        if not preview:
            handle, staging = tempfile.mkstemp(prefix='.resonate-export-',suffix=os.path.splitext(path)[1],dir=os.path.dirname(os.path.abspath(path)))
            os.close(handle)
        try:
            command = mix_command(self.app.ffmpeg, clips, staging, self.position if preview else 0, codec,
                                  tracks=copy.deepcopy(self.tracks), master=self.mastering and not preview)
        except ValueError as error:
            self.busy = False; self.status.configure(text=str(error))
            if not preview: os.remove(staging)
            return
        def worker():
            try:
                self.proc = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=self.api.NO_WINDOW)
                _, error = self.proc.communicate()
                if self.proc.returncode: raise ValueError(error.decode(errors='replace')[-300:] or 'Task cancelled')
                if not preview: os.replace(staging,path)
                self.messages.put(('preview', path) if preview else ('finished', 'Exported: '+os.path.basename(path)))
            except Exception as error:
                self.messages.put(('finished', str(error)))
                try: os.remove(staging)
                except OSError: pass
        threading.Thread(target=worker, daemon=True).start()

    def cancel(self):
        self.cancelled = True
        if self.proc is not None and self.proc.poll() is None: self.proc.terminate()

    def save_project(self):
        path = filedialog.asksaveasfilename(parent=self.app, defaultextension='.resonate.json', filetypes=[('Resonate project', '*.resonate.json')])
        if path:
            with open(path, 'w', encoding='utf-8') as stream: json.dump({'version': 2, 'clips': self.clips, 'tracks': self.tracks,
                                              'beat': getattr(self.app, 'beat_pattern', None)}, stream)

    def open_project(self):
        if self.busy: return
        path = filedialog.askopenfilename(parent=self.app, filetypes=[('Resonate project', '*.json')])
        if not path: return
        try:
            with open(path, encoding='utf-8') as stream: data = json.load(stream)
            clips = data['clips']
            if not isinstance(clips, list): raise ValueError('Invalid project')
            tracks = data.get('tracks')
            if tracks is None:  # version 1 projects: one clip per row
                tracks = [new_track(i+1) for i in range(len(clips))]
                for i, clip in enumerate(clips): clip['track'] = i
            if not isinstance(tracks, list): raise ValueError('Invalid project')
            for track in tracks:
                if not (isinstance(track['name'], str) and isinstance(track['mute'], bool) and isinstance(track['solo'], bool)
                        and 0 <= track['volume'] <= 1.5 and -1 <= track['pan'] <= 1): raise ValueError('Invalid track settings')
            for clip in clips:
                if not (isinstance(clip['track'], int) and 0 <= clip['track'] < len(tracks)): raise ValueError('Invalid clip track')
                clip.setdefault('speed',1.);clip.setdefault('reverse',False)
                tempo_filters(clip['speed'])
                if not isinstance(clip['reverse'],bool):raise ValueError('Invalid reverse setting')
                for key in ('duration', 'in', 'out', 'offset', 'fade_in', 'fade_out'):
                    if not isinstance(clip[key], (int, float)) or not math.isfinite(clip[key]): raise ValueError('Invalid clip time')
                if not (0<=clip['in']<clip['out']<=clip['duration'] and clip['offset']>=0): raise ValueError('Invalid clip range')
                if not os.path.isfile(clip['path']): raise ValueError('Missing audio: '+clip['path'])
                peaks=clip.get('peaks',[])
                if not isinstance(peaks,list) or len(peaks)>100000 or any(not isinstance(v,(float,int)) or not math.isfinite(v) or not 0<=v<=1 for v in peaks):raise ValueError('Invalid waveform data')
            if data.get('beat'): self.app.beat_pattern = studio.validate(data['beat'])
            self.snapshot(); self.clips, self.tracks = clips, tracks; self.select(None); self.fit()
        except Exception as error: self.status.configure(text=str(error))

    def destroy(self):
        if self.closed: return
        if self.recording: self.finish_record(keep=True)
        self.closed = True; self.cancel(); self.stop(); self.precision_timer(False)
        self.app.timeline_project = copy.deepcopy(self.clips)
        self.app.timeline_tracks = copy.deepcopy(self.tracks)
        self.app.active_editor = None
        for job in (self.job, self.zoom_job, self.inspector_job):
            if job is not None: self.after_cancel(job)
        if self.app.activity_wave.winfo_exists(): self.app.activity_wave.animate(True)
        super().destroy()
