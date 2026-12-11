# MasterClip 1.6.5 — streams that just ended, FFmpeg that fixes itself, any AI

## Fixed
- **Streams that just ended work.** For an hour or more after a YouTube stream ends, YouTube is still
  processing it and every download failed ("ffmpeg exited with code 3199971767"). MasterClip now fetches
  the stream's own pieces directly (a 60 s part in about 4 s).
- **"Keep clipping" on a stream that already ended** no longer stops with "This stream isn't live right
  now". It clips the best parts of the past stream instead, and says so.
- **"Record N min" when the stream ended meanwhile** takes the stream's last N minutes instead of
  downloading the whole (often hours-long) stream.
- **"FFmpeg is not installed".** The downloader was never told where MasterClip's own FFmpeg is, so on
  PCs without FFmpeg on PATH every time-range download failed. Fixed. If FFmpeg is missing altogether
  (antivirus took it, or a source-folder install), MasterClip downloads it once at start (about 100 MB)
  with a progress banner, instead of failing at the first clip.
- **YouTube captions:** styled caption files (sent twice, with invisible padding and labels like
  "[Mr. Beast]" or "(upbeat music)") gave doubled words, stray "MUSIC)" words and scrambled two-line
  captions. They are now read correctly.
- Notes from the download step (like "the whole-stream scan was blocked") no longer vanish from the job.
- Just-ended streams always use the original-language sound, never one of YouTube's dubbed tracks.

## New
- **Any AI** in AI boost: ChatGPT (OpenAI), OpenRouter, Groq, DeepSeek, Mistral, Grok (xAI), Together,
  LM Studio on this PC, or any service with an OpenAI-style API (type its address). Pick the service,
  paste the key, press Save & test. "Find models" lists the service's models; leave Model empty and a
  good one is picked. Keys stay in Windows Credential Manager. Only what was said is sent, never the video.

## Not done in this release
- A new MasterClipSetup-1.6.5.exe has not been built yet (run packaging\build.ps1).
- Any AI was tested with fake services (request format, errors, model lists), not with a real paid key.
