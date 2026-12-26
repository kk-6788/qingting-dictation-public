"""One topmost dictation field for a complete right-Alt turn."""
import ctypes as c
from ctypes import wintypes as w
import tkinter as tk
from difflib import SequenceMatcher
import win32api as api
import win32gui as g
from mini import MiniEditor, BG, CARD, FG, MINT, MUTED, LINE, px, face, button, clipboard_menu

_NOACTIVATE=0x08000000
_TOOLWINDOW=0x80

def caret_in_result(draft,final,pos):
    """Keep a clicked position close to its word when the hypothesis settles."""
    if not draft: return len(final)
    if draft in final: return final.rfind(draft)+pos
    blocks=SequenceMatcher(None,draft,final,autojunk=False).get_matching_blocks()
    for i,j,n in blocks:
        if i<=pos<i+n: return j+pos-i
        if i>pos: return max(0,j-(i-pos))
    return min(pos,len(final))

def combine_edit(draft,edited,final):
    """Never replace a user's typing with late recognition. Retain an alternative if ambiguous."""
    if not final or final==draft: return edited,False
    if edited==draft: return final,False
    if not edited: return '',True
    if draft and final.count(draft)==1:
        prefix,_,suffix=final.partition(draft)
        # Bound each overlap by the extra characters typed on that side.
        # A spelling correction inside the draft can coexist with both.
        anchors=SequenceMatcher(None,draft,edited,autojunk=False).get_matching_blocks()[:-1]
        if not anchors: return edited,True
        first,last=anchors[0],anchors[-1]
        before=max(0,first.b-first.a)
        after=max(0,(len(edited)-last.b)-(len(draft)-last.a))
        left=min(before,len(prefix))
        right=min(after,len(suffix))
        while left and not prefix.endswith(edited[:left]): left-=1
        while right and not suffix.startswith(edited[-right:]): right-=1
        return prefix[:len(prefix)-left]+edited+suffix[right:],False
    if final.startswith(edited): return final,False
    return edited,True

def rounded(hwnd,width,height):
    create=c.windll.gdi32.CreateRoundRectRgn
    create.restype=w.HANDLE
    region=create(0,0,width+1,height+1,px(25),px(25))
    if region and not c.windll.user32.SetWindowRgn(w.HWND(hwnd),w.HANDLE(region),True):
        c.windll.gdi32.DeleteObject(w.HANDLE(region))

class AltBar(MiniEditor):
    """Stay passive until text is clicked or the second right Alt requests review."""
    def __init__(self,app,bounds=None):
        self.app=app
        self.started=self.engaged=self.can_send=False
        self.review_focused=False
        self.phase='live'
        self.original=self.draft=''
        self.other=None
        self.remember=tk.BooleanVar(app.r,value=app.book.enabled)
        self.win=win=tk.Toplevel(app.r,bg=LINE)
        try:
            self.build(bounds)
        except Exception:
            win.destroy()
            raise

    def build(self,bounds):
        win=self.win
        win.withdraw()
        win.title('轻听 · 右 Alt')
        win.overrideredirect(True)
        win.attributes('-toolwindow',True)
        win.attributes('-topmost',True)
        if not bounds:
            mon=api.MonitorFromWindow(g.GetForegroundWindow() or g.GetDesktopWindow(),2)
            bounds=api.GetMonitorInfo(mon)['Work']
        self.bounds=bounds
        l,t,r,b=bounds
        width=min(px(438),r-l-8)
        height=px(130)
        surface=tk.Frame(win,bg=BG)
        surface.pack(fill='both',expand=True,padx=1,pady=1)
        top=self.top=tk.Frame(surface,bg=BG)
        top.place(x=px(13),y=px(5),relwidth=1,width=-px(25),height=px(24))
        self.title=tk.Label(top,bg=BG,fg=MINT,font=face(12,True),padx=0,bd=0)
        self.title.pack(side='left')
        self.close=tk.Label(top,text='×',bg=BG,fg=MUTED,font=face(18),padx=px(6),cursor='hand2',bd=0)
        self.close.pack(side='right')
        self.close.bind('<Button-1>',self.escape)
        self.mode=tk.Label(top,bg='#283b3f',fg=MINT,font=face(12),padx=px(8),pady=px(2),cursor='hand2',bd=0)
        self.mode.pack(side='right',padx=px(6))
        self.mode.bind('<Button-1>',self.change_mode)
        self.hint=tk.Label(top,text='点文字可改字',bg=BG,fg=MUTED,font=face(12),bd=0,anchor='w')
        self.hint.pack(side='left',padx=(px(10),0),expand=True,fill='x')
        self.mode_label()
        self.text=box=tk.Text(surface,width=1,height=2,bg=CARD,fg=FG,relief='flat',
                              wrap='char',font=face(15),bd=0,undo=True,maxundo=50,
                              insertbackground=MINT,selectbackground='#475a85',selectforeground=FG,
                              exportselection=False,highlightthickness=1,highlightbackground=LINE,
                              highlightcolor='#569990',padx=px(8),pady=px(4),spacing3=px(2),
                              takefocus=True,cursor='xterm',state='disabled')
        box.place(x=px(11),y=px(33),relwidth=1,width=-px(22),height=px(54))
        self.placeholder=tk.Label(surface,text='正在听…',font=face(15),bg=CARD,fg=MUTED,
                                  bd=0,anchor='w',cursor='xterm')
        self.placeholder.bind('<Button-1>',self.click_text)
        self.placeholder.place(x=px(21),y=px(38),height=px(21))
        self.footer=tk.Frame(surface,bg=BG)
        self.footer.place(x=px(13),y=px(91),relwidth=1,width=-px(26),height=px(31))
        self.stop=button(self.footer,'结束并改字',self.click_text,True)
        self.stop.pack(side='right')
        self.meter=tk.Canvas(self.footer,bg=BG,bd=0,highlightthickness=0,width=px(35),height=px(20))
        self.meter.pack(side='left')
        self.live_hint=tk.Label(self.footer,font=face(12),bg=BG,fg=MUTED,bd=0)
        self.live_hint.pack(side='left',padx=px(8))
        self.mode_label()
        box.bind('<Button-1>',self.click_text)
        box.bind('<Control-Return>',self.primary)
        box.bind('<Control-KP_Enter>',self.primary)
        win.bind('<Control-Return>',self.primary)
        win.bind('<Escape>',self.escape)
        win.protocol('WM_DELETE_WINDOW',self.escape)
        win.geometry(f'{width}x{height}+{(l+r-width)//2}+{max(t,b-height-px(24))}')
        win.update_idletasks()
        self.hwnd=g.GetAncestor(win.winfo_id(),2)
        self.passive(True)
        win.deiconify()
        win.update_idletasks()
        self.hwnd=g.GetAncestor(win.winfo_id(),2)
        self.passive(True)
        g.SetWindowPos(self.hwnd,-1,0,0,0,0,0x13)  # NOMOVE | NOSIZE | NOACTIVATE
        rounded(self.hwnd,width,height)
        self.render('',0,0)

    def passive(self,value):
        flags=g.GetWindowLong(self.hwnd,-20)|_TOOLWINDOW
        g.SetWindowLong(self.hwnd,-20,flags|_NOACTIVATE if value else flags&~_NOACTIVATE)

    def mode_label(self):
        review=self.app.review.get()
        direct='直接输入' if self.app.auto.get() else '保留文字'
        self.mode.config(text='✓ 先校对' if review else direct,bg='#243d40' if review else '#33374a',
                         fg=MINT if review else FG)
        if hasattr(self,'live_hint'):
            outcome='停下改字' if review else direct
            self.live_hint.config(text='再按右 Alt '+outcome)

    def change_mode(self,event=None):
        if self.phase=='live':
            self.app.review.set(not self.app.review.get())
            self.app.ask_review=self.app.review.get()
            self.mode_label()
        return 'break'

    def set_value(self,value,position=None,live=False,keep_undo=False):
        box=self.text
        box.config(state='normal')
        if keep_undo: box.edit_separator()
        box.replace('1.0','end-1c',value)
        if keep_undo: box.edit_separator()
        else: box.edit_reset()
        box.edit_modified(False)
        box.mark_set('insert','end-1c' if position is None else f'1.0+{position}c')
        box.see('insert')
        if live: box.config(state='disabled')
        if value or not live: self.placeholder.place_forget()

    def render(self,preview,elapsed,level):
        if self.phase!='live': return
        self.title.config(text='听写中  %02d:%02d'%divmod(int(elapsed),60))
        if preview!=self.draft:
            self.draft=preview
            self.set_value(preview,live=True)
            if not preview: self.placeholder.place(x=px(21),y=px(38),height=px(21))
        self.meter.delete('all')
        for i,n in enumerate((4,8,6,10,5,8,4)):
            dy=n*(.32+min(level,1)*.68)
            self.meter.create_line(px(2+i*5),px(10-dy),px(2+i*5),px(10+dy),
                                   fill=('#7ee1ce','#9bd0ff','#baadff')[i//3],width=px(2))

    def busy(self):
        if self.phase=='edit': return
        self.phase='busy'
        self.title.config(text='整理中…')
        self.mode.pack_forget()
        self.meter.pack_forget()
        self.stop.pack_forget()
        self.live_hint.config(text='正在补齐最后几个字')
        if not self.draft: self.placeholder.config(text='正在识别…')
        if self.engaged: self.hint.config(text='可以直接改字')

    def click_text(self,event=None):
        if self.phase=='edit' or self.engaged: return
        self.engaged=True
        self.app.ask_review=True
        position=None
        if event and event.widget==self.text:
            position=len(self.text.get('1.0',self.text.index(f'@{event.x},{event.y}')))
        self.passive(False)
        self.set_value(self.draft,position)
        self.text.focus_force()
        self.review_focused=g.GetForegroundWindow()==self.hwnd
        self.hint.config(text='可以直接改字')
        if self.app.state=='rec': self.app.toggle(None)
        return 'break'

    def activate(self,final,can_send,previously_sent,focus=True):
        # Reuse the actual text widget from the first Alt. Never rebuild it on finalization.
        self.busy()
        box=self.text
        pos=len(box.get('1.0','insert'))
        typing=self.value()
        current,conflict=combine_edit(self.draft,typing,final)
        self.phase='edit'
        self.can_send=can_send
        self.original=self.app.source_text
        self.passive(False)
        if not self.engaged or current!=typing:
            caret=caret_in_result(typing,current,pos) if self.engaged else None
            # Late recognition is a separate, reversible step after the user's edits.
            selection=box.tag_ranges('sel') if self.engaged else ()
            selected=[len(box.get('1.0',i)) for i in selection]
            self.set_value(current,caret,keep_undo=self.engaged and typing!=self.draft)
            if len(selected)==2 and typing and current.count(typing)==1:
                offset=current.index(typing)
                box.tag_add('sel',*(f'1.0+{offset+i}c' for i in selected))
        self.placeholder.place_forget()
        self.title.config(text='改字')
        self.note=self.hint
        self.live_hint.pack_forget()
        if conflict:
            self.remember.set(False)
            self.other=final
            self.alt=tk.Label(self.top,text='看完整原文',font=face(12),fg=MINT,bg=CARD,padx=px(5),cursor='hand2')
            self.alt.pack(side='right',before=self.hint)
            self.alt.bind('<Button-1>',self.swap)
        self.action=button(self.footer,'确认输入' if can_send else '保存并复制',self.primary,True)
        self.action.pack(side='right')
        self.secondary=button(self.footer,'复制' if can_send else '仅保存',
                              lambda:self.finish('copy' if self.can_send else 'save'))
        self.secondary.pack(side='right',padx=px(6))
        self.learn=tk.Checkbutton(self.footer,text='记住改词',font=face(12),bg=BG,fg=FG,selectcolor=CARD,
                    bd=0,highlightthickness=0,padx=0,activebackground=BG,activeforeground=MINT,
                    cursor='hand2',variable=self.remember,command=self.describe)
        if self.app.book.enabled and not self.app.private_result:
            if not conflict: self.learn.pack(side='left')
            self.add_words()
        clipboard_menu(box,self.app.copy_result)
        box.bind('<<Modified>>',self.modified)
        self.describe()
        if previously_sent: self.note.config(text='原窗口已输入，改好后可复制')
        if focus: box.focus_force()
        self.review_focused=self.review_focused or g.GetForegroundWindow()==self.hwnd
        if can_send and not self.review_focused and not conflict:
            self.note.config(text='点一下文字改字，或点「确认输入」',fg=MINT)
        box.see('insert')
        self.started=True

    def add_words(self):
        import tkinter.font as tkfont
        font=tkfont.Font(font=face(12))
        used=0
        for word,n in self.app.book.frequent():
            size=font.measure(word)+px(16)
            if size>px(122): continue
            if used+size>px(155): break
            label=tk.Label(self.footer,bg=CARD,fg='#c7d2fa',text=word,font=face(12),bd=0,
                           padx=px(5),pady=px(3),cursor='hand2')
            label.pack(side='left',padx=(px(4),0))
            label.bind('<Button-1>',lambda e,s=word:self.insert(s))
            used+=size

    def swap(self,event):
        if self.other is None: return
        new,self.other=self.other,self.value()
        self.set_value(new)
        self.alt.config(text='看完整原文' if self.other==self.original else '回到修改稿')
        self.describe()
        self.text.focus_set()

    def describe(self):
        if self.phase!='edit': return
        if not self.original:
            self.note.config(text='识别未完成，当前文字已保留',fg='#ffd09e')
        elif self.other is not None and self.other==self.original:
            self.note.config(text='识别有变动，已保留手改稿',fg='#ffd09e')
        elif self.other is not None:
            self.note.config(text='完整原文，可切回手改稿',fg=MUTED)
        else:
            super().describe()
            if self.can_send and self.value()==self.original:
                self.note.config(text='右 Alt 输入    ·    Esc 取消',fg=MUTED)

    def escape(self,event=None):
        if self.phase=='edit': return self.finish('cancel')
        self.app.cancel()
        return 'break'

    def primary(self,event=None):
        if self.phase=='edit': return super().primary(event)
        return 'break'
