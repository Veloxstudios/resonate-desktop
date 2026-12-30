"""Builds the FFmpeg command for a multi-track mix. No GUI imports."""
import math


def clip_length(clip):
    return (clip['out']-clip['in'])/clip.get('speed',1.)


def tempo_filters(speed):
    if not math.isfinite(speed) or not .25<=speed<=4:raise ValueError('Speed must be between 0.25× and 4×')
    filters=[]
    while speed<.5:filters.append('atempo=0.5');speed/=.5
    while speed>2:filters.append('atempo=2.0');speed/=2
    filters.append(f'atempo={speed:.8f}')
    return filters


def new_track(number):
    return {'name': f'Track {number}', 'volume': 1.0, 'pan': 0.0, 'mute': False, 'solo': False}


def audible_clips(clips, tracks):
    """Clips that should be heard: solo wins over everything except mute."""
    soloed = any(t['solo'] for t in tracks)
    return [c for c in clips
            if not tracks[c['track']]['mute'] and (not soloed or tracks[c['track']]['solo'])]


def track_filters(track):
    chain = ''
    if track['volume'] != 1:
        chain += f",volume={track['volume']:.3f}"
    if track['pan']:
        left, right = min(1, 1-track['pan']), min(1, 1+track['pan'])
        chain += f",pan=stereo|c0={left:.3f}*c0|c1={right:.3f}*c1"
    return chain


# Gentle glue compression, then loudness levelling to streaming level.
MASTER = 'acompressor=threshold=0.125:ratio=2:attack=20:release=250,loudnorm=I=-14:TP=-1:LRA=11,aresample=48000'


def mix_command(ffmpeg, clips, destination, start=0, codec=None, tracks=None, master=False):
    """Trim each input accurately, apply its fades, then place it on the timeline."""
    if not clips:
        raise ValueError("Add at least one audio clip first.")
    if tracks is not None:
        clips = audible_clips(clips, tracks)
        if not clips:
            raise ValueError("Every track with audio is muted. Unmute one first.")
    cmd = [ffmpeg, '-v', 'error', '-nostdin', '-y']
    # Seek up to 1 s early and trim that lead-in off: compressed decoders (MP3)
    # need a few frames to warm up, so seeking straight to 'in' shifts the audio.
    prerolls = [min(clip['in'], 1.) for clip in clips]
    for clip, preroll in zip(clips, prerolls):
        cmd += ['-ss', str(clip['in']-preroll), '-t', str(clip['out']-clip['in']+preroll), '-i', clip['path']]
    filters = []
    for i, clip in enumerate(clips):
        duration = clip_length(clip)
        chain = f'[{i}:a:0]atrim=start={prerolls[i]},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo'
        if clip.get('reverse'):chain+=',areverse'
        chain+=','+','.join(tempo_filters(clip.get('speed',1.)))
        for name in ('fade_in', 'fade_out'):
            length = min(max(0, clip.get(name, 0)), duration)
            if length:
                begin = 0 if name == 'fade_in' else duration-length
                chain += f",afade=t={'in' if name=='fade_in' else 'out'}:st={begin}:d={length}"
        if tracks is not None:
            chain += track_filters(tracks[clip['track']])
        chain += f",adelay={round(clip['offset']*1000)}:all=1[a{i}]"
        filters.append(chain)
    labels = ''.join(f'[a{i}]' for i in range(len(clips)))
    filters.append(f'{labels}amix=inputs={len(clips)}:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.95:latency=1[mix]')
    source = '[mix]'
    if master:
        filters.append(f'[mix]{MASTER}[master]')
        source = '[master]'
    output = source
    if start:
        filters.append(f'{source}atrim=start={start},asetpts=PTS-STARTPTS[preview]')
        output = '[preview]'
    cmd += ['-filter_complex', ';'.join(filters), '-map', output]
    return cmd + (codec or ['-c:a', 'pcm_s16le']) + [destination]
