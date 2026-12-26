import json
import unittest

from core.court.media_intake import MAX_HEADER_BYTES, inspect_header


class MediaIntakeHeaderTests(unittest.TestCase):
    def test_supported_signatures(self):
        samples = (
            (".PNG", b"\x89PNG\r\n\x1a\n", "png"),
            (".jpg", b"\xff\xd8\xff\xe0", "jpeg"),
            (".JPEG", b"\xff\xd8\xff\xe1", "jpeg"),
            (".gif", b"GIF87a", "gif"),
            (".gif", b"GIF89a", "gif"),
            (".webp", b"RIFF\x10\x00\x00\x00WEBP", "webp"),
            (".pdf", b"%PDF-2.0\r", "pdf"),
            (".mp3", b"ID3\x04\x00\x00\x00\x00\x00\x00", "mp3"),
            (".mp3", b"\xff\xfb\x90\x64", "mp3"),
            (".wav", b"RIFF\x24\x00\x00\x00WAVE", "wav"),
            (".flac", b"fLaC", "flac"),
            (".ogg", b"OggS\x00\x02", "ogg"),
            (".oga", b"OggS\x00\x00", "ogg"),
            (".mp4", b"\x00\x00\x00\x18ftypisom", "mp4"),
            (".m4a", b"\x00\x00\x00\x18ftypM4A ", "m4a"),
            (".mov", b"\x00\x00\x00\x18ftypqt  ", "quicktime"),
            (".webm", b"\x1a\x45\xdf\xa3\x93\x42\x82\x88", "ebml"),
            (".mkv", b"\x1a\x45\xdf\xa3\x93\x42\x82\x88", "ebml"),
        )
        for extension, prefix, kind in samples:
            with self.subTest(extension=extension, kind=kind):
                signal = inspect_header(extension, prefix)
                self.assertEqual(signal["status"], "header_matches_extension")
                self.assertEqual(signal["expected_kind"], kind)
                self.assertEqual(signal["observed_kind"], kind)

    def test_mismatch_is_a_typed_observation(self):
        result = inspect_header(".png", b"%PDF-1.7\n")
        self.assertEqual(result, {
            "tool": "ragleap.court.media_intake",
            "version": "1.0.0",
            "status": "header_does_not_match_extension",
            "expected_kind": "png",
            "observed_kind": "pdf",
        })

    def test_audio_and_video_container_mismatches_are_not_hidden(self):
        self.assertEqual(inspect_header(".mp4", b"\x00\x00\x00\x18ftypM4A ")["status"],
                         "header_does_not_match_extension")
        self.assertEqual(inspect_header(".wav", b"OggS\x00\x02")["observed_kind"], "ogg")
        self.assertEqual(inspect_header(".webp", b"RIFF\x10\x00\x00\x00WAVE")["status"],
                         "header_does_not_match_extension")
        self.assertEqual(inspect_header(".mov", b"\x00\x00\x00\x18ftypisom")["status"],
                         "header_does_not_match_extension")

    def test_truncated_and_unknown_headers_abstain(self):
        for extension, prefix in (
            (".png", b"\x89PNG"),
            (".pdf", b"%PDF-1.70\n"),
            (".gif", b""),
            (".webp", b"RIFF\x10\x00\x00\x00AVIF"),
        ):
            with self.subTest(extension=extension, prefix=prefix):
                signal = inspect_header(extension, prefix)
                self.assertEqual(signal["status"], "header_unrecognized")
                self.assertIsNone(signal["observed_kind"])

    def test_unsupported_extension_does_not_echo_original_token(self):
        signal = inspect_header(".weird", b"GIF89a")
        self.assertEqual(signal["status"], "extension_not_checked")
        self.assertIsNone(signal["expected_kind"])
        self.assertEqual(signal["observed_kind"], "gif")
        self.assertNotIn(".weird", json.dumps(signal))

    def test_rejects_oversized_or_nonprimitive_inputs(self):
        for extension, prefix in (
            (".png", b"X" * (MAX_HEADER_BYTES + 1)),
            (".longsuffix", b"GIF89a"),
            (None, b"GIF89a"),
            (".gif", bytearray(b"GIF89a")),
        ):
            with self.subTest(extension=extension):
                signal = inspect_header(extension, prefix)
                self.assertEqual(signal["status"], "input_not_checked")
                self.assertIsNone(signal["expected_kind"])
                self.assertIsNone(signal["observed_kind"])


if __name__ == "__main__":
    unittest.main()
