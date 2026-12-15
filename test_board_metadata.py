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
class RefreshSourceTests(unittest.TestCase):
    def setUp(self):
        import metadata_refresh as refresh
        from unittest.mock import patch
        self.refresh=refresh
        self.patch=patch
        self.old='a'*64
        self.live='b'*64
        self.current={'masterVersion':self.old}

    def test_preferred_raw_first(self):
        r=self.refresh
        with self.patch.dict('os.environ',{},clear=True), self.patch.object(r,'_read_raw',return_value=self.live) as raw, self.patch.object(r,'_read_private') as private, self.patch.object(r,'_refresh_source',side_effect=lambda c,v,read,label: (read('version.txt'),label)):
            result=r.refresh(self.current,self.live)
        self.assertEqual(result,(self.live,r.PREFERRED_REPO))
        raw.assert_called_once_with(r.PREFERRED_REPO,'version.txt')
        private.assert_not_called()

    def test_private_cli_then_upstream_only_if_matching(self):
        r=self.refresh
        def raw(repo,name):
            if repo==r.PREFERRED_REPO:raise OSError('unavailable')
            return self.old
        with self.patch.dict('os.environ',{},clear=True), self.patch.object(r,'_read_raw',side_effect=raw), self.patch.object(r,'_read_private',return_value=self.live) as private:
            def verify(c,v,read,label):
                if read('version.txt')!=v:raise ValueError('Source version differs')
                return c,label
            with self.patch.object(r,'_refresh_source',side_effect=verify):
                self.assertEqual(r.refresh(self.current,self.live)[1],r.PREFERRED_REPO+' via GitHub CLI')
                private.side_effect=ValueError('GitHub CLI cannot read preferred repository')
                with self.assertRaisesRegex(ValueError,'No matching metadata source'):
                    r.refresh(self.current,self.live)

    def test_actual_source_rejects_mismatch_before_tables(self):
        r=self.refresh
        with self.patch.object(r,'build') as build:
            with self.assertRaisesRegex(ValueError,'differs from live'):
                r._refresh_source(self.current,self.live,lambda name:self.old,'test')
            build.assert_not_called()

    def test_matching_cache_no_network(self):
        r=self.refresh
        with self.patch.object(r,'_read_raw') as raw, self.patch.object(r,'_read_private') as private:
            self.assertIs(r.refresh(self.current,self.old)[0],self.current)
            raw.assert_not_called()
            private.assert_not_called()

if __name__=='__main__':unittest.main()
