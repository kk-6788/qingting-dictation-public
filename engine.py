import multiprocessing as mp
import os, time, re
from pathlib import Path
from speech_text import reduce_fillers
from wordbook import safe_text

def room():
    import ctypes as c
    mem=(c.c_uint64*8)()
    mem[0]=64
    if not c.windll.kernel32.GlobalMemoryStatusEx(mem): return 0
    return min(mem[2],mem[4])//1048576

def consensus(primary,others):
    # Change a single aligned character only with matching context on both sides.
    a,b=others
    protected='零一二三四五六七八九十百千万亿两不没别勿未无否'
    out=list(primary)
    for i in range(min(len(primary),len(a),len(b))-2):
        if a[i]!=b[i] or a[i]==primary[i]: continue
        if any(ch in protected or not '一'<=ch<='鿿' for ch in (primary[i],a[i])): continue
        left=slice(max(0,i-3),i)
        right=slice(i+1,i+3)
        if all(primary[k]==a[k]==b[k] for k in (left,right)):
            out[i]=a[i]
    return ''.join(out)

class NoiseFilter:
    """Causal 32 ms overlap-add. Learn a broadband floor only on flat spectra."""
    def __init__(self,np):
        self.np=np
        self.win=np.sqrt(np.hanning(513)[:-1]).astype('float32')
        self.left=np.zeros(256,'float32')
        self.buf=np.zeros(256,'float32')
        self.history=[]
        self.floor=None
        self.first=True
        self.active=False
        self.ahead=0
    def process(self,x,end):
        # Clean input goes straight through. When the floor becomes measurable,
        # skip samples already delivered while the filter was warming up.
        y=self.push(x,end)
        if not self.active and self.floor is None:
            self.ahead+=len(x)-len(y)
            return x
        self.active=True
        skip=min(self.ahead,len(y))
        self.ahead-=skip
        return y[skip:]
    def push(self,x,end=False):
        np=self.np
        data=np.concatenate((self.buf,x))
        available=len(data)
        if end: data=np.pad(data,(0,512))
        n=(len(data)-256)//256
        if not n:
            self.buf=data
            return np.empty(0,'float32')
        frames=np.lib.stride_tricks.sliding_window_view(data,512)[::256]
        self.buf=data[n*256:].copy()
        z=np.fft.rfft(frames*self.win)
        power=z.real**2+z.imag**2
        band=power[:,5:235]+1e-12
        flat=np.exp(np.mean(np.log(band),axis=1))/np.mean(band,axis=1)
        for i in range(n):
            if flat[i]>.39:
                self.history.append(power[i].copy())
                self.history=self.history[-24:]
                if len(self.history)>=6:
                    level=np.mean(self.history,axis=0)
                    self.floor=np.convolve(level,[.1,.2,.4,.2,.1],'same') if np.mean(level)>.0003 else None
            if self.floor is not None:
                ratio=self.floor/(power[i]+1e-10)
                z[i]*=np.maximum(.16,1-1.5*ratio)
        y=np.fft.irfft(z)*self.win
        out=y[:,:256].copy()
        out[0]+=self.left
        out[1:]+=y[:-1,256:]
        self.left=y[-1,256:].copy()
        start=256 if self.first else 0
        self.first=False
        return out.reshape(-1)[start:available if end else None].astype('float32')


def online(pipe,so,np):
    from sentence import Context,fix_words,fallback
    model=so.OnlineRecognizer.from_zipformer2_ctc(
        model='stream/model.int8.onnx',tokens='stream/tokens.txt',num_threads=2)
    stream=None
    editor=None
    if room()>=620:
        try: editor=Context(so)
        except (OSError,RuntimeError,ValueError,MemoryError): pass
    pipe.send((True,None))
    while True:
        packet=pipe.recv_bytes()
        final=packet[0]&1
        light=bool(packet[0]&2)
        if stream is None:
            stream=model.create_stream()
            noise=NoiseFilter(np)
            # Same acoustic weights, three staggered chunk boundaries.
            helpers=[model.create_stream(),model.create_stream()]
            for h,pad in zip(helpers,(3520,7680)):
                h.accept_waveform(16000,np.zeros(pad,dtype='float32'))
            shown=''
            total=0
            peak=0
            onset=[]
            try: terms=rules()
            except (OSError,UnicodeError): terms=None
            if editor:
                editor.previous_raw=editor.previous=editor.punctuated=''
        x=np.frombuffer(packet,dtype='<i2',offset=1).astype('float32')/32768
        # Filter the primary track only, preserve independent unfiltered evidence.
        filtered=noise.process(x,bool(final))
        if len(filtered): stream.accept_waveform(16000,filtered)
        if len(x):
            if not final:
                for h in helpers: h.accept_waveform(16000,x)
            total+=len(x)
            peak=max(peak,np.max(np.abs(x)))
            if onset is not None and total<=12800:
                onset.append(x)
        if final:
            stream.accept_waveform(16000,np.zeros(11200,dtype='float32'))
            stream.input_finished()
        while model.is_ready(stream): model.decode_stream(stream)
        text=model.get_result(stream).strip()
        if not final:
            for h in helpers:
                while model.is_ready(h): model.decode_stream(h)
        candidates=[model.get_result(h).strip() for h in helpers]
        text=consensus(text,candidates)
        if not final:
            # A supplemental lane may extend a caption, never rewrite its prefix.
            best=text
            for draft in candidates:
                if len(text)>=4 and not draft.startswith(text):
                    end=draft.rfind(text[-4:],max(0,len(draft)-10))
                    if end<0: continue
                    draft=text+draft[end+4:]
                if len(draft)>=2 and len(draft)>len(best) and draft.startswith(text):
                    best=draft
            if shown.startswith(best): best=shown
            text=best
        # A single early preview, on a separate stream so the final text is unaffected.
        if not final and onset is not None and total>=8000:
            if not text and total<=12800 and peak>=.006:
                early=model.create_stream()
                early.accept_waveform(16000,np.concatenate(onset))
                early.accept_waveform(16000,np.zeros(11200,dtype='float32'))
                early.input_finished()
                while model.is_ready(early): model.decode_stream(early)
                draft=model.get_result(early).strip()
                if len(draft)>=2: text=draft
                del early
            onset=None
        if final:
            if total<4000 or peak<.006: text=''
            stream=onset=helpers=h=noise=None
        else:
            shown=text
        del packet,x,filtered
        if final and text and light and safe_text(text):
            original=text
            try:
                text=replace_terms(text,terms)
                if editor:
                    text=editor.format(text,terms=terms)
                else:
                    from sentence import GUARD
                    if not GUARD.search(text):
                        text=fallback(text if terms and any(v in text for v in terms[1].values()) else fix_words(text))
            except Exception:
                text=original
        pipe.send((True,text))
        # The preview is delivered first. Prepare punctuation while audio accumulates.
        if not final and light and editor and len(text)>=3 and safe_text(text):
            try: editor.format(replace_terms(text,terms),preview=True,terms=terms)
            except Exception: pass
        if final and editor:
            editor.previous_raw=editor.previous=editor.punctuated=''

class BoundaryReview:
    """Look for sentence boundaries without exposing the output to text rewrites."""
    def __init__(self,so):
        self.so=so
        self.model=None

    def review(self,prefix,part):
        # Discard the recognizer's guesses for the second opinion. Count only
        # letters and digits so tokenization and spacing cannot shift a cut.
        text=(prefix+' '+part).strip()
        if not re.search(r'[。，,]|\.(?=\s|[一-鿿])',text.rstrip('。.!?！？,，')):
            return None
        raw=re.sub(r'[。！？!?，,；;、]|\.(?=\s|[一-鿿]|$)',' ',text).strip()
        if not any(ch.isalnum() for ch in raw): return None
        if self.model is None:
            if room()<320 or not Path('punct/model.int8.onnx').is_file(): return None
            so=self.so
            config=so.OfflinePunctuationModelConfig('punct/model.int8.onnx',num_threads=2)
            self.model=so.OfflinePunctuation(so.OfflinePunctuationConfig(config))
        proposed=self.model.add_punctuation(raw)
        seen=[]
        marks={}
        for ch in proposed:
            if ch.isalnum(): seen.append(ch)
            elif ch in '，。！？、；：,!?;': marks[len(seen)]=ch
        if seen!=[ch for ch in text if ch.isalnum()]: return None
        return marks

def prepare_voice(x,np):
    """Keep quiet, modulated speech. Never amplify silence or a steady floor."""
    if len(x)<4800: return None
    frames=x[:len(x)//320*320].reshape(-1,320)
    rms=np.std(frames,axis=1)
    floor,upper=np.percentile(rms,(10,95))
    if len(rms)>160:
        # A short word may occupy less than five percent of a long recording.
        upper=max(upper,np.partition(rms,-8)[-8]*.25)
    if upper<.00016 or upper<1.45*floor: return None
    active=frames[rms>=max(upper*.25,floor*1.35,.00014)]
    if len(active)<4: return None
    # Check for voiced structure before lifting low-level noise. Subsample
    # long utterances so this costs at most 64 small FFTs.
    probe=active[::max(1,(len(active)+63)//64)]
    spec=np.abs(np.fft.rfft(probe*np.hanning(320)))[:,2:130]**2
    flat=np.exp(np.log(spec+1e-16).mean(axis=1))/(spec.mean(axis=1)+1e-16)
    if np.count_nonzero(flat<.25)<max(2,len(probe)//10): return None
    # A little silence at each end gives the non-streaming model context
    # on both sides of a short utterance or a cut made in a longer pause.
    gain=min(.94/max(float(np.max(np.abs(x))),1e-6),.06/float(np.sqrt(np.mean(x*x))))
    return np.pad(x*np.float32(gain),(1600,2240))

def recognize(pipe,lang,with_context=False):
    os.environ['HF_HUB_OFFLINE']='1'
    os.environ['OPENBLAS_NUM_THREADS']='1'
    try:
        import numpy as np
        sv=Path(__file__).resolve().parent/'sv'
        import sherpa_onnx
        os.chdir(sv)
        if lang=='stream': return online(pipe,sherpa_onnx,np)
        model=sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model='model.int8.onnx',tokens='tokens.txt',num_threads=4,
            language=lang or 'auto',use_itn=True)
        # A launcher already in memory may still send plain PCM until restarted.
        reviewer=BoundaryReview(sherpa_onnx) if with_context else None
        pipe.send((True,None))
        while True:
            if reviewer is not None:
                data,prefix=pipe.recv()
            else:
                data,prefix=pipe.recv_bytes(),None
            x=np.frombuffer(data,dtype='<i2').astype('float32')/32768
            del data
            text=''
            x=prepare_voice(x,np)
            if x is not None:
                stream=model.create_stream()
                stream.accept_waveform(16000,x)
                model.decode_stream(stream)
                text=stream.result.text.strip()
                del stream
            del x
            if prefix is not None:
                try: marks=reviewer.review(prefix,text)
                except (RuntimeError,ValueError,MemoryError,OSError): marks=None
                text=(text,marks)
            pipe.send((True,text))
    except (EOFError,BrokenPipeError):
        pass
    except Exception as exc:
        pipe.send((False,'本地识别失败，请检查模型文件。'+type(exc).__name__))

class Engine:
    def __init__(self):
        self.proc=None
        self.deadline=0
        self.next_check=0
    def start(self,lang="stream"):
        if self.proc and self.proc.is_alive() and self.lang==lang: return
        self.close()
        self.lang=lang
        self.ready=False
        self.deadline=time.monotonic()+60
        self.pipe,other=mp.Pipe()
        self.proc=mp.Process(target=recognize,args=(other,lang,lang is None),daemon=True)
        self.proc.start()
        other.close()
    def submit(self,data,prefix=None):
        if self.lang is None: self.pipe.send((data,prefix))
        else: self.pipe.send_bytes(data)
        self.deadline=time.monotonic()+60
    def read(self):
        if self.pipe.poll():
            result=self.pipe.recv()
            self.deadline=time.monotonic()+60
            if result==(True,None):
                self.ready=True
                return None
            return result
        if not self.proc.is_alive() or time.monotonic()>self.deadline:
            raise RuntimeError('识别超时或进程已退出')
    def release_idle(self):
        now=time.monotonic()
        if not self.proc or now<self.next_check: return
        self.next_check=now+5
        free=room()
        idle=now-self.deadline+60
        if self.lang=='stream':
            if idle>=900 or (idle>=20 and free<220): self.close()
            return
        if idle>=900 or (idle>=15 and free<1200) or (idle>=60 and free<1800):
            self.close()
    def close(self):
        if self.proc:
            self.pipe.close()
            self.proc.join(.15)
            if self.proc.is_alive():
                self.proc.terminate()
                self.proc.join(1)
            self.proc.close()
            self.proc=None

def rules():
    pairs={}
    dictionary = Path(__file__).with_name('词典.txt')
    if not dictionary.exists(): return None
    for line in dictionary.read_text(encoding='utf-8-sig').splitlines():
        if not line or line.startswith('#') or '=' not in line: continue
        src,dst=map(str.strip,line.split('=',1))
        if src and dst: pairs[src.casefold()]=dst
    if not pairs: return None
    options=[]
    for src in sorted(pairs,key=len,reverse=True):
        before=r'(?<![a-zA-Z])' if src[0].isascii() and src[0].isalpha() else ''
        after=r'(?![a-zA-Z])' if src[-1].isascii() and src[-1].isalpha() else ''
        options.append(before+re.escape(src)+after)
    return re.compile('|'.join(options),re.I),pairs

def replace_terms(s,terms):
    if not terms: return s
    pattern,pairs=terms
    return pattern.sub(lambda m:pairs.get(m[0].casefold(),m[0]),s)

def clean(s,light=True,apply_terms=True):
    if light:
        s=reduce_fillers(s)
    return ' '.join((replace_terms(s,rules()) if apply_terms else s).split())
