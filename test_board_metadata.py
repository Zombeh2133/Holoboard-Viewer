import unittest
from board_metadata import Metadata
class MetadataTests(unittest.TestCase):
    def setUp(self):self.m=Metadata()
    def test_sora(self):
        self.assertEqual(self.m.name('chr-00001'),'Tokino Sora')
        self.assertEqual(self.m.positions('chr-00001')['G-009'],[-1,-6])
        self.assertEqual(self.m.effect('chr-00001','G-009'),'Grants Technique UP 10 to All.')
        self.assertEqual(self.m.location('chr-00001','G-009'),'6 grid spaces below and 1 grid spaces left of center')
        self.assertIn('80',self.m.details('chr-00001','G-009'))
        self.assertIn('Sense',self.m.effect('chr-00001','G-018'))
    def test_member_specific(self):
        self.assertNotEqual(self.m.node('chr-00001','G-021'),self.m.node('chr-00006','G-021'))
        self.assertIn('100',self.m.effect('chr-00001','G-021'))
        self.assertIn('200',self.m.effect('chr-00006','G-021'))
    def test_missing_and_card(self):
        self.assertEqual(self.m.name('unknown'),'unknown')
        self.assertEqual(self.m.positions('unknown'),{})
        self.assertEqual(self.m.location('unknown','G-009'),'Coordinates unavailable')
        self.assertIn('Radiant Soul Jam',self.m.card_name('card-00012-4-cmmn-0000-00'))
if __name__=='__main__':unittest.main()
