"""Minimal Windows GUI for Hoshidori JSON single-operation tests."""
import sys,threading,queue
from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from board_import import load_profiles,plan,live_state,confirm_single,rpc_request,verify_change,RPC_METHODS
from board_metadata import Metadata,COLORS

ROOT=Path(__file__).resolve().parent
UPSTREAM=ROOT/'vendor'/'holodori-profile-export'
WRITE_METHODS=set(RPC_METHODS.values())

def with_account(region,operation):
    if not UPSTREAM.is_dir():raise RuntimeError('Run Setup.bat first.')
    sys.path.insert(0,str(UPSTREAM))
    from holodori_profile_export.client import GameClient
    from holodori_profile_export.sources.steam import read_credential
    from holodori_profile_export import proto,profile
    class LimitedClient(GameClient):
        def call(self,method,body=b'',token=None):
            if method not in ({'rpc.api.Auth/Login','rpc.api.Master/Get','rpc.api.User/Get'}|WRITE_METHODS):raise RuntimeError('RPC not allowed')
            return super().call(method,body,token)
    with LimitedClient(region) as client:
        token=client.auth_login(read_credential())
        if not token:raise RuntimeError('No authenticated session')
        def read():return profile.build(client.user_get(token))['payload']['userData']
        def modify(change):
            method,body=rpc_request(change,proto)
            return client.call(method,body,token)
        return operation(read,modify)

class App:
    def __init__(self,root):
        self.root=root;root.title('Holoboard JSON Uploader — node and connector test');root.geometry('1370x790');root.minsize(1000,620)
        self.profiles=[];self.changes=[];self.validated=None;self.busy=False;self.q=queue.Queue();self.meta=Metadata();self.boards={}
        top=ttk.Frame(root,padding=10);top.pack(fill='x')
        self.region=tk.StringVar(value='us')
        ttk.Label(top,text='Server:').pack(side='left')
        self.reg=ttk.Combobox(top,textvariable=self.region,values=['us','as','jp'],state='readonly',width=5);self.reg.pack(side='left',padx=5);self.reg.bind('<<ComboboxSelected>>',lambda _:self.invalidate())
        self.open=ttk.Button(top,text='Open Hoshidori JSON',command=self.load);self.open.pack(side='left',padx=5)
        self.selection=ttk.Combobox(top,state='readonly',width=40);self.selection.pack(side='left',padx=5);self.selection.bind('<<ComboboxSelected>>',lambda _:self.invalidate())
        self.validate=ttk.Button(top,text='Compare with game',command=self.compare,state='disabled');self.validate.pack(side='left',padx=5)
        self.apply=ttk.Button(top,text='Apply ONE selected change',command=self.write,state='disabled');self.apply.pack(side='left',padx=5)
        self.status=tk.StringVar(value='Open a holodori-node-profiles v1 JSON file. No artwork or asset downloads.')
        ttk.Label(root,textvariable=self.status,wraplength=1050,padding=10).pack(fill='x')
        columns=('character','node','effect','operation','before','after','status')
        table_frame=ttk.Frame(root);table_frame.pack(fill='both',expand=True,padx=10,pady=5)
        table_frame.rowconfigure(0,weight=1);table_frame.columnconfigure(0,weight=1)
        self.table=ttk.Treeview(table_frame,columns=columns,show='headings',selectmode='browse',height=9)
        for k,w in zip(columns,(150,65,260,85,220,220,240)):
            self.table.heading(k,text=k.title());self.table.column(k,width=w,anchor='w',minwidth=55)
        self.table.grid(row=0,column=0,sticky='nsew')
        sy=ttk.Scrollbar(table_frame,orient='vertical',command=self.table.yview);sy.grid(row=0,column=1,sticky='ns')
        sx=ttk.Scrollbar(table_frame,orient='horizontal',command=self.table.xview);sx.grid(row=1,column=0,sticky='ew')
        self.table.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
        self.table.bind('<<TreeviewSelect>>',self.on_select)
        preview=ttk.LabelFrame(root,text='Selected node — location reference',padding=8);preview.pack(fill='x',padx=10,pady=5)
        self.canvas=tk.Canvas(preview,width=490,height=300,bg='#172235',highlightthickness=0);self.canvas.pack(side='left',padx=(0,12))
        self.canvas.bind('<Configure>',lambda _:self.render_preview())
        detail=ttk.Frame(preview);detail.pack(side='left',fill='both',expand=True)
        self.detail_text=tk.StringVar(value='Select a change to see its member, effect and location.')
        ttk.Label(detail,textvariable=self.detail_text,wraplength=730,justify='left').pack(anchor='nw',fill='x',pady=6)
        self.focus=tk.BooleanVar(value=False)
        ttk.Checkbutton(detail,text='Zoom into selected node',variable=self.focus,command=self.render_preview).pack(anchor='w',pady=5)
        ttk.Label(detail,text='Filled = unlocked now | hollow = locked | gold ring = selected\nSquare = connector socket; diagram uses actual grid coordinates, not game artwork.',wraplength=650).pack(anchor='w',pady=5)
        self.log=tk.Text(root,height=4,state='disabled',wrap='word');self.log.pack(fill='x',padx=10,pady=5)
        ttk.Label(root,text='One operation per confirmation. Node unlocks may spend materials; resets may affect dependent nodes. Connector removals and bulk writes are disabled.',padding=8).pack(fill='x')
        root.after(100,self.poll)
    def selected_change(self):
        sel=self.table.selection()
        if not sel:return None
        i=int(sel[0])
        return self.changes[i] if 0<=i<len(self.changes) else None
    def on_select(self,*_):
        self.buttons();self.render_preview()
    def render_preview(self):
        cv=self.canvas;cv.delete('all')
        change=self.selected_change()
        if change is None:
            self.detail_text.set('Select a change to see its member, effect and location.')
            cv.create_text(cv.winfo_width()/2,cv.winfo_height()/2,text='Select a node or connector',fill='#aab9ce');return
        cid,nid=change.character,change.socket
        name=self.meta.name(cid)
        label={'connect':'Connector change','release':'Unlock','reset':'Reset'}[change.kind]
        details=f'{name} ({cid}) — {nid} — {label}\n'+self.meta.details(cid,nid)
        if change.kind=='connect':
            details+='\nBefore: '+(self.meta.card_name(change.before) if change.before else 'Empty')+'\nAfter: '+(self.meta.card_name(change.after) if change.after else 'Empty')
        if change.issue:details+='\nBlocked: '+change.issue
        self.detail_text.set(details)
        positions=self.meta.positions(cid)
        if nid not in positions:
            cv.create_text(cv.winfo_width()/2,cv.winfo_height()/2,text='Node coordinates unavailable',fill='#aab9ce');return
        w=max(1,cv.winfo_width());h=max(1,cv.winfo_height());tx,ty=positions[nid]
        if self.focus.get():
            # Include nearby coordinates only; keep the same orientation as the game.
            subset={n:(x,y) for n,(x,y) in positions.items() if abs(x-tx)<=3 and abs(y-ty)<=3}
            cx,cy=tx,ty;scale=max(1,min((w-55)/8,(h-45)/8,42))
        else:
            subset=positions
            xs,ys=zip(*positions.values());cx=(min(xs)+max(xs))/2;cy=(min(ys)+max(ys))/2
            scale=max(1,min((w-60)/max(1,max(xs)-min(xs)+1),(h-50)/max(1,max(ys)-min(ys)+1),28))
        released,cards=self.boards.get(cid,(set(),{}))
        def xy(x,y):return w/2+(x-cx)*scale,h/2-(y-cy)*scale
        for n,(x,y) in subset.items():
            px,py=xy(x,y);row=self.meta.node(cid,n);grade=row[1] if row else 1
            r=max(2.2,scale*(.40 if n.startswith('S-') or grade>=2 else .30))
            color=COLORS.get(n[:1],'#9da9bc');active=n in released or n in cards or n=='S-001'
            if n==nid:cv.create_oval(px-r-4,py-r-4,px+r+4,py+r+4,outline='#ffdf62',width=3)
            draw=cv.create_rectangle if n.startswith('S-') else cv.create_oval
            draw(px-r,py-r,px+r,py+r,fill=color if active else '#28384b',outline=color,width=1)
            if self.focus.get():
                cv.create_text(px,py+r+8,text=n,fill='#dce6f4',font=('Segoe UI',8))
        px,py=xy(tx,ty)
        cv.create_text(w/2,12,text=f'{name} • {nid}',fill='#fff0a7',font=('Segoe UI',10,'bold'))
        if not self.focus.get():
            lx=min(w-40,max(40,px+30));ly=min(h-14,max(26,py-13))
            cv.create_line(px,py,lx,ly,fill='#ffdf62')
            cv.create_text(lx,ly,text=nid,fill='#ffdf62',font=('Segoe UI',9,'bold'))
    def note(self,msg):
        self.log.configure(state='normal');self.log.insert('end',msg+'\n');self.log.see('end');self.log.configure(state='disabled')
    def buttons(self):
        self.open.configure(state='disabled' if self.busy else 'normal')
        self.reg.configure(state='disabled' if self.busy else 'readonly')
        self.selection.configure(state='disabled' if self.busy else 'readonly')
        self.validate.configure(state='normal' if self.profiles and not self.busy else 'disabled')
        change=self.selected_change()
        ok=not self.busy and self.validated is not None and change is not None and change.ready
        self.apply.configure(state='normal' if ok else 'disabled')
    def invalidate(self):
        self.validated=None;self.changes=[]
        self.table.delete(*self.table.get_children());self.boards={};self.buttons();self.render_preview()
        if self.profiles:
            p=self.profiles[self.selection.current()]
            self.status.set(f"Loaded {len(p['characters'])} boards; compare with the game to see proposed changes.")
    def load(self):
        path=filedialog.askopenfilename(filetypes=[('Hoshidori JSON','*.json'),('All files','*.*')])
        if not path:return
        try:profiles=load_profiles(path)
        except Exception as e:messagebox.showerror('Invalid JSON',str(e));return
        self.profiles=profiles;self.selection.configure(values=[p['name'] for p in profiles]);self.selection.current(0);self.invalidate()
    def task(self,fn):
        self.busy=True;self.buttons()
        def run():
            try:self.q.put(('ok',fn()))
            except Exception as e:self.q.put(('error',type(e).__name__+': '+str(e) if isinstance(e,(ValueError,RuntimeError,FileNotFoundError)) else type(e).__name__))
        threading.Thread(target=run,daemon=True).start()
    def compare(self):
        if not messagebox.askokcancel('Read account','Close the game first. Use the latest local Steam login in the selected region? Authentication may affect an existing session.'):return
        profile=self.profiles[self.selection.current()];region=self.region.get()
        self.validated=None;self.status.set('Reading live board state…')
        def job():
            data=with_account(region,lambda read,connect:read())
            return ('compare',profile,region,data)
        self.task(job)
    def show(self,profile,region,data):
        uid,_,self.boards=live_state(data);self.changes,add,remove=plan(profile,data);self.validated=(profile,region,uid)
        self.table.delete(*self.table.get_children())
        for i,c in enumerate(self.changes):
            before=self.meta.card_name(c.before) if c.kind=='connect' and c.before else c.before or 'Empty'
            after=self.meta.card_name(c.after) if c.kind=='connect' and c.after else c.after or 'Empty'
            self.table.insert('','end',iid=str(i),values=(self.meta.name(c.character),c.socket,self.meta.effect(c.character,c.socket),{'connect':'Connector','release':'Unlock','reset':'Reset'}[c.kind],before,after,c.issue or ('Ready — server checks apply' if c.kind!='connect' else 'Ready')))
        if self.changes:self.table.selection_set('0');self.table.focus('0')
        self.render_preview()
        ready=sum(c.ready and c.kind=='connect' for c in self.changes)
        nodes=sum(c.ready and c.kind!='connect' for c in self.changes)
        self.status.set(f"{data.get('userProfile',{}).get('name','')} · {uid} · {region.upper()} | {ready} eligible connector changes, {add} node additions and {remove} node removals ({nodes} eligible node operations)")
        self.note('Compared live state. Unchanged nodes and connectors are omitted.')
    def write(self):
        sel=self.table.selection()
        if not sel or not self.validated:return
        change=self.changes[int(sel[0])]
        if not change.ready:return
        profile,region,uid=self.validated
        warning={'connect':'Replace the selected connector.', 'release':'Unlock this node. The server may consume materials and enforce prerequisites.', 'reset':'Reset this node. The server may also reset dependent nodes or affect connectors and resources. Refunds are not guaranteed.'}[change.kind]
        if not messagebox.askyesno('Confirm live '+change.kind,f'Account {uid} ({region.upper()})\n{self.meta.name(change.character)} ({change.character}) / {change.socket}\n{change.before or "Empty"} → {change.after}\n\n{warning}\n\nSend exactly one experimental game RPC? Unofficial access may violate game rules. No automatic retry.'):return
        self.validated=None;self.status.set('Rechecking account and sending one selected operation…')
        def job():
            def op(read,modify):
                fresh=read();confirm_single(profile,fresh,uid,change)
                try:modify(change)
                except Exception:
                    # Do not retry a write when the transport outcome is uncertain.
                    raise RuntimeError('Write outcome unknown. Compare with game again before any further action.') from None
                try:data=read()
                except Exception:raise RuntimeError('Write sent; verification failed. Compare with game again.') from None
                ok,collateral=verify_change(change,fresh,data)
                return ('write',profile,region,data,ok,collateral)
            return with_account(region,op)
        self.task(job)
    def poll(self):
        try:
            while True:
                k,v=self.q.get_nowait();self.busy=False
                if k=='error':
                    self.validated=None;self.status.set('Operation failed or unverified. Compare again.');self.note(v);messagebox.showerror('Operation failed',v)
                elif v[0]=='compare':self.show(*v[1:])
                else:
                    _,p,r,data,ok,collateral=v;self.show(p,r,data)
                    self.note('Verified: selected change matches live account.' if ok else 'Not verified: selected change does not match live account.')
                    if collateral:
                        self.note('Warning: additional board differences detected: '+', '.join(collateral))
                        self.validated=None;messagebox.showwarning('Additional changes','Unexpected board differences detected. Compare again and inspect in game before continuing.')
                self.buttons()
        except queue.Empty:pass
        self.root.after(100,self.poll)
if __name__=='__main__':
    root=tk.Tk();App(root);root.mainloop()
