"""Local UI for the dictation caption and editor."""
import ctypes as c
from ctypes import wintypes as w
from functools import lru_cache
import os,struct
from PIL import Image,ImageFont,ImageDraw,ImageFilter
import win32api as api,win32gui as g

@lru_cache(24)
def font(px,bold=False):
    return ImageFont.truetype(os.path.join(os.environ['WINDIR'],'Fonts','msyhbd.ttc' if bold else 'msyh.ttc'),px)

def tail(text,face,width):
    if face.getlength(text)<=width: return [text]
    def split(s,limit):
        lo,hi=0,len(s)
        while lo+1<hi:
            m=(lo+hi)//2
            if face.getlength(s[-m:])<=limit: lo=m
            else: hi=m
        n=max(1,lo)
        return s[:-n],s[-n:]
    head,last=split(text,width)
    if face.getlength(head)>width:
        head='…'+split(head,width-face.getlength('…'))[1]
    elif len(head)<len(last)//2:
        n=len(text)//2
        if max(face.getlength(text[:n]),face.getlength(text[n:]))<=width:
            head,last=text[:n],text[n:]
    return [head,last]

@lru_cache(4)
def plate(W,H,S):
    q=lambda n:round(n*S)
    mask=Image.new('L',(W,H))
    box=(q(15),q(10),W-q(15),H-q(20))
    ImageDraw.Draw(mask).rounded_rectangle(box,q(19),fill=255)
    shadow=Image.new('RGBA',mask.size,(7,10,22,0))
    shadow.putalpha(mask.filter(ImageFilter.GaussianBlur(q(6))).point(lambda a:a*0.30))
    img=Image.new('RGBA',mask.size)
    img.paste(shadow,(0,q(4)))
    panel=Image.new('RGBA',mask.size)
    dr=ImageDraw.Draw(panel)
    dr.rounded_rectangle(box,q(19),fill='#191b24',outline='#414450',width=max(1,q(.8)))
    return Image.alpha_composite(img,panel)

class Indicator:
    def __init__(self,events=None):
        self.g=g
        self.events=events
        self.result=None
        self.live_ticket=None
        self.review=False
        self.feedback='复制'
        wc=g.WNDCLASS()
        wc.hInstance=api.GetModuleHandle(None)
        wc.lpszClassName='QingTingCaption'
        wc.lpfnWndProc=self.window_proc
        g.RegisterClass(wc)
        self.h=g.CreateWindowEx(0x080800A8,wc.lpszClassName,'',0x80000000,0,0,1,1,0,0,wc.hInstance,None)
        self.scale=c.windll.user32.GetDpiForSystem()/96*.80
        self.visible=False
        self.levels=[0]*7
        self.dc=g.CreateCompatibleDC(0)
        self.bitmap=None
        self.size=None

    def hit(self,x,y):
        if not self.size: return None
        x,y=x/self.scale,y/self.scale
        right,height=(n/self.scale for n in self.size)
        if 15<=y<=50:
            if self.result:
                if right-97<=x<=right-23: return 'copy'
                if right-169<=x<right-97: return 'edit'
            if self.live_ticket and right-256<=x<=right-141: return 'review_now'
        if self.result and 28<=x<=right-28 and 50<y<height-21: return 'edit'

    def window_proc(self,h,msg,wp,lp):
        if self.result or self.live_ticket:
            if msg==0x84:
                x,y=g.ScreenToClient(h,(c.c_short(lp).value,c.c_short(lp>>16).value))
                return 1 if self.hit(x,y) else -1
            if msg==0x21: return 3  # MA_NOACTIVATE
            if msg==0x20:
                g.SetCursor(g.LoadCursor(0,32649))
                return 1
            if msg==0x201:
                # Post actions only. Never call Tk or run a modal loop in a native callback.
                action=self.hit(c.c_short(lp).value,c.c_short(lp>>16).value)
                if action: self.events.put((action,self.result or self.live_ticket))
                return 0
        return g.DefWindowProc(h,msg,wp,lp)

    def copy_feedback(self,result,ok):
        if self.result is not result: return
        self.feedback='已复制' if ok else '重试'
        x,y,_,_=g.GetWindowRect(self.h)
        self.present(self.draw(*result,self.size[0]),x,y)

    def draw(self,title,text,width,level=0):
        live=title.startswith('●')
        S=self.scale
        q=lambda v:round(S*v)
        face=font(q(18))
        lines=tail(' '.join(text.split())[-180:],face,width-q(84))
        H=q(108 if len(lines)==1 else 134)
        img=plate(width,H,S).copy()
        d=ImageDraw.Draw(img)
        def label(x,y,s,sz,color,bold=False,anchor='lm'):
            d.text((q(x),q(y)),s,font=font(q(sz),bold),fill=color,anchor=anchor)
        if live:
            self.levels=self.levels[1:]+[level]
            for j,a in enumerate(self.levels):
                half=(.4+.6*a)*[4,7,10,6,9,6,4][j]
                x=35+j*4.6
                d.rounded_rectangle((q(x),q(34-half),q(x+2.3),q(34+half)),q(1.2),fill=['#77ead8','#79e5e5','#81dbef','#93ccff','#a6b9ff','#b6acff','#caacff'][j])
            label(77,33,'听写中',13,'#a7e5e4',True)
            secs=next((int(n) for n in title.split() if n.isdigit()),0)
            label(129,33,'%02d:%02d'%divmod(secs,60),13,'#a6aab9')
            right=width/S-35
            d.rounded_rectangle((q(right-214),q(19),q(right-112),q(47)),q(8),fill='#243e40',outline='#396062')
            label(right-163,33,'结束并编辑',14,'#99f0db',True,'mm')
            d.rounded_rectangle((q(right-96),q(23),q(right-38),q(45)),q(6),fill='#2c2e39',outline='#454855')
            label(right-67,33,'右 Alt',12,'#e3e5f1',anchor='mm')
            label(right,33,'校对' if self.review else '结束',13,'#b4b9c9',anchor='rm')
        else:
            ok=title.startswith('听写结果')
            tint='#80e0ca' if ok else '#c5baff' if '整理' in title else '#ffca93'
            d.ellipse((q(35),q(30),q(42),q(37)),fill=tint)
            label(52,33,'听写结果' if ok else title.split('·')[0].strip(),13,tint,True)
            if title in ('听写结果','未自动输入','已保存','已复制'):
                right=width/S-30
                d.rounded_rectangle((q(right-131),q(19),q(right-71),q(47)),q(8),fill='#2e3143',outline='#484f68')
                label(right-101,33,'编辑',14,'#c8d0ff',True,'mm')
                d.rounded_rectangle((q(right-60),q(20),q(right),q(46)),q(8),fill='#243e40',outline='#396062')
                label(right-30,33,self.feedback,14,'#99f0db',True,'mm')
        for j,s in enumerate(lines):
            y=62+j*26
            label(35,y,s,18,'#f7f8ff')
        if live and text and not text.endswith('…'):
            x=q(39)+round(face.getlength(lines[-1]))
            d.rounded_rectangle((x,q(y-9),x+q(2),q(y+10)),q(1),fill='#98e5da')
        return img

    def present(self,img,x,y):
        W,H=img.size
        if self.size!=img.size:
            info=struct.pack('<IiiHHIIiiII',40,W,-H,1,32,0,0,0,0,0,0)
            bits=c.c_void_p()
            create=c.windll.gdi32.CreateDIBSection
            create.restype=w.HANDLE
            bitmap=create(w.HDC(self.dc),info,0,c.byref(bits),None,0)
            if not bitmap: raise c.WinError()
            g.SelectObject(self.dc,bitmap)
            if self.bitmap: g.DeleteObject(self.bitmap)
            self.bitmap,self.bits,self.size=bitmap,bits,img.size
        raw=img.convert('RGBa').tobytes('raw','BGRa')
        c.memmove(self.bits,raw,len(raw))
        g.UpdateLayeredWindow(self.h,0,(x,y),(W,H),self.dc,(0,0),0,(0,0,255,1),2)
        if not self.visible:
            g.SetWindowPos(self.h,-1,x,y,W,H,0x50)
            self.visible=True
    def show(self,msg,line='',level=0):
        result=(msg,line) if self.events is not None and msg in ('听写结果','未自动输入','已保存','已复制') and line else None
        live=(self.live_ticket or object()) if self.events is not None and msg.startswith('●') else None
        if bool(self.result or self.live_ticket)!=bool(result or live):
            g.SetWindowLong(self.h,-20,0x08080088 if result or live else 0x080800A8)
        self.result=result
        self.live_ticket=live
        self.feedback='复制'
        if not msg:
            self.levels=[0]*7
            self.visible=False
            g.ShowWindow(self.h,0)
            return
        if not self.visible:
            mon=api.MonitorFromWindow(g.GetForegroundWindow() or g.GetDesktopWindow(),2)
            self.bounds=api.GetMonitorInfo(mon)['Work']
        l,t,r,b=self.bounds
        width=min(r-l,round(530*self.scale))
        img=self.draw(msg,line,width,level)
        self.present(img,(l+r-width)//2,b-img.height-round(12*self.scale))

def editor(app,r):
    import tkinter as tk
    from PIL import ImageTk
    from pathlib import Path
    S=c.windll.user32.GetDpiForSystem()/96
    q=lambda x:round(x*S)
    bg='#15171f'
    card='#1f222e'
    accent='#92e8d9'
    ink='#f3f5ff'
    muted='#a4aac2'
    r.title('轻听')
    ico=Path(__file__).with_name('qingting.ico')
    r.iconbitmap(str(ico))
    def titlebar():
        hwnd=w.HWND(c.windll.user32.GetAncestor(r.winfo_id(),2))
        for prop,val in [(20,1),(35,0x1f1715)]:
            c.windll.dwmapi.DwmSetWindowAttribute(hwnd,prop,c.byref(c.c_int(val)),4)
    r.after_idle(titlebar)
    r.configure(bg=bg)
    r.resizable(False,False)
    r.option_add('*Font','{Microsoft YaHei UI} 10')
    def put(widget,x,y,width,height):
        widget.place(x=q(x),y=q(y),width=q(width),height=q(height))
        return widget
    base=tk.Label(r,bd=0,padx=0,pady=0,bg=bg,highlightthickness=0)
    base.pack()
    def roundbox(d,box,rad,color,border=None):
        d.rounded_rectangle(tuple(q(v) for v in box),q(rad),fill=color,outline=border,width=q(1))
    art=Image.new('RGB',(q(524),q(462)),bg)
    d=ImageDraw.Draw(art)
    def tag(x,y,s,sz,color,bold=False):
        d.text((q(x),q(y)),s,anchor='lm',font=font(q(sz),bold),fill=color)
    icon=Image.open(ico).convert('RGBA').resize((q(41),q(41)),Image.Resampling.LANCZOS)
    art.paste(icon,(q(20),q(17)),icon)
    tag(70,36,'轻听',21,ink,True)
    d.ellipse((q(131),q(34),q(137),q(40)),fill=accent)
    tag(145,36,'本地听写',12,muted)
    roundbox(d,(22,74,502,284),17,card,'#333745')
    tag(40,98,'听写内容',14,ink,True)
    d.line((q(40),q(242),q(484),q(242)),fill='#363a49',width=q(1))
    d.line((q(24),q(385),q(500),q(385)),fill='#2a2e3a',width=q(1))
    roundbox(d,(198,408,258,434),6,'#242733','#404454')
    tag(212,420,'右 Alt',12,'#e1e5f9',True)
    tag(267,420,'开始 / 结束',12,muted)
    base.art=ImageTk.PhotoImage(art)
    base.config(image=base.art)
    class Control(tk.Button):
        def __init__(self,x,y,width,height,title,cmd,style='plain',var=None):
            self.title,self.style,self.var=title,style,var
            self.w,self.h=width,height
            self.hot=False
            self.surface=card if style=='copy' else bg
            super().__init__(base,command=cmd,relief='flat',overrelief='flat',bd=0,highlightthickness=0,padx=0,pady=0,cursor='hand2',bg=self.surface,activebackground=self.surface,disabledforeground='',takefocus=True)
            put(self,x,y,width,height)
            self.bind('<Enter>',lambda e:self.hover(True))
            self.bind('<Leave>',lambda e:self.hover(False))
            self.bind('<FocusIn>',lambda e:self.draw())
            self.bind('<FocusOut>',lambda e:self.draw())
            if var: var.trace_add('write',lambda *_:self.draw())
            self.draw()
        def hover(self,v):
            self.hot=v
            self.draw()
        def config(self,**kw):
            self.title=kw.pop('text',self.title)
            super().config(**kw)
            self.draw()
        def draw(self):
            disabled=self.cget('state')=='disabled'
            hot=self.hot and not disabled
            width,height=self.w,self.h
            img=Image.new('RGB',(q(width),q(height)),self.surface)
            pen=ImageDraw.Draw(img)
            cy=height/2
            if disabled and self.title=='取消':
                self.place_forget()
                self.photo=ImageTk.PhotoImage(img)
                super().config(image=self.photo)
                return
            if self.title=='取消': put(self,174,400,174,44)
            color=ink
            cx=width/2
            if self.style=='toggle':
                on=self.var.get()
                roundbox(pen,(1,cy-8,29,cy+8),8,('#baffef' if hot else accent) if on else '#505467')
                x=21 if on else 9
                pen.ellipse((q(x-5.5),q(cy-5.5),q(x+5.5),q(cy+5.5)),fill='#161b24' if on else '#e8ebfa')
                cx=67
            elif self.style=='record':
                stop=self.title=='结束录音'
                roundbox(pen,(0,0,width-1,height-1),12,'#ffada8' if stop else '#b6fff2' if hot else accent)
                color='#122629'
                cx+=11
                if stop: roundbox(pen,(25,cy-6,37,cy+6),3,'#632932')
                else:
                    roundbox(pen,(27,cy-9,34,cy+2),4,'#122629')
                    pen.arc((q(24),q(cy-6),q(37),q(cy+6)),0,180,fill='#122629',width=q(1.4))
                    pen.line((q(30.5),q(cy+6),q(30.5),q(cy+9)),fill='#122629',width=q(1.4))
            elif self.style=='menu':
                roundbox(pen,(0,0,width-1,height-1),10,'#343848' if hot else '#242733','#373b4b')
                cx-=8
                pen.line([(q(width-23),q(cy-2)),(q(width-19),q(cy+2)),(q(width-15),q(cy-2))],fill=muted,width=q(1.4))
            else:
                if hot: roundbox(pen,(0,0,width-1,height-1),9,'#343848')
                color='#c0c8ee' if self.style=='copy' else muted
            if self.focus_get()==self: roundbox(pen,(1,1,width-2,height-2),10,None,'#838ecf')
            pen.text((q(cx),q(cy-1)),self.title,anchor='mm',font=font(q(14),self.style=='record'),fill='#999eaf' if disabled else color)
            self.photo=ImageTk.PhotoImage(img)
            super().config(image=self.photo)
    app.text=put(tk.Text(base,wrap='char',relief='flat',bd=0,highlightthickness=0,bg=card,fg=ink,undo=True,spacing3=q(5),insertbackground=accent,selectbackground='#414f77',selectforeground=ink,font=('Microsoft YaHei UI',-q(15))),40,123,444,110)
    app.status=put(tk.Label(base,anchor='w',bg=card,fg=muted,font=('Microsoft YaHei UI',-q(12)),text='语音仅在本机处理，不保存录音'),38,248,448,29)
    # The empty editor has its own illustration. It never becomes part of the text.
    import math
    wave=Image.new('RGB',(q(444)*2,q(110)*2),card)
    pen=ImageDraw.Draw(wave)
    for j in range(73):
        t=j/72
        env=sum(h*math.exp(-((t-x)/sigma)**2) for x,h,sigma in [(.21,7,.075),(.38,20,.07),(.50,29,.045),(.62,18,.075),(.77,8,.045)])
        h=1.1+env*(.68+.32*math.cos(j*2.45))
        x=222+(j-36)*4.7
        col=tuple(round((v*(1-t)+z*t)*min(1,.35+3.3*min(t,1-t))) for v,z in zip((95,243,214),(194,150,255)))
        pen.rounded_rectangle(tuple(round(pos*S*2) for pos in (x-1.25,37-h,x+1.25,37+h)),q(3),fill=col)
    wave=wave.resize((q(444),q(110)),Image.Resampling.LANCZOS)
    ImageDraw.Draw(wave).text((q(222),q(87)),'说话后，文字会显示在这里',anchor='mm',font=font(q(14)),fill='#c9cee2')
    base.wave=ImageTk.PhotoImage(wave)
    empty=tk.Label(base,image=base.wave,bg=card,bd=0,padx=0,pady=0,highlightthickness=0,cursor='xterm')
    def update_empty(event=None):
        if event and event.type==tk.EventType.VirtualEvent:
            if not app.text.edit_modified():return
            app.text.edit_modified(False)
        if app.state=='idle' and not app.text.get('1.0','end-1c') and r.focus_get()!=app.text:
            put(empty,40,123,444,110)
            empty.lift()
        else: empty.place_forget()
    app.update_empty=update_empty
    empty.bind('<Button-1>',lambda e:(empty.place_forget(),app.text.focus_set()))
    app.text.bind('<<Modified>>',update_empty)
    app.text.bind('<FocusIn>',lambda e:empty.place_forget())
    app.text.bind('<FocusOut>',lambda e:r.after_idle(update_empty))
    app.text.configure(exportselection=False)
    def select_all(event=None):
        app.text.tag_add('sel','1.0','end-1c')
        return 'break'
    def copy_text(event):
        app.copy()
        return 'break'
    menu=tk.Menu(app.text,tearoff=False,bg=card,fg=ink,activebackground='#373f56',activeforeground=ink)
    menu.add_command(label='复制',accelerator='Ctrl+C',command=app.copy)
    menu.add_command(label='复制全文',command=lambda:app.copy(True))
    menu.add_separator()
    menu.add_command(label='全选',accelerator='Ctrl+A',command=select_all)
    def context_menu(event):
        app.text.focus_set()
        menu.entryconfigure(0,label='复制选中内容' if app.text.tag_ranges('sel') else '复制')
        menu.tk_popup(event.x_root,event.y_root)
        return 'break'
    app.text.bind('<Control-c>',copy_text)
    app.text.bind('<Control-a>',select_all)
    app.text.bind('<Button-3>',context_menu)
    update_empty()
    app.minibtn=Control(226,84,92,29,'小窗编辑',app.edit_last,'copy')
    app.correctbtn=Control(323,84,90,29,'记住纠错',app.correct,'copy')
    Control(419,84,64,29,'复制',app.copy,'copy')
    app.opts=[]
    for x,title,var in [(38,'自动输入',app.auto),(209,'兼容粘贴',app.paste),(373,'轻整理',app.light)]:
        app.opts.append(Control(x,295,108,35,title,lambda v=var:v.set(not v.get()),'toggle',var))
    for x,title,var in [(38,'先校对',app.review),(209,'词语记忆',app.learn),(373,'少语气词',app.fillers)]:
        app.opts.append(Control(x,336,108,35,title,lambda v=var:v.set(not v.get()),'toggle',var))
    app.opts.append(Control(234,20,140,35,'常用词与纠错',app.show_memory,'menu'))
    app.paste.trace_add('write',lambda *_:app.say('兼容粘贴会用识别文字覆盖剪贴板' if app.paste.get() else '直接输入，不使用剪贴板'))
    popup=tk.Menu(r,tearoff=False,bg=card,fg=ink,activebackground='#373f56',activeforeground=ink)
    def select(s):
        app.language.set(s)
        lang.config(text=s)
    for name in ('极速中文','中文','英文','自动检测'):
        popup.add_command(label=name,command=lambda s=name:select(s))
    lang=Control(390,20,112,35,app.language.get(),lambda:popup.tk_popup(lang.winfo_rootx(),lang.winfo_rooty()+lang.winfo_height()),'menu')
    app.opts.append(lang)
    app.record=Control(23,400,144,44,'开始录音',lambda:app.toggle(None),'record')
    app.cancelbtn=Control(174,400,174,44,'取消',app.cancel)
    app.cancelbtn.config(state='disabled')
    app.opts.append(Control(407,400,94,44,'个人词典',lambda:os.startfile(str(Path(__file__).with_name('词典.txt')))))





