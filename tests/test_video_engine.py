import unittest
from pathlib import Path
from unittest.mock import patch

from video_engine import (
    VideoEngineError,
    build_ffmpeg_command,
    extract_specs,
    format_duration,
    parse_timestamp,
)


class TestTimestampParsing(unittest.TestCase):
    def test_seconds_integer_and_float(self):
        self.assertAlmostEqual(parse_timestamp("0"), 0.0)
        self.assertAlmostEqual(parse_timestamp("1.57"), 1.57)
        self.assertAlmostEqual(parse_timestamp("117.25"), 117.25)

    def test_mm_ss_and_hh_mm_ss(self):
        self.assertAlmostEqual(parse_timestamp("01:57"), 117.0)
        self.assertAlmostEqual(parse_timestamp("00:01:57.5"), 117.5)
        self.assertAlmostEqual(parse_timestamp("1:02:03"), 3723.0)

    def test_invalid_timestamps_raise(self):
        for bad in ["", "   ", "-5", "abc", "01:60", "1:2:3:4", "00:-10"]:
            with self.subTest(bad=bad):
                with self.assertRaises(VideoEngineError):
                    parse_timestamp(bad)


class TestFormatDuration(unittest.TestCase):
    def test_formats_seconds_to_hh_mm_ss(self):
        self.assertEqual(format_duration(0), "00:00:00.00")
        self.assertEqual(format_duration(117.5), "00:01:57.50")
        self.assertEqual(format_duration(3723.25), "01:02:03.25")


class TestBuildFfmpegCommand(unittest.TestCase):
    def test_start_only_with_faststart(self):
        cmd = build_ffmpeg_command(
            ffmpeg_path="ffmpeg",
            input_path=Path("in.mp4"),
            output_path=Path("out.mp4"),
            start_sec=1.57,
            end_sec=None,
            faststart=True,
        )
        self.assertEqual(
            cmd,
            [
                "ffmpeg",
                "-y",
                "-ss",
                "1.570",
                "-i",
                "in.mp4",
                "-c:v",
                "copy",
                "-c:a",
                "copy",
                "-movflags",
                "+faststart",
                "out.mp4",
            ],
        )

    def test_with_end_time_uses_duration_and_no_faststart(self):
        cmd = build_ffmpeg_command(
            ffmpeg_path="ffmpeg",
            input_path=Path("in.mp4"),
            output_path=Path("out.mp4"),
            start_sec=10.0,
            end_sec=25.5,
            faststart=False,
        )
        self.assertIn("-t", cmd)
        t_idx = cmd.index("-t")
        self.assertEqual(cmd[t_idx + 1], "15.500")
        self.assertNotIn("-movflags", cmd)

    def test_end_before_or_equal_start_raises(self):
        with self.assertRaises(VideoEngineError):
            build_ffmpeg_command("ffmpeg", Path("a.mp4"), Path("b.mp4"), 10.0, 10.0)
        with self.assertRaises(VideoEngineError):
            build_ffmpeg_command("ffmpeg", Path("a.mp4"), Path("b.mp4"), 10.0, 5.0)


class TestExtractSpecs(unittest.TestCase):
    def test_extracts_video_and_audio_fields(self):
        sample = {
            "format": {"format_name": "mov,mp4", "duration": "120.5", "size": "1048576", "bit_rate": "5000000"},
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "codec_long_name": "H.264",
                    "profile": "High",
                    "width": 3840,
                    "height": 2160,
                    "display_aspect_ratio": "16:9",
                    "sample_aspect_ratio": "1:1",
                    "r_frame_rate": "60/1",
                    "avg_frame_rate": "60/1",
                    "pix_fmt": "yuv420p",
                    "color_space": "bt709",
                    "color_transfer": "bt709",
                    "color_primaries": "bt709",
                    "bit_rate": "4800000",
                    "duration": "120.5",
                    "nb_frames": "7230",
                },
                {
                    "codec_type": "audio",
                    "codec_name": "aac",
                    "codec_long_name": "AAC",
                    "profile": "LC",
                    "sample_rate": "44100",
                    "channels": 2,
                    "channel_layout": "stereo",
                    "bit_rate": "192000",
                    "duration": "120.5",
                },
            ],
        }
        specs = extract_specs(sample)
        self.assertEqual(specs["video_resolution"], "3840x2160")
        self.assertEqual(specs["file_size_bytes"], 1048576)
        self.assertAlmostEqual(specs["duration_sec"], 120.5)
        self.assertIn("h264", specs["video_codec"])
        self.assertIn("aac", specs["audio_codec"])


if __name__ == "__main__":
    unittest.main()
