"""Opt-in end-to-end test for the direct Voice Live turn-detection STT sample."""

import os
import re
import subprocess
import sys

import pytest

LIVE_TIMEOUT_SECONDS = 90  # Bound the WAV demo and its protocol shutdown.


@pytest.mark.skipif(
    os.getenv("TURN_DETECTION_STT_LIVE_TEST") != "1",
    reason="Set TURN_DETECTION_STT_LIVE_TEST=1 to exercise a real Voice Live endpoint.",
)
class TestLiveTurnDetectionSTT:
    def test_sample_returns_one_final(self) -> None:
        """Run the WAV demo and verify one final for a synthetic area code."""
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "samples.VoiceLiveSpeechRecognizer.python.sample",
                os.environ["TURN_DETECTION_STT_LIVE_WAV"],
                "--prompt",
                "What is your area code?",
            ],
            capture_output=True,
            text=True,
            timeout=LIVE_TIMEOUT_SECONDS,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        finals = re.findall(r"^Recognized: (.*)$", result.stdout, re.MULTILINE)
        assert [re.sub(r"\D", "", transcript) for transcript in finals] == ["415"]
