"""Small, bundled public master-data lookup; no network or account writes."""
import json,re
from pathlib import Path
from decimal import Decimal,InvalidOperation

BRANCHES={'R':'Leader','B':'Card','G':'All Members','Y':'Content','S':'Connector socket'}
COLORS={'R':'#ed6578','B':'#69a8ef','G':'#26bd91','Y':'#e9ad43','S':'#a48bd2'}

class Metadata:
    def __init__(self,data=None):
        self.data=data if data is not None else json.loads(Path(__file__).with_name('board_metadata.json').read_text(encoding='utf-8'))
    def name(self,cid):
        return self.data['characters'].get(cid,[cid,''])[0]
    def positions(self,cid):
        model=self.data['characters'].get(cid,['',''])[1]
        return self.data['positions'].get(model,{})
    def card_name(self,card):
        row=self.data['cards'].get(card)
        return f'{self.name(row[0])} — {row[1]}' if row else card
    def node(self,cid,nid):
        rows=self.data['nodes'].get(nid,[])
        specific=[r for r in rows if cid in r[0]]
        generic=[r for r in rows if not r[0]]
        candidates=specific or generic
        return candidates[0] if len(candidates)==1 else None
    def effect(self,cid,nid):
        if nid.startswith('S-'):return 'Connector socket'
        row=self.node(cid,nid)
        if not row:return 'Effect unavailable'
        desc,value,target=self.data['effects'].get(row[2],['Effect unavailable','',''])
        try:
            number=Decimal(str(value))
            desc=desc.replace('[value/10]',format(number/10,'f')).replace('[value]',str(value))
        except InvalidOperation:pass
        # The localized template sometimes refers to a character group.
        if '[character]' in desc:
            match=re.search(r'(chr-\d{5})',target)
            desc=desc.replace('[character]',self.name(match[1]) if match else target.split('grp-',1)[-1].replace('_',' ').replace('-',' ') if 'grp-' in target else '[target character/group]')
        return desc
    def location(self,cid,nid):
        pos=self.positions(cid)
        if nid not in pos or 'S-001' not in pos:return 'Coordinates unavailable'
        x,y=pos[nid];cx,cy=pos['S-001'];dx,dy=x-cx,y-cy
        parts=[]
        if dy:parts.append(f'{abs(dy)} grid spaces '+('above' if dy>0 else 'below'))
        if dx:parts.append(f'{abs(dx)} grid spaces '+('right' if dx>0 else 'left'))
        return ' and '.join(parts)+' of center' if parts else 'Center socket'
    def details(self,cid,nid):
        row=self.node(cid,nid)
        lines=[self.effect(cid,nid),BRANCHES.get(nid[:1],'Unknown branch')+' branch',self.location(cid,nid)]
        if row:
            lines.append(f'Grade {row[1]} | Board points: {row[3]}')
            if row[4]:lines.append('Unlock material cost: '+', '.join(f'{quantity} × {resource}' for resource,quantity in row[4]))
            if row[5]:lines.append('Requirement: '+row[5].removeprefix('cd-').replace('player_level-','Player level '))
        return '\n'.join(lines)
