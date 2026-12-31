import unittest
import numpy as np
import noaa_prototype as rx

class SpectrumTest(unittest.TestCase):
    def test_status_does_not_repeat_fft(self):
        now=[1.]
        fft=rx.AudioSpectrum(np,lambda: now[0]);fft.reset(7)
        now[0]+=.25
        pcm=np.ones(2048,dtype=np.int16)
        fft.push(pcm)
        first=fft.preview(7)
        now[0]+=.07;fft.push(pcm)
        self.assertIs(fft.preview(7),first)
        self.assertNotEqual(fft.read(7)['id'],first['id'])
        fft.reset(8)
        self.assertIsNone(fft.preview(8))

    def test_rf_snapshot(self):
        now = [1.0]
        spectrum = rx.RFSpectrum(np, lambda: now[0])
        tone = (.5*np.exp(2j*np.pi*187500*np.arange(1024)/960000)).astype(np.complex64)
        spectrum.reset(7)
        spectrum.push(tone)
        self.assertIsNone(spectrum.read(7))
        now[0] += .25
        self.assertIsNone(spectrum.read(7))
        spectrum.push(tone)
        frame = spectrum.read(7)
        self.assertEqual(len(frame['bins']), 160)
        self.assertEqual(np.argmax(frame['bins']), 90)  # +37.5 kHz from selection
        self.assertEqual(max(frame['bins']), -6)
        self.assertIs(spectrum.read(7), frame)
        self.assertIsNone(spectrum.read(8))
        now[0] += .031
        spectrum.push(tone)
        self.assertNotEqual(spectrum.read(7)['id'], frame['id'])
        now[0] += .6
        self.assertIsNone(spectrum.read(7))
        spectrum.reset(8)
        self.assertIsNone(spectrum.read(8))

    def test_contiguous_distinct_audio_frames(self):
        now = [1.]
        fft = rx.AudioSpectrum(np, lambda: now[0])
        fft.reset(1)
        now[0] += .25
        fft.push(np.arange(2048+1536*2, dtype=np.int16))
        for prior in range(3):
            self.assertEqual(fft.next_frame(1, prior)['id'], prior+1)
        self.assertIsNone(fft.next_frame(1, 3))

    def test_recent_pcm(self):
        self.assertTrue(hasattr(rx, 'AudioSpectrum'))
        now = [1.0]
        fft = rx.AudioSpectrum(np, lambda: now[0])
        tone = (16384*np.sin(2*np.pi*1000*np.arange(4096)/48000)).astype(np.int16)
        fft.reset(7)
        fft.push(tone)
        self.assertIsNone(fft.read(7))
        now[0] += .25
        for part in np.split(tone, 8): fft.push(part)
        frame = fft.read(7)
        self.assertEqual(len(frame['bins']), 133)
        self.assertAlmostEqual((np.argmax(frame['bins'])+13)*48000/2048, 1000, delta=12)
        self.assertAlmostEqual(max(frame['bins']), -6, delta=1)
        self.assertIsNone(fft.read(8))
        now[0] += .032
        fft.push(tone*0)
        self.assertNotEqual(fft.read(7)['id'], frame['id'])
        now[0] += .031
        self.assertTrue(fft.read(7)['silent'])
        now[0] += 1
        self.assertIsNone(fft.read(7))
        fft.reset(8)
        self.assertIsNone(fft.read(8))
