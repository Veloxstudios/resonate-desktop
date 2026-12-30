---
name: make-audio
description: Make beats, melodies, loops or full songs, mix or master tracks, and convert audio with Resonate. Use when the user asks for a beat, music, a backing track, a mix or an audio conversion.
---

# Make audio with Resonate

Use the `resonate` tools: `make_beat`, `mix_audio`, `convert_audio`, `audio_info`, `list_audio`.

## A beat
1. Start from the closest preset, then change drum rows to fit what the user described.
2. For a melody, pick one key and keep to its notes. Leave gaps; a few held notes beat sixteen busy ones.
3. Keep `reverb` and `echo` under 0.4 unless the user wants a spacey sound.

## A song
1. Choose one `bpm` and use it for every part.
2. Make each part as its own beat: drums, bass or chords (C3 to B3), then the lead (C4 to C5).
3. Arrange them with `mix_audio`. A part's start time is its bar number times `seconds_per_bar`. Repeat a clip to loop it.
4. A simple shape: 4 bars intro, 8 verse, 8 chorus with every part, 4 outro with a `fade_out`.
5. Set `volume` near 1 for drums and 0.5 to 0.7 for melody and chords.

## After making something
Give the user the audio file's path, and say that the project file opens in Resonate (Studio > File > Open project).
You can't hear the result, so describe what you made and ask what to change.
