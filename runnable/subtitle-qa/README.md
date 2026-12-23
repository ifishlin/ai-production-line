# Subtitle QA

A small, runnable extraction from a larger AI video-localization pipeline. It checks timed captions, proposes deterministic timing and segmentation changes, and compares the before and after results before keeping a repair.

```bash
python3 check_subtitles.py examples/captions.json
```

The included synthetic fixture has an overlapping caption and a caption that disappears too soon. The JSON output includes before and after findings, the repair decision and the accepted captions. Lower scores mean fewer or less severe findings. This fixture goes from 9 to 0 under the audit's scoring rules.

The CLI expects a JSON array with numeric `start` and `end` times in seconds and a `text` field. Captions can include an optional `logprob` from ASR. The baseline uses Python's standard library. With `--media`, the audit can use faster-whisper speech detection when available, or fall back to FFmpeg audio levels.

The excerpt covers the QA stage. Its score measures timing and readability rules. Translation quality and speech recognition accuracy require separate evaluation.
