"""Read-only comparison of a Hoshidori preset and a live board."""
from board_import import CARD_ALIASES, live_state, desired_nodes

ROOT = 'S-001'
DIFF_COLORS = {'add':'#30d58b', 'remove':'#f07178', 'connector':'#ffd166'}

def compare_board(profile, data, cid):
    _, _, boards = live_state(data)
    desired = profile['characters'][cid]
    exists = cid in boards
    live_nodes, live_cards = boards.get(cid, (set(), {}))
    target_nodes = desired_nodes(desired)
    live_nodes = (set(live_nodes) | set(live_cards)) - {ROOT}
    target_cards = {s:CARD_ALIASES.get(c,c) for s,c in desired['connectCards'].items()}
    sockets = sorted(set(live_cards) | set(target_cards))
    return {'exists':exists,'live_nodes':live_nodes,'target_nodes':target_nodes,
            'add':target_nodes-live_nodes,'remove':live_nodes-target_nodes,
            'live_cards':dict(live_cards),'target_cards':target_cards,
            'connectors':[(s,live_cards.get(s,''),target_cards.get(s,'')) for s in sockets
                          if live_cards.get(s,'') != target_cards.get(s,'')]}

def summary(profile, data):
    return {cid:compare_board(profile,data,cid) for cid in profile['characters']}

def draw_board(canvas, positions, state, side, focus=None):
    """Same extent/scale policy on each pane; explicit differences in both."""
    from board_metadata import COLORS
    canvas.delete('all')
    if not positions:
        canvas.create_text(15,15,anchor='nw',text='Board coordinates unavailable',fill='white')
        return
    w=max(canvas.winfo_width(),1); h=max(canvas.winfo_height(),1)
    if focus in positions:
        cx,cy=positions[focus]
        shown={n:(x,y) for n,(x,y) in positions.items() if abs(x-cx)<=4 and abs(y-cy)<=4}
        scale=max(1,min((w-45)/9,(h-45)/9,42))
    else:
        shown=positions
        xs,ys=zip(*positions.values());cx=(min(xs)+max(xs))/2;cy=(min(ys)+max(ys))/2
        scale=max(1,min((w-40)/(max(xs)-min(xs)+1),(h-40)/(max(ys)-min(ys)+1),32))
    active=state[side+'_nodes'];cards=state[side+'_cards']
    changed_sockets={s for s,_,_ in state['connectors']}
    for n,(x,y) in shown.items():
        px=w/2+(x-cx)*scale;py=h/2-(y-cy)*scale
        radius=max(2.5,scale*.31)
        color=COLORS.get(n[:1],'#aab9ce')
        fill=color if n in active or n in cards or (n==ROOT and (side=='target' or state['exists'])) else '#25344a'
        diff=('connector' if n in changed_sockets else 'add' if n in state['add'] else 'remove' if n in state['remove'] else None)
        if diff:
            canvas.create_oval(px-radius-3,py-radius-3,px+radius+3,py+radius+3,
                               outline=DIFF_COLORS[diff],width=2)
        draw=canvas.create_rectangle if n.startswith('S-') else canvas.create_oval
        draw(px-radius,py-radius,px+radius,py+radius,fill=fill,outline=color)
        if focus and scale>=22:
            canvas.create_text(px,py+radius+8,text=n,fill='#dce6f4',font=('Segoe UI',8))
        if n==focus:
            canvas.create_oval(px-radius-5,py-radius-5,px+radius+5,py+radius+5,outline='white',width=1)
    if side=='live' and not state['exists']:
        canvas.create_text(w/2,12,text='No live board returned',fill='#f07178')
