import tkinter as tk
from tkinter import ttk,messagebox
from queue import Queue,Empty
import threading
from board_data import COLORS,Snapshot,load_master,read_live,demo
BG='#101522'; PANEL='#202a3a'; FG='#e9eef8'; ACC='#85cdf7'
class Viewer:
    def __init__(self,root):
        self.root=root;root.title('Holoboard Viewer — read only');root.geometry('1320x820');root.minsize(1000,620);root.configure(bg=BG)
        self.s=None;self.cid=None;self.selected=None;self.zoom=25;self.q=Queue();self.ids=[]
        st=ttk.Style();st.theme_use('clam');st.configure('.',background=PANEL,foreground=FG,fieldbackground=BG,font=('Segoe UI',10));st.configure('TButton',padding=6);st.configure('Treeview',background=BG,fieldbackground=BG,foreground=FG,rowheight=26);st.map('Treeview',background=[('selected','#345476')])
        top=tk.Frame(root,bg=BG,padx=15,pady=12);top.pack(fill='x');tk.Label(top,text='HOLOBOARD / VIEWER',font=('Segoe UI',20,'bold'),bg=BG,fg=FG).pack(side='left')
        self.region=tk.StringVar(value='us');ttk.Combobox(top,textvariable=self.region,values=['us','as','jp'],state='readonly',width=5).pack(side='right')
        self.read=ttk.Button(top,text='Read live account',command=self.start);self.read.pack(side='right',padx=5);self.demo=ttk.Button(top,text='Demo',command=lambda:self.set_snapshot(demo(),'DEMO · synthetic fixture only'));self.demo.pack(side='right')
        self.update=tk.BooleanVar(value=True);ttk.Checkbutton(top,text='Refresh master data',variable=self.update).pack(side='right',padx=10)
        self.status=tk.StringVar(value='Select region and read your Steam account. No profile imports.');tk.Label(root,textvariable=self.status,bg='#273a54',fg=FG,anchor='w',padx=15,pady=10).pack(fill='x')
        body=tk.PanedWindow(root,bg=BG,sashwidth=5);body.pack(fill='both',expand=True,padx=10,pady=10)
        left=tk.Frame(body,bg=PANEL,padx=10,pady=10);mid=tk.Frame(body,bg=PANEL,padx=8,pady=8);right=tk.Frame(body,bg=PANEL,padx=10,pady=10);body.add(left,width=235,minsize=170);body.add(mid,width=755,minsize=400);body.add(right,width=320,minsize=250)
        tk.Label(left,text='HOLOMEMS',fg=ACC,bg=PANEL,font=('Segoe UI',11,'bold')).pack(anchor='w');self.search=tk.StringVar();ttk.Entry(left,textvariable=self.search).pack(fill='x',pady=8);self.search.trace_add('write',lambda *_:self.populate())
        self.members=tk.Listbox(left,bg=BG,fg=FG,selectbackground='#345476',font=('Segoe UI',10),exportselection=False,highlightthickness=0);self.members.pack(fill='both',expand=True);self.members.bind('<<ListboxSelect>>',self.choose)
        bar=tk.Frame(mid,bg=PANEL);bar.pack(fill='x');self.title=tk.StringVar(value='No account loaded');tk.Label(bar,textvariable=self.title,bg=PANEL,fg=FG,font=('Segoe UI',14,'bold')).pack(side='left')
        for name,cmd in [('Fit',self.fit),('−',lambda:self.adjust(-3)),('+',lambda:self.adjust(3))]:ttk.Button(bar,text=name,width=4,command=cmd).pack(side='right',padx=2)
        opts=tk.Frame(mid,bg=PANEL);opts.pack(fill='x',pady=5);self.locked=tk.BooleanVar(value=True);self.flip=tk.BooleanVar(value=False);self.ranges=tk.BooleanVar(value=True)
        for name,var in [('Locked nodes',self.locked),('Connector range',self.ranges),('Flip Y',self.flip)]:ttk.Checkbutton(opts,text=name,variable=var,command=self.draw).pack(side='left',padx=4)
        wrap=tk.Frame(mid,bg=BG);wrap.pack(fill='both',expand=True);wrap.columnconfigure(0,weight=1);wrap.rowconfigure(0,weight=1);self.c=tk.Canvas(wrap,bg=BG,highlightthickness=0);self.c.grid(row=0,column=0,sticky='nsew')
        sy=ttk.Scrollbar(wrap,orient='vertical',command=self.c.yview);sy.grid(row=0,column=1,sticky='ns');sx=ttk.Scrollbar(wrap,orient='horizontal',command=self.c.xview);sx.grid(row=1,column=0,sticky='ew');self.c.configure(xscrollcommand=sx.set,yscrollcommand=sy.set)
        self.c.bind('<ButtonPress-2>',lambda e:self.c.scan_mark(e.x,e.y));self.c.bind('<B2-Motion>',lambda e:self.c.scan_dragto(e.x,e.y,gain=1));self.c.bind('<MouseWheel>',lambda e:self.adjust(3 if e.delta>0 else -3))
        legend=tk.Frame(mid,bg=PANEL);legend.pack(fill='x',pady=6)
        for k,n in [('R','Leader'),('B','Card'),('G','All member'),('Y','Content'),('S','Connector')]:tk.Label(legend,text='● '+n,bg=PANEL,fg=COLORS[k]).pack(side='left',padx=5)
        tk.Label(right,text='BOARD DETAILS',fg=ACC,bg=PANEL,font=('Segoe UI',11,'bold')).pack(anchor='w');self.stats=tk.StringVar();tk.Label(right,textvariable=self.stats,bg=PANEL,fg=FG,wraplength=280,justify='left').pack(fill='x',pady=8)
        self.cards=ttk.Treeview(right,columns=('node','card'),show='headings',height=10);self.cards.heading('node',text='Node');self.cards.heading('card',text='Equipped connector');self.cards.column('node',width=70,stretch=False);self.cards.column('card',width=180);self.cards.pack(fill='x');self.cards.bind('<<TreeviewSelect>>',lambda e:self.inspect(self.cards.selection()[0]) if self.cards.selection() else None)
        self.details=tk.Text(right,bg=BG,fg=FG,wrap='word',font=('Segoe UI',10),padx=9,pady=9,state='disabled');self.details.pack(fill='both',expand=True,pady=8);root.after(100,self.poll)
    def start(self):
        if not messagebox.askokcancel('Read your account','Use the newest local Steam game login for the selected region?\nClose the game first; logging in may affect an existing session. No board changes or account transfers will be performed.'):return
        self.read.configure(state='disabled');self.demo.configure(state='disabled');reg=self.region.get();upd=self.update.get()
        def worker():
            try:
                progress=lambda x:self.q.put(('status',x));m,stale=load_master(progress,upd);s=Snapshot(read_live(reg,progress),m);self.q.put(('result',(s,f'LIVE · {reg.upper()} · {s.profile.get("name","Unknown account")} · {len(s.boards)} boards'+(' · some master tables cached' if stale else ' · public English master data'))))
            except Exception as e:
                self.q.put(('error',str(e) if isinstance(e,(FileNotFoundError,RuntimeError)) and len(str(e))<300 else type(e).__name__))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        try:
            while True:
                k,v=self.q.get_nowait()
                if k=='status':self.status.set(v);continue
                self.read.configure(state='normal');self.demo.configure(state='normal')
                if k=='result':self.set_snapshot(*v)
                else:self.status.set('Read failed — previous view retained');messagebox.showerror('Unable to read account',v+'\nCheck setup, region, internet and local Steam login.')
        except Empty:pass
        self.root.after(100,self.poll)
    def set_snapshot(self,s,status):
        self.s=s;self.cid=None;self.selected=None;self.status.set(status);self.search.set('');self.populate()
        if self.ids:self.members.selection_set(0);self.choose()
        else:self.c.delete('all');self.title.set('No Holomems returned');self.stats.set('');self.cards.delete(*self.cards.get_children());self.info('No character or board data returned.')
    def populate(self):
        self.members.delete(0,'end');self.ids=[]
        if not self.s:return
        term=self.search.get().casefold()
        for cid in self.s.ids:
            n=self.s.master.name(cid)
            if term in (n+' '+cid).casefold():
                self.ids.append(cid);self.members.insert('end',n)
                if cid==self.cid:self.members.selection_set(len(self.ids)-1)
    def choose(self,*_):
        sel=self.members.curselection()
        if not sel:return
        self.cid=self.ids[sel[0]];self.selected=None;m=self.s.master;r,p,w=self.s.board(self.cid);self.title.set(m.name(self.cid));self.stats.set(f'{len(r)} unlocked nodes · {len(p)} equipped connectors\n{self.cid}');self.cards.delete(*self.cards.get_children())
        for n,c in sorted(p.items()):self.cards.insert('','end',iid=n,values=(n,m.card_name(c)))
        self.info('Select any node or connector.\n\n'+'\n'.join(w));self.fit()
    def info(self,text):
        self.details.configure(state='normal');self.details.delete('1.0','end');self.details.insert('1.0',text);self.details.configure(state='disabled')
    def inspect(self,n):
        self.selected=n;m=self.s.master;r,p,w=self.s.board(self.cid);node=m.node(self.cid,n);c=p.get(n);text=[n,'Unlocked' if n in r else 'Not listed as unlocked',f'Coordinates: {m.board_positions(self.cid).get(n,"Unknown")}',f'Grade: {node.get("grade","—")}']
        effect=m.node_effects.get(node.get('skillTreeEffectId'),{});desc=m.lang.get(effect.get('descriptionLangId'))
        if desc:text+=['',desc]
        if c:
            card,levels,shape=m.connector(c);text+=['','EQUIPPED CONNECTOR',m.card_name(c),c,m.name(card.get('characterId','Unknown')),f'Potential upgrades: {self.s.owned.get(c,{}).get("potentialUpgradeCount","unknown")}']
            text += [f'Level {l}: {d}' for l,d in levels] or ['Effect metadata unavailable.']
            text+=['','All master effect levels shown; active level mapping not verified.','Range is a master-coordinate offset preview, not a calculated live bonus.']
        self.info('\n'.join(text+['']+w));self.draw()
    def adjust(self,d):self.zoom=max(10,min(65,self.zoom+d));self.draw()
    def fit(self):
        if not self.cid:return
        p=self.s.master.board_positions(self.cid)
        if p:
            xs,ys=zip(*p.values());self.root.update_idletasks();self.zoom=max(10,min(36,int(min((self.c.winfo_width()-65)/(max(xs)-min(xs)+1),(self.c.winfo_height()-65)/(max(ys)-min(ys)+1)))))
        self.draw();self.c.xview_moveto(0);self.c.yview_moveto(0)
    def draw(self):
        c=self.c;c.delete('all')
        if not self.cid:return
        m=self.s.master;pos=m.board_positions(self.cid);released,pairs,_=self.s.board(self.cid)
        if not pos:c.create_text(20,25,text='Board coordinates unavailable. Use the connector list.',anchor='nw',fill=FG);return
        z=self.zoom;xs,ys=zip(*pos.values());a,b,d,e=min(xs),max(xs),min(ys),max(ys);margin=36
        def xy(p):x,y=p;return margin+(x-a)*z,margin+((y-d) if self.flip.get() else (e-y))*z
        width=2*margin+(b-a)*z;height=2*margin+(e-d)*z;c.configure(scrollregion=(0,0,width,height))
        for i in range(a,b+1):
            x,_=xy((i,0));c.create_line(x,margin,x,height-margin,fill='#253148')
        for i in range(d,e+1):
            _,y=xy((0,i));c.create_line(margin,y,width-margin,y,fill='#253148')
        if self.selected in pairs and self.selected in pos and self.ranges.get():
            _,_,shape=m.connector(pairs[self.selected]);ox,oy=pos[self.selected]
            for dx,dy in shape:
                x,y=xy((ox+dx,oy+dy));c.create_rectangle(x-z*.48,y-z*.48,x+z*.48,y+z*.48,fill='#4c376d',outline='#bca1f5',width=2)
        for n,p in pos.items():
            unlocked=n in released;equipped=bool(pairs.get(n))
            if not self.locked.get() and not unlocked and not equipped:continue
            x,y=xy(p);r=z*.37;color=COLORS.get(n[:1],'#9aacc5');tag='node:'+n;outline='#f7faff' if n==self.selected else color if unlocked or equipped else '#47536a';fill=color if unlocked else '#263247'
            if equipped:fill='#8b61ca';outline='#fff4c4'
            make=c.create_rectangle if n.startswith('S') else c.create_oval;make(x-r,y-r,x+r,y+r,fill=fill,outline=outline,width=2 if equipped or n==self.selected else 1,tags=(tag,))
            if equipped or z>=28:c.create_text(x,y,text='◆' if equipped else n.split('-')[-1],fill=BG if unlocked and not equipped else FG,font=('Segoe UI',max(7,int(z*.28)),'bold'),tags=(tag,))
            c.tag_bind(tag,'<Button-1>',lambda event,n=n:self.inspect(n))
if __name__=='__main__':
    root=tk.Tk();Viewer(root);root.mainloop()
