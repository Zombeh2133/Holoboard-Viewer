"""Windows GUI for Hoshidori node import, reset and single-connector experiments."""
import sys,threading,queue
from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from board_import import load_profiles,plan,live_state,confirm_single,rpc_request,verify_change,RPC_METHODS
from board_metadata import Metadata,COLORS
from board_connectors import (CONNECT_METHOD, PURCHASE_METHOD, connector_plan, connector_rpc_request,
                              apply_connector_once, socket_purchase_rpc_request, apply_socket_purchase,
                              active_connector_batch_plan, apply_active_connectors,
                              connector_transfer_plan, apply_connector_transfers, connector_eligible_card)
from board_batch import apply_nodes,node_changes,reset_plan,reset_all_nodes,manual_actions,green_cube_budget,GREEN_CUBE_ID
from app_update import VERSION,check as check_app_update,install as install_app_update
from board_checks import decode_balances,checked_plan,preflight,costs,level_for
from board_paths import suggest_bridges,suggest_required_socket_unlocks,describe_path_gap,blocked_report
from metadata_refresh import load_cached,refresh

ROOT=Path(__file__).resolve().parent
UPSTREAM=ROOT/'vendor'/'holodori-profile-export'
WRITE_METHODS=set(RPC_METHODS.values())

def with_account(region,operation,*,connector_only=False,socket_purchase_only=False):
    if connector_only and socket_purchase_only:raise ValueError('Choose exactly one connector operation mode')
    if not getattr(sys,'frozen',False):
        if not UPSTREAM.is_dir():raise RuntimeError('Run Setup.bat first.')
        if str(UPSTREAM) not in sys.path:sys.path.insert(0,str(UPSTREAM))
    from holodori_profile_export.client import GameClient
    from holodori_profile_export.sources.steam import read_credential
    from holodori_profile_export import proto,profile,schema
    allowed_writes=({PURCHASE_METHOD} if socket_purchase_only else
                    {CONNECT_METHOD} if connector_only else WRITE_METHODS)
    class LimitedClient(GameClient):
        def call(self,method,body=b'',token=None):
            if method not in ({'rpc.api.Auth/Login','rpc.api.Master/Get','rpc.api.User/Get'}|allowed_writes):raise RuntimeError('RPC not allowed')
            return super().call(method,body,token)
    with LimitedClient(region) as client:
        token=client.auth_login(read_credential())
        if not token:raise RuntimeError('No authenticated session')
        def read():
            raw=client.user_get(token)
            data=profile.build(raw)['payload']['userData']
            data.update(decode_balances(raw,proto,schema))
            data['masterVersion']=client.master_version
            return data
        def modify(change):
            method,body=(socket_purchase_rpc_request(change,proto) if socket_purchase_only else
                         connector_rpc_request(change,proto) if connector_only else rpc_request(change,proto))
            return client.call(method,body,token)
        return operation(read,modify)

class App:
    def __init__(self,root):
        self.root=root;root.title('Holoboard Viewer v'+VERSION);root.geometry('1370x790');root.minsize(1000,620)
        self.profiles=[];self.changes=[];self.validated=None;self.busy=False;self.q=queue.Queue();self.meta=Metadata(load_cached(Metadata().data));self.boards={};self.snapshot=None;self.compare_profile=None;self.cancel_batch=threading.Event();self.batch_running=False
        top=ttk.Frame(root,padding=10);top.pack(fill='x')
        self.region=tk.StringVar(value='us')
        ttk.Label(top,text='Server:').pack(side='left')
        self.reg=ttk.Combobox(top,textvariable=self.region,values=['us','as','jp'],state='readonly',width=5);self.reg.pack(side='left',padx=5);self.reg.bind('<<ComboboxSelected>>',lambda _:self.invalidate())
        self.open=ttk.Button(top,text='Open Hoshidori JSON',command=self.load);self.open.pack(side='left',padx=5)
        self.selection=ttk.Combobox(top,state='readonly',width=40);self.selection.pack(side='left',padx=5);self.selection.bind('<<ComboboxSelected>>',lambda _:self.invalidate())
        self.validate=ttk.Button(top,text='Compare with game',command=self.compare,state='disabled');self.validate.pack(side='left',padx=5)
        self.apply=ttk.Button(top,text='Apply ONE selected change',command=self.write,state='disabled');self.apply.pack(side='left',padx=5)
        self.refresh_button=ttk.Button(top,text='Refresh metadata',command=self.refresh_metadata);self.refresh_button.pack(side='left',padx=5)
        actions=ttk.Frame(root,padding=(10,0));actions.pack(fill='x')
        self.reset_all=ttk.Button(actions,text='Reset all nodes',command=self.reset_boards,state='disabled')
        self.reset_all.pack(side='left',padx=5)
        self.apply_all=ttk.Button(actions,text='Apply all nodes',command=self.write_all,state='disabled');self.apply_all.pack(side='left',padx=5)
        ttk.Label(actions,text='Nodes / RPC:').pack(side='left',padx=(8,2))
        self.batch_size=tk.StringVar(value='10')
        self.batch_combo=ttk.Combobox(actions,textvariable=self.batch_size,values=['1','5','10','20'],state='readonly',width=3)
        self.batch_combo.pack(side='left',padx=(0,5))
        self.cancel_button=ttk.Button(actions,text='Stop batch',command=self.stop_batch,state='disabled');self.cancel_button.pack(side='left',padx=5)
        self.server_check=tk.BooleanVar(value=False)
        self.server_check_button=ttk.Checkbutton(actions,text='Let game validate uncertain paths',variable=self.server_check,command=self.change_path_mode)
        self.server_check_button.pack(side='left',padx=5)
        self.bridge_mode=tk.BooleanVar(value=False)
        self.bridge_button=ttk.Checkbutton(actions,text='Add missing path nodes',variable=self.bridge_mode,command=self.buttons)
        self.bridge_button.pack(side='left',padx=5)
        route_actions=ttk.Frame(root,padding=(10,0));route_actions.pack(fill='x')
        self.auto_routes=tk.BooleanVar(value=False)
        self.auto_routes_button=ttk.Checkbutton(
            route_actions,text='Prioritize connected route batches (experimental)',
            variable=self.auto_routes,command=self.change_auto_route)
        self.auto_routes_button.pack(side='left',padx=5)
        ttk.Label(route_actions,text='Send full connected node lists; no isolated distant-node requests.',
                  wraplength=850).pack(side='left',padx=8)
        self.update_button=ttk.Button(actions,text='Check for updates',command=self.check_updates);self.update_button.pack(side='right',padx=5)
        ttk.Label(actions,text='v'+VERSION).pack(side='right',padx=5)
        root.protocol('WM_DELETE_WINDOW',self.on_close)
        self.status=tk.StringVar(value='Open a holodori-node-profiles v1 JSON file. No artwork or asset downloads.')
        ttk.Label(root,textvariable=self.status,wraplength=1050,padding=10).pack(fill='x')
        self.tabs=ttk.Notebook(root);self.tabs.pack(fill='both',expand=True,padx=8,pady=4)
        changes_tab=ttk.Frame(self.tabs);self.tabs.add(changes_tab,text='Proposed changes')
        self.manual_tab=ttk.Frame(self.tabs);self.tabs.add(self.manual_tab,text='Manual actions')
        self.connector_tab=ttk.Frame(self.tabs);self.tabs.add(self.connector_tab,text='Connectors (experimental)')
        materials_tab=ttk.Frame(self.tabs);self.tabs.add(materials_tab,text='Materials')
        self.log_tab=ttk.Frame(self.tabs);self.tabs.add(self.log_tab,text='Activity log')
        columns=('character','node','effect','operation','before','after','status')
        table_frame=ttk.Frame(changes_tab);table_frame.pack(fill='both',expand=True,padx=10,pady=5)
        table_frame.rowconfigure(0,weight=1);table_frame.columnconfigure(0,weight=1)
        self.table=ttk.Treeview(table_frame,columns=columns,show='headings',selectmode='browse',height=9)
        for k,w in zip(columns,(150,65,260,85,220,220,240)):
            self.table.heading(k,text=k.title());self.table.column(k,width=w,anchor='w',minwidth=55)
        self.table.grid(row=0,column=0,sticky='nsew')
        sy=ttk.Scrollbar(table_frame,orient='vertical',command=self.table.yview);sy.grid(row=0,column=1,sticky='ns')
        sx=ttk.Scrollbar(table_frame,orient='horizontal',command=self.table.xview);sx.grid(row=1,column=0,sticky='ew')
        self.table.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
        self.table.bind('<<TreeviewSelect>>',self.on_select)
        self.copy_report_button=ttk.Button(changes_tab,text='Copy blocked node report',command=self.copy_blocked_report,state='disabled')
        self.copy_report_button.pack(anchor='e',padx=12,pady=2)
        preview=ttk.LabelFrame(changes_tab,text='Selected node — location reference',padding=8);preview.pack(fill='x',padx=10,pady=5)
        self.canvas=tk.Canvas(preview,width=490,height=300,bg='#172235',highlightthickness=0);self.canvas.pack(side='left',padx=(0,12))
        self.canvas.bind('<Configure>',lambda _:self.render_preview())
        detail=ttk.Frame(preview);detail.pack(side='left',fill='both',expand=True)
        self.detail_text=tk.StringVar(value='Select a change to see its member, effect and location.')
        ttk.Label(detail,textvariable=self.detail_text,wraplength=730,justify='left').pack(anchor='nw',fill='x',pady=6)
        self.focus=tk.BooleanVar(value=False)
        ttk.Checkbutton(detail,text='Zoom into selected node',variable=self.focus,command=self.render_preview).pack(anchor='w',pady=5)
        ttk.Label(detail,text='Filled = unlocked now | hollow = locked | gold ring = selected\nSquare = connector socket; diagram uses actual grid coordinates, not game artwork.',wraplength=650).pack(anchor='w',pady=5)
        self.manual_rows=()
        self.build_manual_tab(self.manual_tab)
        self.build_connector_tab(self.connector_tab)
        self.build_materials(materials_tab)
        self.build_log(self.log_tab)
        ttk.Label(root,text='Node batches do not equip cards. Use Connectors for S-001–S-004 placements; locked socket activation is experimental. Every write is verified.',padding=8).pack(fill='x')
        root.after(100,self.poll)
        root.after(250,self.refresh_metadata)
        if getattr(sys,'frozen',False):root.after(700,self.startup_update_check)
    def build_connector_tab(self,parent):
        self.connector_rows=[]
        toolbar=ttk.Frame(parent,padding=(12,8));toolbar.pack(fill='x')
        self.connector_status=tk.StringVar(value='Compare with game to read connector assignments.')
        ttk.Label(toolbar,textvariable=self.connector_status).pack(side='left')
        self.apply_connector_button=ttk.Button(toolbar,text='Apply selected connector',
            command=self.write_connector,state='disabled')
        self.apply_connector_button.pack(side='right',padx=4)
        self.apply_connectors_button=ttk.Button(toolbar,text='Apply all active connectors',
            command=self.write_active_connectors,state='disabled')
        self.apply_connectors_button.pack(side='right',padx=4)
        self.purchase_socket_button=ttk.Button(toolbar,text='Purchase selected socket (test)',
            command=self.purchase_socket,state='disabled')
        self.purchase_socket_button.pack(side='right',padx=4)
        self.transfer_plan=None
        frame=ttk.Frame(parent,padding=(10,0,10,10));frame.pack(fill='both',expand=True)
        frame.columnconfigure(0,weight=1);frame.rowconfigure(0,weight=1)
        columns=('character','socket','state','current','requested','status')
        self.connector_table=ttk.Treeview(frame,columns=columns,show='headings',selectmode='browse')
        for col,width in zip(columns,(200,65,105,240,240,330)):
            self.connector_table.heading(col,text=col.title())
            self.connector_table.column(col,width=width,anchor='w',minwidth=55)
        self.connector_table.grid(row=0,column=0,sticky='nsew')
        sy=ttk.Scrollbar(frame,orient='vertical',command=self.connector_table.yview)
        sx=ttk.Scrollbar(frame,orient='horizontal',command=self.connector_table.xview)
        sy.grid(row=0,column=1,sticky='ns');sx.grid(row=1,column=0,sticky='ew')
        self.connector_table.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
        self.connector_table.bind('<<TreeviewSelect>>',lambda _:self.buttons())
        ttk.Label(parent,padding=(12,0,12,8),wraplength=1050,
            text='All sockets S-001–S-004 are supported for explicit JSON card assignments. '
                 'Apply all active connectors automatically orders replacements, one verified RPC at a time. '
                 'Locked sockets: use Purchase selected socket (test) first. If verified, apply the card separately. '
                 'Apply all can clear an unrequested source socket to transfer its card, or use a temporary unused card for cycles. All removals are confirmed.').pack(anchor='w')
    def selected_connector(self):
        sel=self.connector_table.selection()
        if not sel:return None
        i=int(sel[0])
        return self.connector_rows[i] if 0<=i<len(self.connector_rows) else None
    def render_connectors(self):
        self.connector_rows=[];self.transfer_plan=None
        self.connector_table.delete(*self.connector_table.get_children())
        if self.snapshot is None or self.compare_profile is None:
            self.connector_status.set('Compare with game to read connector assignments.')
            return
        self.connector_rows=connector_plan(self.compare_profile,self.snapshot,self.meta,self.region.get())
        self.transfer_plan=connector_transfer_plan(self.compare_profile,self.snapshot,self.meta,self.region.get())
        blocked={(c.character,c.socket):reason for c,reason in self.transfer_plan.blocked}
        for i,c in enumerate(self.connector_rows):
            self.connector_table.insert('', 'end',iid=str(i),values=(
                self.meta.name(c.character),c.socket,
                'Locked' if c.locked else ('Occupied' if c.before else 'Active / empty'),
                self.meta.card_name(c.before) if c.before else 'Empty',
                self.meta.card_name(c.after),
                c.issue or ('Ready — purchase test only' if c.locked else (blocked.get((c.character,c.socket)) or ('Ready — replace current card' if c.before else 'Ready — equip card')))))
        self.connector_status.set(f'{len(self.connector_rows)} requested · {self.transfer_plan.total} planned · {len(self.transfer_plan.blocked)} blocked')
        first=next((i for i,c in enumerate(self.connector_rows) if c.ready),None)
        if first is not None:
            self.connector_table.selection_set(str(first));self.connector_table.focus(str(first))
    def write_connector(self):
        if self.busy or self.validated is None or self.snapshot is None:return
        change=self.selected_connector()
        if change is None or not change.ready or change.locked:return
        profile,region,uid=self.validated
        snapshot,meta=self.snapshot,self.meta
        current=meta.card_name(change.before) if change.before else 'Empty'
        requested=meta.card_name(change.after)
        lines=[
            f'Account {uid} ({region.upper()})',
            f'{meta.name(change.character)} ({change.character}) / {change.socket}',
            f'Current: {current}' + (f' ({change.before})' if change.before else ''),
            f'Requested: {requested} ({change.after})',
            '',
            'Active socket: this tests card placement/replacement only.',
        ]
        lines.extend(('', 'Send exactly ONE ConnectNode RPC? No other nodes or cards are approved. '
            'The game may reject it or have unverified side effects. Live board and balances will be checked. '
            'No retry or rollback. Close the game before continuing. Unofficial access may violate game rules.'))
        if not messagebox.askyesno('Confirm experimental connector placement','\n'.join(lines)):return
        self.validated=None
        self.note(f'ConnectNode test: {meta.name(change.character)} / {change.socket} → {change.after} (active)')
        self.status.set('Rechecking account and testing one connector placement…')
        def job():
            def op(read,modify):
                return apply_connector_once(profile,snapshot,meta,region,uid,change,read,modify)
            return ('connector',profile,region,with_account(region,op,connector_only=True))
        self.task(job)
    def purchase_socket(self):
        if self.busy or self.validated is None or self.snapshot is None:return
        change=self.selected_connector()
        if change is None or not change.ready or not change.locked:return
        profile,region,uid=self.validated
        snapshot,meta=self.snapshot,self.meta
        lines=[
            f'Account {uid} ({region.upper()})',
            f'{meta.name(change.character)} ({change.character}) / {change.socket}',
            'Locked → Active / empty',
            'Known socket purchase cost:',
        ]
        lines.extend(f'{name}: need {needed} / own {owned}' for name,needed,owned in costs(meta,change.character,change.socket,snapshot))
        lines.extend(('', 'Send exactly ONE ReleaseNode RPC for this socket only? '
            'No card will be placed. An earlier socket-only request was rejected; this is a controlled test. '
            'The game may reject it or have unverified side effects. No retries or rollback. '
            'If the socket is verified active, apply the requested card in a separate confirmation. '
            'Close the game before continuing. Unofficial access may violate game rules.'))
        if not messagebox.askyesno('Confirm experimental socket purchase','\n'.join(lines)):return
        self.validated=None
        self.note(f'ReleaseNode socket purchase test: {meta.name(change.character)} / {change.socket} (locked → active / empty)')
        self.status.set('Rechecking account and testing one socket purchase…')
        def job():
            def op(read,modify):
                return apply_socket_purchase(profile,snapshot,meta,region,uid,change,read,modify)
            return ('socket-purchase',profile,region,change,with_account(region,op,socket_purchase_only=True))
        self.task(job)
    def write_active_connectors(self):
        if self.busy or self.validated is None or self.snapshot is None or self.transfer_plan is None:return
        approved=self.transfer_plan
        profile,region,uid=self.validated
        snapshot,meta=self.snapshot,self.meta
        for c,reason in approved.blocked:
            self.note(f'Transfer blocked: {meta.name(c.character)} / {c.socket}: {reason}')
        if not approved.steps:
            self.tabs.select(self.log_tab)
            messagebox.showinfo('No eligible transfers','No complete transfer sequence can be planned. See Activity log for blocked assignments.')
            return
        temporary=[step.change for step in approved.steps if step.temporary]
        detachments=[step.change for step in approved.steps if step.detach]
        # Record the exact entire plan before confirmation, including the spare
        # card and its final replacement; only reviewed sockets may change.
        for step in approved.steps:
            c=step.change
            self.note(f"Transfer plan ({step.kind}): {meta.name(c.character)} / {c.socket}: {c.before or 'empty'} → {c.after or 'empty'}")
        self.tabs.select(self.log_tab)
        preview=[f"{meta.name(c.character)} / {c.socket}: {meta.card_name(c.before) if c.before else 'Empty'} → {meta.card_name(c.after)} ({c.after})" for c in temporary]
        removal_preview=[f"{meta.name(c.character)} / {c.socket}: remove {meta.card_name(c.before)} ({c.before})" for c in detachments]
        removal_text=('\n\nSource cards to remove (sockets remain unlocked if verified):\n'+'\n'.join(removal_preview)) if detachments else ''
        if not messagebox.askyesno('Confirm all active connector placements',
            f'Account {uid} ({region.upper()})\n'
            f'{approved.total} final assignments, {len(temporary)} temporary placements, '
            f'{len(approved.blocked)} blocked.\n\n'
            'Temporary card placements (then replaced by the intended cards):\n'
            +('\n'.join(preview) if preview else 'None')+removal_text+
            '\n\nNo resets or purchases. Any source removal is an experimental empty-card ConnectNode and must verify the socket stays unlocked. '
            'If stopped or rejected, a temporary card may remain or a source may be empty. See Activity log and Compare again. '
            'No automatic retry or rollback. Close the game first. Unofficial access may violate game rules.'):
            return
        self.validated=None;self.cancel_batch.clear();self.batch_running=True
        self.status.set('Rechecking account before approved transfer sequence…')
        def job():
            def op(read,modify):
                return apply_connector_transfers(profile,snapshot,meta,region,uid,approved,read,modify,
                    self.cancel_batch.is_set,lambda msg:self.q.put(('progress',msg)))
            return ('connector-batch',profile,region,with_account(region,op,connector_only=True))
        self.task(job)
    def build_manual_tab(self,parent):
        controls=ttk.Frame(parent,padding=(12,8));controls.pack(fill='x')
        self.manual_title=tk.StringVar(
            value='No manual actions. Compare with game to analyze your preset.')
        ttk.Label(controls,textvariable=self.manual_title).pack(side='left')
        self.save_manual_button=ttk.Button(
            controls,text='Save manual list...',command=self.save_manual_list,
            state='disabled')
        self.save_manual_button.pack(side='right',padx=4)
        self.copy_manual_button=ttk.Button(
            controls,text='Copy full manual list',command=self.copy_manual_list,
            state='disabled')
        self.copy_manual_button.pack(side='right',padx=4)
        frame=ttk.Frame(parent,padding=(10,0,10,10))
        frame.pack(fill='both',expand=True)
        frame.columnconfigure(0,weight=1);frame.rowconfigure(0,weight=1)
        cols=('character','node','operation','reason')
        self.manual_table=ttk.Treeview(
            frame,columns=cols,show='headings',height=17)
        for k,width in zip(cols,(240,90,115,750)):
            self.manual_table.heading(k,text=k.title())
            self.manual_table.column(k,width=width,anchor='w',minwidth=65)
        self.manual_table.grid(row=0,column=0,sticky='nsew')
        sy=ttk.Scrollbar(frame,orient='vertical',command=self.manual_table.yview)
        sx=ttk.Scrollbar(frame,orient='horizontal',command=self.manual_table.xview)
        sy.grid(row=0,column=1,sticky='ns')
        sx.grid(row=1,column=0,sticky='ew')
        self.manual_table.configure(yscrollcommand=sy.set,xscrollcommand=sx.set)
        ttk.Label(
            parent,
            text='All blocked, unsupported, deferred and missing prerequisite '
                 'nodes appear here. No node is omitted from the full list. '
                 'After manual changes, use Compare with game.',
            padding=(12,0,12,8),wraplength=1050
        ).pack(anchor='w')
    def manual_list_text(self):
        if not self.manual_rows:
            return 'No manual nodes or missing connector prerequisites.\n'
        lines=[
            f'Holoboard Viewer v{VERSION} — {len(self.manual_rows)} manual actions',
            'Buy/unlock or reset the listed nodes in game as appropriate, '
            'then Compare with game before applying the remaining preset.',
            '',
        ]
        lines.extend(
            f'{self.meta.name(row.character)} ({row.character}) / '
            f'{row.node} — {row.operation}: {row.reason}'
            for row in self.manual_rows
        )
        return '\n'.join(lines)+'\n'
    def set_manual_actions(self,rows):
        self.manual_rows=tuple(rows)
        self.manual_table.delete(*self.manual_table.get_children())
        for i,row in enumerate(self.manual_rows):
            self.manual_table.insert('', 'end',iid=str(i),values=(
                f'{self.meta.name(row.character)} ({row.character})',
                row.node,row.operation,row.reason,
            ))
        self.manual_title.set(
            f'{len(self.manual_rows)} node(s) / prerequisite(s) need manual '
            'attention' if self.manual_rows else
            'No blocked nodes or missing connector prerequisites.')
        state='normal' if self.manual_rows else 'disabled'
        self.copy_manual_button.configure(state=state)
        self.save_manual_button.configure(state=state)
    def copy_manual_list(self):
        if not self.manual_rows:return
        self.root.clipboard_clear()
        self.root.clipboard_append(self.manual_list_text())
        self.note(f'Copied all {len(self.manual_rows)} manual actions.')
    def save_manual_list(self):
        if not self.manual_rows:return
        dest=filedialog.asksaveasfilename(
            title='Save complete manual node list',
            defaultextension='.txt',
            initialfile='Holoboard-Manual-Actions.txt',
            filetypes=[('Text files','*.txt'),('All files','*.*')],
        )
        if not dest:return
        try:
            Path(dest).write_text(self.manual_list_text(),encoding='utf-8')
        except OSError as exc:
            messagebox.showerror('Save manual list',str(exc))
            return
        self.note(f'Saved {len(self.manual_rows)} manual actions.')
    def build_log(self,parent):
        toolbar=ttk.Frame(parent,padding=(12,8));toolbar.pack(fill='x')
        ttk.Label(toolbar,text='Activity log — imports, progress, skipped nodes and errors').pack(side='left')
        ttk.Button(toolbar,text='Copy log',command=self.copy_log).pack(side='right',padx=(5,0))
        ttk.Button(toolbar,text='Clear log',command=self.clear_log).pack(side='right',padx=(5,0))
        frame=ttk.Frame(parent,padding=(10,0,10,10));frame.pack(fill='both',expand=True)
        self.log=tk.Text(frame,state='disabled',wrap='word',font=('Consolas',10),padx=10,pady=8)
        self.log.pack(side='left',fill='both',expand=True)
        scroll=ttk.Scrollbar(frame,orient='vertical',command=self.log.yview)
        scroll.pack(side='right',fill='y')
        self.log.configure(yscrollcommand=scroll.set)
    def copy_log(self):
        content=self.log.get('1.0','end-1c')
        if not content:return
        self.root.clipboard_clear();self.root.clipboard_append(content)
    def clear_log(self):
        self.log.configure(state='normal')
        self.log.delete('1.0','end')
        self.log.configure(state='disabled')
    def blocked_connector_map(self,changes):
        """Find locked connector requirements whether present in JSON or not."""
        missing={}
        for change in changes:
            if change.kind!='release' or change.ready:
                continue
            issue=change.issue or ''
            socket=None
            if issue.startswith('Unlock requires connector socket '):
                socket=issue.split('socket ',1)[1].split(' ',1)[0]
            elif change.socket in ('S-002','S-003','S-004') and 'in-game action' in issue:
                socket=change.socket
            if socket in ('S-002','S-003','S-004'):
                missing.setdefault(change.character,set()).add(socket)
        return {cid:tuple(sorted(nodes)) for cid,nodes in missing.items()}
    def manual_connector_message(self, missing):
        """One actionable message, grouped by Holomem and exact socket ID."""
        if not missing:return ''
        lines=[]
        for cid,nodes in sorted(missing.items()):
            lines.append(f'{self.meta.name(cid)} ({cid}): '+', '.join(sorted(nodes)))
        shown='\n'.join(lines[:12])
        if len(lines)>12:shown+=f'\n... and {len(lines)-12} more members'
        return ('Node batches cannot activate these locked sockets:\n'+shown+
                '\nIf the JSON specifies a card, try Purchase selected socket (test) on the Connectors tab. '
                'Otherwise activate the socket MANUALLY in game. '
                'Then select Compare with game and Apply All Nodes again.')
    def build_materials(self,parent):
        self.material_summary=tk.StringVar(value='Compare with the game to read actual balances.')
        ttk.Label(parent,textvariable=self.material_summary,padding=8).pack(fill='x')
        ttk.Label(parent,text='Total unlock costs for this preset. Resets are not counted as refunds. Board points are per Holomem.',padding=5).pack(fill='x')
        frame=ttk.Frame(parent);frame.pack(fill='both',expand=True)
        self.material_table=ttk.Treeview(frame,columns=('resource','needed','owned','remaining'),show='headings')
        for col,w in zip(('resource','needed','owned','remaining'),(350,110,110,110)):
            self.material_table.heading(col,text=col.title());self.material_table.column(col,width=w)
        self.material_table.pack(side='left',fill='both',expand=True)
        sy=ttk.Scrollbar(frame,orient='vertical',command=self.material_table.yview);sy.pack(side='right',fill='y');self.material_table.configure(yscrollcommand=sy.set)
        self.material_table.tag_configure('short',foreground='#c43e49')
    def render_materials(self):
        self.material_table.delete(*self.material_table.get_children())
        if self.snapshot is None:
            self.material_summary.set('Compare with the game to read actual balances.');return
        totals={};unknown=0
        for c in self.changes:
            if c.kind!='release':continue
            if self.meta.node(c.character,c.socket) is None:unknown+=1;continue
            for name,needed,owned in costs(self.meta,c.character,c.socket,self.snapshot):
                key=self.meta.name(c.character)+' — Board points' if name=='Board points' else name
                old=totals.get(key,(0,owned));totals[key]=(old[0]+needed,owned)
        for name,(needed,owned) in sorted(totals.items()):
            self.material_table.insert('','end',values=(name,needed,'Unknown' if owned is None else owned,'Unknown' if owned is None else owned-needed),tags=('short' if owned is not None and owned<needed else '',))
        self.material_summary.set(f'Player level: {level_for(self.meta,self.snapshot) or "Unknown"} | {len(totals)} required resources | {unknown} nodes with unknown cost')
    def refresh_metadata(self):
        if self.busy:return
        current=self.meta.data
        expected=self.snapshot.get('masterVersion') if self.snapshot else None
        def job():
            try:data,msg=refresh(current,expected)
            except Exception as e:return ('metadata',current,'Metadata unchanged: '+str(e))
            return ('metadata',data,msg)
        self.task(job)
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
            cv.create_text(cv.winfo_width()/2,cv.winfo_height()/2,text='Select a node',fill='#aab9ce');return
        cid,nid=change.character,change.socket
        name=self.meta.name(cid)
        label={'release':'Unlock','reset':'Reset'}[change.kind]
        details=f'{name} ({cid}) — {nid} — {label}\n'+self.meta.details(cid,nid)
        if change.kind=='release' and self.snapshot is not None:
            for name,needed,owned in costs(self.meta,cid,nid,self.snapshot):
                details+=f'\n{name}: need {needed} / own {owned if owned is not None else "Unknown"}'
        if change.issue:
            details+='\nBlocked: '+change.issue
        if nid.startswith('S-') and nid!='S-001':
            details+='\nNode operations never place cards. For an explicit JSON assignment, try the separate socket purchase on the Connectors tab; otherwise activate manually in game.'
        if self.snapshot is not None and self.compare_profile is not None and change.kind=='release':
            local,_,_=checked_plan(self.compare_profile,self.snapshot,self.meta,self.region.get())
            if any(row.character==cid and row.socket==nid and row.issue=='Unlock requires a connected neighboring node' for row in local):
                details+='\nLocal grid hint: '+describe_path_gap(self.compare_profile,self.snapshot,self.meta,cid,nid)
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
        self.refresh_button.configure(state='disabled' if self.busy else 'normal')
        self.reg.configure(state='disabled' if self.busy else 'readonly')
        self.selection.configure(state='disabled' if self.busy else 'readonly')
        self.validate.configure(state='normal' if self.profiles and not self.busy else 'disabled')
        change=self.selected_change()
        ok=not self.busy and self.validated is not None and change is not None and change.ready
        self.apply.configure(state='normal' if ok else 'disabled')
        connector=self.selected_connector()
        connector_ok=not self.busy and self.validated is not None and connector is not None and connector.ready
        self.apply_connector_button.configure(state='normal' if connector_ok and not connector.locked else 'disabled')
        self.purchase_socket_button.configure(state='normal' if connector_ok and connector.locked else 'disabled')
        bulk_ok=not self.busy and self.validated is not None and bool(active_connector_batch_plan(self.connector_rows))
        self.apply_connectors_button.configure(state='normal' if bulk_ok else 'disabled')
        all_ok=(not self.busy and self.validated is not None and (
            any(c.ready for c in node_changes(self.changes)) or
            ((self.bridge_mode.get() or self.auto_routes.get())
             and any(c.kind=='release' for c in node_changes(self.changes)))))
        self.apply_all.configure(state='normal' if all_ok else 'disabled')
        self.reset_all.configure(state='normal' if not self.busy and self.validated is not None and self.snapshot is not None else 'disabled')
        self.cancel_button.configure(state='normal' if self.batch_running and not self.cancel_batch.is_set() else 'disabled')
        self.update_button.configure(state='disabled' if self.busy else 'normal')
        self.server_check_button.configure(state='disabled' if self.busy else 'normal')
        self.bridge_button.configure(state='disabled' if self.busy else 'normal')
        self.auto_routes_button.configure(state='disabled' if self.busy else 'normal')
        self.batch_combo.configure(state='disabled' if self.busy else 'readonly')
        self.copy_report_button.configure(state='normal' if self.snapshot is not None and self.compare_profile is not None and not self.busy else 'disabled')
    def copy_blocked_report(self):
        if self.snapshot is None or self.compare_profile is None:return
        strict,_,_=checked_plan(self.compare_profile,self.snapshot,self.meta,self.region.get())
        lines,counts=blocked_report(self.compare_profile,self.snapshot,self.meta,strict)
        if not lines:
            messagebox.showinfo('Blocked node report','No blocked node differences in this comparison.')
            return
        header=f"Holoboard Viewer v{VERSION} — {len(lines)} blocked nodes\n"
        header+=f"Inferred path gaps: {counts['missing_path']}; uncertain paths: {counts['waiting_or_uncertain']}; other blockers: {counts['other']}\n"
        report=header+'\n'.join(lines)
        self.root.clipboard_clear();self.root.clipboard_append(report)
        self.note(f'Copied {len(lines)} blocked node details to clipboard.')
        messagebox.showinfo('Blocked node report',f'Copied {len(lines)} blocked nodes with member IDs, node IDs and possible missing paths.')
    def change_auto_route(self):
        if self.auto_routes.get():
            self.note('Route-batch mode: Apply All groups connected nodes in one ReleaseNode RPC; no unsupported endpoint-only requests.')
        self.buttons()
    def change_path_mode(self):
        if self.server_check.get() and not messagebox.askyesno('Uncertain board paths',
            'Board coordinates are not an authoritative dependency graph. This option lets the game decide uncertain node paths. A reset could affect dependent nodes or materials. Every write is verified; the app stops on a rejection, unexpected change or uncertain result. Nothing is automatically rolled back. Enable this option?'):
            self.server_check.set(False)
        if self.validated is not None and self.snapshot is not None:
            p,r,_=self.validated
            self.show(p,r,self.snapshot)
        self.buttons()
    def invalidate(self):
        self.validated=None;self.changes=[];self.snapshot=None;self.compare_profile=None
        self.set_manual_actions(())
        self.render_materials();self.render_connectors()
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
        self.validated=None;self.snapshot=None;self.compare_profile=None;self.changes=[];self.boards={}
        self.set_manual_actions(())
        self.table.delete(*self.table.get_children());self.render_materials();self.render_connectors();self.render_preview()
        self.status.set('Reading live board state…')
        def job():
            data=with_account(region,lambda read,connect:read())
            meta=self.meta.data;msg=''
            if region!='jp' and data.get('masterVersion')!=meta.get('masterVersion'):
                try:meta,msg=refresh(meta,data.get('masterVersion'))
                except Exception as e:msg='Metadata refresh unavailable: '+str(e)
            return ('compare',profile,region,data,meta,msg)
        self.task(job)
    def show(self,profile,region,data):
        # Preserve already-activated connector sockets needed by the target
        # branch when displaying the diff; they must not appear as resets
        # simply because the uploaded JSON omitted their socket IDs.
        display_profile,missing_sockets_map=suggest_required_socket_unlocks(profile,data,self.meta)
        uid,_,self.boards=live_state(data);self.changes,add,remove=checked_plan(display_profile,data,self.meta,region,server_check=self.server_check.get());self.validated=(profile,region,uid)
        self.changes=[c for c in self.changes if c.before!=c.after]
        self.snapshot=data;self.compare_profile=profile
        self.render_materials();self.render_connectors()
        self.table.delete(*self.table.get_children())
        strict={ (c.kind,c.character,c.socket):c for c in checked_plan(display_profile,data,self.meta,region)[0] }
        for i,c in enumerate(self.changes):
            local=strict.get((c.kind,c.character,c.socket))
            status=c.issue or ('Game validation required — '+local.issue if local and local.issue else 'Ready — server checks apply')
            if c.kind=='release' and local and local.issue=='Unlock requires a connected neighboring node':
                hint=describe_path_gap(profile,data,self.meta,c.character,c.socket)
                status=('Game check: ' if self.server_check.get() and c.ready else '')+hint
            self.table.insert('','end',iid=str(i),values=(self.meta.name(c.character),c.socket,self.meta.effect(c.character,c.socket),{'release':'Unlock','reset':'Reset'}[c.kind],c.before,c.after,status))
        if self.changes:self.table.selection_set('0');self.table.focus('0')
        self.render_preview()
        nodes=sum(c.ready for c in self.changes)
        sockets=sum(c.ready and c.kind=='release' and c.socket.startswith('S-') for c in self.changes)
        blocked_sockets=self.blocked_connector_map(self.changes)
        missing_sockets=sum(len(nodes) for nodes in blocked_sockets.values())
        self.status.set(f"{data.get('userProfile',{}).get('name','')} · {uid} · {region.upper()} | {add} JSON node additions, {remove} removals; {missing_sockets} locked connector socket(s) block node operations")
        if blocked_sockets:
            self.note(self.manual_connector_message(blocked_sockets))
        else:
            self.note('Compared live nodes. No missing mandatory connector socket detected.')
        strict_rows=checked_plan(display_profile,data,self.meta,region)[0]
        self.set_manual_actions(manual_actions(
            display_profile,data,self.meta,strict_rows
        ))
        blockers,totals=blocked_report(display_profile,data,self.meta,strict_rows)
        if totals['missing_path']:
            examples=[line for line in blockers if 'Missing required connector socket' in line]
            if examples:
                self.note('Missing connector prerequisite: '+examples[0])
    def write(self):
        sel=self.table.selection()
        if not sel or not self.validated:return
        change=self.changes[int(sel[0])]
        if not change.ready:return
        profile,region,uid=self.validated
        server_check=self.server_check.get()
        warning={'release':'Unlock this node. The server may consume materials and enforce prerequisites.', 'reset':'Reset this node regardless of occupied connectors. The game may also remove connectors or dependent nodes; refunds are not guaranteed. Connector setup is manual.'}[change.kind]
        if change.kind=='release' and change.socket.startswith('S-'):
            warning+=' This unlocks the connector socket node ONLY. No card is assigned.'
        if server_check and change.kind!='connect':
            warning+=' Unverified local paths will be checked by the game; dependent changes are possible.'
        if not messagebox.askyesno('Confirm live '+change.kind,f'Account {uid} ({region.upper()})\n{self.meta.name(change.character)} ({change.character}) / {change.socket}\n{change.before or "Empty"} → {change.after}\n\n{warning}\n\nSend exactly one experimental game RPC? Unofficial access may violate game rules. No automatic retry.'):return
        self.validated=None;self.status.set('Rechecking account and sending one selected operation…')
        def job():
            def op(read,modify):
                fresh=read();confirm_single(profile,fresh,uid,change)
                checked=preflight(change,self.meta,fresh,region,server_check=server_check)
                if not checked.ready:raise ValueError(checked.issue or 'Change is no longer eligible')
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
    def on_close(self):
        if self.batch_running:
            self.stop_batch()
            messagebox.showinfo('Batch stopping','The current game operation must finish before closing.')
            return
        if self.busy:
            messagebox.showinfo('Operation running','Close the application after the current operation finishes.')
            return
        self.root.destroy()
    def stop_batch(self):
        self.cancel_batch.set()
        self.status.set('Stopping after the current verified RPC…')
        self.buttons()
    def reset_boards(self):
        if self.busy or not self.validated or self.snapshot is None:return
        p,r,uid=self.validated
        snapshot=self.snapshot;meta=self.meta
        groups,blocked=reset_plan(p,snapshot,meta,r)
        _,_,boards=live_state(snapshot)
        occupied=[f'{meta.name(cid)}/{socket}' for cid,(_,cards) in sorted(boards.items())
                  for socket in sorted(cards) if socket!='S-001']
        occupied_note=''
        if occupied:
            preview=', '.join(occupied[:8])
            if len(occupied)>8:preview+=f' (+{len(occupied)-8} more)'
            occupied_note=f'\n{len(occupied)} equipped non-root connector socket(s) are reset targets: {preview}\nResetNode removes both the socket unlock and its equipped card when accepted by the game.\n'
        blockers='\n'.join(meta.name(cid)+': '+reason for cid,reason in blocked.items())
        if not groups:
            messagebox.showinfo('Reset all nodes',blockers or 'All live boards already have no non-root nodes or equipped non-root sockets to reset.')
            return
        total=sum(len(g.nodes) for g in groups)
        scope='\n'.join(f'{meta.name(g.character)}: {len(g.nodes)} nodes' for g in groups[:10])
        if len(groups)>10:scope+=f'\n… and {len(groups)-10} more members'
        if len(blocked)>8:blockers='\n'.join(blockers.splitlines()[:8])+f'\n… and {len(blocked)-8} more; full details in the log'
        if not messagebox.askyesno('Confirm reset all nodes',
            f'Account {uid} ({r.upper()})\nReset ALL {total} unlocked non-root nodes / occupied sockets on {len(groups)} boards across the ENTIRE ACCOUNT, including members outside the JSON and nodes you intend to unlock again?\n\n{scope}\n\n'
            'ResetNode resets targeted socket nodes AND detaches their equipped connector cards. Occupied sockets are targeted even when absent from released node IDs. The central S-001 socket/card are preserved. No ConnectNode writes are sent. Server rejection or unexpected results stop the batch.\n'
            + occupied_note
            + ('\nBoards blocked by metadata/region:\n'+blockers+'\n' if blockers else '')
            + '\nRefunds and reset behavior are not guaranteed. Each board is verified; the app stops on unexpected results. No automatic rollback or retry. This does not apply the JSON afterwards.\n\nProceed with the reset?'):
            return
        for g in groups:self.note(f'Reset target: {meta.name(g.character)} — {len(g.nodes)} nodes')
        for cid,reason in blocked.items():self.note(f'Reset skip: {meta.name(cid)} — {reason}')
        self.validated=None;self.cancel_batch.clear();self.batch_running=True
        self.status.set('Rechecking account before resetting nodes…')
        def job():
            def op(read,modify):
                return reset_all_nodes(p,snapshot,meta,r,uid,groups,read,modify,
                    self.cancel_batch.is_set,
                    lambda done,total,g:self.q.put(('progress',f'{done}/{total} nodes verified — resetting {meta.name(g.character)}')))
            return ('batch',p,r,with_account(r,op))
        self.task(job)
    def write_all(self):
        if self.busy or not self.validated or self.snapshot is None:return
        original,region,uid=self.validated
        snapshot=self.snapshot;meta=self.meta
        server_check=self.server_check.get()
        batch_size=int(self.batch_size.get())
        auto_routes=self.auto_routes.get()
        # Direct ReleaseNode for an empty S-004 returned INVALID_ARGUMENT.
        # Report mandatory sockets but never silently add them as write targets.
        profile,auto_sockets=suggest_required_socket_unlocks(original,snapshot,meta)
        extra={}
        unresolved={}
        if self.bridge_mode.get():
            profile,extra,unresolved=suggest_bridges(profile,snapshot,meta)
        # Apply All intentionally uses strict local connectivity even if the
        # user enabled server validation for experimental single-node writes.
        approved=node_changes(checked_plan(profile,snapshot,meta,region,
                                        server_check=False)[0])
        manual_sockets=self.blocked_connector_map(approved)
        if not any(c.ready for c in approved):
            rows=manual_actions(profile,snapshot,meta,approved)
            self.set_manual_actions(rows)
            self.tabs.select(self.manual_tab)
            self.note(f'No eligible writes; {len(rows)} manual node(s) / prerequisite(s) listed.')
            messagebox.showinfo('Manual action needed',
                f'No supported node operations are currently eligible. '
                f'{len(rows)} manual action(s) are listed in the Manual actions tab. '
                'Complete them in game, then Compare with game.')
            return
        unlocks=sum(c.kind=='release' for c in approved)
        resets=len(approved)-unlocks
        extra_count=sum(len(nodes) for nodes in extra.values())
        budget=green_cube_budget(meta,snapshot,approved)
        green_note=''
        if budget and budget[1]>budget[0]:
            reset_green_ready=sum(
                1 for c in approved if c.kind=='reset' and c.ready
                and any(
                    rid==GREEN_CUBE_ID
                    for rid,_qty in (meta.node(c.character,c.socket) or [None]*4+[[]])[4]
                )
            )
            green_note=(
                f'\nGREEN CUBE SHORTAGE: {budget[0]:,} available vs '
                f'{budget[1]:,} needed for all requested remaining green unlocks '
                f'({budget[1]-budget[0]:,} short).\n'
                f'{reset_green_ready} currently eligible green-node reset(s) '
                'already scheduled by the JSON will be prioritized before '
                'unlocking anything. Only approved reset targets will be touched. '
                'The game may refund fewer cubes than expected or none. '
                'The app checks the live balance after each verified reset '
                'and never assumes refunds.\n'
            )
        auto_socket_count=sum(len(nodes) for nodes in manual_sockets.values())
        socket_note=''
        if auto_socket_count:
            details=[]
            for cid,nodes in sorted(manual_sockets.items()):
                for node in nodes:
                    budget=', '.join(
                        f'{need} {name} (available: {have if have is not None else "unknown"})'
                        for name,need,have in costs(meta,cid,node,snapshot))
                    details.append(f'{meta.name(cid)} ({cid}) / {node}: '+(budget or 'Costs unavailable'))
            preview='\n'.join(details[:12])
            if len(details)>12:preview+=f'\n... and {len(details)-12} more'
            socket_note=(
                f'\nCONNECTOR SOCKETS REQUIRING MANUAL IN-GAME ACTIVATION: {auto_socket_count}\n'
                'These socket nodes are missing from the JSON but required to reach desired branches. '
                'Buy these socket nodes manually in game, without equipping cards, '
                'then Compare with game and Apply All again. The app will not retry '
                'the rejected connector RPC or a distant-node auto-unlock.\n'
                +preview+'\nNo connector cards will be placed.\n')
        additions=''
        if extra_count:
            examples='\n'.join(
                f"{meta.name(cid)}: {', '.join(nodes[:8])}"+(f" (+{len(nodes)-8} more)" if len(nodes)>8 else '')
                for cid,nodes in list(extra.items())[:8])
            additions=(f'\nEXTRA NODES OUTSIDE THE JSON: {extra_count} inferred path nodes will be kept unlocked.\n'
                       f'They may consume additional materials/board points. The inferred grid is NOT authoritative.\n'
                       f'{examples}\n'
                       'These extras are only added to this session plan; your original JSON is NOT modified. Re-comparing the original JSON later may suggest resetting them.\n')
        unresolved_note=''
        if unresolved:
            unresolved_note='\nUnresolved boards (no inferred bridge plan): '+', '.join(
                f'{meta.name(cid)} ({reason})' for cid,reason in list(unresolved.items())[:5])+'\n'
        if not messagebox.askyesno('Confirm all node changes',
            f'Account {uid} ({region.upper()})\n\n{unlocks} unlocks and {resets} resets across the planned nodes.\n'
            +socket_note+green_note+additions+unresolved_note+
            'Only node writes are sent in this batch. Use Connectors separately for card placement; resetting occupied sockets may detach them automatically.\n'
            'Board coordinates are an estimate, and the game can reject an inferred path. Materials may be consumed. Refunds are not guaranteed.\n'
            + ('Let game validate uncertain paths applies to individual node tests only; Apply All still requires locally connected paths.\n' if server_check else '')
            + (('CONNECTED ROUTE BATCHES: Group up to '+str(batch_size)+' already-approved nodes in root-to-target order and send the complete node list in a ReleaseNode request. The game UI may calculate a cheap route, but the RPC is NOT assumed to auto-purchase unlisted nodes. No extra nodes outside this approved plan are purchased deliberately.\n')
               if auto_routes else
               (f'Apply All groups up to {batch_size} locally eligible nodes per ReleaseNode/ResetNode RPC, with safe connectivity ordering.\n'))
            +f'Resets still use up to {batch_size} nodes per ResetNode RPC.\n'
            +'The app stops on unexpected results, and never retries or rolls back an uncertain write.\n\nProceed?'):
            return
        self.validated=None;self.cancel_batch.clear();self.batch_running=True
        self.status.set('Rechecking account before connected route batches…' if auto_routes else
                        f'Rechecking account before node batches (up to {batch_size} nodes/RPC)…')
        def job():
            def op(read,modify):
                result=apply_nodes(profile,snapshot,meta,region,uid,approved,read,modify,
                    self.cancel_batch.is_set,
                    lambda done,total,b:self.q.put(('progress',
                        f'{done}/{total} verified — {b.kind} {meta.name(b.character)} batch of {len(b.nodes)}: '
                        +', '.join(b.nodes[:4])+(' …' if len(b.nodes)>4 else ''))),
                    server_check=server_check,batch_size=batch_size,auto_routes=auto_routes,
                    manual_progress=lambda msg:self.q.put(('progress',msg)))
                if extra_count:
                    result.reason+=f' {extra_count} inferred bridge nodes were in this session plan only; update the original JSON before re-applying.'
                if auto_socket_count and not result.uncertain:
                    _,_,live=live_state(result.data)
                    still_missing={
                        cid:tuple(nid for nid in nodes
                                  if cid in live and
                                  nid not in live[cid][0] and nid not in live[cid][1])
                        for cid,nodes in manual_sockets.items()}
                    still_missing={cid:nodes for cid,nodes in still_missing.items() if nodes}
                    if still_missing:
                        result.reason+='\n\n'+self.manual_connector_message(still_missing)
                return result
            return ('batch',profile,region,with_account(region,op))
        self.task(job)
    def startup_update_check(self):
        if self.busy:self.root.after(1000,self.startup_update_check);return
        self.check_updates(silent=True)
    def check_updates(self,silent=False):
        if self.busy:return
        def job():
            try:return ('update-check',check_app_update(),silent,'')
            except Exception as e:return ('update-check',None,silent,str(e))
        self.task(job)
    def begin_update(self,update):
        self.status.set('Downloading and verifying v'+update['version']+'…')
        def job():
            install_app_update(update)
            return ('update-install',)
        self.task(job)
    def poll(self):
        try:
            while True:
                k,v=self.q.get_nowait()
                if k=='progress':
                    if not self.cancel_batch.is_set():self.status.set(v)
                    self.note(v);continue
                self.busy=False;self.batch_running=False
                if k=='error':
                    self.validated=None;self.status.set('Operation failed or unverified. Compare again.');self.note(v)
                    self.tabs.select(self.log_tab)
                    messagebox.showerror('Operation failed',v)
                elif v[0]=='socket-purchase':
                    _,p,r,change,result=v
                    self.note(result.reason)
                    if result.status=='verified':
                        self.show(p,r,result.data)
                        for i,c in enumerate(self.connector_rows):
                            if (c.character,c.socket)==(change.character,change.socket):
                                self.connector_table.selection_set(str(i));self.connector_table.focus(str(i))
                                self.connector_table.see(str(i))
                                break
                        self.tabs.select(self.connector_tab)
                        messagebox.showinfo('Socket purchase test',result.reason)
                    else:
                        self.invalidate()
                        self.status.set(result.reason)
                        self.tabs.select(self.log_tab)
                        messagebox.showwarning('Socket purchase test stopped',result.reason)
                elif v[0]=='connector':
                    _,p,r,result=v
                    self.note(result.reason)
                    if result.status=='verified':
                        self.show(p,r,result.data)
                        self.tabs.select(self.connector_tab)
                        messagebox.showinfo('Connector test',result.reason)
                    else:
                        self.invalidate()
                        self.status.set(result.reason)
                        self.tabs.select(self.log_tab)
                        messagebox.showwarning('Connector test stopped',result.reason)
                elif v[0]=='connector-batch':
                    _,p,r,result=v
                    summary=f'{result.applied}/{result.total} active connector placements verified. '+result.reason
                    self.note(summary)
                    if result.status in ('verified','cancelled','partial'):
                        self.show(p,r,result.data)
                        self.tabs.select(self.connector_tab)
                        if result.status=='partial':
                            self.validated=None
                            messagebox.showwarning('Connector batch incomplete',summary)
                        else:
                            messagebox.showinfo('Connector batch result',summary)
                    else:
                        self.invalidate()
                        self.status.set(summary)
                        self.tabs.select(self.log_tab)
                        messagebox.showwarning('Connector batch stopped',summary)
                elif v[0]=='batch':
                    _,p,r,result=v
                    if result.uncertain:
                        self.validated=None;self.snapshot=None;self.compare_profile=None;self.changes=[];self.boards={}
                        self.table.delete(*self.table.get_children());self.render_materials();self.render_connectors();self.render_preview()
                        self.status.set(result.reason)
                        self.note(f'{result.applied}/{result.total} verified. '+result.reason)
                        self.tabs.select(self.log_tab)
                        messagebox.showwarning('Batch stopped',f'{result.applied}/{result.total} verified. '+result.reason)
                    else:
                        self.show(result.profile or p,r,result.data)
                        if result.manual_nodes:
                            self.set_manual_actions(result.manual_nodes)
                            self.tabs.select(self.manual_tab)
                        self.note(f'{result.applied}/{result.total} verified. '+result.reason)
                        if result.manual_nodes:
                            self.note(
                                f'MANUAL NODES: {len(result.manual_nodes)} total. '
                                'Open Manual actions to view, copy or save every entry.'
                            )
                        elif result.applied<result.total:
                            self.tabs.select(self.manual_tab)
                        messagebox.showinfo('Batch result',
                            f'{result.applied}/{result.total} verified. '+result.reason)
                elif v[0]=='update-check':
                    _,update,silent,error=v
                    if error:
                        self.note('Application update check unavailable: '+error)
                        if not silent:messagebox.showwarning('Update check unavailable',error)
                    elif update:
                        if getattr(sys,'frozen',False):
                            if messagebox.askyesno('Application update',f"Version {update['version']} is available.\n\n{update['notes']}\n\nDownload, verify and restart now?"):
                                self.begin_update(update)
                        else:messagebox.showinfo('Application update','New version '+update['version']+' is available. Update your source checkout.')
                    elif not silent:messagebox.showinfo('Application update','You are on the latest version.')
                elif v[0]=='update-install':
                    self.root.destroy();return
                elif v[0]=='metadata':
                    _,data,msg=v;self.meta=Metadata(data);self.note(msg)
                    was_validated=self.validated is not None
                    if self.snapshot is not None and self.compare_profile is not None:
                        self.show(self.compare_profile,self.region.get(),self.snapshot)
                        if not was_validated:self.validated=None
                    self.status.set(msg)
                elif v[0]=='compare':
                    _,p,r,data,meta,msg=v;self.meta=Metadata(meta);self.show(p,r,data)
                    if msg:self.note(msg)
                else:
                    _,p,r,data,ok,collateral=v;self.show(p,r,data)
                    self.note('Verified: selected change matches live account.' if ok else 'Not verified: selected change does not match live account.')
                    if not ok:self.validated=None
                    if collateral:
                        self.note('Warning: additional board differences detected: '+', '.join(collateral))
                        self.validated=None;messagebox.showwarning('Additional changes','Unexpected board differences detected. Compare again and inspect in game before continuing.')
                self.buttons()
        except queue.Empty:pass
        self.root.after(100,self.poll)
def gui_smoke_test():
    # Exercise the actual widgets without network access or local credentials.
    import traceback
    root=tk.Tk()
    root.withdraw()
    callback_errors=[]
    root.report_callback_exception=lambda *exc:callback_errors.append(''.join(traceback.format_exception(*exc)))
    try:
        app=App(root)
        assert app.meta.positions('chr-00001')
        assert len(app.tabs.tabs())==5
        assert app.tabs.tab(app.connector_tab,'text')=='Connectors (experimental)'
        assert app.apply_connector_button.instate(('disabled',)), 'Connector button must initially be disabled'
        assert app.apply_connectors_button.instate(('disabled',)), 'Bulk connector button must initially be disabled'
        assert app.purchase_socket_button.instate(('disabled',)), 'Purchase button must initially be disabled'
        cid='chr-00001';card='card-00030-5-uniq-0125-00'
        app.compare_profile={'name':'smoke','characters':{
            cid:{'selectedNodeIds':['S-004'],'connectCards':{'S-004':card}}}}
        app.snapshot={'user':{'publicUserId':'smoke'},'userCardList':[{'cardId':card}],
            'userCharacterSkillTreeList':[{'characterId':cid,
                'releasedSkillTreeNodeGroupIds':['S-004'],
                'connectedSkillTreeNodeGroupIds':[],'connectedSkillTreeNodeCardIds':[]}],
            'masterVersion':app.meta.data['masterVersion'],'materials':{},'boardPoints':{}}
        app.validated=(app.compare_profile,'us','smoke')
        app.render_connectors();app.buttons()
        assert len(app.connector_table.get_children())==1
        assert app.selected_connector().after==card
        assert app.apply_connector_button.instate(('!disabled',)), 'Eligible connector must enable the button'
        assert app.apply_connectors_button.instate(('!disabled',)), 'Eligible active connector must enable bulk button'
        assert app.purchase_socket_button.instate(('disabled',)), 'An active socket cannot be purchased'
        oldcard='card-00012-4-cmmn-0000-00';other='chr-00002'
        app.snapshot['userCardList'].append({'cardId':oldcard})
        app.snapshot['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeGroupIds']=['S-004']
        app.snapshot['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds']=[oldcard]
        app.compare_profile['characters'][other]={'selectedNodeIds':[], 'connectCards':{'S-001':card}}
        app.snapshot['userCharacterSkillTreeList'].append({'characterId':other,
            'releasedSkillTreeNodeGroupIds':[],
            'connectedSkillTreeNodeGroupIds':[], 'connectedSkillTreeNodeCardIds':[]})
        app.render_connectors();app.buttons()
        assert app.selected_connector().before==oldcard
        assert len(active_connector_batch_plan(app.connector_rows))==2
        assert app.apply_connectors_button.instate(('!disabled',)), 'Occupied and repeated-target sockets enable batch'
        # Duplicate final targets cannot both be satisfied by exclusive transfers.
        from unittest.mock import patch
        assert app.transfer_plan.total==0 and len(app.transfer_plan.blocked)==2
        with patch.object(messagebox,'showinfo') as info, patch.object(app,'task') as task:
            app.apply_connectors_button.invoke()
            info.assert_called_once()
            task.assert_not_called()
        # Both cards are occupied. A third owned, unused card breaks the cycle.
        app.compare_profile['characters'][other]['connectCards']['S-001']=oldcard
        app.snapshot['userCharacterSkillTreeList'][1]['connectedSkillTreeNodeGroupIds']=['S-001']
        app.snapshot['userCharacterSkillTreeList'][1]['connectedSkillTreeNodeCardIds']=[card]
        spare=next(c for c in app.meta.data['cards'] if c not in (card,oldcard) and connector_eligible_card(app.meta,c))
        app.snapshot['userCardList'].append({'cardId':'card-00001-3-nrml-0000-00'})
        app.snapshot['userCardList'].append({'cardId':spare})
        app.render_connectors();app.buttons()
        assert app.transfer_plan.total==2 and len(app.transfer_plan.steps)==3
        assert app.apply_connectors_button.instate(('!disabled',))
        with patch.object(messagebox,'askyesno',return_value=True) as confirm, patch.object(app,'task') as task:
            app.apply_connectors_button.invoke()
            task.assert_called_once()
            assert '2 final assignments, 1 temporary placements, 0 blocked' in confirm.call_args.args[1]
            assert spare in confirm.call_args.args[1]
        app.batch_running=False
        app.validated=(app.compare_profile,'us','smoke')
        del app.compare_profile['characters'][other]
        app.render_connectors();app.buttons()
        assert app.transfer_plan.total==1 and len(app.transfer_plan.steps)==2
        assert app.transfer_plan.steps[0].detach
        with patch.object(messagebox,'askyesno',return_value=True) as confirm, patch.object(app,'task') as task:
            app.apply_connectors_button.invoke()
            task.assert_called_once()
            assert 'Source cards to remove' in confirm.call_args.args[1]
            assert card in confirm.call_args.args[1]
        app.batch_running=False
        app.validated=(app.compare_profile,'us','smoke')
        app.snapshot['userCharacterSkillTreeList'].pop()
        app.snapshot['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeGroupIds']=[]
        app.snapshot['userCharacterSkillTreeList'][0]['connectedSkillTreeNodeCardIds']=[]
        # Check real widget states for an eligible locked socket with a complete path.
        from board_paths import _graph,_route
        pos=app.meta.positions(cid)
        route=_route(_graph(pos,{n for n in pos if app.meta.node(cid,n)}),{'S-001'},'S-004')
        assert route and route[-1]=='S-004'
        app.snapshot['userCharacterSkillTreeList'][0]['releasedSkillTreeNodeGroupIds']=list(route[:-1])
        app.snapshot['userProfile']={'exp':next(exp for level,exp in app.meta.data['levels'] if level==30)}
        app.snapshot['boardPoints']={app.meta.data['pointIds'][cid]:100}
        app.render_connectors();app.buttons()
        assert app.selected_connector().locked
        assert app.purchase_socket_button.instate(('!disabled',)), 'Eligible locked socket must enable purchase'
        assert app.apply_connector_button.instate(('disabled',)), 'Locked socket cannot equip directly'
        assert app.apply_connectors_button.instate(('disabled',)), 'Locked socket cannot enter active bulk'
        app.validated=None;app.snapshot=None;app.compare_profile=None
        app.render_connectors();app.buttons()
        assert app.apply_connector_button.instate(('disabled',)), 'Invalidated comparison must disable the connector button'
        assert app.apply_connectors_button.instate(('disabled',)), 'Invalidated comparison must disable bulk connector button'
        assert app.tabs.tab(app.log_tab,'text')=='Activity log'
        assert app.tabs.tab(app.manual_tab,'text')=='Manual actions'
        from board_batch import ManualNode
        app.set_manual_actions((
            ManualNode('chr-00001','S-004','Unlock connector','Buy manually'),
        ))
        assert len(app.manual_table.get_children())==1
        assert 'S-004' in app.manual_list_text()
        app.set_manual_actions(())
        assert not app.manual_table.get_children()
        app.note('Smoke test log message')
        assert 'Smoke test log message' in app.log.get('1.0','end-1c')
        app.clear_log()
        assert not app.log.get('1.0','end-1c')
        assert app.reset_all.cget('text')=='Reset all nodes'
        assert app.batch_combo.get()=='10'
        assert not app.auto_routes.get()
        assert app.meta.card_name('card-00030-5-uniq-0125-00')!='card-00030-5-uniq-0125-00'
        root.update_idletasks()
        if callback_errors:
            raise RuntimeError('Tk callback failed: '+callback_errors[0])
    finally:
        root.destroy()

def offline_smoke_test(marker):
    # The frozen, windowed executable must exit rather than show a modal
    # unhandled-exception dialog in CI. Always leave a diagnostic marker.
    import traceback
    try:
        if not getattr(sys,'frozen',False) and str(UPSTREAM) not in sys.path:
            sys.path.insert(0,str(UPSTREAM))
        from holodori_profile_export.client import GameClient
        from holodori_profile_export.sources.steam import read_credential
        from holodori_profile_export import proto,profile,schema
        from holodori_asset_tools import api,catalog
        gui_smoke_test()
    except Exception:
        Path(marker).write_text('ERROR\n'+traceback.format_exc(),encoding='utf-8')
        return 1
    Path(marker).write_text('OK',encoding='utf-8')
    return 0

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--self-test':
        sys.exit(offline_smoke_test(sys.argv[2]))
    else:
        root=tk.Tk();App(root);root.mainloop()
