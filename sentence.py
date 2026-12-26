# coding: utf-8
"""Chinese dictation post-processing, with conservative context constraints."""
import re
import gzip,json

# Confusable but individually valid words. Require evidence from nearby words.
# Only the matched span is replaced, never the clue itself.
pairs=[
 ('在','再',r'(?:等会|明天|下次|稍后|待会儿?|之后|以后|然后|过一会儿?)$',r'^(?:说|试|发(?!票|布会)|做|改|看|来|问|检查|处理|联系|讨论|确认|决定|打开|安排|继续|考虑|提交|开始)'),
 ('在','再',r'(?:请|麻烦|能不能|可以|帮我|让他|需要|要|想|不妨|不用|不要)$',r'^(?:试|看|来|说|改|发|写|读|听|讲|做|检查|确认|运行|测试|生成|优化|重复)(?:一|几|两|多|遍|次|个|下)'),
 ('再','在',r'(?:我|你|他|她|它|就|还|正|放|存|出现|显示|保存|安装|停留|运行|打开|输入|写|放置)$',r'^(?:电脑|桌面|窗口|屏幕|输入框|文件夹|这里|那里|家里|公司|办公室|后台|本地|上面|下面|里面|左边|右边|工作区|手机|路上|开会)'),
 ('在','再',r'(?:能不能|可以|请|希望|麻烦|帮我|要|需要|应该|能|可不可以)$',r'^(?:快|慢|小|大|高|低|好|多|少|清楚|准确|清晰|简洁)(?:一|些|点|一点|一些|几|得|儿)'),
 ('软键','软件',r'(?:这个|那个|一款|一个|安装|使用|打开|这款|语音|开发|电脑)$',r'^(?!盘)'),
 ('操做','操作','',r'^(?:系统|流程|步骤|方法|界面|说明|方式|手册|记录|权限)'),
 ('做业','作业',r'(?:交|写|批改|检查|布置|完成|家庭|课后)$',''),
 ('反映','反应',r'(?:软件|系统|电脑|这个|应用|程序|按钮|识别|它|输入法|界面|模型|设备|鼠标|键盘|屏幕|轻听|网页|手机)(?:的)?$',r'^(?:速度|时间|慢|很慢|太慢|迟钝|有点慢|比较慢|不过来)'),
 ('反应','反映',r'(?:向|跟|给).{0,6}$',r'^(?:一下|这个|一个|问题|情况|意见|需求|了这个)'),
 ('意件','意见',r'(?:提|听|我的|征求|一点|一些|什么|不同|没有)$',''),
 ('以经','已经','',r'^(?:完成|开始|处理|说|做好|收到|可以|安装|发|完成|改|结束|打开|确认)'),
 ('布署','部署',r'(?:重新|本地|开始|进行|自动|先|不要|已经)$',''),
 ('部暑','部署',r'(?:重新|本地|开始|进行|自动|先|不要|已经)$',''),
 ('在次','再次','',r'^(?:尝试|确认|检查|启动|运行|打开|提醒|测试|提交|强调)'),
 ('做为','作为','',r'^(?:一个|我的|你的|参考|默认|备份|标准|输入|输出)'),
 ('在','再',r'(?:然后|之后|明天|稍后|回头|等会儿?)$',r'^(?:帮我|发给|给我|给你|试试|优化|考虑|调整|修改|尝试|试一下|试一次|联系)'),
 ('形式','形势',r'(?:经济|国际|当前经济|市场|国际政治)$',r'^(?:下|变化|严峻|影响|分析|发展|不容)'),
 ('形势','形式',r'(?:以|用|采用|通过).{1,8}的$',r'^(?:展示|呈现|输出|保存|发送|表达|交付|进行|来)'),
 ('权力','权利',r'(?:有|享有|合法|自己的|个人|消费者的)$',r'^(?:拒绝|选择|要求|决定|知道|申请|获得|保护)'),
 ('登陆','登录',r'(?:请|需要|重新|先|自动|扫码|直接|帮我|账号)$',r'^(?:账号|账户|系统|软件|网站|平台|网页|微信|页面|界面|失败|成功|验证)'),
 ('制定','指定',r'(?:我|你|用户|之前|刚才|按照)$',r'^的(?:路径|位置|文件夹|目录|账号|时间|格式|浏览器|模型)'),
 ('方按','方案',r'(?:这个|那个|一份|一个|制定|设计|优化|开发|解决|实施|备选|工作)$',''),
 ('指定','制定',r'(?:请|我们|先|需要|帮我|一起|重新|开始)$',r'^(?:一份|一个|新的|明年|下周|详细的)?(?:计划|方案|规则|政策|标准|策略)'),
 ('必须','必需',r'(?:生活|工作|系统运行|日常生活|人体)$',r'^(?:品|的营养|的物质)'),
 ('必需','必须',r'(?:你|我们|他|大家|这件事|用户|我|这个)$',r'^(?:要|先|在|做|完成|满足|确认|通过|保证|遵守)'),
]
compiled=[(src,dst,re.compile(left),re.compile(right)) for src,dst,left,right in pairs]

def fix_words(text):
    for src,dst,left,right in compiled:
        if src not in text: continue
        text=re.sub(src,lambda m:dst if left.search(text[max(0,m.start()-14):m.start()]) and right.search(text[m.end():m.end()+15]) else src,text)
    return text

PROTECTED=set('零〇一二三四五六七八九十百千万亿两点年月日时分秒元角不没别勿未无否莫非禁止你我他她它们的得地了把是和或将吗就才还也都但再在到去会来想请要能让给有又对很与于可以这那为向上下来过从比用正先后个说做啊吧呢着被而等多么些更最哪谁该吗')
PUNCT=set('，。？！、；：,!?;')
GUARD=re.compile(r'https?://|www\.|[A-Za-z]:[\\/]|[\w.+-]+@[\w.-]+|[a-zA-Z0-9_-]+\.[a-zA-Z]{2,}|[{}<>\x60]|^\s*[-+/*=]|[《「“"]')
DIRECT=re.compile(r'^(?:请问|那|那么|你|您|我们|大家|到底|现在|这个|还|你们|能|也|那你|这件事|我想问一下|我想问){0,4}(?:能不能|可不可以|需不需要|要不要|有没有|是不是|行不行|能否|是否可以|怎么才能|如何才能|为什么)')
UNFINISHED=re.compile(r'(?:因为|如果|但是|我想|然后|接下来|还要|比如|我希望|能不能|所以|就是|也就是说|我觉得|首先|或者|以及|还有|想要|只要|我想说的是)$')
SHORT=re.compile(r'^(?:今天|明天|后天|下周[一二三四五六日天]?|周[一二三四五六日天])?(?:早上|上午|中午|下午|晚上)?[零一二三四五六七八九十两0-9]+点(?:半|[一二三四五六七八九十0-9]+分?)?$')

def restore(raw,pred,preview=False):
    # Keep original spelling and spacing. Reject any non-punctuation edits.
    marks={}
    pos=0
    for ch in pred:
        if ch.isspace():continue
        while pos<len(raw) and raw[pos].isspace():pos+=1
        if pos<len(raw) and raw[pos]==ch:
            pos+=1
        elif ch in PUNCT and pos:
            marks[pos]=ch
        else: return raw
    if raw[pos:].strip():return raw
    out=[]
    start=0
    for idx,letter in enumerate(raw,1):
        out.append(letter)
        if idx not in marks:continue
        sign=marks[idx]
        part=raw[start:idx].strip()
        if idx==len(raw):
            if preview or UNFINISHED.search(part):continue
            if sign=='。' and (len(raw)<=4 or SHORT.fullmatch(raw)):continue
        if sign in '。？' and (DIRECT.search(part) or part.endswith(('吗','行不行','好不好','对不对','能不能做到'))):
            sign='？'
        if sign in '，。？！；': start=idx
        out.append(sign)
    return ''.join(out)

def fallback(s):
    if len(s)<2 or GUARD.search(s) or any(ch in PUNCT for ch in s):return s
    s=re.sub(r'(?<=吗)(?=你|我|如果|有的话|那就|还有|请)','？',s)
    s=re.sub(r'(?<=[一-鿿]{3})(?=但是|而且|所以|顺便|然后再|能不能|可不可以)','，',s)
    s=re.sub(r'^(如果.{2,18}?的话)(?=.{2})',r'\1，',s)
    tail=re.split('[，？]',s)[-1]
    if UNFINISHED.search(tail):return s
    if tail.endswith(('吗','怎么样','怎么办','行不行','好不好')) or DIRECT.search(tail):return s+'？'
    if len(s)>4 and not SHORT.fullmatch(s) and (s.endswith(('了','一下','完成','谢谢')) or re.search('，|^请|^我想|^我们',s)):return s+'。'
    return s

class Context:
    def __init__(self,so):
        self.model=so.OfflinePunctuation(so.OfflinePunctuationConfig(
            so.OfflinePunctuationModelConfig('punct/model.int8.onnx',num_threads=2)))
        with gzip.open('punct/terms.json.gz','rt',encoding='utf8') as fp:
            self.py,self.freq,self.index=json.load(fp)
        self.model.add_punctuation('今天下午我们开会你能来吗')
        self.previous=''
        self.punctuated=''
        self.previous_raw=''

    def spelling(self,s):
        s=fix_words(s)
        result=list(s)
        sy=[self.py.get(ch,'') for ch in s]
        for length in (6,5,4,3):
            for i in range(len(s)-length+1):
                end=i+length
                word=s[i:end]
                if word in self.freq or '' in sy[i:end]:continue
                alt=self.index.get(' '.join(sy[i:end]))
                if not alt or sum(x!=y for x,y in zip(word,alt))!=1:continue
                j=next(k for k in range(i,end) if s[k]!=alt[k-i])
                if s[j] in PROTECTED or alt[j-i] in PROTECTED or result[j]!=s[j]:continue
                if re.search('我叫|名叫|姓名|人名|姓|叫做|公司名|文件名|用户名|账号',s[max(0,i-6):i]):continue
                if any(s[l:r] in self.freq for l in range(max(0,j-4),j+1)
                       for r in range(max(l+2,j+1),min(len(s),l+5)+1)):continue
                result[j]=alt[j-i]
        return ''.join(result)

    def format(self,raw,preview=False,terms=None):
        if not raw or GUARD.search(raw) or not re.search('[一-鿿]',raw):return raw
        if raw==self.previous_raw:
            return self.punctuated.rstrip('，。！？、；') if preview else self.punctuated
        text=self.spelling(raw)
        if terms:
            for value in terms[1].values():
                if value in raw and raw.count(value)!=text.count(value):
                    text=raw
                    break
        if any(ch in PUNCT for ch in text):return text
        if text!=self.previous:
            prefix=''
            tail=text
            # Reuse the stable prefix, limit inference when a long turn ends.
            if len(text)>58 and self.previous and text.startswith(self.previous[:len(text)-38]):
                count=0
                for j,ch in enumerate(self.punctuated):
                    if ch not in PUNCT: count+=1
                    if count>len(text)-38:break
                    if ch in PUNCT and count>=len(text)-58:
                        prefix=self.punctuated[:j+1]
                        tail=text[count:]
            pred=self.model.add_punctuation(tail)
            self.previous=text
            self.punctuated=prefix+restore(tail,pred)
        self.previous_raw=raw
        return self.punctuated.rstrip('，。！？、；') if preview else self.punctuated
