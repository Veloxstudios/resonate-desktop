<p align="center">
  <img src="docs/icon.png" width="96" alt="Resonate Desktop icon">
</p>

<h1 align="center">Resonate Desktop</h1>

<p align="center">
  A minimal, black audio converter for Windows.<br>
  Convert audio files and pull the sound out of videos, in batches, entirely on your own computer.
</p>

<p align="center">
  <a href="https://github.com/Veloxstudios/resonate-desktop/releases/latest"><b>⬇ Download for Windows</b></a>
</p>

![Resonate Desktop](docs/screenshot.png)

## Download

1. Go to the [latest release](https://github.com/Veloxstudios/resonate-desktop/releases/latest).
2. Download **`Resonate-Desktop.exe`**.
3. Double-click it. Nothing to install: FFmpeg is built in.

> **Windows SmartScreen** may say *"Windows protected your PC"* because the app isn't code-signed.
> Click **More info → Run anyway**.

## Features

- **9 output formats**: MP3, WAV, FLAC, AAC (M4A), ALAC (lossless M4A), OGG, OPUS, WMA, AIFF
- **Batch conversion**: add files one by one or a whole folder (subfolders included)
- **Extract audio from video**: MP4, MKV, MOV, AVI, WEBM, WMV, FLV
- **Quality controls**: bitrate (64 to 320 kbps), sample rate, mono or stereo
- **Safe by default**: never overwrites existing files unless you ask it to
- **Keeps tags**: title, artist, album and so on are carried over where the format supports them
- **Live progress** for each file and for the whole batch, with cancel
- **Settings**: remember your last choices, open the output folder when done, play a sound when done
- **100% offline**: your files never leave your computer

![Settings panel](docs/settings.png)

## Studio

Press **Studio** to open the Resonate window, with a home screen, studio, beat maker, library and converter:

- **Playlist and mixer**: multiple tracks with volume, pan, mute and solo
- **Beat maker**: starter beats, 16-step drum machine, melody editor, reverb, echo and filter
- **Recording**: record your microphone while your song plays, with an optional metronome click
- **Mastering**: one switch for compression and loudness levelling on export

Beats, recordings, projects and exports are saved in `Music\Resonate`. The window uses Microsoft Edge WebView2, which
Windows 10 and 11 normally include; without it, the classic timeline opens instead.

## Use it from Claude or ChatGPT

Ask for a beat, a song, a mix or a conversion in plain words. Everything is made on your computer, saved in
`Music\Resonate\AI`, and comes with a project file you can open in the studio.

First install [uv](https://docs.astral.sh/uv/getting-started/installation/); it fetches everything else by itself.

**Claude Code**

```
/plugin marketplace add Veloxstudios/resonate-desktop
/plugin install resonate@veloxstudios
```

**ChatGPT desktop app and Codex** (they share these settings). Download this repository, then run:

```
codex mcp add resonate -- uv run --script "C:\path\to\resonate-desktop\resonate_cli.py" mcp
```

Without the Codex CLI, open the ChatGPT desktop app's **Settings > MCP servers**, add a **STDIO** server and enter the
same command. ChatGPT on the web can't start programs on your computer; it needs OpenAI's
[Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels).

**Command line**

```
uv run --script resonate_cli.py beat --preset Dancehall --bars 4 --name "My beat"
uv run --script resonate_cli.py mix "My beat.wav" vocals.mp3@4.8 --master --format mp3
uv run --script resonate_cli.py --help
```

## AI stem isolation (optional)

The multi-clip timeline can split a clip into vocals, instrumental, drums, bass, guitar, piano and other sounds,
locally with [Demucs](https://github.com/facebookresearch/demucs). The engine is installed separately:

1. Install 64-bit [Python 3.13](https://www.python.org/downloads/windows/) (keep the "py launcher" option ticked).
2. Download `setup-isolation.ps1` from the [latest release](https://github.com/Veloxstudios/resonate-desktop/releases/latest)
   and put it next to `Resonate-Desktop.exe`.
3. Run `powershell -ExecutionPolicy Bypass -File setup-isolation.ps1`. NVIDIA GPUs get the CUDA build
   automatically (about 2.5 GB); add `-Cpu` for the smaller CPU-only build.

AMD Radeon support through DirectML (`setup-isolation-directml.ps1`) is experimental and untested on Radeon hardware.

## Run from source

Requires Python 3.10+ on Windows.

```powershell
pip install -r requirements.txt
python resonate_desktop.py
```

## Build the .exe

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

The single-file app appears at `dist\Resonate Desktop.exe`.

## License

Resonate Desktop is free software, released under the [GNU GPL v3](LICENSE).

The Windows download bundles **[FFmpeg](https://ffmpeg.org)** 7.1 (the GPL v3 "essentials" build
by [gyan.dev](https://www.gyan.dev/ffmpeg/builds/), as packaged by
[imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg)). FFmpeg is a trademark of Fabrice Bellard.
FFmpeg's source code is available at [ffmpeg.org/download.html](https://ffmpeg.org/download.html).
