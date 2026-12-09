from __future__ import annotations

import sys
import types
import unittest
from unittest.mock import patch

import numpy as np

from core import audio_devices


class AudioPlaybackTests(unittest.TestCase):
    def test_play_pcm_uses_selected_device_and_waits_for_playback(self):
        observed = {}
        sd = types.ModuleType("sounddevice")

        def play(samples, samplerate, device):
            observed["samples"] = samples.copy()
            observed["samplerate"] = samplerate
            observed["device"] = device

        def wait():
            observed["waited"] = True

        sd.play = play
        sd.wait = wait

        with patch.object(audio_devices, "resolve", return_value=7) as resolve:
            with patch.dict(sys.modules, {"sounddevice": sd}):
                result = audio_devices.play_pcm(
                    b"\x01\x00\xff\x7f", "USB Headphones", 24000)

        self.assertTrue(result["ok"], result)
        resolve.assert_called_once_with("USB Headphones", "output")
        np.testing.assert_array_equal(
            observed["samples"], np.array([1, 32767], dtype=np.int16))
        self.assertEqual(observed["samplerate"], 24000)
        self.assertEqual(observed["device"], 7)
        self.assertTrue(observed["waited"])

    def test_play_pcm_refuses_to_silently_fall_back_for_missing_named_device(self):
        sd = types.ModuleType("sounddevice")
        sd.play = lambda *a, **kw: self.fail("must not play on another device")
        sd.wait = lambda: self.fail("must not wait without playback")

        with patch.object(audio_devices, "resolve", return_value=None):
            with patch.dict(sys.modules, {"sounddevice": sd}):
                result = audio_devices.play_pcm(
                    b"\x01\x00\x02\x00", "Disconnected headset", 24000)

        self.assertFalse(result["ok"])
        self.assertIn("is unavailable", result["verdict"])
        self.assertIn("System default", result["verdict"])

    def test_play_pcm_allows_the_explicit_system_default(self):
        observed = {}
        sd = types.ModuleType("sounddevice")
        sd.play = lambda samples, samplerate, device: observed.update(
            samplerate=samplerate, device=device)
        sd.wait = lambda: observed.update(waited=True)

        with patch.object(audio_devices, "resolve", return_value=None):
            with patch.dict(sys.modules, {"sounddevice": sd}):
                result = audio_devices.play_pcm(
                    b"\x01\x00\x02\x00", audio_devices.DEFAULT_LABEL, 24000)

        self.assertTrue(result["ok"], result)
        self.assertIsNone(observed["device"])
        self.assertTrue(observed["waited"])

    def test_play_pcm_rejects_incomplete_samples_before_opening_audio(self):
        sd = types.ModuleType("sounddevice")
        sd.play = lambda *a, **kw: self.fail("invalid PCM must not be played")
        sd.wait = lambda: self.fail("invalid PCM must not be played")

        with patch.dict(sys.modules, {"sounddevice": sd}):
            result = audio_devices.play_pcm(b"\x01", "", 24000)

        self.assertFalse(result["ok"])
        self.assertIn("incomplete 16-bit", result["verdict"])


if __name__ == "__main__":
    unittest.main()
