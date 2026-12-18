import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from app import _concat_file_entry, _write_segment_ass


class SegmentSubtitleTests(unittest.TestCase):
    def test_segment_subtitles_are_clipped_and_rebased(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "captions.ass"
            segment = Path(directory) / "captions_segment.ass"
            source.write_text(
                "[Events]\n"
                "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                "Dialogue: 0,0:00:02.00,0:00:05.00,Default,,0,0,0,,crosses start\n"
                "Dialogue: 0,0:00:06.00,0:00:10.00,Default,,0,0,0,,crosses end\n"
                "Dialogue: 0,0:00:11.00,0:00:12.00,Default,,0,0,0,,outside\n",
                encoding="utf-8",
            )

            _write_segment_ass(source, segment, 4, 4)

            lines = segment.read_text(encoding="utf-8").splitlines()
            dialogue_lines = [line for line in lines if line.startswith("Dialogue:")]
            self.assertEqual(len(dialogue_lines), 2)
            self.assertIn("0:00:00.00,0:00:01.00", dialogue_lines[0])
            self.assertIn("0:00:02.00,0:00:04.00", dialogue_lines[1])
            self.assertNotIn("outside", segment.read_text(encoding="utf-8"))


class TimelineTimestampTests(unittest.TestCase):
    def test_timestamps_accept_seconds_and_clock_formats(self):
        self.assertEqual(app.BlurVideoApp._parse_timestamp("90.5"), 90.5)
        self.assertEqual(app.BlurVideoApp._parse_timestamp("01:30.5"), 90.5)
        self.assertEqual(app.BlurVideoApp._parse_timestamp("1:01:30,5"), 3690.5)

    def test_timestamp_rejects_invalid_components_and_non_finite_values(self):
        for value in ("-1", "01:60", "1:60:00", "nan", "1:2:3:4"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "Format waktu tidak valid"):
                    app.BlurVideoApp._parse_timestamp(value)


class ConcatListTests(unittest.TestCase):
    def test_concat_entry_escapes_quotes_and_keeps_spaces(self):
        entry = _concat_file_entry(Path("D:/video's folder/part 1.mkv"))

        self.assertEqual(entry, "file 'D:/video'\\''s folder/part 1.mkv'")


class ResumeIndexTests(unittest.TestCase):
    def test_checkpoint_is_found_only_for_unchanged_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.mp4"
            source.write_bytes(b"video")
            output = root / "result.mkv"
            checkpoint = Path(str(output) + ".resume")
            checkpoint.mkdir()
            manifest_path = checkpoint / "manifest.json"
            manifest = {
                **app.BlurVideoApp._source_fingerprint(source),
                "output_path": str(output),
                "duration": 8,
                "segment_seconds": 4,
                "filter_graph": "[0:v]null[outv]",
                "video_output": "[outv]",
                "subtitle_ass_path": None,
                "watermark_ass_path": None,
                "crf": 18,
            }
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            index_path = root / "resume_jobs.json"
            index_path.write_text(
                json.dumps({str(source.resolve()): str(manifest_path.resolve())}),
                encoding="utf-8",
            )
            worker = app.BlurVideoApp.__new__(app.BlurVideoApp)

            with patch.object(app, "RESUME_INDEX_PATH", index_path):
                self.assertEqual(worker._find_resume_manifest(source), manifest_path)
                source.write_bytes(b"changed video")
                with self.assertRaisesRegex(ValueError, "sudah berubah"):
                    worker._find_resume_manifest(source)


class SingleExportFailureTests(unittest.TestCase):
    def test_disk_full_removes_partial_output_and_reports_retry_mode(self):
        class FailedProcess:
            stdout = iter(["No space left on device\n", "Conversion failed!\n"])

            def wait(self):
                return 1

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "partial.mkv"
            output.write_bytes(b"partial output")
            worker = app.BlurVideoApp.__new__(app.BlurVideoApp)
            worker.duration = 8
            worker.messages = app.queue.Queue()
            worker.process = None

            with patch.object(app.subprocess, "Popen", return_value=FailedProcess()):
                worker._run_ffmpeg(["ffmpeg"], output)

            kind, payload = worker.messages.get_nowait()
            self.assertEqual(kind, "single_error")
            self.assertTrue(payload["disk_full"])
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
