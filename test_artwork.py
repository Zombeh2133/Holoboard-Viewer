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
class StyleTests(unittest.TestCase):
    def test_exact_effect(self):
        from board_style import find_node,sprite_key
        e={'effectType':'SkillTreeEffectType_SKILL_TREE_EFFECT_TYPE_PERFORMANCE_UP','iconAssetIdSuffix':'-solo'}
        rows=[('img_skill_tree_icon_performance_up_solo',Path('a.png')),('img_skill_tree_icon_performance_up_all',Path('b.png'))]
        self.assertEqual(find_node(rows,'R-001',{},e),Path('a.png'))
        self.assertEqual(sprite_key('R-001',{'grade':2},e),'node:R:2:performance_up_solo')
        self.assertIsNone(find_node(rows+[('other_node_performance_up_solo',Path('c.png'))],'R-001',{},e))
    def test_background(self):
        from board_style import find_background
        self.assertEqual(find_background([('img_skill_tree_bg_00001',Path('a.png')),('img_skill_tree_icon_00001',Path('b.png'))],'00001'),Path('a.png'))
        self.assertIsNone(find_background([], '00001'))
    def test_override(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(artwork,'CACHE',Path(tmp)):
            a=artwork.Artwork();p=Path(tmp)/'sprite.png';p.write_bytes(b'example')
            a.set_sprite('socket',p);self.assertEqual(a.override_path('socket',a.sprite_overrides()),p)
            a.set_sprite('socket',None);self.assertIsNone(a.override_path('socket',a.sprite_overrides()))
class OfficialSpriteTests(unittest.TestCase):
    def test_exact_sprite_names(self):
        from board_style import find_exact,find_node,effect_asset,shell_asset
        e={'effectType':'SkillTreeEffectType_SKILL_TREE_EFFECT_TYPE_LIVE_SCORE_BONUS_ADD_PERMIL_UP_BY_MUSIC_SKILL_TREE_CHARACTER_AND_MUSIC_SINGER_TYPE','iconAssetIdSuffix':'-solo'}
        name='img_skill_icon_tree_livescorebonusaddpermilupbymusicskilltreecharacterandmusicsingertype-solo'
        self.assertEqual(effect_asset(e),name)
        rows=[(name+' / 000_'+name,Path('cdn.png')),('Steam UI / '+name,Path('local.png')),('Steam UI / '+name+'_shadow',Path('shadow.png'))]
        self.assertEqual(find_node(rows,'R-001',{},e),Path('local.png'))
        self.assertEqual(find_exact(rows,name+'_shadow'),Path('shadow.png'))
        self.assertEqual(shell_asset('R-001',1,True),'ui_710_ico_node_red_lv1')
        self.assertEqual(shell_asset('Y-001',2,False),'ui_710_ico_node_yellow_deactive_lv2')
        self.assertEqual(shell_asset('S-001',1,False),'ui_710_ico_socket_lock')
    def test_skill_frame(self):
        from board_style import effect_art
        e={'effectType':'SkillTreeEffectType_SKILL_TREE_EFFECT_TYPE_LIVE_DECK_LEADER_ACTIVE_SKILL_LEVEL_UP','liveActiveSkillId':'live_active_skill-skill_tree-life_recovery'}
        main='img_skill_icon_tree_livedeckleaderactiveskilllevelup'
        inner='img_skill_icon_active_liferecovery'
        rows=[('Steam UI / '+main,Path('frame.png')),('Steam UI / '+inner,Path('skill.png'))]
        self.assertEqual(effect_art(rows,e),(Path('frame.png'),Path('skill.png'),main))
        e['effectType']='SkillTreeEffectType_SKILL_TREE_EFFECT_TYPE_LIVE_DECK_LEADER_ACTIVE_SKILL_ADDITION'
        self.assertEqual(effect_art(rows,e),(Path('skill.png'),None,inner))
    def test_new_catalog_filter(self):
        es=[('bundle',entry('img_skill_icon_tree_performanceup')),('bundle',entry('ui_710_ico_node_red_lv1')),('bundle',entry('ui_700_pattern_graph')),('bundle',entry('img_card_foo'))]
        self.assertEqual(len(artwork.board_assets(es)),3)
    def test_find_game_library(self):
        from game_sprites import find_game,set_game_folder,sprite_wanted
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);steam=root/'Steam';lib=root/'Library';cache=root/'cache';apps=steam/'steamapps';apps.mkdir(parents=True)
            (apps/'libraryfolders.vdf').write_text('"path" "'+str(lib)+'"')
            install=lib/'steamapps'/'common'/'hololiveDreams';aa=install/'hololive-Dreams_Data'/'StreamingAssets'/'aa'/'StandaloneWindows64';aa.mkdir(parents=True)
            (aa/'sample.bundle').write_bytes(b'test')
            self.assertEqual(find_game(cache,[steam]),aa)
            self.assertEqual(set_game_folder(cache,install),aa)
            self.assertEqual(find_game(cache,[]),aa)
        self.assertTrue(sprite_wanted('ui_710_ico_node_blue_lv2'))
        self.assertFalse(sprite_wanted('img_card_full_xyz'))
class RenderTests(unittest.TestCase):
    def test_faces_and_square(self):
        from board_style import node_face,card_square
        red=node_face('R',True,48);green=node_face('G',True,48);locked=node_face('R',False,48)
        self.assertNotEqual(red.getpixel((24,24)),green.getpixel((24,24)))
        self.assertNotEqual(red.getpixel((24,24)),locked.getpixel((24,24)))
        self.assertEqual(red.getpixel((0,0))[3],0)
        self.assertEqual(card_square(Image.new('RGBA',(70,50),'white'),48).size,(48,48))
    def test_dedicated_icon_preference_and_duplicate_detection(self):
        from board_style import find_exact,duplicate_effects
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);a=root/'a.png';b=root/'b.png';c=root/'c.png'
            Image.new('RGBA',(12,12),'red').save(a);Image.new('RGBA',(12,12),'red').save(b);Image.new('RGBA',(12,12),'green').save(c)
            n='img_skill_icon_tree_allparameterup';p='img_skill_icon_tree_performanceup'
            rows=[('Steam UI / '+n,c),('Exact CDN / '+n,a),('Exact CDN / '+p,b)]
            self.assertEqual(find_exact(rows,n),a)
            self.assertEqual(duplicate_effects(rows),{n,p})
    def test_normal_effect_never_uses_unrelated_active_icon(self):
        from board_style import effect_art
        e={'effectType':'SkillTreeEffectType_SKILL_TREE_EFFECT_TYPE_PERFORMANCE_UP','liveActiveSkillId':'live_active_skill-skill_tree-life_recovery'}
        rows=[('Steam UI / img_skill_icon_active_liferecovery',Path('wrong.png'))]
        self.assertIsNone(effect_art(rows,e)[0])
if __name__=='__main__':unittest.main()
