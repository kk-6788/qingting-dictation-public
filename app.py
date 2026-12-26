import ctypes as c, ctypes.wintypes as w
import queue, time, threading, os, sys, re
from pathlib import Path
from difflib import SequenceMatcher
from engine import Engine,clean,room,rules,replace_terms
from wordbook import Wordbook,safe_text
from speech_text import contextual_words

LANGUAGES={'自动检测':None,'极速中文':'stream','中文':'zh','英文':'en'}

# Only reconsider punctuation already proposed by the recognizer.
_BREAK=re.compile(r'([，。！？!?；;]|(?<=[一-鿿]),|,(?=\s*[一-鿿])|(?<=[A-Za-z])\.(?=\s+[\w]|[一-鿿]))')
_OPEN=re.compile(r'(?:能不能|可不可以|是不是|能否|我想|想要|我希望|我需要|麻烦|帮我|'
                 r'然后|因为|所以|就是|比如|如果|还有|或者|以及|这个|那个|一个|'
                 r'改成|换成|设置为|让[我你他她它]|把|就)$')
_KEEP=re.compile(r'^(?:不|没|别|对|是|好|停|嗯+|呃+|可以|好的|不用|不要|不是|不行|谢谢|你好)$')
_END=re.compile(r'(?:了|吗|吧|呢|谢谢|再见|到这里|说完|完成|结束|[不别]发)$')
_NEXT=re.compile(r'^(?:我|你|您|他|她|接下来|另外|明天|下次|第[一二三四五六七八九十\d]+[件个步])')

def sparse_punctuation(text,preview=False,marks=None):
    if preview:
        text=re.sub(r'(?:[，。,]+|(?<!\.)\.)$','',text)
    parts=_BREAK.split(text)
    clause=''
    offset=0
    for i in range(1,len(parts),2):
        left,mark,right=parts[i-1].rstrip(),parts[i],parts[i+1].lstrip()
        clause+=left
        offset+=sum(ch.isalnum() for ch in left)
        if (mark in '，,。.' and left and right and left[-1].isalnum() and right[0].isalnum()
                and not (left[-1].isdigit() and right[0].isdigit())
                and not _KEEP.fullmatch(left.strip())):
            # Count English words and numbers as units, not as separate letters.
            length=len(re.findall(r'[一-鿿]|[A-Za-z0-9]+(?:\.[A-Za-z0-9]+)*',clause))
            mixed=re.search('[一-鿿]',clause+right)
            continuous=marks is not None and offset not in marks
            if mark=='.' and (not continuous or re.search(r'\b(?:[A-Z]|Dr|Mr|Ms|Mrs|Prof|etc|e\.g|i\.e)$',left)):
                clause=''
                continue
            # A model comma is a possible clause break, not a full stop.
            if (mark=='。' and marks and marks.get(offset) in ('，',',','、')
                    and not _END.search(left) and not _NEXT.match(right)):
                parts[i]=mark='，'
            weak=mixed and mark in '，,' and length<12 and not right.startswith(('但是','不过','可是'))
            if continuous or weak or _OPEN.search(left) or right.startswith(('也就','就会','都','的话')):
                space=left[-1].isascii() or right[0].isascii()
                parts[i-1],parts[i],parts[i+1]=left,' ' if space else '',right
                continue
        clause=''
    return ''.join(parts)

u=c.WinDLL('user32',use_last_error=True)
u.GetForegroundWindow.restype=w.HWND
u.GetAncestor.restype=w.HWND
u.GetAncestor.argtypes=[w.HWND,w.UINT]
class Focus(c.Structure):
    _fields_=[('size',w.DWORD),('flags',w.DWORD),('active',w.HWND),('focus',w.HWND),('rest',w.HWND*4),('rect',w.RECT)]
def target():
    f=Focus()
    f.size=c.sizeof(f)
    if u.GetGUIThreadInfo(0,c.byref(f)) and f.active and f.focus:
        return f.active,f.focus

_UNITS=re.compile(r'\d+(?:[.,:]\d+)*|[零〇一二三四五六七八九十百千万亿两]+|[^\W_]')
_CRITICAL=re.compile(r'[零〇一二三四五六七八九十百千万亿两\d不没无否非莫未别禁勿]')

def _essential(text):
    return re.findall(r'\d+(?:[.,:]\d+)*|[零〇一二三四五六七八九十百千万亿两]+|[不没无否非莫未别禁勿]|'
                      r'(?<![a-z])(?:not|no|never|without|cannot|[a-z]+n[\x27’]t)(?![a-z])',text.casefold())

def matches_prefix(prefix,whole):
    a=_UNITS.findall(prefix.casefold())
    b=_UNITS.findall(whole.casefold())[:len(a)]
    if not a or len(b)<len(a): return False
    if [t for t in a if _CRITICAL.match(t)]!=[t for t in b if _CRITICAL.match(t)]: return False
    check=SequenceMatcher(None,a,b,autojunk=False)
    return check.ratio()>=.75 and all(tag=='equal' or (tag=='replace' and j-i==l-k)
                                    for tag,i,j,k,l in check.get_opcodes())

def covers_both(prefix,tail,whole):
    # The end may be much quieter than the beginning. Compare it separately
    # so a long intact prefix can never compensate for a missing short tail.
    if not tail or not matches_prefix(prefix,whole): return False
    if _essential(prefix+' '+tail)!=_essential(whole): return False
    left=_UNITS.findall(prefix.casefold())
    right=_UNITS.findall(tail.casefold())
    merged=_UNITS.findall(whole.casefold())
    if len(merged)<len(left)+max(1,len(right)*.7): return False
    if len(merged)>len(left)+len(right)+max(2,len(right)*.2): return False
    limit=min(len(right),len(merged)-len(left))
    check=SequenceMatcher(None,right,merged[-limit:],autojunk=False)
    return check.ratio()>=.72

def owner(dest):
    if not dest: return None
    ids=[]
    for handle in dest:
        pid=w.DWORD()
        tid=u.GetWindowThreadProcessId(w.HWND(handle),c.byref(pid))
        if not tid: return None
        ids.append((pid.value,tid))
    return tuple(ids)

class Key(c.Structure):
    _fields_=[('kind',w.DWORD),('alignment',w.DWORD),('vk',w.WORD),('scan',w.WORD),('flags',w.DWORD),('time',w.DWORD),('extra',c.c_size_t),('pad',c.c_size_t)]
assert c.sizeof(Key)==40
def type_text(dest,s):
    if not dest or not s or dest!=target() or any(u.GetAsyncKeyState(k)&32768 for k in [16,17,18,91,92]): return False
    data=s.encode('utf-16le')
    buf=(Key*len(data))()
    for i in range(0,len(data),2):
        n=int.from_bytes(data[i:i+2],'little')
        buf[i]=Key(1,0,0,n,4)
        buf[i+1]=Key(1,0,0,n,6)
    return dest==target() and u.SendInput(len(buf),buf,c.sizeof(Key))==len(buf)

def paste_text(dest,s,root):
    if not dest or not s or dest!=target() or any(u.GetAsyncKeyState(k)&32768 for k in [16,17,18,91,92]):
        return False
    root.clipboard_clear()
    root.clipboard_append(s)
    keys=(Key*4)(Key(1,0,17),Key(1,0,86),Key(1,0,86,0,2),Key(1,0,17,0,2))
    return dest==target() and u.SendInput(4,keys,c.sizeof(Key))==4

class RightAlt:
    def __init__(self,events):
        self.events=events
        self.pressed=False
        self.solo=False
    def handle(self,vk,down):
        if vk!=0xA5:
            if down: self.solo=False
            return False
        if down and not self.pressed:
            self.pressed=True
            self.solo=not any(u.GetAsyncKeyState(k)&32768 for k in [16,17,0xA4,91,92])
        elif not down and self.pressed:
            self.pressed=False
            if self.solo: self.events.put(('toggle',target()))
            self.solo=False
        return True

def listen(events):
    # Reserve right Alt only. Never store keystrokes or handle injected input.
    handler=RightAlt(events)
    callback=c.WINFUNCTYPE(c.c_ssize_t,c.c_int,w.WPARAM,w.LPARAM)
    u.CallNextHookEx.restype=c.c_ssize_t
    u.CallNextHookEx.argtypes=[w.HANDLE,c.c_int,w.WPARAM,w.LPARAM]
    @callback
    def on_key(code,msg,ptr):
        if code==0:
            info=c.cast(ptr,c.POINTER(w.DWORD))
            if not (info[2]&16) and handler.handle(info[0],msg in (256,260)):
                return 1
        return u.CallNextHookEx(None,code,msg,ptr)
    u.SetWindowsHookExW.restype=w.HANDLE
    u.SetWindowsHookExW.argtypes=[c.c_int,callback,w.HINSTANCE,w.DWORD]
    kernel=c.windll.kernel32
    kernel.GetModuleHandleW.restype=w.HMODULE
    hook=u.SetWindowsHookExW(13,on_key,kernel.GetModuleHandleW(None),0)
    if not hook:
        events.put(('error',None))
        return
    events.put(('ready',None))
    msg=w.MSG()
    try:
        while u.GetMessageW(c.byref(msg),None,0,0)>0:
            u.TranslateMessage(c.byref(msg))
            u.DispatchMessageW(c.byref(msg))
    finally:
        u.UnhookWindowsHookEx(w.HANDLE(hook))

from appearance import Indicator,editor

class Tray:
    name='QingTingVoiceTray1'
    def __init__(self,app):
        import win32gui as g,win32api
        self.app=app
        self.g=g
        self.restart=g.RegisterWindowMessage('TaskbarCreated')
        wc=g.WNDCLASS()
        wc.hInstance=win32api.GetModuleHandle(None)
        wc.lpszClassName=self.name
        wc.lpfnWndProc=self.handle
        g.RegisterClass(wc)
        self.h=g.CreateWindow(self.name,'QingTing',0,0,0,0,0,0,0,wc.hInstance,None)
        self.icon=g.LoadImage(0,str(Path(__file__).with_name('qingting.ico')),1,win32api.GetSystemMetrics(49),win32api.GetSystemMetrics(50),16)
        self.add()
    def add(self):
        g=self.g
        icon=self.icon
        g.Shell_NotifyIcon(g.NIM_ADD,(self.h,1,7,0x8051,icon,'轻听 · 右 Alt 听写 · 单击打开，右键退出'))
    def handle(self,h,msg,wp,lp):
        g=self.g
        if msg==self.restart:
            self.add()
        elif msg==0x8053 and self.app.state=='idle' and not self.app.editing:
            self.app.events.put(('exit_idle',None))
        elif msg==0x8052 or (msg==0x8051 and lp==0x202):
            self.app.events.put(('show',None))
        elif msg==0x8051 and lp==0x205:
            menu=g.CreatePopupMenu()
            try:
                g.AppendMenu(menu,0,1,'打开轻听')
                g.AppendMenu(menu,0,2,'退出轻听')
                x,y=g.GetCursorPos()
                u.SetForegroundWindow(w.HWND(h))
                cmd=g.TrackPopupMenu(menu,0x102,x,y,0,h,None)
                if cmd in (1,2): self.app.events.put(('show' if cmd==1 else 'exit',None))
            finally:
                g.DestroyMenu(menu)
        else: return g.DefWindowProc(h,msg,wp,lp)
        return 0
    def close(self):
        try: self.g.Shell_NotifyIcon(self.g.NIM_DELETE,(self.h,1))
        finally:
            self.g.DestroyWindow(self.h)
            self.g.DestroyIcon(self.icon)

class App:
    alt_bar=None
    alt_start=False
    last_alt=False
    def __init__(self,r,check=False,book=None):
        import tkinter as tk
        self.r=r
        self.tray=None
        self.engine=Engine()
        self.events=queue.Queue()
        self.indicator=None if check else Indicator(self.events)
        self.state='idle'
        self.hide_at=0
        self.stream=None
        self.dest=None
        self.dest_owner=None
        self.source_text=''
        self.private_result=False
        self.counted=set()
        self.sent=False
        self.mini=None
        self.editing=False
        self.memory_window=None
        self.ask_review=False
        self.review_target=None
        self.record_target=None
        self.focus_changed=False
        self.terms=None
        self.dictionary_error=False
        self.book=book if book is not None else Wordbook(':memory:' if check else None)
        if not self.book.lex_ready:
            threading.Thread(target=self.book.load_lexicon,daemon=True).start()
        self.bad=False
        self.auto=tk.BooleanVar(value=True)
        self.paste=tk.BooleanVar(value=False)
        self.light=tk.BooleanVar(value=True)
        self.language=tk.StringVar(value='自动检测')
        self.learn=tk.BooleanVar(value=self.book.enabled)
        self.review=tk.BooleanVar(value=self.book.review)
        self.fillers=tk.BooleanVar(value=self.book.fillers)
        editor(self,r)
        if self.book.error: self.say(self.book.error)
        for key,var in [('enabled',self.learn),('review',self.review),('fillers',self.fillers)]:
            var.trace_add('write',lambda *_,k=key,v=var:self.preference(k,v.get()))
        r.protocol('WM_DELETE_WINDOW',self.quit)
        if not check:
            threading.Thread(target=listen,args=(self.events,),daemon=True).start()
            r.after(50,self.tick)
            r.after(400,self.warm)
    def warm(self):
        # Preload once when memory permits. Never open a microphone here.
        if self.state!='idle' or self.engine.proc: return
        import sounddevice
        lang=LANGUAGES[self.language.get()]
        if room()>=(280 if lang=='stream' else 1200):
            self.engine.start(lang)
    def say(self,msg):
        self.status.config(text=msg)
    def preference(self,key,value):
        setattr(self.book,key,value)
        if key=='enabled':
            self.source_text=self.text.get('1.0','end-1c')
            self.counted.clear()
        if not self.book.save(): return self.say(self.book.error)
        msgs={'enabled':('暂停学习和自动纠错，已有记录保留','词频与纠错只保存在本机'),
              'review':('右 Alt 结束后按原设置输入','右 Alt 结束后，先在小窗确认文字'),
              'fillers':('保留识别到的语气词','减少停顿中的呃、额、嗯、哦')}
        self.say(msgs[key][int(value)])
    def show_memory(self):
        if self.editing or self.state!='idle': return
        if self.memory_window and self.memory_window.win.winfo_exists():
            self.memory_window.win.lift()
            return
        from mini import MemoryWindow
        self.memory_window=MemoryWindow(self)
    def edit_last(self):
        if self.state!='idle' or self.editing: return
        current=self.text.get('1.0','end-1c')
        if not current.strip(): return self.say('听写结束后，可在小窗修改文字')
        self.open_mini(current,None,compact=self.last_alt)
    def clear_bar(self):
        bar,self.alt_bar=self.alt_bar,None
        if bar: bar.win.destroy()
    def active_bar(self):
        if self.alt_bar is None or u.GetForegroundWindow()!=self.alt_bar.hwnd: return False
        if self.alt_bar.engaged: self.alt_bar.review_focused=True
        return True
    def left_recording(self):
        # Windows can leave the original field active until the first click.
        if self.active_bar(): return False
        if self.alt_bar and self.alt_bar.engaged and getattr(self.alt_bar,'review_focused',True):
            return True
        return bool(self.record_target and target()!=self.record_target)
    def watch_review_focus(self):
        mini,dest=self.mini,self.review_target
        if not mini or not mini.started or not dest: return
        fg=u.GetForegroundWindow()
        if not fg: return
        if fg==mini.hwnd:
            if not getattr(mini,'review_focused',True):
                mini.review_focused=True
                mini.describe()
            return
        # An unactivated popup is not a switch away from the recipient.
        # Check the exact child HWND and both owners, not only the top-level window.
        if (not getattr(mini,'review_focused',True) and fg==dest[0] and
                target()==dest and self.dest_owner and owner(dest)==self.dest_owner):
            return
        self.review_target=None
        mini.detach()
    def make_bar(self):
        from altbar import AltBar
        if self.indicator: self.indicator.show('')
        self.alt_bar=AltBar(self)
    def hotkey(self,dest):
        if self.editing:
            # Only the active, unsent Alt editor can turn another right Alt into a commit.
            mini=self.mini
            if (getattr(mini,'phase',None)=='edit' and mini.can_send and self.review_target
                    and dest and dest[0]==mini.hwnd and u.GetForegroundWindow()==mini.hwnd):
                self.finish_mini(mini,'send')
            return
        self.alt_start=self.state=='idle'
        try: self.toggle(dest)
        finally: self.alt_start=False
    def open_mini(self,text,dest,compact=False,focus=True):
        from mini import MiniEditor
        if self.editing or self.state!='idle': return
        self.hide_at=0
        self.editing=True
        bounds=getattr(self.indicator,'bounds',None)
        if self.indicator: self.indicator.show('')
        self.review_target=dest if (dest and (dest==target() or self.active_bar()) and
                                    self.dest_owner and owner(dest)==self.dest_owner) else None
        self.setstate('idle')
        try:
            if compact and not self.alt_bar: self.make_bar()
            if self.alt_bar:
                self.alt_bar.activate(text,bool(self.review_target),self.sent,focus)
                self.mini,self.alt_bar=self.alt_bar,None
            else:
                self.mini=MiniEditor(self,text,bounds,bool(self.review_target),self.sent)
            self.say('在下方小窗改字，Ctrl + Enter 确认，Esc 取消')
        except Exception:
            self.clear_bar()
            self.editing=False
            self.review_target=None
            self.setstate('idle')
            self.say('小窗打开失败，可在主窗口编辑或复制')
            self.notice('未自动输入',text)
    def write_main(self,text):
        self.text.config(state='normal')
        self.text.replace('1.0','end-1c',text)
        self.text.edit_reset()
        self.text.mark_set('insert','end-1c')
        self.text.see('insert')
    def accept_edit(self,value,remember=True):
        changes=[]
        self.private_result=self.private_result or not safe_text(value) or not safe_text(self.source_text)
        if self.source_text and remember and self.book.enabled:
            original=self.source_text if not self.private_result else ''
            self.counted,changes=self.book.confirm(original,value if original else '',self.counted)
        self.source_text=value
        return changes
    def finish_mini(self,mini,action):
        if self.mini is not mini: return
        if action!='cancel':
            if getattr(mini,'waiting',None): return
            if any(u.GetAsyncKeyState(k)&32768 for k in (13,17)):
                # Keep key auto-repeat inside the editor until both keys are up.
                mini.waiting=action
                self.r.after(20,lambda:self.release_confirm(mini))
                return
        value=mini.value()
        if action!='cancel' and not value.strip():
            mini.note.config(text='文字为空，请输入内容或点击取消')
            return
        if action=='send' and any(ch in value for ch in '\r\n\t\x00'):
            mini.note.config(text='多行文字请用「保存并复制」，避免意外换行')
            return
        if action=='copy' and not self.copy_result(value):
            mini.note.config(text='剪贴板正忙，文字已保留，请重试')
            return
        dest=self.review_target
        can_send=(action=='send' and mini.can_send and dest and
                  u.GetForegroundWindow()==mini.hwnd and owner(dest)==self.dest_owner)
        if action=='send' and not can_send:
            mini.detach()
            self.review_target=None
            return
        remember=mini.remember.get()
        self.mini=None
        self.review_target=None
        if can_send:
            # Request focus while our editor is still the foreground window.
            u.SetForegroundWindow(w.HWND(dest[0]))
        mini.win.destroy()
        if action=='cancel':
            self.editing=False
            self.setstate('idle')
            self.say('已取消编辑，原文保留在轻听')
            return
        self.write_main(value)
        changes=self.accept_edit(value,remember)
        suffix=(' · 已记住 %d 处改词'%len(changes)) if changes else ''
        if self.book.error: suffix=' · '+self.book.error
        if can_send:
            self.r.after(55,lambda:self.deliver_edit(dest,value,suffix))
            return
        self.editing=False
        self.setstate('idle')
        title='已复制' if action=='copy' else '已保存'
        self.say(title+suffix)
        self.notice(title,value)
    def release_confirm(self,mini):
        if self.mini is not mini: return
        if any(u.GetAsyncKeyState(k)&32768 for k in (13,17)):
            self.r.after(20,lambda:self.release_confirm(mini))
            return
        action,mini.waiting=mini.waiting,None
        if u.GetForegroundWindow()==mini.hwnd: self.finish_mini(mini,action)
    def deliver_edit(self,dest,value,suffix):
        self.editing=False
        self.setstate('idle')
        try:
            sent=dest==target() and owner(dest)==self.dest_owner and self.emit_text(dest,value)
        except Exception: sent=False
        self.sent=bool(sent)
        self.say(('已尝试输入原窗口' if sent else '原输入框或焦点已变，请手动复制')+suffix)
        self.notice('听写结果' if sent else '未自动输入',value)
    def emit_text(self,dest,value):
        return paste_text(dest,value,self.r) if self.paste.get() else type_text(dest,value)
    def correct(self):
        from tkinter import simpledialog,TclError
        try:
            a,b=self.text.index('sel.first'),self.text.index('sel.last')
        except TclError:
            return self.say('请先选中听错的词，再点「记住纠错」')
        src=self.text.get(a,b)
        if not src.strip() or len(src)>40 or any(ch in src for ch in '=\r\n') or src.startswith('#'):
            return self.say('请选择一个短词或名字')
        self.editing=True
        try:
            dst=simpledialog.askstring('记住纠错',f'以后把「{src}」替换为下方写法',parent=self.r)
            if not dst or not dst.strip() or dst.strip()==src: return
            dst=dst.strip()
            if len(dst)>80 or any(ch in dst for ch in '\r\n'):
                return self.say('请填写单行短词')
            with Path(__file__).with_name('词典.txt').open('a',encoding='utf-8') as f:
                f.write(f'\n{src.strip()}={dst}\n')
            self.text.replace(a,b,dst)
            self.source_text=self.text.get('1.0','end-1c')
            self.terms=rules()
            self.say('已记入个人词典，下次听写生效')
        except (OSError,UnicodeError):
            self.say('词典写入失败，请检查文件权限')
        finally:
            self.editing=False
    def copy(self,whole=False):
        sel=self.text.tag_ranges('sel')
        s=self.text.get(*sel) if sel and not whole else self.text.get('1.0','end-1c')
        copied=self.copy_result(s)
        if (copied and self.state=='idle' and not self.editing and self.source_text and s!=self.source_text
                and (whole or not sel or s==self.text.get('1.0','end-1c'))):
            changes=self.accept_edit(s)
            if self.book.error: self.say(self.book.error)
            elif changes: self.say('已复制并记住 %d 处改词'%len(changes))
            if self.indicator and self.indicator.result: self.notice('已复制',s)
        return copied
    def copy_result(self,s):
        import tkinter as tk
        if not s: return False
        try:
            self.r.clipboard_clear()
            self.r.clipboard_append(s)
        except tk.TclError:
            self.say('剪贴板正忙，请重试')
            return False
        if self.state=='idle': self.say('已复制到剪贴板')
        return True
    def setstate(self,state):
        self.state=state
        self.update_empty()
        self.hide_at=0
        if self.alt_bar:
            if state=='busy': self.alt_bar.busy()
        elif self.indicator:
            if state=='rec': self.indicator.show('●  正在听写    ·    右 Alt 结束','请说话…')
            elif state=='busy': self.indicator.show('整理中…',self.preview or '请稍候…')
        self.record.config(text={'idle':'开始录音','rec':'结束录音','busy':'识别中…'}[state],state='disabled' if state=='busy' or self.editing else 'normal')
        self.cancelbtn.config(state='disabled' if state=='idle' else 'normal')
        self.text.config(state='disabled' if self.editing else 'normal')
        for o in [self.correctbtn,self.minibtn,*self.opts]:
            o.config(state='normal' if state=='idle' and not self.editing else 'disabled')
    def audio(self,data,frames,t,status):
        if status: self.bad=True
        if len(self.buf)<32000*60: self.buf.extend(data)
    def stop(self):
        if self.stream:
            s,self.stream=self.stream,None
            try: s.abort()
            finally: s.close()
    def toggle(self,dest):
        if getattr(self,'editing',False): return
        try:
            if self.state=='idle':
                import sounddevice as sd
                self.record_target=dest or target()
                self.focus_changed=False
                self.dest=dest if self.auto.get() and dest and dest[0]!=u.GetAncestor(self.r.winfo_id(),2) else None
                self.dest_owner=owner(self.dest)
                if self.dest_owner and self.dest_owner[0][0]==os.getpid():
                    self.dest=self.dest_owner=None
                self.ask_review=self.review.get()
                if self.indicator: self.indicator.review=self.ask_review
                self.buf=bytearray()
                self.pending=None
                self.preview=''
                self.sparse=self.language.get()=='自动检测' and self.light.get()
                self.dictionary_error=False
                try: self.terms=rules()
                except (OSError,UnicodeError):
                    self.terms=None
                    self.dictionary_error=True
                self.committed=''
                self.split_result=None
                self.history=bytearray()
                self.split=0
                self.scanned=0
                self.quiet=0
                self.hot_peak=0
                self.last_size=0
                self.next_label=0
                self.bad=self.dictionary_error
                self.stream=sd.RawInputStream(samplerate=16000,channels=1,dtype='int16',latency='low',callback=self.audio)
                self.stream.start()
                self.started=time.monotonic()
                if self.alt_start:
                    try: self.make_bar()
                    except Exception: self.clear_bar()
                self.setstate('rec')
                self.say('● 正在录音')
                self.engine.start(LANGUAGES[self.language.get()])
            elif self.state=='rec':
                self.stop()
                self.setstate('busy')
                self.say('正在本地识别…')
                self.process_audio()
        except Exception as e:
            self.cancel('启动或录音失败，请检查麦克风及权限。'+type(e).__name__,failed=True)
    def cancel(self,msg='已取消',*,failed=False):
        try: self.stop()
        except Exception: pass
        keep=failed and self.alt_bar and self.alt_bar.engaged
        if not keep: self.clear_bar()
        self.buf=bytearray()
        self.history=None
        self.split_result=None
        self.pending=None
        self.engine.close()
        self.setstate('idle')
        if keep:
            # A decoder failure must not discard an ongoing edit or learn a partial result.
            self.dest=None
            self.ask_review=self.sent=False
            self.source_text=''
            self.counted=set()
            self.private_result=self.last_alt=True
            self.open_mini('',None,focus=False)
            return self.say('识别未完成，手改文字已保留，可保存或复制')
        self.say(msg)
        self.notice('已停止',msg)
    def notice(self,title,line):
        self.clear_bar()
        if self.indicator:
            self.indicator.show(title,line)
        self.hide_at=time.monotonic()+(8 if title in ('听写结果','未自动输入') else 5)
    def find_pause(self):
        # 20 ms PCM frames. Split only within a sustained quiet gap.
        quiet_frames=45 if self.sparse else 17
        while self.scanned+640<=len(self.buf):
            block=self.buf[self.scanned:self.scanned+640]
            self.scanned+=640
            peak=max(abs(n) for n in memoryview(block).cast('h'))
            self.hot_peak=max(peak,self.hot_peak)
            if peak<min(220,max(7,self.hot_peak*.09)):
                self.quiet+=1
            else:
                self.quiet=0
            if self.quiet>=quiet_frames and self.scanned>=144000:
                return self.scanned-5120
        return 0
    def joined(self,text):
        prefix=self.committed
        space=' ' if prefix and text and prefix[-1].isascii() and text[0].isascii() else ''
        return prefix+space+text
    def polish(self,text,final=False):
        # Keep manual dictionary entries authoritative, including stream mode
        # where the worker has already applied them in its final pass.
        fast=final and self.light.get() and getattr(self.engine,'lang',None)=='stream'
        if not safe_text(text): return ' '.join(text.split())
        text=clean(text,self.fillers.get(),apply_terms=False)
        manual=self.terms
        if self.light.get() and not fast:
            fixed=contextual_words(text)
            if not manual or (not manual[0].search(text) and not any(v in text for v in manual[1].values())):
                text=fixed
        if manual and not fast: text=replace_terms(text,manual)
        if not manual: return self.book.apply(text)
        # Protect dictionary outputs even when they coincide with a learned source.
        if not any(value in text for value in manual[1].values()): return self.book.apply(text)
        parts=re.split('('+'|'.join(re.escape(s) for s in sorted(set(manual[1].values()),key=len,reverse=True))+')',text)
        return ''.join(self.book.apply(s) if i%2==0 else s for i,s in enumerate(parts))
    def process_audio(self):
        # Limit preview work to one short window. Never type interim hypotheses.
        if not self.engine.ready or self.pending:
            try:
                result=self.engine.read()
            except (EOFError,OSError,RuntimeError):
                if self.pending!='whole': raise
                result=(False,'')
            if result:
                ok,text=result
                if not ok and self.pending=='whole':
                    # The optional second pass must never lose a complete first pass.
                    self.engine.close()
                    ok,text=True,''
                if not ok: return self.cancel(text,failed=True)
                kind=self.pending
                self.pending=None
                marks=None
                if isinstance(text,tuple): text,marks=text
                if not any(ch.isalnum() for ch in text): text=''
                if kind in ('final','whole','tail'):
                    if kind=='tail' and text:
                        try:
                            self.engine.submit(bytes(self.history+self.buf),'' if self.sparse else None)
                        except (EOFError,OSError,RuntimeError,MemoryError):
                            self.engine.close()
                        else:
                            self.split_result=(text,marks)
                            self.pending='whole'
                            self.history=None
                            self.buf.clear()
                            return
                    if kind=='whole':
                        tail,split_marks=self.split_result
                        self.split_result=None
                        if covers_both(self.committed,tail,text): full=text
                        else: full,marks=self.joined(tail),split_marks
                    else: full=self.joined(text)
                    self.buf.clear()
                    self.history=None
                    return self.result(True,sparse_punctuation(full,marks=marks) if self.sparse else full)
                if kind=='chunk' and text:
                    self.committed=self.joined(text)
                    if self.history is not None:
                        if len(self.history)+self.split<=32000*16:
                            self.history.extend(self.buf[:self.split])
                        else: self.history=None
                    del self.buf[:self.split]
                    self.scanned=self.quiet=self.last_size=0
                    self.hot_peak=0
                if text:
                    caption=self.committed if kind=='chunk' else self.joined(text)
                    if self.sparse: caption=sparse_punctuation(caption,preview=True,marks=marks)
                    caption=self.polish(caption)
                    if self.preview!=caption:
                        self.preview=caption
                        self.next_label=0
        if not self.engine.ready or self.pending: return
        if self.engine.lang=='stream':
            final=self.state=='busy'
            end=len(self.buf)
            if final or end-self.last_size>=960:
                flag=int(final) | (2 if self.light.get() else 0)
                self.engine.submit(bytes([flag])+bytes(self.buf[self.last_size:end]))
                self.last_size=end
                self.pending='final' if final else 'preview'
                if final: self.buf.clear()
            return
        prefix=self.committed if self.sparse else None
        if self.state=='busy':
            self.engine.submit(bytes(self.buf),prefix)
            if self.history and len(self.history)+len(self.buf)<=32000*16:
                self.pending='tail'
            else:
                self.buf.clear()
                self.pending='final'
                self.history=None
        elif len(self.buf)-self.last_size>=12800:
            self.last_size=len(self.buf)
            self.split=self.find_pause()
            if self.split:
                self.engine.submit(bytes(self.buf[:self.split]),prefix)
                self.pending='chunk'
            else:
                # Keep more context while waiting for a longer pause in mixed speech.
                window=320000 if self.sparse else 160000
                self.engine.submit(bytes(self.buf[-window:]),prefix)
                self.pending='preview'
    def result(self,ok,s):
        self.setstate('idle')
        if not ok: return self.cancel(s,failed=True)
        engaged=self.alt_bar and self.alt_bar.engaged
        private=not safe_text(s)
        detected=bool(s)
        if detected: s=self.polish(s,True)
        if not s and not detected and not engaged:
            self.notice('没有识别到文字','请检查麦克风或靠近一点再说')
            return self.say('未检测到清晰语音，上次结果已保留')
        if not s and not engaged:
            self.notice('只听到语气词','本次未输入，已保留上次结果')
            return self.say('已略过语气词，上次结果已保留')
        if s: self.write_main(s)
        self.source_text=s
        self.private_result=not s or private or not safe_text(s)
        self.counted=set()
        self.sent=False
        self.last_alt=bool(self.alt_bar)
        if self.ask_review:
            self.ask_review=False
            away=self.left_recording() or (self.focus_changed and not self.active_bar())
            if away and engaged:
                # Keep unfinished typing visible without taking focus from a new window.
                return self.open_mini(s,None,focus=False)
            if away:
                self.notice('未自动输入',s)
                return self.say('焦点已变化，点击浮窗文字可继续校对')
            return self.open_mini(s,None if self.bad or self.focus_changed else self.dest)
        self.clear_bar()
        title='未自动输入'
        if self.bad: self.say('音频或词典读取异常，请核对后手动复制')
        elif (self.dest and self.dest_owner and not self.focus_changed and self.dest==target()
              and owner(self.dest)==self.dest_owner and self.emit_text(self.dest,s)):
            title='听写结果'
            self.sent=True
            self.say('已尝试输入。如果没有出字，可勾选「兼容粘贴」再试')
        else: self.say('已保留文字，请核对后复制')
        if not self.bad:
            self.accept_edit(s)
            if self.book.error: self.say(self.book.error)
        self.notice(title,s)
    def tick(self):
        try:
            while not self.events.empty():
                kind,dest=self.events.get_nowait()
                if kind=='error':
                    self.say('右 Alt 未启用，请重新启动轻听')
                    self.r.deiconify()
                elif kind=='ready' and self.tray:
                    self.tray.g.SetWindowText(self.tray.h,'QingTing Ready')
                elif kind=='show':
                    self.r.deiconify()
                    self.r.lift()
                elif kind=='copy' and self.indicator and dest is self.indicator.result:
                    copied=self.copy_result(dest[1])
                    self.indicator.copy_feedback(dest,copied)
                elif kind=='edit' and self.indicator and dest is self.indicator.result:
                    self.edit_last()
                elif (kind=='review_now' and self.state=='rec' and self.indicator
                      and dest is self.indicator.live_ticket):
                    self.ask_review=True
                    self.toggle(None)
                elif kind=='exit': return self.quit()
                elif kind=='exit_idle' and self.state=='idle' and not self.editing: return self.quit()
                elif kind=='toggle': self.hotkey(dest)
            self.watch_review_focus()
            if self.state in ('rec','busy') and self.left_recording():
                self.dest=None
                self.focus_changed=True
            if self.state=='rec':
                elapsed=time.monotonic()-self.started
                self.process_audio()
                if self.state=='rec' and elapsed>=self.next_label:
                    self.next_label=elapsed+.13
                    header='●  正在听写    %02d / 60 秒    ·    右 Alt 结束'%elapsed
                    self.say(header)
                    if self.indicator or self.alt_bar:
                        samples=memoryview(bytes(self.buf[-3200:])).cast('h')
                        peak=max((abs(v) for v in samples),default=0)
                        level=min(1,(peak/8000)**.6)
                        if self.alt_bar:
                            self.alt_bar.render(self.preview,elapsed,level)
                        else:
                            self.indicator.show(header,self.preview or ('正在加载语音模型…' if not self.engine.ready else '正在听…'),level)
                if self.state=='rec' and elapsed>=60: self.toggle(None)
            elif self.state=='busy':
                self.process_audio()
            else:
                if self.engine.proc and not self.engine.ready:
                    answer=self.engine.read()
                    if answer: self.cancel(answer[1])
                self.engine.release_idle()
                if self.hide_at and time.monotonic()>=self.hide_at:
                    if self.indicator: self.indicator.show('')
                    self.hide_at=0
        except Exception as e: self.cancel('处理失败，已停止。'+type(e).__name__,failed=True)
        self.r.after(8 if self.state=='busy' else 15 if self.state=='rec' else 25,self.tick)
    def quit(self):
        self.cancel()
        if self.tray: self.tray.close()
        self.r.destroy()

def main():
    global tk
    try:
        import tkinter as tk
        silent='--silent' in sys.argv
        kernel=c.WinDLL('kernel32',use_last_error=True)
        kernel.CreateMutexW.restype=w.HANDLE
        instance=kernel.CreateMutexW(None,False,'Local\\QingTingDesktopHotkey')
        if instance and c.get_last_error()==183:
            if not silent:
                import win32gui as g
                h=g.FindWindow(Tray.name,None)
                if h: g.PostMessage(h,0x8052,0,0)
            raise SystemExit
        u.SetProcessDPIAware()
        # A fresh checkout has no personal dictionary. Never overwrite an existing one.
        dictionary = Path(__file__).with_name('词典.txt')
        if not dictionary.exists():
            dictionary.touch(exist_ok=True)
        root=tk.Tk()
        root.withdraw()
        app=App(root)
        app.tray=Tray(app)
        root.protocol('WM_DELETE_WINDOW',root.withdraw)
        if not silent: root.deiconify()
        root.mainloop()
    except Exception as exc:
        u.MessageBoxW(None,'启动失败，请检查本机 Python 环境。'+str(exc),'轻听',16)

if __name__=='__main__':
    main()

