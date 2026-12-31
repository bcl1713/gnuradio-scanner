import unittest
from scanner import Detector

class DetectorTests(unittest.TestCase):
    def test_signal_remains_held_with_zero_minimum_and_hang(self):
        d=Detector(0,0)
        self.assertTrue(d.update(1,True))
        self.assertTrue(d.update(2,True))
        self.assertFalse(d.update(2,False))
    def test_first_signal_holds_at_least_sixty_seconds_and_hang(self):
        d = Detector(60, 2)
        self.assertTrue(d.update(0, True))
        self.assertTrue(d.update(59.99, False))
        self.assertFalse(d.update(60, False))
        self.assertTrue(d.update(70, True))
        self.assertTrue(d.update(129, True))
        self.assertTrue(d.update(130, False))
        self.assertFalse(d.update(131, False))

if __name__ == '__main__': unittest.main()
