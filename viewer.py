import tkinter as tk
from tkinter import ttk,messagebox,filedialog
from queue import Queue,Empty
import threading
from concurrent.futures import ThreadPoolExecutor
from PIL import Image,ImageTk,ImageOps
from board_style import sprite_key,find_node,find_background,glyph,find_exact,shell_asset,effect_asset,effect_art,node_face,card_square,duplicate_effects
from artwork import Artwork,CACHE as ART_CACHE
from game_sprites import extract_local,set_game_folder,find_game
from board_data import COLORS,Snapshot,load_master,read_live,demo,save_session,load_session,clear_session
BG='#101522'; PANEL='#202a3a'; FG='#e9eef8'; ACC='#85cdf7'
class Viewer:
    def __init__(self,root):
        self.root=root;root.title('Holoboard Viewer v0.7 — read only');root.geometry('1320x820');root.minsize(1000,620);root.configure(bg=BG)
        self.s=None;self.cid=None;self.selected=None;self.zoom=25;self.q=Queue();self.ids=[];self.art=Artwork();self.art_pool=ThreadPoolExecutor(max_workers=1);self.art_paths={};self.art_pending=set();self.images=[];self.preview={};self.is_demo=False;self.resize_job=None;self.syncing=False;self.sync_stop=threading.Event();self.photo_cache={};self.offline_snapshot=False;self.reading=False;self.pan_x=0;self.pan_y=0;self.drag=None;self.sprite_rows=[];self.sprite_overrides={};self.sprite_lookup={};self.background_photo=None;self.reload_sprites()
        st=ttk.Style();st.theme_use('clam');st.configure('.',background=PANEL,foreground=FG,fieldbackground=BG,font=('Segoe UI',10));st.configure('TButton',padding=6);st.configure('Treeview',background=BG,fieldbackground=BG,foreground=FG,rowheight=26);st.map('Treeview',background=[('selected','#345476')])
        top=tk.Frame(root,bg=BG,padx=15,pady=12);top.pack(fill='x');tk.Label(top,text='HOLOBOARD / VIEWER',font=('Segoe UI',20,'bold'),bg=BG,fg=FG).pack(side='left')
        self.region=tk.StringVar(value='us');ttk.Combobox(top,textvariable=self.region,values=['us','as','jp'],state='readonly',width=5).pack(side='right')
        self.read=ttk.Button(top,text='Refresh live account',command=self.start);self.read.pack(side='right',padx=5);self.demo=ttk.Button(top,text='Demo',command=lambda:self.set_snapshot(demo(),'DEMO · synthetic fixture only'));self.demo.pack(side='right')
        ttk.Button(top,text='Clear saved session',command=self.clear_saved).pack(side='right',padx=4)
        self.update=tk.BooleanVar(value=False);ttk.Checkbutton(top,text='Refresh master data',variable=self.update).pack(side='right',padx=10)
        self.status=tk.StringVar(value='Select region and read your Steam account. No profile imports.');tk.Label(root,textvariable=self.status,bg='#273a54',fg=FG,anchor='w',padx=15,pady=10).pack(fill='x')
        cachebar=tk.Frame(root,bg=PANEL,padx=12,pady=5);cachebar.pack(fill='x')
        self.cache_status=tk.StringVar(value='Artwork cache · download all cards and board assets once')
        tk.Label(cachebar,textvariable=self.cache_status,fg=FG,bg=PANEL,anchor='w').pack(side='left',fill='x',expand=True)
        self.cache_progress=ttk.Progressbar(cachebar,length=150,mode='determinate');self.cache_progress.pack(side='left',padx=8)
        self.sync_button=ttk.Button(cachebar,text='Download / update all art',command=lambda:self.start_sync(refresh=True));self.sync_button.pack(side='left',padx=4)
        self.cancel_button=ttk.Button(cachebar,text='Cancel',command=self.sync_stop.set,state='disabled');self.cancel_button.pack(side='left')
        ttk.Button(cachebar,text='Board art gallery',command=self.gallery).pack(side='left',padx=4)
        ttk.Button(cachebar,text='Extract game UI',command=self.extract_game_ui).pack(side='left',padx=4)
        body=tk.PanedWindow(root,bg=BG,sashwidth=5);body.pack(fill='both',expand=True,padx=10,pady=10)
        left=tk.Frame(body,bg=PANEL,padx=10,pady=10);mid=tk.Frame(body,bg=PANEL,padx=8,pady=8);right=tk.Frame(body,bg=PANEL,padx=10,pady=10);body.add(left,width=235,minsize=170);body.add(mid,width=755,minsize=400);body.add(right,width=320,minsize=250)
        tk.Label(left,text='HOLOMEMS',fg=ACC,bg=PANEL,font=('Segoe UI',11,'bold')).pack(anchor='w');self.search=tk.StringVar();ttk.Entry(left,textvariable=self.search).pack(fill='x',pady=8);self.search.trace_add('write',lambda *_:self.populate())
        self.members=tk.Listbox(left,bg=BG,fg=FG,selectbackground='#345476',font=('Segoe UI',10),exportselection=False,highlightthickness=0);self.members.pack(fill='both',expand=True);self.members.bind('<<ListboxSelect>>',self.choose)
        bar=tk.Frame(mid,bg=PANEL);bar.pack(fill='x');self.title=tk.StringVar(value='No account loaded');tk.Label(bar,textvariable=self.title,bg=PANEL,fg=FG,font=('Segoe UI',14,'bold')).pack(side='left')
        for name,cmd in [('Fit',self.fit),('−',lambda:self.adjust(-3)),('+',lambda:self.adjust(3))]:ttk.Button(bar,text=name,width=4,command=cmd).pack(side='right',padx=2)
        opts=tk.Frame(mid,bg=PANEL);opts.pack(fill='x',pady=5);self.locked=tk.BooleanVar(value=True);self.flip=tk.BooleanVar(value=False);self.ranges=tk.BooleanVar(value=True);self.show_art=tk.BooleanVar(value=True);self.game_style=tk.BooleanVar(value=True)
        for name,var in [('Locked nodes',self.locked),('Connector range',self.ranges),('Flip Y',self.flip),('Card art',self.show_art),('Game style',self.game_style)]:ttk.Checkbutton(opts,text=name,variable=var,command=self.draw).pack(side='left',padx=4)
        wrap=tk.Frame(mid,bg=BG);wrap.pack(fill='both',expand=True);wrap.columnconfigure(0,weight=1);wrap.rowconfigure(0,weight=1);self.c=tk.Canvas(wrap,bg=BG,highlightthickness=0);self.c.grid(row=0,column=0,sticky='nsew')
        for button in (1,2):
            self.c.bind(f'<ButtonPress-{button}>',self.pan_start)
            self.c.bind(f'<B{button}-Motion>',self.pan_move)
            self.c.bind(f'<ButtonRelease-{button}>',self.pan_end)
        self.c.bind('<MouseWheel>',self.zoom_at);self.c.bind('<Configure>',self.on_resize)
        self.c.configure(cursor='hand2')
        legend=tk.Frame(mid,bg=PANEL);legend.pack(fill='x',pady=6)
        for k,n in [('R','Leader'),('B','Card'),('G','All member'),('Y','Content'),('S','Connector')]:tk.Label(legend,text='● '+n,bg=PANEL,fg=COLORS[k]).pack(side='left',padx=5)
        tk.Label(right,text='BOARD DETAILS',fg=ACC,bg=PANEL,font=('Segoe UI',11,'bold')).pack(anchor='w');self.stats=tk.StringVar();tk.Label(right,textvariable=self.stats,bg=PANEL,fg=FG,wraplength=280,justify='left').pack(fill='x',pady=8)
        self.cards=ttk.Treeview(right,columns=('node','card'),show='headings',height=5);self.cards.heading('node',text='Node');self.cards.heading('card',text='Equipped connector');self.cards.column('node',width=70,stretch=False);self.cards.column('card',width=180);self.cards.pack(fill='x');self.cards.bind('<<TreeviewSelect>>',lambda e:self.inspect(self.cards.selection()[0]) if self.cards.selection() else None)
        self.art_label=tk.Label(right,text='Select a connector',bg=BG,fg=FG,height=2);self.art_label.pack(fill='x',pady=4)
        actions=tk.Frame(right,bg=PANEL);actions.pack(fill='x')
        ttk.Button(actions,text='Preview placement',command=self.preview_dialog).pack(side='left')
        ttk.Button(actions,text='Reset preview',command=self.reset_preview).pack(side='right')
        self.details=tk.Text(right,bg=BG,fg=FG,wrap='word',font=('Segoe UI',10),padx=9,pady=9,state='disabled');self.details.pack(fill='both',expand=True,pady=8);root.after(100,self.poll);root.after(0,self.restore_saved)
    def restore_saved(self):
        try:
            restored=load_session()
            if restored is None:return
            s,region,saved_at=restored
            self.region.set(region)
            label=saved_at.astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')
            self.set_snapshot(s,f'CACHED · {region.upper()} · {s.profile.get("name","Unknown account")} · {len(s.boards)} boards · Last pulled {label}')
            self.cache_status.set('Offline view · cached artwork only; update artwork manually if needed')
        except Exception:
            self.status.set('Saved session could not be loaded. Refresh live account to rebuild it.')
    def clear_saved(self):
        if self.reading:return
        if not messagebox.askyesno('Clear saved session','Delete the locally saved board snapshot? Artwork and master data will be kept.'):return
        try:clear_session()
        except OSError:
            messagebox.showerror('Unable to clear','Could not remove the saved session file.');return
        if self.offline_snapshot:
            self.s=None;self.cid=None;self.selected=None;self.preview={};self.offline_snapshot=False
            self.populate();self.c.delete('all');self.title.set('No account loaded');self.stats.set('')
            self.cards.delete(*self.cards.get_children());self.info('Refresh live account to load your boards.');self.update_art_panel()
            self.status.set('Saved session cleared. No account loaded.')
        else:self.status.set('Saved session cleared. Current view remains until you close the app.')
    def start(self):
        if not messagebox.askokcancel('Read your account','Use the newest local Steam game login for the selected region?\nClose the game first; logging in may affect an existing session. No board changes or account transfers will be performed.'):return
        self.reading=True;self.read.configure(state='disabled');self.demo.configure(state='disabled');reg=self.region.get();upd=self.update.get()
        def worker():
            try:
                progress=lambda x:self.q.put(('status',x));m,stale=load_master(progress,upd)
                data=read_live(reg,progress);s=Snapshot(data,m)
                note=' · some master tables cached' if stale else ' · public English master data'
                try:save_session(reg,data);note+=' · saved locally'
                except (OSError,ValueError,TypeError):note+=' · unable to save snapshot'
                self.q.put(('result',(s,f'LIVE · {reg.upper()} · {s.profile.get("name","Unknown account")} · {len(s.boards)} boards'+note)))
            except Exception as e:
                self.q.put(('error',str(e) if isinstance(e,(FileNotFoundError,RuntimeError)) and len(str(e))<300 else type(e).__name__))
        threading.Thread(target=worker,daemon=True).start()
    def poll(self):
        try:
            while True:
                k,v=self.q.get_nowait()
                if k=='status':self.status.set(v);continue
                if k=='cache_progress':
                    done,total,ok,failed,name=v
                    self.cache_progress.configure(maximum=max(1,total),value=done)
                    self.cache_status.set(f'Artwork {done}/{total} · {ok} ready · {failed} unavailable · '+name[:38]);continue
                if k=='cache_card':
                    card,path=v;self.art_paths[card]=path;self.art_pending.discard(card)
                    if self.cid and card in self.current_board()[1].values():
                        self.draw();self.update_art_panel()
                    continue
                if k=='sprites_ready':
                    self.photo_cache.clear();self.reload_sprites()
                    if self.cid:self.draw()
                    continue
                if k=='cache_done':
                    self.syncing=False;self.sync_button.configure(state='normal');self.cancel_button.configure(state='disabled')
                    self.cache_status.set(v);self.photo_cache.clear();self.reload_sprites()
                    if self.cid:self.draw();self.update_art_panel()
                    continue
                if k=='art':
                    card,path=v;self.art_pending.discard(card);self.art_paths[card]=path
                    if self.cid:
                        self.draw();self.update_art_panel()
                    continue
                self.reading=False;self.read.configure(state='normal');self.demo.configure(state='normal')
                if k=='result':
                    self.set_snapshot(*v)
                    # Automatically warm the cache after a live read, using the
                    # saved catalog. Manual update checks for new CDN revisions.
                    if not self.syncing:self.start_sync(refresh=False)
                else:self.status.set('Read failed — previous view retained');messagebox.showerror('Unable to read account',v+'\nCheck setup, region, internet and local Steam login.')
        except Empty:pass
        self.root.after(100,self.poll)
    def set_snapshot(self,s,status):
        self.s=s;self.cid=None;self.selected=None;self.preview={};self.is_demo=status.startswith('DEMO');self.offline_snapshot=status.startswith('CACHED');self.status.set(status);self.search.set('');self.populate()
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
        self.cid=self.ids[sel[0]];self.selected=None;self.refresh_board();self.fit()
    def current_board(self):
        r,p,w=self.s.board(self.cid)
        return r,self.preview.get(self.cid,p),w
    def refresh_board(self):
        m=self.s.master;r,p,w=self.current_board();self.title.set(m.name(self.cid)+(' · PREVIEW' if self.cid in self.preview else ''))
        self.stats.set(f'{len(r)} unlocked nodes · {len(p)} equipped connectors\n{self.cid}')
        self.cards.delete(*self.cards.get_children())
        for n,c in sorted(p.items()):
            self.cards.insert('','end',iid=n,values=(n,m.card_name(c)));self.request_art(c)
        self.info('Select any node or connector.\nPreview changes are local only.\n\n'+'\n'.join(w));self.update_art_panel();self.draw()
    def extract_game_ui(self):
        if self.syncing:return
        if not find_game(ART_CACHE):
            folder=filedialog.askdirectory(title='Select hololive Dreams Steam game folder')
            if not folder:return
            try:set_game_folder(ART_CACHE,folder)
            except ValueError as exc:messagebox.showerror('Invalid game folder',str(exc));return
        self.syncing=True;self.sync_stop.clear();self.sync_button.configure(state='disabled');self.cancel_button.configure(state='normal')
        def worker():
            try:
                result=self.scan_local_ui()
                msg=f"Game UI cache · {result['count']} extracted · {len(result['missing'])} expected sprites missing"
            except Exception as exc:msg='Game UI extraction failed: '+type(exc).__name__
            self.q.put(('cache_done',msg))
        threading.Thread(target=worker,daemon=True).start()
    def scan_local_ui(self):
        result=extract_local(ART_CACHE,stop=self.sync_stop,progress=lambda i,n,name:self.q.put(('cache_progress',(i,n,0,0,'Reading Steam UI: '+name))))
        self.q.put(('sprites_ready',None))
        return result
    def start_sync(self,refresh=False):
        if self.syncing:return
        self.syncing=True;self.sync_stop.clear();self.sync_button.configure(state='disabled');self.cancel_button.configure(state='normal')
        self.cache_status.set('Preparing full artwork cache…')
        master=self.s.master if self.s and not self.is_demo else None
        equipped=set()
        if self.s and not self.is_demo:
            for cid in self.s.ids:equipped.update(self.s.board(cid)[1].values())
        def worker():
            try:
                m=load_master(lambda x:self.q.put(('cache_progress',(0,1,0,0,x))),update=refresh)[0] if refresh or master is None else master
                try:local=self.scan_local_ui()
                except Exception:local={'count':0,'missing':[],'found':False}
                if self.sync_stop.is_set():self.q.put(('cache_done','Cancelled; completed artwork retained'));return
                cards=sorted(((cid,row.get('assetId')) for cid,row in m.cards.items()),key=lambda x:(x[0] not in equipped,x[0]))
                exact=self.art.sync_exact_board(m.node_effects.values(),cards,stop=self.sync_stop,progress=lambda *v:self.q.put(('cache_progress',v)),refresh=refresh)
                self.q.put(('sprites_ready',None))
                if self.sync_stop.is_set():self.q.put(('cache_done','Cancelled; completed artwork retained'));return
                result=self.art.sync(cards,progress=lambda *v:self.q.put(('cache_progress',v)),
                                     on_card=lambda c,p:self.q.put(('cache_card',(c,p))),stop=self.sync_stop,refresh=False)
                label='Cancelled; cached files retained' if result['cancelled'] else 'Artwork sync complete'
                msg=f"{label} · {result['ready']} ready · {result['unavailable']} unavailable · {result['board_assets']} board · {result['card_variants']} extra card assets · {local['count']} local UI sprites · {exact['ready']} exact assets"
            except Exception as exc:msg='Artwork sync failed: '+type(exc).__name__+' · retry with Download / update all art'
            self.q.put(('cache_done',msg))
        threading.Thread(target=worker,daemon=True).start()
    def reload_sprites(self):
        self.sprite_rows=self.art.gallery();self.sprite_overrides=self.art.sprite_overrides();self.sprite_lookup={};self.bad_effects=duplicate_effects(self.sprite_rows)
    def sprite_path(self,key,auto):
        if key not in self.sprite_lookup:
            self.sprite_lookup[key]=self.art.override_path(key,self.sprite_overrides) or auto()
        return self.sprite_lookup[key]
    def cached_face(self,branch,unlocked,size):
        key=('face',branch,unlocked,size)
        if key not in self.photo_cache:
            if len(self.photo_cache)>=512:self.photo_cache.clear()
            self.photo_cache[key]=ImageTk.PhotoImage(node_face(branch,unlocked,size))
        return self.photo_cache[key]
    def socket_photo(self,card,size):
        if not self.show_art.get():return None
        asset=self.s.master.cards.get(card,{}).get('assetId') or card.removeprefix('card-')
        path=self.art.exact_path('img_card_thumb_'+asset)
        # Fall back only to a square image, never squeeze a landscape card.
        path=path or self.art_paths.get(card)
        if not path:return None
        key=('socket',str(path),size)
        if key in self.photo_cache:return self.photo_cache[key]
        try:
            with Image.open(path) as im:
                if not .80<=im.width/max(1,im.height)<=1.25:return None
                photo=ImageTk.PhotoImage(card_square(im,size))
            if len(self.photo_cache)>=512:self.photo_cache.clear()
            self.photo_cache[key]=photo;return photo
        except Exception:return None
    def named_sprite(self,name,size,*,muted=False):
        if not name:return None
        path=self.sprite_path('exact:'+name,lambda:find_exact(self.sprite_rows,name))
        return self.local_photo(path,size,muted=muted)
    def grid_photo(self,width,height):
        path=self.sprite_path('exact:ui_700_pattern_graph',lambda:find_exact(self.sprite_rows,'ui_700_pattern_graph'))
        if not path:return None
        key=('game-grid',str(path),width,height)
        if key in self.photo_cache:return self.photo_cache[key]
        try:
            with Image.open(path) as im:
                tile=im.convert('RGBA');tile.thumbnail((56,56),Image.Resampling.LANCZOS)
                tile.putalpha(tile.getchannel('A').point(lambda a:int(a*.18)))
            result=Image.new('RGBA',(width,height))
            for x in range(0,width,tile.width):
                for y in range(0,height,tile.height):result.paste(tile,(x,y))
            photo=ImageTk.PhotoImage(result)
            if len(self.photo_cache)>=512:self.photo_cache.clear()
            self.photo_cache[key]=photo;return photo
        except Exception:return None
    def local_photo(self,path,size,*,cover=False,muted=False):
        if not path:return None
        key=(str(path),size,cover,muted)
        if key in self.photo_cache:return self.photo_cache[key]
        try:
            with Image.open(path) as im:
                im=im.convert('RGBA')
                if cover:im=ImageOps.fit(im,size,method=Image.Resampling.LANCZOS)
                else:im.thumbnail(size,Image.Resampling.LANCZOS)
                if muted:im.putalpha(im.getchannel('A').point(lambda a:int(a*.48)))
                photo=ImageTk.PhotoImage(im.copy())
            if len(self.photo_cache)>=512:self.photo_cache.clear()
            self.photo_cache[key]=photo;return photo
        except Exception:return None
    def gallery(self):
        dialog=tk.Toplevel(self.root);dialog.title('Cached board artwork');dialog.geometry('850x580');dialog.configure(bg=PANEL)
        self.reload_sprites();rows=self.sprite_rows;filtered=[];term=tk.StringVar()
        ttk.Entry(dialog,textvariable=term).pack(fill='x',padx=12,pady=8)
        body=tk.Frame(dialog,bg=PANEL);body.pack(fill='both',expand=True,padx=12,pady=8)
        lb=tk.Listbox(body,bg=BG,fg=FG,width=46,exportselection=False);lb.pack(side='left',fill='both')
        panel=tk.Label(body,bg=BG,fg=FG,text='Select a cached sprite',wraplength=360);panel.pack(side='right',fill='both',expand=True)
        def populate(*_):
            lb.delete(0,'end');filtered.clear()
            for name,path in rows:
                if term.get().casefold() in name.casefold():filtered.append((name,path));lb.insert('end',name)
            if not filtered:panel.configure(text='No matching cached board images',image='');panel.image=None
        def select(*_):
            if not lb.curselection():return
            name,path=filtered[lb.curselection()[0]]
            try:
                with Image.open(path) as im:im.thumbnail((420,440),Image.Resampling.LANCZOS);panel.image=ImageTk.PhotoImage(im.copy())
                panel.configure(image=panel.image,text=name,compound='top')
            except Exception:panel.configure(image='',text='Unable to display image')
        term.trace_add('write',populate);lb.bind('<<ListboxSelect>>',select);populate()
        buttons=tk.Frame(dialog,bg=PANEL);buttons.pack(fill='x',padx=12,pady=5)
        def assign(kind,clear=False):
            if not self.cid:return
            if kind=='background':key='background:'+self.cid
            else:
                if not self.selected:messagebox.showinfo('Select node','Select a board node first.',parent=dialog);return
                m=self.s.master;node=m.node(self.cid,self.selected);effect=m.node_effects.get(node.get('skillTreeEffectId'),{})
                key=sprite_key(self.selected,node,effect)
            if not clear and not lb.curselection():return
            self.art.set_sprite(key,None if clear else filtered[lb.curselection()[0]][1])
            self.reload_sprites();self.draw()
        ttk.Button(buttons,text='Use as member background',command=lambda:assign('background')).pack(side='left',padx=3)
        ttk.Button(buttons,text='Use for selected node type',command=lambda:assign('node')).pack(side='left',padx=3)
        ttk.Button(buttons,text='Reset background',command=lambda:assign('background',True)).pack(side='left',padx=3)
        ttk.Button(buttons,text='Reset node art',command=lambda:assign('node',True)).pack(side='left',padx=3)
        def copy_inventory():
            dialog.clipboard_clear();dialog.clipboard_append('\n'.join(name for name,path in rows));dialog.update_idletasks()
        ttk.Button(dialog,text='Copy asset names',command=copy_inventory).pack(pady=3)
        def report():
            from pathlib import Path
            import json
            from PIL import ImageDraw
            m=self.s.master if self.s else None
            names=sorted({effect_asset(e) for e in m.node_effects.values() if effect_asset(e)} if m else set())
            names+=sorted({n for n in self.bad_effects if n not in names})
            folder=ART_CACHE/'diagnostics';folder.mkdir(parents=True,exist_ok=True)
            sheet=Image.new('RGB',(800,max(110,((len(names)+3)//4)*110)), '#263247');draw=ImageDraw.Draw(sheet)
            lines=[]
            for i,name in enumerate(names):
                x=(i%4)*200;y=(i//4)*110;path=find_exact(self.sprite_rows,name)
                if path:
                    try:
                        with Image.open(path) as im:
                            im=im.convert('RGBA');im.thumbnail((68,68));sheet.paste(im,(x+65,y+3),im)
                    except Exception:pass
                label=name.removeprefix('img_skill_icon_tree_')
                draw.text((x+4,y+73),label[:30],fill='white')
                draw.text((x+4,y+89),'DUPLICATE' if name in self.bad_effects else 'Found' if path else 'Missing',fill='#ffcb80' if name in self.bad_effects or not path else '#93e1a9')
                lines.append({'name':name,'path':str(path.relative_to(ART_CACHE)) if path and path.is_relative_to(ART_CACHE) else None,'duplicate':name in self.bad_effects})
            sheet.save(folder/'node-icons.png')
            (folder/'node-icons.json').write_text(json.dumps(lines,indent=2),encoding='utf-8')
            messagebox.showinfo('Asset report',f'Saved node-icons.png and node-icons.json to {folder}',parent=dialog)
        ttk.Button(dialog,text='Save node icon contact sheet',command=report).pack(pady=3)
        tk.Label(dialog,text='Only cached game sprites are selectable. Automatic matches are tentative; manual choices are saved locally.',bg=PANEL,fg=FG,wraplength=790).pack(pady=5)
    def request_art(self,card):
        if self.is_demo or not self.show_art.get() or card in self.art_pending:return
        asset=self.s.master.cards.get(card,{}).get('assetId')
        if self.art_paths.get(card):return
        path=self.art.cached(card,asset)
        if path:self.art_paths[card]=path;return
        if self.offline_snapshot or self.syncing or card in self.art_paths:return
        self.art_pending.add(card)
        def worker():
            try:path=self.art.get(card,asset)
            except Exception:path=None
            self.q.put(('art',(card,path)))
        self.art_pool.submit(worker)
    def photo(self,card,size):
        path=self.art_paths.get(card)
        if not path or not self.show_art.get():return None
        key=(str(path),size)
        if key in self.photo_cache:return self.photo_cache[key]
        try:
            with Image.open(path) as im:
                im.thumbnail(size,Image.Resampling.LANCZOS);photo=ImageTk.PhotoImage(im.copy())
            if len(self.photo_cache)>=256:self.photo_cache.clear()
            self.photo_cache[key]=photo;return photo
        except Exception:return None
    def update_art_panel(self):
        self.panel_image=None
        card=self.current_board()[1].get(self.selected) if self.cid else None
        if card:
            self.request_art(card);self.panel_image=self.photo(card,(240,145))
        self.art_label.configure(image=self.panel_image or '',height=0 if self.panel_image else 2,
                                 text='' if self.panel_image else ('Artwork loading / unavailable' if card else 'Select a connector'))
    def preview_dialog(self):
        if not self.cid or not self.selected:return
        r,p,w=self.current_board();node=self.selected
        if w or node not in r or not node.startswith('S-'):
            messagebox.showinfo('Preview','Select an unlocked connector socket with valid board data.');return
        dialog=tk.Toplevel(self.root);dialog.title('Local connector preview');dialog.geometry('540x470');dialog.transient(self.root);dialog.configure(bg=PANEL)
        tk.Label(dialog,text='Choose an owned connector for '+node,bg=PANEL,fg=FG,pady=8).pack()
        term=tk.StringVar();ttk.Entry(dialog,textvariable=term).pack(fill='x',padx=10)
        lb=tk.Listbox(dialog,bg=BG,fg=FG,selectbackground='#345476',exportselection=False);lb.pack(fill='both',expand=True,padx=10,pady=8);choices=[]
        def populate(*_):
            lb.delete(0,'end');choices.clear()
            for card in sorted(self.s.owned,key=self.s.master.card_name):
                if not self.s.master.cards.get(card,{}).get('skillTreeConnectEffectId'):continue
                name=self.s.master.card_name(card)
                if term.get().casefold() not in (name+' '+card).casefold():continue
                choices.append(card);lb.insert('end',name)
        term.trace_add('write',populate);populate()
        def apply(remove=False):
            if not remove and not lb.curselection():return
            updated=dict(p)
            if remove:updated.pop(node,None)
            else:
                card=choices[lb.curselection()[0]]
                for old in [n for n,v in updated.items() if v==card]:updated.pop(old)
                updated[node]=card
            self.preview[self.cid]=updated;dialog.destroy();self.refresh_board();self.inspect(node)
        ttk.Button(dialog,text='Preview selected card',command=apply).pack(side='left',padx=10,pady=10)
        ttk.Button(dialog,text='Remove connector locally',command=lambda:apply(True)).pack(side='right',padx=10,pady=10)
        dialog.grab_set()
    def reset_preview(self):
        if not self.cid:return
        self.preview.pop(self.cid,None);self.refresh_board()
    def on_resize(self,event):
        if self.resize_job:self.root.after_cancel(self.resize_job)
        self.resize_job=self.root.after(100,self.draw)
    def info(self,text):
        self.details.configure(state='normal');self.details.delete('1.0','end');self.details.insert('1.0',text);self.details.configure(state='disabled')
    def inspect(self,n):
        if not self.cid:return
        self.selected=n;m=self.s.master;r,p,w=self.current_board();node=m.node(self.cid,n);c=p.get(n)
        lines=[n,'Unlocked' if n in r else 'Not listed as unlocked',f'Coordinates: {m.board_positions(self.cid).get(n,"Unknown")}',f'Grade: {node.get("grade","—")}']
        effect=m.node_effects.get(node.get('skillTreeEffectId'),{});desc=m.lang.get(effect.get('descriptionLangId'))
        if desc:lines+=['','BASE NODE EFFECT',desc]
        sources=self.s.node_sources(self.cid,n,p)
        if sources:
            lines+=['','CONNECTORS IN RANGE']
            for socket,card,ef in sources:
                lines += [f'{socket} · {m.card_name(card)}',m.lang.get(ef.get('descriptionLangId'),ef.get('connectEffectType','Unknown'))]
            lines+=['Actual stacking / final bonus not verified.']
        if c:
            card,levels,shape=m.connector(c);owned=self.s.owned.get(c,{})
            active=m.active_connector(c,owned);covered=m.coverage(self.cid,n,c,owned)
            lines+=['','EQUIPPED CONNECTOR',m.card_name(c),c,m.name(card.get('characterId','Unknown')),f'Potential upgrades: {owned.get("potentialUpgradeCount","unknown")}']
            if active:
                lines += [f'Active effect level: {active.get("level",1)}',m.lang.get(active.get('descriptionLangId'),active.get('connectEffectType','Unknown')),f'{len(covered & r)} unlocked / {len(covered)} total nodes in coordinate range','Nodes in range: '+', '.join(sorted(covered))]
            else:lines += ['Active level unavailable; master effect levels:']+[f'Level {l}: {d}' for l,d in levels]
            lines+=['','Coverage is based on master offsets; exact orientation and stacking require in-game comparison.']
        self.info('\n'.join(lines+['']+w));self.update_art_panel();self.draw()
    def pan_start(self,event):
        self.drag=(event.x,event.y,self.pan_x,self.pan_y,False,event.num)
        self.c.configure(cursor='fleur')
    def pan_move(self,event):
        if self.drag is None:return
        x,y,px,py,moved,button=self.drag
        dx,dy=event.x-x,event.y-y
        if not moved and dx*dx+dy*dy<16:return
        self.drag=(x,y,px,py,True,button)
        nx,ny=px+dx,py+dy
        self.c.move('board',nx-self.pan_x,ny-self.pan_y)
        self.pan_x,self.pan_y=nx,ny
    def pan_end(self,event):
        drag=self.drag;self.drag=None;self.c.configure(cursor='hand2')
        if drag is None or drag[4] or drag[5]!=1:return
        for item in reversed(self.c.find_overlapping(event.x-2,event.y-2,event.x+2,event.y+2)):
            for tag in self.c.gettags(item):
                if tag.startswith('node:'):
                    self.inspect(tag[5:]);return
    def zoom_at(self,event):
        old=self.zoom;new=max(10,min(80,old+(3 if event.delta>0 else -3)))
        if new==old:return
        cx,cy=self.c.winfo_width()/2,self.c.winfo_height()/2
        scale=new/old;self.pan_x=event.x-cx-(event.x-cx-self.pan_x)*scale;self.pan_y=event.y-cy-(event.y-cy-self.pan_y)*scale
        self.zoom=new;self.draw()
    def adjust(self,d):self.zoom=max(10,min(80,self.zoom+d));self.draw()
    def fit(self):
        if not self.cid:return
        self.pan_x=self.pan_y=0
        p=self.s.master.board_positions(self.cid)
        if p:
            xs,ys=zip(*p.values());self.root.update_idletasks();self.zoom=max(10,min(36,int(min((self.c.winfo_width()-65)/(max(xs)-min(xs)+1),(self.c.winfo_height()-65)/(max(ys)-min(ys)+1)))))
        self.draw()
    def draw(self):
        c=self.c;c.delete('all');self.images=[];self.resize_job=None
        if not self.cid:return
        m=self.s.master;pos=m.board_positions(self.cid);released,pairs,_=self.current_board()
        if not pos:c.create_text(20,25,text='Board coordinates unavailable. Use the connector list.',anchor='nw',fill=FG);return
        z=self.zoom;xs,ys=zip(*pos.values());a,b,d,e=min(xs),max(xs),min(ys),max(ys)
        width=max(1,c.winfo_width());height=max(1,c.winfo_height());cx=width/2+self.pan_x;cy=height/2+self.pan_y
        def xy(p):
            x,y=p;return cx+(x-(a+b)/2)*z,cy+((y-(d+e)/2) if self.flip.get() else ((d+e)/2-y))*z
        style=self.game_style.get();c.configure(bg='#dce5f1' if style else BG)
        if style:
            char=m.characters.get(self.cid,{})
            path=self.sprite_path('background:'+self.cid,lambda:find_background(self.sprite_rows,char.get('assetId')))
            bg=self.local_photo(path,(width,height),cover=True)
            if bg:self.images.append(bg);c.create_image(width/2,height/2,image=bg)
            else:
                # Screenshot-inspired fallback, not an extracted game background.
                color=str(char.get('color1','ed8fb3')).lstrip('#')
                if len(color)!=6 or any(ch not in '0123456789abcdefABCDEF' for ch in color):color='ed8fb3'
                mixed='#'+''.join(f'{int(int(color[i:i+2],16)*.65+255*.35):02x}' for i in (0,2,4))
                c.create_polygon(0,height*.27,width*.22,height*.28,width*.55,height*.26,width,height*.28,width,height*.73,width*.65,height*.72,width*.25,height*.74,0,height*.73,fill=mixed,outline='')
                # A subtle watermark rather than an opaque label across the nodes.
                tint='#'+''.join(f'{int(int(mixed[i:i+2],16)*.76+255*.24):02x}' for i in (1,3,5))
                c.create_text(width/2,height*.50,text=m.name(self.cid),fill=tint,font=('Segoe UI',max(18,min(74,int(width/max(9,len(m.name(self.cid)))*1.15))),'bold'))
            grid=self.grid_photo(width,height)
            if grid:self.images.append(grid);c.create_image(width/2,height/2,image=grid)
            elif not bg:
                for x in range(12,width,28):
                    for y in range(12,height,28):
                        c.create_line(x-2,y,x+2,y,fill='#becddd');c.create_line(x,y-2,x,y+2,fill='#becddd')
        visible=set(pos) if self.locked.get() else released|set(pairs)
        sparkle=self.named_sprite('ui_710_img_kira',(max(4,int(z*.16)),max(4,int(z*.16)))) if style else None
        if sparkle:self.images.append(sparkle)
        for n,k in m.paths(self.cid):
            if n not in visible or k not in visible:continue
            both=n in released and k in released
            if style:
                if sparkle:
                    x1,y1=xy(pos[n]);x2,y2=xy(pos[k]);c.create_image((x1+x2)/2,(y1+y2)/2,image=sparkle,tags=('board',))
            else:
                c.create_line(*xy(pos[n]),*xy(pos[k]),fill=COLORS.get(n[:1],'#65768f') if both and n[:1]==k[:1] else '#53657c' if both else '#263247',width=max(2,z*.15),tags=('board',))
        covered=set()
        if self.selected in pairs and self.ranges.get():
            card=pairs[self.selected];covered=m.coverage(self.cid,self.selected,card,self.s.owned.get(card,{}))
        for n,p in pos.items():
            if n not in visible:continue
            unlocked=n in released;equipped=bool(pairs.get(n));x,y=xy(p);node=m.node(self.cid,n);effect=m.node_effects.get(node.get('skillTreeEffectId'),{});grade=int(node.get('grade',1));r=z*(.44 if n.startswith('S-') else .46 if grade>=2 else .32);color=COLORS.get(n[:1],'#9aacc5');tag='node:'+n;tags=('board',tag)
            if n in covered:c.create_oval(x-r-3,y-r-3,x+r+3,y+r+3,fill='#ac81ed',outline='#fff4c4',width=2,tags=tags)
            outline='#fff4c4' if equipped else '#f7faff' if n==self.selected else color if unlocked else '#9aafc4' if style else '#47536a'
            fill='#8b61ca' if equipped else color if unlocked else '#b6c6d9' if style else '#263247'
            size=max(9,int(r*2));socket=n.startswith('S-')
            shell=self.named_sprite(shell_asset(n,grade,unlocked or equipped),(size,size)) if style else None
            if shell:
                self.images.append(shell);c.create_image(x,y,image=shell,tags=tags)
            else:
                make=c.create_rectangle if socket else c.create_oval
                make(x-r,y-r,x+r,y+r,fill=fill,outline=outline,width=2 if equipped or n==self.selected else 1,tags=tags)
            if style and not socket:
                face=self.cached_face(n[:1],unlocked,max(6,int(size*.79)))
                self.images.append(face);c.create_image(x,y,image=face,tags=tags)
            if shell and n==self.selected:c.create_oval(x-r-2,y-r-2,x+r+2,y+r+2,outline='#fff4c4',width=2,tags=tags)
            photo=None;inner_photo=None
            if equipped:
                self.request_art(pairs[n]);photo=self.socket_photo(pairs[n],max(12,int(size*.86))) if style else self.photo(pairs[n],(max(12,int(size*.82)),max(12,int(size*.82))))
            elif style and not socket:
                key=sprite_key(n,node,effect)
                choice_key='effect-art:'+key+':'+str(effect.get('liveActiveSkillId',''))
                if choice_key not in self.sprite_lookup:
                    self.sprite_lookup[choice_key]=effect_art(self.sprite_rows,effect)
                main,inner,art_name=self.sprite_lookup[choice_key]
                override=self.art.override_path(key,self.sprite_overrides)
                if override:main=override;inner=None
                path=main or self.sprite_path(key,lambda:find_node(self.sprite_rows,n,node,effect))
                if art_name in self.bad_effects and not override:path=None;inner=None;art_name=None
                glyphsize=max(7,int(size*.66));shadow_size=max(8,int(size*.76))
                shadow=self.named_sprite(art_name+'_shadow' if art_name else None,(shadow_size,shadow_size),muted=not unlocked)
                if shadow:self.images.append(shadow);c.create_image(x,y,image=shadow,tags=tags)
                photo=self.local_photo(path,(glyphsize,glyphsize))
                inner_size=max(5,int(glyphsize*.659))
                inner_photo=self.local_photo(inner,(inner_size,inner_size))
            elif style and socket:
                # The official socket and lock are complete sprites.
                if not shell:photo=self.named_sprite('ui_999_ico_plus' if unlocked else 'ui_999_ico_lock',(max(8,int(size*.6)),max(8,int(size*.6))))
            if photo:
                self.images.append(photo);c.create_image(x,y,image=photo,tags=tags)
                if inner_photo:self.images.append(inner_photo);c.create_image(x,y-glyphsize*.05,image=inner_photo,tags=tags)
            elif (style and not (socket and shell)) or equipped or (not style and z>=28):
                label='◆' if equipped else ('+' if unlocked else '▣') if socket else glyph(effect,n) if style else n.split('-')[-1]
                c.create_text(x,y,text=label,fill='#ffffff' if style or equipped else BG if unlocked else FG,font=('Segoe UI',max(6,int(r*.9)),'bold'),tags=tags)
            if style and not socket:
                star_size=max(5,int(size*.25))
                star=self.named_sprite('ui_710_img_star',(star_size,star_size),muted=not unlocked)
                if star:
                    self.images.append(star)
                    for i in range(max(1,grade)):
                        c.create_image(x+(i-(max(1,grade)-1)/2)*star_size,y+r*.82,image=star,tags=tags)
                elif grade>=2:c.create_text(x,y+r*.70,text='•'*grade,fill='#fff5d5',font=('Segoe UI',max(4,int(r*.55))),tags=tags)
        c.create_text(width/2,14,text='Drag to move · wheel to zoom · click a node to inspect',fill='#475d79' if style else '#8295b0',font=('Segoe UI',9))
if __name__=='__main__':
    root=tk.Tk();app=Viewer(root);root.protocol('WM_DELETE_WINDOW',lambda:(app.sync_stop.set(),app.art_pool.shutdown(wait=False,cancel_futures=True),root.destroy()));root.mainloop()
