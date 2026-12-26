"""Light dictation cleanup. Keep quoted words, literal text and lexical 额."""
import re
from sentence import GUARD,fix_words

_LITERAL=re.compile(r'https?://\S+|www\.\S+|[a-zA-Z]:[\\/]\S+|[\w.+-]+@[\w.-]+|'
                    r'“[^”]*”?|「[^」]*」?|『[^』]*』?|《[^》]*》?|‘[^’]*’?|'
                    r'"[^"]*"?|[‘’]?[`][^`]*[`]?')
_MENTION=re.compile(r'(?:语气词|口头禅|拟声词|填充词|语助词|这个字|这几个字|发音|读音|怎么写|怎么读|念作|念成|拼音|打出|输入一个|写一个|比如说?[，、 ]*[呃额嗯哦])')
_REFERENCE=re.compile(r'(?:把|去掉|删除|保留|输入|写出|写下|写成|打出|输出|加上|加个|念出|读出|改成|换成|替换|改为|提到)(?:这个|一个)?[呃额嗯哦]+(?:[和跟与或、， ]|这个|那个|这几|换|改|替|删|去|字|词|音|[。！？!?.]|$)|[呃额嗯哦](?:这个词|这个音|怎么念|换成|改成|替换为)')
_FILL=re.compile(r'[呃额嗯哦]+')
_START=re.compile(r'(?:我|你|您|他|她|它|那|这|再|好|就|是|对|请|想|让|把|先|帮|然后|可以|能|还|有|要|需要|其实|如果|没|不|今天|明天|现在|接下来|首先|第|最后|[a-zA-Z])')
_LEFT=re.compile(r'(?:我想|我们|然后|那个|这个|就是|需要|还有|可以|希望|接下来|准备|所以|比如|可能|首先|应该|想让|继续|再|把|请|帮我|功能|一个)$')
_AMOUNT=re.compile(r'(?:金|总|余|名|配|份|限|数|全|定|巨|差|超|大|小|高|低|足|面|满|等|过|增|缺|减|账|款|票|销|额|交易|销售|营业|成交|合同|贷款|消费|支付|转账|投资|预算|注册|报销|前|头|扶|抚|抵|摸|按|捂|脑|宽|额头|您的|他的|她的|我的|这个|的)$')
_NOUN=re.compile(r'(?:外|度|定|头|角|温|前|叶|上|间|中|骨|边|高|满|数|手|部|面|纹|发|下|顶|后|内|款|大|为|是|有|达|超|在|的|和|及|占|人|里|不足|多少|限制|增加|减少|变化|[0-9])')
_PUNCT='，,、。.!！？?；;：:…'
_SOFT='，,、 \u3000\t'

def reduce_fillers(text):
    if not _FILL.search(text) or _MENTION.search(text) or _REFERENCE.search(text): return text
    protected=[m.span() for m in _LITERAL.finditer(text)]
    out=[]
    start=0
    for match in _FILL.finditer(text):
        i,j=match.span()
        if any(a<=i<b for a,b in protected): continue
        if text[i]=='额' and _AMOUNT.search(text[:i]): i+=1
        if text[j-1]=='额' and _NOUN.match(text[j:]): j-=1
        if i>=j: continue
        word=text[i:j]
        left,right=text[:i],text[j:]
        prev=left[-1:]
        following=right[:1]
        at_left=not left or prev in _PUNCT or prev.isspace()
        at_right=not right or following in _PUNCT or following.isspace()
        if right.startswith(('哼','豁','了一声','了两声','一声','了一下','一下','字','音','逆','声','姆','吼','唷','嘿')): continue
        if following and following in '？！?!' and at_left: continue
        if '额' in word:
            if _AMOUNT.search(left) or _NOUN.match(right): continue
            if not (at_left or _LEFT.search(left)): continue
            if not at_right and not _START.match(right): continue
        if '哦' in word:
            if not at_left and not _LEFT.search(left): continue
            if not at_right and not _START.match(right): continue
            if left.strip() and not right.strip('，,。 .') and not at_left: continue
        # Don't join numeric groups, abbreviations or fragments of a filename.
        before=left.rstrip(_SOFT)
        after=right.lstrip(_SOFT)
        if before and after and before[-1].isdigit() and after[0].isdigit(): continue
        if before and after and before[-1] in '「“‘《"' and after[0] in '」”’》"': continue
        lo=max(start,len(before))
        hi=len(text)-len(after)
        if not before or (before and before[-1] in _PUNCT):
            hi+=len(after)-len(after.lstrip('。.…；;'+_SOFT))
        sep=''
        if before and after and before[-1].isalnum() and after[0].isalnum():
            if before[-1].isascii() or after[0].isascii(): sep=' '
        out.append(text[start:lo]+sep)
        start=hi
    out.append(text[start:])
    result=''.join(out).strip()
    return result if any(ch.isalnum() for ch in result) else ''

def contextual_words(text):
    """Apply only constrained collocations, no blanket homophone replacement."""
    if GUARD.search(text) or _MENTION.search(text): return text
    return fix_words(text)
