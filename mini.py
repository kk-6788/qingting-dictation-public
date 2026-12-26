"""Small, keyboard-editable continuation of the passive dictation caption."""
import ctypes as c
import tkinter as tk
from tkinter import messagebox
from pathlib import Path
import win32api as api
import win32gui as g
from wordbook import infer_edits,safe_text

BG='#191b24'
CARD='#242735'
MUTED='#afb6cb'
FG='#f3f5ff'
MINT='#92e8d9'
LINE='#3c4257'
FONT='Microsoft YaHei UI'

def px(v):
    return round(v*c.windll.user32.GetDpiForSystem()/96)

def face(n,bold=False):
    return (FONT,-px(n),'bold' if bold else 'normal')

def button(parent,label,cmd,main=False):
    bg=MINT if main else '#303548'
    color='#102727' if main else FG
    item=tk.Button(parent,text=label,command=cmd,relief='flat',bd=0,highlightthickness=0,
                   font=face(13,main),cursor='hand2',bg=bg,fg=color,padx=px(12),pady=px(5),
                   activebackground='#c5fff1' if main else '#424961',activeforeground=color)
    item.bind('<Enter>',lambda e:item.config(bg=item['activebackground']))
    item.bind('<Leave>',lambda e:item.config(bg=bg))
    return item

def clipboard_menu(text,copy):
    def all_text(event=None):
        text.tag_add('sel','1.0','end-1c')
        return 'break'
    def do_copy(event=None):
        sel=text.tag_ranges('sel')
        copy(text.get(*sel) if sel else text.get('1.0','end-1c'))
        return 'break'
    menu=tk.Menu(text,tearoff=False,bg=CARD,fg=FG,activebackground=LINE,activeforeground=FG)
    menu.add_command(label='撤销',accelerator='Ctrl+Z',command=lambda:text.event_generate('<<Undo>>'))
    menu.add_separator()
    menu.add_command(label='剪切',accelerator='Ctrl+X',command=lambda:text.event_generate('<<Cut>>'))
    menu.add_command(label='复制',accelerator='Ctrl+C',command=do_copy)
    menu.add_command(label='粘贴',accelerator='Ctrl+V',command=lambda:text.event_generate('<<Paste>>'))
    menu.add_command(label='全选',accelerator='Ctrl+A',command=all_text)
    def show(event):
        text.focus_set()
        menu.tk_popup(event.x_root,event.y_root)
        return 'break'
    text.bind('<Control-a>',all_text)
    text.bind('<Control-c>',do_copy)
    text.bind('<Button-3>',show)

class MiniEditor:
    def __init__(self,app,text,bounds,can_send,previously_sent):
        self.app=app
        self.can_send=can_send
        self.started=False
        self.original=app.source_text
        self.remember=tk.BooleanVar(app.r,value=app.book.enabled)
        self.win=win=tk.Toplevel(app.r,bg=LINE)
        win.withdraw()
        win.title('轻听 · 编辑听写')
        win.overrideredirect(True)
        win.attributes('-topmost',True)
        win.attributes('-toolwindow',True)
        outer=tk.Frame(win,bg=BG,padx=px(15),pady=px(11))
        outer.pack(fill='both',expand=True,padx=1,pady=1)
        top=tk.Frame(outer,bg=BG)
        top.pack(fill='x')
        tk.Label(top,text='编辑听写',font=face(14,True),bg=BG,fg=MINT).pack(side='left')
        self.hint=tk.Label(top,text=('确认后输入原窗口' if can_send else
                       '原窗口已输入，修改后可复制' if previously_sent else '修改后可保存或复制'),
                       font=face(12),bg=BG,fg=MUTED)
        self.hint.pack(side='left',padx=px(8))
        x=tk.Label(top,text='×',font=face(19),bg=BG,fg=MUTED,padx=px(6),cursor='hand2')
        x.pack(side='right')
        x.bind('<Button-1>',lambda e:self.finish('cancel'))
        self.text=box=tk.Text(outer,width=1,height=3,bg=CARD,fg=FG,relief='flat',wrap='char',
                              font=face(16),bd=0,undo=True,maxundo=50,insertbackground=MINT,
                              selectbackground='#475a85',selectforeground=FG,exportselection=False,
                              highlightthickness=1,highlightbackground=LINE,highlightcolor='#569990',
                              padx=px(9),pady=px(6),spacing3=px(3))
        box.pack(fill='both',expand=True,pady=(px(7),px(4)))
        box.insert('1.0',text)
        box.edit_reset()
        box.mark_set('insert','end-1c')
        box.edit_modified(False)
        clipboard_menu(box,app.copy_result)
        words=[s for s,n in app.book.frequent() if len(s)<=12][:4] if app.book.enabled else []
        if words:
            chips=tk.Frame(outer,bg=BG)
            chips.pack(fill='x',pady=(px(3),0))
            tk.Label(chips,text='常用',font=face(12),bg=BG,fg=MUTED).pack(side='left')
            for s in words:
                item=tk.Label(chips,text=s,bg=CARD,fg='#c4cdef',font=face(12),cursor='hand2',
                              padx=px(7),pady=px(2))
                item.pack(side='left',padx=(px(5),0))
                item.bind('<Button-1>',lambda e,w=s:self.insert(w))
        self.note=tk.Label(outer,anchor='w',bg=BG,fg=MUTED,font=face(12))
        self.note.pack(fill='x',pady=(px(4),px(6)))
        bottom=tk.Frame(outer,bg=BG)
        bottom.pack(fill='x')
        self.learn=tk.Checkbutton(bottom,text='记住改词',variable=self.remember,command=self.describe,
                      highlightthickness=0,relief='flat',font=face(12),bg=BG,fg=FG,selectcolor=CARD,
                      bd=0,activeforeground=MINT,activebackground=BG,cursor='hand2')
        if app.book.enabled: self.learn.pack(side='left')
        self.action=button(bottom,'确认输入' if can_send else '保存并复制',self.primary,True)
        self.action.pack(side='right')
        self.secondary=button(bottom,'保存并复制' if can_send else '仅保存',
                               lambda:self.finish('copy' if self.can_send else 'save'))
        self.secondary.pack(side='right',padx=px(7))
        self.cancel=button(bottom,'取消',lambda:self.finish('cancel'))
        self.cancel.pack(side='right')
        win.bind('<Control-Return>',self.primary)
        box.bind('<Control-Return>',self.primary)
        box.bind('<Control-KP_Enter>',self.primary)
        win.bind('<Escape>',lambda e:self.finish('cancel'))
        win.protocol('WM_DELETE_WINDOW',lambda:self.finish('cancel'))
        box.bind('<<Modified>>',self.modified)
        self.describe()
        if not bounds:
            mon=api.MonitorFromWindow(g.GetForegroundWindow() or g.GetDesktopWindow(),2)
            bounds=api.GetMonitorInfo(mon)['Work']
        l,t,r,b=bounds
        win.update_idletasks()
        width=min(px(486),r-l-8)
        height=min(win.winfo_reqheight()+px(2),b-t-8)
        # '+-N' means a negative absolute coordinate on a secondary monitor.
        win.geometry(f'{width}x{height}+{(l+r-width)//2}+{max(t,b-height-px(25))}')
        win.deiconify()
        win.lift()
        win.update_idletasks()
        self.hwnd=g.GetAncestor(win.winfo_id(),2)
        # The native caption never takes focus. This editor does, on explicit request only.
        box.focus_force()
        box.see('insert')
        self.started=True

    def insert(self,word):
        selection=self.text.tag_ranges('sel')
        if selection: self.text.replace(*selection,word)
        else: self.text.insert('insert',word)
        self.text.see('insert')
        self.text.focus_set()

    def modified(self,event):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            self.describe()

    def describe(self):
        s=self.value()
        pairs=[]
        if not s.strip(): note='文字为空，可取消本次听写'
        elif not self.remember.get(): note='本次不学习改词'
        elif self.app.private_result or not safe_text(s) or not safe_text(self.original): note='本次跳过学习，只保留编辑结果'
        elif s!=self.original:
            pairs=infer_edits(self.original,s,self.app.book.lex,self.app.book.py)
            note='将记住  '+'、'.join(a+' → '+b for a,b in pairs) if pairs else '这次只改正文，不生成替换规则'
            if len(note)>37: note=note[:36]+'…'
        else: note='Ctrl + Enter 确认    ·    Esc 取消'
        self.note.config(text=note,fg=MINT if pairs else MUTED)

    def detach(self):
        if not self.can_send: return
        self.can_send=False
        self.action.config(text='保存并复制')
        self.secondary.config(text='仅保存')
        self.hint.config(text='焦点已变，改为保存或复制')

    def value(self):
        return self.text.get('1.0','end-1c')

    def primary(self,event=None):
        return self.finish('send' if self.can_send else 'copy')

    def finish(self,action):
        self.app.finish_mini(self,action)
        return 'break'

class MemoryWindow:
    def __init__(self,app):
        self.app=app
        self.win=win=tk.Toplevel(app.r,bg=BG,padx=px(19),pady=px(16))
        win.title('轻听 · 常用词与纠错')
        win.iconbitmap(str(Path(__file__).with_name('qingting.ico')))
        win.transient(app.r)
        win.geometry(f'{px(485)}x{px(410)}')
        win.minsize(px(400),px(340))
        header=tk.Frame(win,bg=BG)
        header.pack(fill='x',pady=(0,px(9)))
        self.tabs=[]
        for i,label in enumerate(('常用词','改词记录')):
            tab=button(header,label,lambda j=i:self.show(j))
            tab.pack(side='left',padx=(0,px(8)))
            self.tabs.append(tab)
        button(header,'清空学习记录',self.clear).pack(side='right')
        self.help=tk.Label(win,bg=BG,fg=MUTED,font=face(12),anchor='w')
        self.help.pack(fill='x',pady=(0,px(10)))
        group=tk.Frame(win,bg=CARD)
        group.pack(fill='both',expand=True)
        bar=tk.Scrollbar(group)
        bar.pack(side='right',fill='y')
        self.list=tk.Listbox(group,font=face(15),bg=CARD,fg=FG,bd=0,highlightthickness=0,
                      selectbackground='#414f77',selectforeground=FG,activestyle='none',
                      exportselection=False,yscrollcommand=bar.set)
        self.list.pack(fill='both',expand=True,padx=px(10),pady=px(9))
        bar.config(command=self.list.yview)
        bottom=tk.Frame(win,bg=BG)
        bottom.pack(fill='x',pady=(px(12),0))
        self.info=tk.Label(bottom,bg=BG,fg=MUTED,font=face(12))
        self.info.pack(side='left')
        button(bottom,'完成',win.destroy,True).pack(side='right')
        button(bottom,'忘记所选',self.forget).pack(side='right',padx=px(7))
        win.bind('<Escape>',lambda e:win.destroy())
        self.show(0)
        win.lift()
    def show(self,index):
        book=self.app.book
        self.index=index
        for i,tab in enumerate(self.tabs): tab.config(fg=MINT if i==index else FG)
        self.help.config(text=('每段听写同一个词只计一次，出现两次后列入常用词。' if not index else
                         '左侧是听错的词，右侧是你确认的写法。个人词典单独保留。'))
        rows=list(book.edits.items())[::-1] if index else book.frequent(1)
        self.rows=rows
        self.list.delete(0,'end')
        for k,v in rows:
            self.list.insert('end',f'{k}     →     {v}' if index else f'{v:>4} 次      {k}')
        if not rows: self.list.insert('end','  暂无改词记录' if index else '  还没有记录到常用词')
        self.info.config(text=book.error or ('当前暂停学习' if not book.enabled else f'仅本机保存  ·  {len(rows)} 条'))
    def forget(self):
        sel=self.list.curselection()
        if not sel or not self.rows: return
        word=self.rows[sel[0]][0]
        self.app.book.forget('edit' if self.index else 'word',word)
        if not self.index: self.app.counted.discard(word)
        self.show(self.index)
    def clear(self):
        if not messagebox.askyesno('清空学习记录','清空自动统计的词频和小窗改词记录？手写的个人词典会保留。',parent=self.win): return
        self.app.book.forget('all',None)
        self.app.counted.clear()
        self.app.source_text=self.app.text.get('1.0','end-1c')
        self.show(self.index)
