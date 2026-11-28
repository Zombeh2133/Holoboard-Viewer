"""Minimal Windows GUI for Hoshidori JSON single-operation tests."""
import sys,threading,queue
from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from board_import import load_profiles,plan,live_state,confirm_single,rpc_request,verify_change,RPC_METHODS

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
        self.root=root;root.title('Holoboard JSON Uploader — node and connector test');root.geometry('1230x660')
        self.profiles=[];self.changes=[];self.validated=None;self.busy=False;self.q=queue.Queue()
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
        columns=('character','node','operation','before','after','status')
        self.table=ttk.Treeview(root,columns=columns,show='headings',selectmode='browse')
        for k,w in zip(columns,(100,70,100,235,235,315)):
            self.table.heading(k,text=k.title());self.table.column(k,width=w,anchor='w')
        self.table.pack(fill='both',expand=True,padx=10,pady=5);self.table.bind('<<TreeviewSelect>>',lambda _:self.buttons())
        self.log=tk.Text(root,height=7,state='disabled',wrap='word');self.log.pack(fill='x',padx=10,pady=5)
        ttk.Label(root,text='One operation per confirmation. Node unlocks may spend materials; resets may affect dependent nodes. Connector removals and bulk writes are disabled.',padding=8).pack(fill='x')
        root.after(100,self.poll)
    def note(self,msg):
        self.log.configure(state='normal');self.log.insert('end',msg+'\n');self.log.see('end');self.log.configure(state='disabled')
    def buttons(self):
        self.open.configure(state='disabled' if self.busy else 'normal')
        self.reg.configure(state='disabled' if self.busy else 'readonly')
        self.selection.configure(state='disabled' if self.busy else 'readonly')
        self.validate.configure(state='normal' if self.profiles and not self.busy else 'disabled')
        sel=self.table.selection()
        ok=not self.busy and self.validated is not None and sel and self.changes[int(sel[0])].ready
        self.apply.configure(state='normal' if ok else 'disabled')
    def invalidate(self):
        self.validated=None;self.changes=[]
        self.table.delete(*self.table.get_children());self.buttons()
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
        uid,_,_=live_state(data);self.changes,add,remove=plan(profile,data);self.validated=(profile,region,uid)
        self.table.delete(*self.table.get_children())
        for i,c in enumerate(self.changes):self.table.insert('','end',iid=str(i),values=(c.character,c.socket,{'connect':'Connector','release':'Unlock','reset':'Reset'}[c.kind],c.before or 'Empty',c.after or 'Empty',c.issue or ('Ready — server checks apply' if c.kind!='connect' else 'Ready')))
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
        if not messagebox.askyesno('Confirm live '+change.kind,f'Account {uid} ({region.upper()})\n{change.character} / {change.socket}\n{change.before or "Empty"} → {change.after}\n\n{warning}\n\nSend exactly one experimental game RPC? Unofficial access may violate game rules. No automatic retry.'):return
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
