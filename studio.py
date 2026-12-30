"""Beat maker screen: tap drums, draw a melody, shape the sound, send it to the studio."""
import copy
import os
import tempfile
import time
import tkinter as tk

import customtkinter as ctk
from dropdowns import ResonateDropdown
from sound import (DRUMS, HIGH, LOW, NOTE_NAMES, PRESETS, STEPS, WAVES, click_track, drum, library,
                   new_pattern, render, step_seconds, tone, validate, write_wav)


def play_file(path, loop=False):
    import winsound
    flags = winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
    winsound.PlaySound(path, flags | (winsound.SND_LOOP if loop else 0))


def play_loop(path):
    play_file(path, loop=True)


def stop_loop():
    import winsound
    winsound.PlaySound(None, 0)


class BeatMaker(ctk.CTkFrame):
    LEFT = 92

    def __init__(self, timeline):
        super().__init__(timeline, fg_color=timeline.api.BG, corner_radius=0)
        self.timeline, self.app, self.api = timeline, timeline.app, timeline.api
        if not getattr(self.app, 'beat_pattern', None):
            self.app.beat_pattern = new_pattern()
        self.pattern = self.app.beat_pattern
        self.view = 'Drums'
        self.playing = False
        self.preview = None
        self.job = None
        self.note = None
        self.painting = None
        self.history = []
        self.samples = {}
        self.place(relx=0, rely=0, relwidth=1, relheight=1)
        self.lift()
        api = self.api

        header = self.row(pady=(16, 8))
        self.button(header, '← Studio', self.destroy, 85).pack(side='left')
        ctk.CTkLabel(header, text='Beat maker', font=api.font(24), text_color=api.TEXT).pack(side='left', padx=14)
        self.button(header, 'Add to studio →', self.send, 130).pack(side='right')

        tools = self.row()
        self.play_btn = self.button(tools, '▶ Play', self.toggle, 75)
        self.play_btn.pack(side='left')
        self.preset = ctk.StringVar(value='Starter beats')
        ResonateDropdown(tools, variable=self.preset, values=list(PRESETS), width=130,
                         command=self.use_preset).pack(side='left', padx=6)
        self.button(tools, 'Undo', self.undo, 60).pack(side='left')
        self.button(tools, 'Clear', self.clear, 60).pack(side='left', padx=4)
        self.button(tools, '+', lambda: self.tempo(5), 34).pack(side='right')
        self.bpm_label = ctk.CTkLabel(tools, text='', text_color=api.TEXT, width=70)
        self.bpm_label.pack(side='right')
        self.button(tools, '−', lambda: self.tempo(-5), 34).pack(side='right')
        ctk.CTkLabel(tools, text='Tempo', text_color=api.MUTED).pack(side='right', padx=4)

        tabs = self.row()
        self.drum_btn = self.button(tabs, '● Drums', lambda: self.show('Drums'), 85)
        self.drum_btn.pack(side='left')
        self.roll_btn = self.button(tabs, 'Melody', lambda: self.show('Melody'), 85)
        self.roll_btn.pack(side='left', padx=4)
        self.hint = ctk.CTkLabel(tabs, text='', text_color=api.MUTED)
        self.hint.pack(side='left', padx=10)

        self.status = ctk.CTkLabel(self, text='', text_color=api.MUTED, anchor='w')
        self.status.pack(side='bottom', fill='x', padx=22, pady=(0, 10))
        effects = self.row(side='bottom')
        self.sliders = {}
        for key, label in [('reverb', 'Reverb'), ('echo', 'Echo'), ('filter', 'Muffle')]:
            ctk.CTkLabel(effects, text=label, text_color=api.MUTED).pack(side='left', padx=(0, 4))
            slider = ctk.CTkSlider(effects, from_=0, to=1, width=130, button_color=api.TEXT,
                                   button_hover_color=api.TEXT, progress_color='#91acff')
            slider.pack(side='left', padx=(0, 14))
            slider.bind('<ButtonRelease-1>', lambda e, k=key, s=slider: self.change(k, round(float(s.get()), 2)))
            self.sliders[key] = slider
        sound = self.row(side='bottom')
        ctk.CTkLabel(sound, text='Melody sound', text_color=api.MUTED).pack(side='left', padx=(0, 6))
        self.wave = ctk.StringVar()
        ResonateDropdown(sound, variable=self.wave, values=WAVES, width=100,
                         command=lambda v: self.change('wave', v)).pack(side='left')
        ctk.CTkLabel(sound, text='Repeat', text_color=api.MUTED).pack(side='left', padx=(16, 6))
        self.bars = ctk.StringVar()
        ResonateDropdown(sound, variable=self.bars, values=['1 bar', '2 bars', '4 bars', '8 bars'], width=90,
                         command=lambda v: self.change('bars', int(v.split()[0]))).pack(side='left')

        self.canvas = tk.Canvas(self, bg='#0b0b0e', highlightthickness=0, height=100, cursor='hand2')
        self.canvas.pack(fill='both', expand=True, padx=22, pady=8)
        self.canvas.bind('<Configure>', lambda e: self.paint())
        self.canvas.bind('<Button-1>', self.press)
        self.canvas.bind('<B1-Motion>', self.stretch)
        self.canvas.bind('<ButtonRelease-1>', self.release)
        self.canvas.bind('<space>', lambda e: self.toggle())
        self.canvas.bind('<Control-z>', lambda e: self.undo())
        self.canvas.focus_set()
        self.sync()
        self.show('Drums')

    def row(self, pady=4, side='top'):
        frame = ctk.CTkFrame(self, fg_color='transparent')
        frame.pack(side=side, fill='x', padx=22, pady=pady)
        return frame

    def button(self, parent, text, command, width):
        return self.api.MotionButton(parent, text=text, command=command, width=width, height=32)

    def sync(self):
        """Show the pattern's settings in every control."""
        p = self.pattern
        self.bpm_label.configure(text=f"{p['bpm']} BPM")
        self.wave.set(p['wave'])
        self.bars.set(f"{p['bars']} bar{'s' if p['bars'] > 1 else ''}")
        for key, slider in self.sliders.items():
            slider.set(p[key])

    def remember(self):
        self.history = (self.history+[copy.deepcopy(self.pattern)])[-50:]

    def undo(self):
        if self.history:
            old = self.history.pop()
            self.pattern.clear()
            self.pattern.update(old)
            self.sync()
            self.paint()
            self.refresh()

    def use_preset(self, name):
        self.after_idle(lambda: self.preset.set('Starter beats'))
        self.remember()
        bpm, hits = PRESETS[name]
        self.pattern['bpm'] = bpm
        self.pattern['drums'] = {d: [int(c == 'x') for c in hits.get(d, '.'*STEPS)] for d in DRUMS}
        self.sync()
        self.show('Drums')
        if not self.playing:
            self.start()
        else:
            self.refresh()
        self.status.configure(text=f'{name} loaded. Change any square to make it yours, or press Undo to go back.')

    def rows(self):
        return DRUMS if self.view == 'Drums' else list(range(HIGH, LOW-1, -1))

    def cell(self):
        width = max(1, self.canvas.winfo_width()-self.LEFT-4)/STEPS
        height = max(1, self.canvas.winfo_height()-24)/len(self.rows())
        return width, min(height, 58)

    TOP = 20

    def paint(self):
        self.canvas.delete('all')
        w, h = self.cell()
        for i in range(STEPS):
            beat = i % 4 == 0
            self.canvas.create_text(self.LEFT+(i+.5)*w, 10, text=str(i//4+1) if beat else '·',
                                    fill='#f2f2f2' if beat else '#4a4a55', font=('Segoe UI', 9))
        for r, row in enumerate(self.rows()):
            y = self.TOP+r*h
            sharp = self.view != 'Drums' and '#' in NOTE_NAMES[row % 12]
            label = row if self.view == 'Drums' else f'{NOTE_NAMES[row % 12]}{row//12-1}'
            self.canvas.create_text(8, y+h/2, text=label, anchor='w', fill='#c9c9d2' if not sharp else '#777784',
                                    font=('Segoe UI', 9 if h > 14 else 7))
            for i in range(STEPS):
                x = self.LEFT+i*w
                fill = '#101014' if sharp else ('#1d1d25' if (i//4) % 2 else '#15151b')
                if self.view == 'Drums' and self.pattern['drums'][row][i]:
                    fill = '#91acff'
                self.canvas.create_rectangle(x+1, y+1, x+w-1, y+h-1, fill=fill, outline='')
        if self.view != 'Drums':
            for start, midi, size in self.pattern['notes']:
                x, y = self.LEFT+start*w, self.TOP+(HIGH-midi)*h
                self.canvas.create_rectangle(x+1, y+1, x+size*w-1, y+h-1, fill='#91acff', outline='#b2a0ff')
        self.playhead()

    def playhead(self):
        self.canvas.delete('head')
        if not self.playing:
            return
        w, h = self.cell()
        step = int((time.perf_counter()-self.began)/step_seconds(self.pattern)) % STEPS
        x = self.LEFT+step*w
        self.canvas.create_rectangle(x, self.TOP, x+w, self.TOP+h*len(self.rows()), outline='#ff727e', width=2, tags='head')

    def tick(self):
        self.playhead()
        self.job = self.after(30, self.tick)

    def show(self, view):
        self.view = view
        self.drum_btn.configure(text=('● ' if view == 'Drums' else '')+'Drums')
        self.roll_btn.configure(text=('● ' if view != 'Drums' else '')+'Melody')
        self.hint.configure(text='Click or drag across squares. Click a drum name to hear it.' if view == 'Drums'
                            else 'Click to add a note, drag right to hold it, click it again to remove.')
        self.paint()

    def locate(self, event):
        """(step, row); step is None on the row's label."""
        w, h = self.cell()
        row = int((event.y-self.TOP)//h)
        if event.y < self.TOP or not 0 <= row < len(self.rows()):
            return None
        step = int((event.x-self.LEFT)//w) if event.x >= self.LEFT else None
        if step is not None and step >= STEPS:
            return None
        return step, self.rows()[row]

    def hear(self, row):
        """Play one sound, unless the loop is already running."""
        if self.playing:
            return
        key = (row, self.pattern['wave'] if self.view != 'Drums' else '')
        try:
            if key not in self.samples:
                handle, path = tempfile.mkstemp(prefix='resonate-hit-', suffix='.wav')
                os.close(handle)
                write_wav(path, drum(row) if self.view == 'Drums' else tone(row, .3, self.pattern['wave']))
                self.samples[key] = path
            play_file(self.samples[key])
        except Exception as error:
            self.status.configure(text=str(error))

    def press(self, event):
        self.canvas.focus_set()
        self.note = self.painting = None
        found = self.locate(event)
        if not found:
            return
        step, row = found
        if step is None:
            self.hear(row)
            return
        self.remember()
        if self.view == 'Drums':
            self.painting = 1-self.pattern['drums'][row][step]
            self.pattern['drums'][row][step] = self.painting
            if self.painting:
                self.hear(row)
        else:
            hit = [n for n in self.pattern['notes'] if n[1] == row and n[0] <= step < n[0]+n[2]]
            if hit:
                self.pattern['notes'].remove(hit[0])
            else:
                self.note = [step, row, 1]
                self.pattern['notes'].append(self.note)
                self.hear(row)
        self.changed = True
        self.paint()

    changed = False

    def stretch(self, event):
        if self.note:
            w, _ = self.cell()
            end = int((event.x-self.LEFT)//w)
            self.note[2] = max(1, min(STEPS, end+1)-self.note[0])
            self.paint()
        elif self.painting is not None:
            found = self.locate(event)
            if found and found[0] is not None and self.pattern['drums'][found[1]][found[0]] != self.painting:
                self.pattern['drums'][found[1]][found[0]] = self.painting
                self.paint()

    def release(self, event):
        self.note = self.painting = None
        if self.changed:
            self.changed = False
            self.refresh()

    def change(self, key, value):
        if self.pattern[key] == value:
            return
        self.remember()
        self.pattern[key] = value
        self.sync()
        self.refresh()

    def tempo(self, delta):
        self.change('bpm', max(40, min(240, self.pattern['bpm']+delta)))

    def clear(self):
        self.remember()
        if self.view == 'Drums':
            for row in self.pattern['drums'].values():
                row[:] = [0]*STEPS
        else:
            self.pattern['notes'].clear()
        self.paint()
        self.refresh()

    def toggle(self):
        if self.playing:
            self.stop()
        else:
            self.start()

    def start(self):
        try:
            handle, path = tempfile.mkstemp(prefix='resonate-beat-', suffix='.wav')
            os.close(handle)
            write_wav(path, render(self.pattern))
            play_loop(path)
        except Exception as error:
            self.status.configure(text=str(error))
            return
        self.preview, self.playing, self.began = path, True, time.perf_counter()
        self.play_btn.configure(text='■ Stop')
        self.tick()

    def stop(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        if self.playing:
            stop_loop()
            self.playing = False
        if self.preview:
            try:
                os.remove(self.preview)
            except OSError:
                pass
            self.preview = None
        if self.winfo_exists():
            self.play_btn.configure(text='▶ Play')
            self.playhead()

    def refresh(self):
        """Edits made while looping are heard straight away."""
        if self.playing:
            self.stop()
            self.start()

    def send(self):
        if self.timeline.busy:
            self.status.configure(text='Wait for the current studio task first.')
            return
        if not self.pattern['notes'] and not any(any(r) for r in self.pattern['drums'].values()):
            self.status.configure(text='Your beat is empty. Pick a starter beat or click some squares first.')
            return
        path = library('Beats')
        write_wav(path, render(self.pattern))
        timeline = self.timeline
        self.destroy()
        timeline.load([path])

    def destroy(self):
        self.stop()
        if self.samples:
            stop_loop()
        for path in self.samples.values():
            try:
                os.remove(path)
            except OSError:
                pass
        self.samples = {}
        timeline = self.timeline
        super().destroy()
        if timeline.winfo_exists():
            timeline.canvas.focus_set()
