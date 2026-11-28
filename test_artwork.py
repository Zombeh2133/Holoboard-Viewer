import tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
import artwork
def entry(name,md5='a'):
    return SimpleNamespace(name=name,md5=md5,objectName='obj',url='https://example.com/a',size=10)
class ArtTests(unittest.TestCase):
    def test_exact_card(self):
        es=[('bundle',entry('img_card_thumb_card1')),('bundle',entry('img_card_thumb_card10'))]
        self.assertEqual(artwork.resolve(es,'card1')[1].name,'img_card_thumb_card1')
        self.assertIsNone(artwork.resolve(es,'card2'))
    def test_board_filter(self):
        es=[('bundle',entry('img_skill_tree_node')),('resource',entry('skill_tree_voice.acb')),('bundle',entry('img_card_foo')),('bundle',entry('ui_holomem_board'))]
        self.assertEqual([e.name for _,e in artwork.board_assets(es)],['img_skill_tree_node','ui_holomem_board'])
    def test_card_variants(self):
        es=[('bundle',entry('img_card_thumb_x')),('bundle',entry('img_card_full_x')),('bundle',entry('img_card_full_x2')),('bundle',entry('img_card_skill_x'))]
        self.assertEqual([e.name for _,e in artwork.card_variants(es,[('card-x','x')])],['img_card_thumb_x','img_card_full_x'])
    def test_revision_and_cache(self):
        self.assertNotEqual(artwork.fingerprint('bundle',entry('x','a')),artwork.fingerprint('bundle',entry('x','b')))
        with tempfile.TemporaryDirectory() as tmp,patch.object(artwork,'CACHE',Path(tmp)):
            a=artwork.Artwork();e=entry('img_card_thumb_x');key=artwork.fingerprint('bundle',e)
            root=Path(tmp)/'assets'/key;root.mkdir(parents=True)
            Image.new('RGBA',(10,10)).save(root/'000_test.png')
            artwork.atomic_json(root/'complete.json',['000_test.png'])
            p=a.get('card-x','x',entries=[('bundle',e)],force_check=True)
            self.assertEqual(p,root/'000_test.png')
            self.assertEqual(a.cached('card-x','x'),p)
            self.assertEqual(a.fetch_entry('bundle',e),([p],True))
    def test_bulk_reports_missing_and_success(self):
        a=artwork.Artwork();progress=[];seen=[]
        with tempfile.TemporaryDirectory() as tmp,patch.object(artwork,'CACHE',Path(tmp)),patch.object(a,'catalog_entries',return_value=[]),patch.object(a,'get',side_effect=lambda c,*args,**kw: Path(tmp)/'ok.png' if c=='one' else None):
            result=a.sync([('one','x'),('two','y')],progress=lambda *v:progress.append(v),on_card=lambda *v:seen.append(v))
        self.assertEqual((result['done'],result['ready'],result['unavailable']),(2,1,1))
        self.assertEqual(seen[0][0],'one')
if __name__=='__main__':unittest.main()
