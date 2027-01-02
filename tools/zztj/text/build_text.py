import json,re,collections,sys
from rapidfuzz.distance import Levenshtein as L
from opencc import OpenCC
cc=OpenCC('t2s'); S='/home/claude/zztj/src/'
B=json.load(open(S+'chinese-classical-corpus/output/zizhi-tongjian.json')); J=json.load(open('clean.json'))
t=open(S+'dz.txt',encoding='utf8').read().replace('\r',''); ix=[m.start() for m in re.finditer(r'●卷第',t)]+[len(t)]
han=lambda c:'\u3400'<=c<='\u9fff' or '\U00020000'<=c<='\U0003ffff'; pua=lambda c:'\ue000'<=c<='\uf8ff'
def gb(c):
    try: c.encode('gb2312'); return True
    except UnicodeEncodeError: return False
M={}
for c in set(t):
    if han(c) and not gb(c) and c not in '乾':
        d=cc.convert(c)
        if d!=c and len(d)==1: M[ord(c)]=d
M.update({ord('馀'):'余',ord('巻'):'卷',ord('?'):'？',ord('!'):'！',ord(','):'，',ord(':'):'：',ord(';'):'；'})
t2=t.translate(M).replace('〓','').replace('防爵','㬭').replace('防逢','㻱').replace('文防弁','文㺹').replace('防旦','䭔')
for a,b in {'Я':'糒','л':'𩅦','A148':'嫕','C171':'阌','A110':'玈','A170':'虨','B120':'蹇','C111':'㔨','A212':'灅','B133':'剺','C090':'垂','C170':'㿊','B111':'羛','C102':'圂','B163':'纂','A134':'幐','QKDP':'詧','{麻女}':'㜷','{衍食}':'餰','{笲弁}':'笲','A191':'毂','C061':'剐','{父者}':'㸙','B134':'㚟','{鹿加}':'麚','{须巾}':'𢄼','{箙服}':'箙','{山义}':'㠖','A081':'柹','{敝衣}':'襒','{畾土}':'垒','日++高':'暠','带++足':'𨇾','匆++心':'忩'}.items(): t2=t2.replace(a,b)
t2=re.sub(r'\[(.)\]',r'\1',t2)
PAIR={}; n0=[0xE900]
def enc(m):
    w=m.group(0)
    if w not in PAIR: PAIR[w]=chr(n0[0]); n0[0]+=1
    return PAIR[w]
t2=re.sub(r'\{艹(.)\}?|[纟讠忄扌氵钅饣犭礻衤亻](?=[\u4e00-\u9fff]).|(?<=.)[善雩旬蜀]阝',enc,t2); DEC={v:k for k,v in PAIR.items()}; GOT=collections.defaultdict(collections.Counter)
ix=[m.start() for m in re.finditer(r'●卷第',t2)]+[len(t2)]
var=str.maketrans('髙歳巻絶靣','高岁卷绝面'); st=collections.Counter(); left=collections.Counter(); V=[]
def ref(s): 
    s=re.sub(r'【[^】]*】','',s); o=''.join(c for c in s if han(c)); n=cc.convert(o); return (n if len(n)==len(o) else o).translate(var)
yr=re.compile(r'公元\s*(前?)\s*([〇○零一二三四五六七八九十百]+)年'); D={c:i for i,c in enumerate('零一二三四五六七八九')}; D.update({'〇':0,'○':0})
def num(s): 
    if '十' in s or '百' in s:
        n=0; cur=0
        for c in s:
            if c=='百': n+=(cur or 1)*100; cur=0
            elif c=='十': n+=(cur or 1)*10; cur=0
            else: cur=D[c]
        return n+cur
    return int(''.join(str(D[c]) for c in s))
HAND=[('猗','','㐌'),('稽侯','','狦'),('子','与公中','罃'),('杀','立公中','罃'),('亦去','遂杀','罃'),('王','为御史','䜣'),('故丞相王','','䜣'),('苗','','䜣'),('成阳侯','皆','䜣'),('严','','䜣'),('等迁','为大司','䜣'),('董','','䜣'),('李','为司徒','䜣'),('李','免丙','䜣'),('及弟','帝其','䜣'),('编','','䜣'),('朱','','㝢'),('朐','忍','䏰'),('于','桥俭','㶏'),('褚','','䇲'),('男','为大司','䜣'),('拔之','走还','䜣'),('罗','侯','睺'),('罗','独','睺'),('永丰侯','','㧑'),('李','自奏','㝏'),('唐','之','㝢'),('昌','记室','㝢'),('员','发','㝢'),('八','舆','㧏'),('崔','发镇','旰'),('逃奔','汗','可'),('神','魏平','䴥'),('冯','者','翊'),('补','决坏','绽'),('补','支党','阙'),('取','防㶉','䴔'),('况','防㶉','䴔'),('防','㶉','䴖'),('并','石带','鍮'),('刘','宗懔','瑴'),('南','长喜','䜌')]
MAN={'犭册':'狦','讠斤':'䜣','衤定':'绽','讠韯':'谶','纟采':'彩','犭屯':'豚','氵隐':'㶏','扌为':'㧑','钅俞':'鍮','氵布':'㳍','忄犬':'忕','钅敖':'鏊','饣追':'馈'}
bad=[]; RAW=[]; FA=[]
for n in range(294):
    raw=list(t2[ix[n]:ix[n+1]]); pos=[i for i,c in enumerate(raw) if han(c) or pua(c)]; x=''.join('□' if pua(raw[i]) or raw[i]=='□' else raw[i] for i in pos)
    if '□' in x:
        for src in (ref(B[n]['content']),''.join(c for g in J[n]['segs'] for p in g[1] for c in p if han(c))):
            for op in L.opcodes(x,src):
                if op.tag=='replace' and op.src_end-op.src_start==op.dest_end-op.dest_start:
                    for k in range(op.src_start,op.src_end):
                        if pua(raw[pos[k]]) and han(src[op.dest_start+k-op.src_start]): GOT[raw[pos[k]]][src[op.dest_start+k-op.src_start]]+=1; raw[pos[k]]=src[op.dest_start+k-op.src_start]; st['补']+=1
    if '防' in raw:
        x=''.join(raw[i] for i in pos); jy=''.join(c for g in J[n]['segs'] for p in g[1] for c in p if han(c)); sk=ref(B[n]['content'])
        def al(a,b):
            d={}
            for op in L.opcodes(a,b):
                for k in range(op.src_start,op.src_end):
                    d[k]=b[op.dest_start+k-op.src_start] if op.tag=='equal' or op.tag=='replace' and op.src_end-op.src_start==op.dest_end-op.dest_start else ''
            return d
        a1,a2=al(x,jy),al(x,sk)
        for k,c in enumerate(x):
            if c=='防':
                h=next((z for a,b,z in HAND if x[max(0,k-len(a)):k]==a and x[k+1:k+1+len(b)]==b),None)
                if not h and n+1 in (132,134): h='䜣'
                if not h and n+1==242 and a1.get(k)!='防': h='㝏'
                if h: raw[pos[k]]=h; continue
            if c=='防' and a1.get(k)!='防':
                w=a1.get(k) or (a2.get(k) if a2.get(k)!='防' else '')
                FA.append((n+1,x[max(0,k-4):k+4],w)); raw[pos[k]]=w or '□'
    RAW.append(raw)
for n in range(294):
    raw=[MAN[DEC[c]] if DEC.get(c) in MAN else (GOT[c].most_common(1)[0][0] if c in GOT else DEC.get(c,c)) for c in RAW[n]]
    s=''.join(raw); left.update(c for c in s if pua(c)); s=''.join('□' if pua(c) else c for c in s)
    ls=[re.sub(r'[ \u3000]+','',l) if not l.startswith('●') else l for l in s.split('\n')]; ls=[l for l in ls if l]
    head=re.sub(r'[ \u3000]+',' ',ls[1]) if len(ls)>1 else ''; h=re.search(r'【([^】]+)】(.*)',s); v=dict(n=n+1,ji=h.group(1).strip() if h else '',span='',years=[])
    if h: v['span']=h.group(2).strip()
    body=ls[1:] if h else ls[1:]
    for l in body:
        if h and '【' in l and l.startswith('【'+v['ji']): continue
        m=yr.search(l)
        if m and len(l)<70: v['years'].append([l,(-1 if m.group(1) else 1)*num(m.group(2)),[]])
        elif v['years']: v['years'][-1][2].append(l)
        else: v.setdefault('pre',[]).append(l)
    V.append(v)
    if not h or v.get('pre') or not v['years']: bad.append((n+1,v['ji'],v.get('pre'),len(v['years'])))
print(st,sum(left.values()),{DEC[k]:''.join(v) for k,v in GOT.items() if k in DEC},'没认出',[DEC[c] for c in DEC if c not in GOT]); print('防',len(FA),[f for f in FA if not f[2]])
json.dump(V,open('text.json','w'),ensure_ascii=False)
