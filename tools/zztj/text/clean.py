import json,re,collections
from rapidfuzz.distance import Levenshtein as L
from opencc import OpenCC
cc=OpenCC('t2s'); S='/home/claude/zztj/src/'
A=json.load(open(S+'zizhitongjian/data.json'))['chapters']; B=json.load(open(S+'chinese-classical-corpus/output/zizhi-tongjian.json'))
var=str.maketrans('髙歳巻絶靣防','高岁卷绝面会'); han=lambda c:'\u3400'<=c<='\u9fff' or '\U00020000'<=c<='\U0003ffff'
def gb(c):
    try: c.encode('gb2312'); return True
    except UnicodeEncodeError: return False
def fix(t):
    t=t.replace('崐','') if '崐' in t else t
    t=re.sub(r'(?<=[，。；：、！？])\s+','',t).replace('!','！').replace('１','1').replace('５','5').replace('９','9').replace('〗',']')
    return re.sub(r'[ \u3000]+','',t)
out=[]; stat=collections.Counter(); ex=[]; ratio=[]
for a,b in zip(A,B):
    segs=[(g['start_time']['original'],[fix(s['original']) for s in g['sentences']]) for g in a['segments']]
    flat=[(i,j,k) for i,(_,ps) in enumerate(segs) for j,p in enumerate(ps) for k,c in enumerate(p) if han(c) or '\ue000'<=c<='\uf8ff' or c=='□']
    x=''.join(segs[i][1][j][k] for i,j,k in flat); xn=''.join(c if not('\ue000'<=c<='\uf8ff') else '□' for c in x)
    y=re.sub(r'【[^】]*】','',b['content']); y=re.sub(r'\[[^\]]*\]','',y); yo=''.join(c for c in y if han(c) or '\ue000'<=c<='\uf8ff'); yn=cc.convert(yo).translate(var)
    if len(yn)!=len(yo): yn=yo.translate(var)
    ins=collections.defaultdict(list); rep={}; same=0
    ops=L.opcodes(xn,yn)
    for n,op in enumerate(ops):
        if op.tag=='equal': same+=op.src_end-op.src_start
        prev=n and ops[n-1].tag=='equal' and ops[n-1].src_end-ops[n-1].src_start; nx=n+1<len(ops) and ops[n+1].tag=='equal' and ops[n+1].src_end-ops[n+1].src_start
        w=yn[op.dest_start:op.dest_end]
        if op.tag=='insert' and len(w)<=2 and prev>=2 and nx>=2 or op.tag=='insert' and len(w)==1 and prev+nx>=4:
            if any(han(c) and not gb(c) for c in w) and all(han(c) for c in w): ins[op.src_start].append(w); stat['补']+=1; ex.append((a['index'],xn[op.src_start-5:op.src_start]+'['+w+']'+xn[op.src_start:op.src_start+5]))
        if op.tag=='replace':
            for p in range(op.src_start,op.src_end):
                if xn[p]=='□' and op.src_end-op.src_start==op.dest_end-op.dest_start:
                    c=yn[op.dest_start+p-op.src_start]
                    if han(c): rep[p]=c; stat['换']+=1
    ratio.append((round(same/len(xn),3),round(len(xn)/len(yn),3),a['index']))
    R=[list(list(p) for p in ps) for _,ps in segs]
    for p,c in rep.items(): i,j,k=flat[p]; R[i][j][k]=c
    for p,ws in ins.items():
        if p<len(flat): i,j,k=flat[p]; R[i][j][k]=''.join(ws)+R[i][j][k]
    for (t,_),r in zip(segs,R): pass
    out.append(dict(n=a['index'],title=b['period'],segs=[(t,[''.join(p) for p in r]) for (t,_),r in zip(segs,R)]))
print(stat); print('覆盖最低',sorted(ratio)[:10]); print('长度比最低',sorted((r[1],r[2]) for r in ratio)[:8],'最高',sorted((r[1],r[2]) for r in ratio)[-5:])
import random; random.seed(3); print(random.sample(ex,45))
T=''.join(p for v in out for _,ps in v['segs'] for p in ps); print('剩余怪字',sum('\ue000'<=c<='\uf8ff' for c in T),collections.Counter(c for c in T if not han(c) and c not in '，。！？；：、“”‘’《》·[]（）〔0123456789').most_common(40))
json.dump(out,open('clean.json','w'),ensure_ascii=False)
print([v['title'] for v in out][::20])
print('常补的字',collections.Counter(re.search(r'\[(.+)\]',e[1]).group(1) for e in ex).most_common(150))
