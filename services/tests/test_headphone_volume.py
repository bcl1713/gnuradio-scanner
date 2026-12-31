import importlib.util
import pathlib
import unittest
from unittest import mock
p=pathlib.Path(__file__).resolve().parents[1]/'headphone_volume.py'
spec=importlib.util.spec_from_file_location('headphone_volume',p)
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
class VolumeTests(unittest.TestCase):
    def test_requires_specific_headphones_sink_not_hdmi(self):
        self.assertTrue(m.has_headphones(' * 56. alsa_output.platform-3f00b840.mailbox.stereo-fallback [vol: 0.78]'))
        self.assertFalse(m.has_headphones(' * 45. alsa_output.platform-3f902000.hdmi.hdmi-stereo [vol: 1.00]'))
    def test_deadline_is_bounded(self):
        clock=iter([0,0,1,2])
        with mock.patch.object(m.time,'monotonic',side_effect=lambda:next(clock)), mock.patch.object(m.time,'sleep'):
            self.assertFalse(m.wait_for(lambda:False,1))
if __name__=='__main__': unittest.main()
