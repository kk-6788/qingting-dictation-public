"""Local word counts and confirmed short corrections. No transcript or audio log."""
from difflib import SequenceMatcher
from pathlib import Path
import gzip,json,os,re,tempfile,unicodedata
from sentence import GUARD,PROTECTED

ROOT=Path(__file__).resolve().parent
_CHINESE=re.compile(r'[\u4e00-\u9fff]+')
_TOKEN=re.compile(r'[a-zA-Z]+|[0-9]+|[ \t]+|.',re.S)
_PRIVATE=re.compile(r'密码|口令|密钥|秘钥|验证码|账号|帐号|银行卡|身份证|手机号|授权码|私钥|助记词|安全码|[0-9]{5}|'
                    r'(?i:(?<![a-z0-9])(?:password|passcode|passphrase|token|bearer|secret|api[ _-]?key|pin|otp)(?![a-z0-9]))|'
                    r'[@_=\\/]|[a-zA-Z]{26,}|(?:[a-zA-Z]\d|\d[a-zA-Z]){2,}')
_COMMON=set(('一个 这个 那个 这些 那些 一些 还有 这样 那样 什么 哪个 如果 然后 可以 可能 所以 '
             '需要 觉得 因为 是否 你们 我们 他们 这种 那种 希望 现在 这里 就是 时候 应该 这么 那么 '
             '直接 不要 不用 请问 以及 但是 好的 首先 其次 最后 想要 知道 已经 进行 没有 不是 不能 '
             '怎么 还是 比较 不要 帮我 一下 一点 其中 其他 再次 其实 之后 之前 里面 目前 多少 '
             '今天 明天 昨天 后天 下周 上午 下午 晚上 早上 星期 这次 刚才 刚刚 可以的话 '
             'the and for from you your with that this would could they was were are we of it to me on '
             'an in if or as at is my have has can do not please then now so yes no will there be').split())
_BLOCK=set('零〇一二三四五六七八九十百千万亿两不没别勿未无否莫非禁停')
_EDGE=set('的得地了在再把是和或与就也你我他她它有要对到让还很都这那给会吗吧呢')
_CHARSET=re.compile(r'[一-鿿a-zA-Z]+(?: [a-zA-Z]+){0,2}')
_LEFT=re.compile(r'(?:打开|点击|启动|用|换成|做|叫|是|给|到|在|帮我|把|我想|关于|进入|名为|开发|一个|优化|修改|这个|那个|让|测试|运行|使用|看|请|的)$')
_RIGHT=re.compile(r'^(?:打开|关掉|启动|运行|软件|程序|工具|项目|功能|里面|界面|模型|应用|文件|系统|这个|那个|的|和|里|上|下|做|帮|把|去|可以|能|以后|输入法|语音|设置|工作台)')
_INTENT=set(('同意 拒绝 允许 禁止 取消 确定 确认 确实 发送 发布 撤回 删除 保留 开启 关闭 打开 '
             '继续 暂停 保存 丢弃 停止 添加 移除 购买 付款 收款 转账 通过 否决 接受 同步 上传 下载 '
             'true false allow deny send cancel delete start stop accept reject enable disable').split())
_VOCAB={'语音输入法','语音识别','输入法','轻听','中英混说','高频词汇','机器学习','人工智能'}
_PROJECT_NAME=re.compile(
    r'(?P<action>打开|启动|重启|运行|优化|开发|测试|调试|更新|修复|安装|进入|切换到)[ \t]*'
    r'(?P<name>[一-鿿]{2,6}?)(?=[ \t]*(?:这个|那个)?(?:项目|软件|客户端|应用|输入法|程序|工作台)'
    r'(?!经理|负责人|成员|主管|总监|团队|专员|助理|组长|领导|工程师|开发者))')

def safe_text(s):
    return len(s)<=1600 and not (_PRIVATE.search(s) or GUARD.search(s))

def term(s):
    if not isinstance(s,str) or not 2<=len(s)<=32: return False
    if s.casefold() in _COMMON or _PRIVATE.search(s): return False
    if not _CHARSET.fullmatch(s): return False
    if _CHINESE.search(s):
        plain=s.replace('识别','').replace('错别','')
        if len(s)>8 or set(plain)&_BLOCK or s[0] in _EDGE or s[-1] in _EDGE: return False
        if any(key in s for key in ('今天','明天','昨天','后天','下午','上午','星期','周末','月份')): return False
    return True

def valid_pair(src,dst):
    if not term(src) or not term(dst) or src==dst: return False
    for item in (src,dst):
        if item.casefold() in _INTENT: return False
        if not item.isascii() and any(k in item for k in _INTENT if not k.isascii()): return False
    return True

def _expand(a,b,i,j,k,l,lex):
    """A one-character correction needs a word as its anchor, never a global character."""
    src,dst=a[i:j],b[k:l]
    if not (_CHINESE.fullmatch(src or ' ') and _CHINESE.fullmatch(dst or ' ')):
        return src,dst
    candidates=[]
    for left in range(min(3,i,k)+1):
        if a[i-left:i]!=b[k-left:k]: continue
        for right in range(min(3,len(a)-j,len(b)-l)+1):
            if a[j:j+right]!=b[l:l+right]: continue
            old,new=a[i-left:j+right],b[k-left:l+right]
            if not valid_pair(old,new) or not (_CHINESE.fullmatch(old) and _CHINESE.fullmatch(new)): continue
            pre,post=b[:k-left],b[l+right:]
            begin=not pre or not _CHINESE.match(pre[-1]) or _LEFT.search(pre)
            end=not post or not _CHINESE.match(post[0]) or _RIGHT.match(post)
            known=new in lex
            if left+right and not (known or old in lex or (begin and end) or (len(new)==2 and (begin or end))): continue
            score=(6*known+2*(old in lex)+3*bool(begin)+3*bool(end)-(left+right)*1.5)
            candidates.append((score,old,new))
    if candidates: return max(candidates)[1:]
    return src,dst

def _missing_character(a,b,first,second,src,dst,lex):
    # Only learn a one-character insertion/deletion inside a known word.
    if len(src)+len(dst)!=1 or not _CHINESE.fullmatch(src+dst): return None
    for size in range(5,1,-1):
        for left in range(1,size):
            right=size-left
            if first<left or second<left: continue
            pre=a[first-left:first]
            post=a[first+len(src):first+len(src)+right]
            if len(post)!=right or pre!=b[second-left:second] or post!=b[second+len(dst):second+len(dst)+right]: continue
            old,new=pre+src+post,pre+dst+post
            if new in lex and old not in lex and valid_pair(old,new): return old,new

def _spelling_change(old,new,lex,readings):
    """A confirmed edit can still be a new intention. Learn only word-like corrections."""
    if old.isascii() and new.isascii():
        a,b=(s.casefold().replace(' ','') for s in (old,new))
        if a==b: return True
        if min(len(a),len(b))<5 or abs(len(a)-len(b))>1: return False
        # Permit a single misplaced letter. Reject negations and changed phrases.
        if ' ' in old or ' ' in new: return False
        diff=[(j-i,l-k) for tag,i,j,k,l in SequenceMatcher(None,a,b).get_opcodes() if tag!='equal']
        return len(diff)==1 and max(diff[0])==1
    if old.isascii()!=new.isascii():
        # E.g. a transliterated product name corrected to its Latin spelling.
        chinese=new if old.isascii() else old
        return bool(_CHINESE.fullmatch(chinese)) and len(chinese)>=2 and chinese not in lex
    if not readings or len(old)!=len(new) or not _CHINESE.fullmatch(old+new): return False
    if any(old[i-1]==new[i-1] and old[i-1] in '小老阿大' and old[i]!=new[i]
           for i in range(1,len(old))) or re.search(
            r'(?:先生|女士|师傅|同学|老师|经理|主任|总|哥|姐|医生)$',old): return False
    for x,y in zip(old,new):
        if x==y: continue
        if {x,y} in ({'买','卖'},{'借','还'},{'关','开'},{'加','减'},{'升','降'},{'进','出'}): return False
        a,b=readings.get(x),readings.get(y)
        if not a or not b: return False
        if a==b: continue
        # Allow a common nasal-final discrepancy, or a close pronunciation
        # for a name that isn't a pair of otherwise valid dictionary words.
        a,b=(unicodedata.normalize('NFD',s).encode('ascii','ignore').decode() for s in (a,b))
        if a.rstrip('g')==b.rstrip('g') and a!=b: continue
        if abs(lex.get(old,0))>=10 and abs(lex.get(new,0))>=10: return False
        if SequenceMatcher(None,a,b).ratio()<.55: return False
    return True

def infer_edits(before,after,lex,readings=None):
    if before==after or not before or not after or not safe_text(before) or not safe_text(after): return []
    a,b=_TOKEN.findall(before),_TOKEN.findall(after)
    if len(a)+len(b)>1200: return []
    ops=SequenceMatcher(None,a,b,autojunk=False).get_opcodes()
    changes=[op for op in ops if op[0]!='equal']
    if len(changes)>8: return []
    pairs={}
    for op,i,j,k,l in changes:
        first=sum(map(len,a[:i]))
        second=sum(map(len,b[:k]))
        src=''.join(a[i:j])
        dst=''.join(b[k:l])
        if any(ch in _BLOCK for ch in src+dst): continue
        if (first and second and before[first-1] in '小老阿大' and before[first-1]==after[second-1]
                and len(src)==len(dst)==1): continue
        if op!='replace':
            pair=_missing_character(before,after,first,second,src,dst,lex)
            if pair: pairs[pair[0].casefold()]=pair
            continue
        if len(src)>8 and not src.isascii() or len(dst)>8 and not dst.isascii(): continue
        if src in _COMMON or dst in _COMMON: continue
        old,new=_expand(before,after,first,first+len(src),second,second+len(dst),lex)
        old,new=old.strip(),new.strip()
        if not valid_pair(old,new): continue
        if not _spelling_change(old,new,lex,readings): continue
        if _CHINESE.fullmatch(old) and _CHINESE.fullmatch(new):
            if len(src)>=4 and len(dst)>=4 and old not in lex and new not in lex: continue
            if (src in _EDGE or dst in _EDGE) and new not in lex: continue
            if abs(lex.get(old,0))>=10 and abs(lex.get(new,0))>=10:
                # Changing one's mind (苹果 -> 香蕉) shouldn't rewrite ordinary nouns.
                if len(src)>=2 and len(dst)>=2:
                    if not readings or [readings.get(ch) for ch in old]!=[readings.get(ch) for ch in new]: continue
                # Disambiguate two ordinary words with their shared object, when available.
                end=before.find(old,max(0,first-len(old)+len(src)),first+len(old))
                if end>=0:
                    tail=before[end+len(old):]
                    for size in (3,2):
                        word=tail[:size]
                        if len(word)==size and word in lex and term(word) and new+word in after and valid_pair(old+word,new+word):
                            old,new=old+word,new+word
                            break
        key=old.casefold()
        if key in pairs and pairs[key]!=(old,new): pairs[key]=None
        else: pairs[key]=(old,new)
    return [v for v in pairs.values() if v]

def pattern_for(word):
    # Chinese text often touches Latin products. Don't match inside an English word or identifier.
    left=r'(?<![a-zA-Z0-9_])' if word[0].isascii() else ''
    right=r'(?![a-zA-Z0-9_])' if word[-1].isascii() else ''
    return left+re.escape(word).replace(r'\ ',r'[ \t]+')+right

class Wordbook:
    def __init__(self,path=None):
        self.path=Path(path) if path else ROOT/'轻听记忆.json'
        self.enabled=True
        self.review=False
        self.fillers=True
        self.words={}
        self.edits={}
        self.project_only=set()
        self.error=''
        self.readonly=False
        self.lex={}
        self.py={}
        self.lex_ready=False
        self._compiled=None
        if path==':memory:':
            self.path=None
            return
        try:
            data=json.loads(self.path.read_text('utf-8-sig'))
            if data.get('version')!=1: raise ValueError('version')
            for key in ('enabled','review','fillers'):
                if type(data.get(key))!=bool: raise ValueError('settings')
                setattr(self,key,data[key])
            for word,n in data['words'].items():
                if term(word) and type(n)==int and 0<n<=1000000: self.words[word]=n
            for old,new in data['edits'].items():
                if valid_pair(old,new): self.edits[old]=new
            scoped=data.get('project_only',[])
            if isinstance(scoped,list):
                self.project_only={s for s in scoped if isinstance(s,str) and s in self.edits}
            if len(self.words)>1500 or len(self.edits)>500: raise ValueError('size')
        except FileNotFoundError: pass
        except (OSError,ValueError,KeyError,TypeError,AttributeError,RecursionError):
            self.error='记忆文件读取失败，原文件已保留'
            self.enabled=False
            self.readonly=True
            self.words.clear()
            self.edits.clear()
            self.project_only.clear()

    def load_lexicon(self):
        # Run once outside the GUI event loop. Reuse the bundled Chinese vocabulary.
        try:
            with gzip.open(ROOT/'sv/punct/terms.json.gz','rt',encoding='utf-8') as f:
                readings,words,_=json.load(f)
            for word in _VOCAB: words.setdefault(word,1)
            self.py,self.lex=readings,words
            self._compiled=None
        except (ValueError,OSError,MemoryError,EOFError): pass
        self.lex_ready=True

    def save(self):
        if self.readonly: return False
        if self.path is None: return True
        data=dict(version=1,enabled=self.enabled,review=self.review,fillers=self.fillers,
                  words=self.words,edits=self.edits)
        if self.project_only: data['project_only']=sorted(self.project_only)
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',delete=False,
                                             dir=self.path.parent,prefix='.qt-',suffix='.tmp') as f:
                tmp=Path(f.name)
                json.dump(data,f,ensure_ascii=False,indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp,self.path)
            self.error=''
            return True
        except (OSError,UnicodeError):
            self.error='记忆未写入磁盘，本次仅在当前会话生效'
            if tmp:
                try: tmp.unlink(missing_ok=True)
                except OSError: pass
            return False

    def frequent(self,minimum=2):
        return sorted(((s,n) for s,n in self.words.items() if n>=minimum),key=lambda x:-x[1])

    def extract(self,text):
        """Only vocabulary entries or standalone English words, never arbitrary Chinese substrings."""
        if not self.enabled or not safe_text(text): return set()
        found=set()
        preferred=sorted(set(self.edits.values()),key=len,reverse=True)
        for word in preferred:
            if word in text and re.search(pattern_for(word),text):
                found.add(word)
                text=re.sub(pattern_for(word),' ',text)
        for m in re.finditer(r'(?<![a-zA-Z0-9_])[a-zA-Z]{2,24}(?![a-zA-Z0-9_])|[一-鿿]+',text):
            part=m[0]
            if part.isascii():
                if term(part): found.add(part)
                continue
            i=0
            while i<len(part)-1:
                for length in range(min(6,len(part)-i),1,-1):
                    word=part[i:i+length]
                    if word in self.lex:
                        if term(word): found.add(word)
                        i+=length
                        break
                else: i+=1
        return found

    def confirm(self,original,edited,counted=()):
        """Count a result once. Later edits undo that result's earlier contributions."""
        if not self.enabled: return set(),[]
        allowed=safe_text(original) and safe_text(edited)
        changes=infer_edits(original,edited,self.lex,self.py) if allowed else []
        dirty=False
        for src,dst in changes:
            for old,new in list(self.edits.items()):
                if old.casefold()==src.casefold() or new==src:
                    del self.edits[old]
                    if old.casefold()!=src.casefold() and old!=dst: self.edits[old]=dst
            self.edits[src]=dst
            # A common word corrected as a project name should still work in ordinary prose.
            # Remember only which short rule is scoped, never the surrounding sentence.
            if (abs(self.lex.get(src,0))>=10 and _CHINESE.fullmatch(src)
                    and any(m['name']==src for m in _PROJECT_NAME.finditer(original))):
                self.project_only.add(src)
            else: self.project_only.discard(src)
            while len(self.edits)>500: del self.edits[next(iter(self.edits))]
            self.project_only.intersection_update(self.edits)
            dirty=True
        current=self.extract(edited) if allowed else set()
        for word in set(counted)-current:
            n=self.words.pop(word,0)
            if n>1: self.words[word]=n-1
            dirty=True
        for word in sorted(current-set(counted)):
            self.words[word]=min(1000000,self.words.pop(word,0)+1)
            dirty=True
        if dirty:
            if len(self.words)>1500:
                self.words=dict(sorted(list(self.words.items())[::-1],key=lambda p:-p[1])[:1300])
            self._compiled=None
            self.save()
        return current,changes

    def forget(self,category,word):
        if category=='edit':
            self.edits.pop(word,None)
        elif category=='word':
            self.words.pop(word,None)
        elif category=='all':
            self.edits.clear()
            self.words.clear()
        self.project_only.intersection_update(self.edits)
        self._compiled=None
        return self.save()

    def _patterns(self):
        if self._compiled is not None: return self._compiled
        direct={k.casefold():v for k,v in self.edits.items() if k not in self.project_only}
        spellings={}
        sounds={}
        for word,n in self.frequent(3):
            if word.isascii():
                if len(word)>=3 and re.search('[A-Z]',word):
                    spellings.setdefault(word.casefold(),[]).append((word,n))
            elif len(word)>=3 and _CHINESE.fullmatch(word):
                key=tuple(self.py.get(c) for c in word)
                if None not in key: sounds.setdefault(key,set()).add(word)
        for key,options in spellings.items():
            if len(options)!=1: continue
            word,n=options[0]
            if self.words.get(key,0)*2>=n: continue
            direct.setdefault(key,word)
            for m in re.finditer(r'(?<=[a-z])(?=[A-Z])',word):
                direct.setdefault(key[:m.start()]+' '+key[m.start():],word)
        protected={v.casefold():v for v in self.edits.values()}
        for k,v in protected.items(): direct.setdefault(k,v)
        sources=sorted(direct,key=len,reverse=True)
        matcher=re.compile('|'.join(map(pattern_for,sources)),re.I) if sources else None
        self._compiled=(matcher,direct,{k:next(iter(v)) for k,v in sounds.items() if len(v)==1})
        return self._compiled

    def _soundalikes(self,text,sounds):
        if not sounds: return text
        result=list(text)
        for m in _CHINESE.finditer(text):
            seq=[self.py.get(c) for c in m[0]]
            for i in range(len(seq)-2):
                for length in range(min(8,len(seq)-i),2,-1):
                    alt=sounds.get(tuple(seq[i:i+length]))
                    if not alt: continue
                    start=m.start()+i
                    source=text[start:start+length]
                    if source in self.lex or source in self.words or re.search('我叫|姓名|人名|名叫|文件名|公司名|叫做|姓',text[max(0,start-6):start]): continue
                    changes=[j for j,(a,b) in enumerate(zip(source,alt)) if a!=b]
                    if len(changes)!=1: continue
                    j=changes[0]
                    if source[j] in PROTECTED or alt[j] in PROTECTED: continue
                    pos=start+j
                    if any(text[a:b] in self.lex for a in range(max(0,pos-4),pos+1)
                           for b in range(max(a+2,pos+1),min(len(text),a+6)+1)): continue
                    if result[pos]==text[pos]: result[pos]=alt[j]
        return ''.join(result)

    def _project_names(self,text):
        """Use a confirmed spelling in a named-project context, never as a global phonetic alias."""
        if not self.edits or not self.py: return text
        def correct(match):
            source=match['name']
            if source in self.project_only and source in self.edits:
                return match[0][:-len(source)]+self.edits[source]
            if source in self.edits or source in self.edits.values() or not term(source):
                return match[0]
            seq=tuple(self.py.get(ch) for ch in source)
            if not all(seq) or set(source)&PROTECTED: return match[0]
            candidates=set()
            for old,new in self.edits.items():
                if not _CHINESE.fullmatch(new) or len(new)!=len(source) or set(new)&PROTECTED: continue
                if not valid_pair(source,new): continue
                if any(len(s)==len(source) and tuple(self.py.get(c) for c in s)==seq for s in (old,new)):
                    candidates.add(new)
                    if len(candidates)>1: return match[0]
            if not candidates: return match[0]
            return match[0][:-len(source)]+candidates.pop()
        return _PROJECT_NAME.sub(correct,text)

    def apply(self,text):
        if not self.enabled or not text or not safe_text(text): return text
        text=self._project_names(text)
        pattern,direct,sounds=self._patterns()
        if not pattern: return self._soundalikes(text,sounds)
        out=[]
        pos=0
        for match in pattern.finditer(text):
            out.append(self._soundalikes(text[pos:match.start()],sounds))
            key=re.sub(r'[ \t]+',' ',match[0].casefold())
            replacement=direct.get(key,match[0])
            # E.g. correcting 轻音 must leave 轻音乐 alone.
            if replacement!=match[0] and _CHINESE.fullmatch(key):
                a,b=match.span()
                if any(text[i:j] in self.lex for i in range(max(0,b-6),a+1)
                       for j in range(b,min(len(text),i+6)+1) if j-i>len(key)):
                    replacement=match[0]
            out.append(replacement)
            pos=match.end()
        out.append(self._soundalikes(text[pos:],sounds))
        return ''.join(out)
