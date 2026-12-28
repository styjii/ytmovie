"""Realistic video records (yt-dlp format for YouTube) for offline tests."""

from __future__ import annotations

import copy

MB = 1024 * 1024
LADDER = [(144, 256), (240, 426), (360, 640), (480, 854), (720, 1280), (1080, 1920), (1440, 2560), (2160, 3840)]


def _video(fid, ext, vcodec, w, h, size, fps=30):
    return {
        "format_id": str(fid),
        "ext": ext,
        "vcodec": vcodec,
        "acodec": "none",
        "width": w,
        "height": h,
        "fps": fps,
        "filesize": size,
        "tbr": size / 1000,
        "protocol": "https",
        "format_note": f"{h}p",
        "video_ext": ext,
        "audio_ext": "none",
        "url": f"https://example.invalid/{fid}",
    }


def _audio(fid, ext, acodec, lang, size, abr=128):
    return {
        "format_id": str(fid),
        "ext": ext,
        "vcodec": "none",
        "acodec": acodec,
        "language": lang,
        "filesize": size,
        "abr": abr,
        "tbr": abr,
        "protocol": "https",
        "format_note": "medium",
        "video_ext": "none",
        "audio_ext": ext,
        "url": f"https://example.invalid/{fid}",
    }


def make_formats(h264_up_to=1080, vp9_up_to=2160, av1_up_to=2160, langs=("fr-FR", "en-US")):
    formats = [
        {
            "format_id": "sb0",
            "ext": "mhtml",
            "vcodec": "none",
            "acodec": "none",
            "format_note": "storyboard",
            "protocol": "mhtml",
            "width": 48,
            "height": 27,
            "url": "https://example.invalid/sb0",
        }
    ]
    for i, (h, w) in enumerate(LADDER):
        if h <= h264_up_to:
            formats.append(_video(130 + i, "mp4", "avc1.64001f", w, h, int(h * 0.06 * MB)))
        if h <= vp9_up_to:
            formats.append(_video(240 + i, "webm", "vp09.00.40.08", w, h, int(h * 0.04 * MB)))
        if h <= av1_up_to:
            formats.append(_video(390 + i, "mp4", "av01.0.08M.08", w, h, int(h * 0.03 * MB)))
    for n, lang in enumerate(langs):
        formats.append(_audio(f"140-{n}", "m4a", "mp4a.40.2", lang, 3 * MB, 128))
        formats.append(_audio(f"251-{n}", "webm", "opus", lang, 2 * MB, 130))
    return formats


def make_info(**kwargs):
    info = {
        "id": "dQw4w9WgXcQ",
        "title": "Exemple de vidéo : <b>test</b> & co",
        "channel": "Chaîne d'exemple",
        "duration": 213,
        "upload_date": "20240502",
        "view_count": 1234567,
        "thumbnail": "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
        "formats": make_formats(**kwargs),
        "subtitles": {
            "en": [{"ext": "vtt", "name": "English"}],
            "fr": [{"ext": "vtt", "name": "French"}],
            "live_chat": [{"ext": "json"}],
        },
        "automatic_captions": {
            "en": [{"ext": "vtt", "name": "English"}],
            "fr": [{"ext": "vtt", "name": "French"}],
            "fr-orig": [{"ext": "vtt", "name": "French (Original)"}],
            "de": [{"ext": "vtt", "name": "German"}],
            "af": [{"ext": "vtt", "name": "Afrikaans"}],
        },
        "live_status": "not_live",
        "is_live": False,
        "webpage_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "extractor": "youtube",
        "extractor_key": "Youtube",
    }
    return copy.deepcopy(info)


def make_facebook_info(share_link: bool = False, progressive_only: bool = False, **kwargs):
    """Facebook record as yt-dlp produces it: DASH (video only + audio without language) and, sometimes,
    "all-in-one" files without announced codec (`sd` without height, `hd` at 720).
    """
    info = {
        "id": "1234567890123456",
        "title": "Vidéo Facebook d'exemple",
        "uploader": "Page d'exemple",
        "duration": 95.4,
        "upload_date": "20240615",
        "view_count": 4321,
        "thumbnail": "https://scontent.fcdg1-1.fna.fbcdn.net/v/t15.5256-10/example_n.jpg",
        "subtitles": {"en": [{"url": "https://video.xx.fbcdn.net/captions.srt"}]},
        "automatic_captions": {},
        "live_status": "not_live",
        "is_live": False,
        "extractor": "facebook",
        "extractor_key": "Facebook",
        "webpage_url": "https://www.facebook.com/watch/?v=1234567890123456",
    }
    formats = [
        {"format_id": "progressive_sd_src", "ext": "mp4", "url": "https://x.invalid/sd", "protocol": "https"},
        {
            "format_id": "progressive_hd_src",
            "ext": "mp4",
            "url": "https://x.invalid/hd",
            "protocol": "https",
            "height": 720,
        },
    ]
    if not progressive_only:
        for fid, h, w in (
            ("dash_360", 360, 640),
            ("dash_540", 540, 960),
            ("dash_720", 720, 1280),
            ("dash_1080", 1080, 1920),
        ):
            f = _video(fid, "mp4", "avc1.64001f", w, h, int(h * 0.05 * MB))
            f.pop("filesize")
            f["filesize_approx"] = int(h * 0.05 * MB)
            formats.append(f)
        audio = _audio("dash_audio", "m4a", "mp4a.40.2", None, 2 * MB)
        audio.pop("language")
        formats.append(audio)
    info["formats"] = formats
    if share_link:
        info["webpage_url"] = "https://www.facebook.com/reel/1234567890123456"
    info.update(kwargs)
    return copy.deepcopy(info)
