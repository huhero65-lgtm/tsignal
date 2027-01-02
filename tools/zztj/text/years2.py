import json,re,collections
V=json.load(open('text.json')); J={x['n']:x for x in json.load(open('clean.json'))}
G='甲乙丙丁戊己庚辛壬癸'; Z='子丑寅卯辰巳午未申酉戌亥'
def gz(y): a=(y if y>0 else y+1)-4; return G[a%10]+Z[a%12]
N='元一二三四五六七八九十'; hd=re.compile(r'^[◎]?(.{0,40}?)(['+N+r'廿]+)年?年?(（.*）|[甲乙丙丁戊己庚辛壬癸].，公元.*)?$')
ERA4=('万岁通天','天册万岁','万岁登封'); ERA3=('中大通','中大同','始建国')
def era(p):
    p=re.sub(r'[（）]','',p)
    for e in ERA4:
        if p.endswith(e): return e
    for e in ERA3:
        if p.endswith(e): return e
    return p
def ruler(p): return re.sub(r'[上中下之止]+$','',p)
def jyear(l): 
    m=re.search(r'(公元)?(前?)(\d+)年?[）)]',l); return (-1 if '前' in l[l.rfind('（') if '（' in l else l.find('('):] else 1)*int(m.group(3)) if m else None
def nn(x): return x[1:] if len(x)>1 and x[0]=='元' else x
def k(l): m=re.search(r'(['+N+r']+)年',l); return nn(m.group(1)) if m else None
out=[]; log=[]; eras=collections.Counter(); prev=-404; cur=''
for v in V:
    L=(v.get('pre') or [])+[x for y in v['years'] for x in [y[0]]+y[2]]; jl=[(k(s[0]),jyear(s[0]),s[0]) for s in J[v['n']]['segs']]; jp=0; ys=[]; cur=''
    for l in L:
        m=hd.match(l) if len(l)<60 and '，' not in l.split('（')[0].replace('，公元','') and '。' not in l else None
        if m and ('年' in l):
            l=l.replace('三三九年','三九九年') if v['n']==111 else l.replace('九二零年','六二零年'); num=m.group(2); g=re.search(r'公元\s*(前?)\s*([〇○零一二三四五六七八九十百]+)年',l); p=m.group(1)+('元' if len(num)>1 and num[0]=='元' else ''); num=nn(num)
            if g: y=[z[1] for z in v['years'] if z[0]==l]; y=y[0] if y else {111:399,188:620}.get(v['n'])
            else: y=None
            if y is None:
                c=[i for i in range(jp,len(jl)) if jl[i][0]==num]; 
                if c: y=jl[c[0]][1]; jp=c[0]+1
            if y is None: log.append((v['n'],l,'无年')); y=prev+1
            if not ys and y<prev or ys and y<=prev or y>prev+ (4 if v['n']<4 else 1): log.append((v['n'],l,prev,y))
            a=re.search(r'（(..)，',l)
            if a and a.group(1)!=gz(y): log.append((v['n'],l,'干支应为'+gz(y)))
            if p: cur=p
            ys.append([cur,num,y,[]]); prev=y
        elif ys: ys[-1][3].append(l)
        else: log.append((v['n'],'丢',l[:30]))
    out.append(dict(n=v['n'],ji=v['ji'],span=v['span'],ys=ys))


B=json.load(open('/home/claude/zztj/src/chinese-classical-corpus/output/zizhi-tongjian.json')); mis=[]
for v,b in zip(out,B):
    if not v['ji']:
        m=re.match(r'(.{1,2}纪[一二三四五六七八九十]+)',J[v['n']]['segs'][0][0]); v['ji']=(b['period'] or (m.group(1) if m else '')).replace(' ',''); mis.append((v['n'],v['ji']))
print('补纪名',mis)
DY=dict(周='周',秦='秦',汉='汉',魏='魏',晋='晋',宋='宋',齐='齐',梁='梁',陈='陈',隋='隋',唐='唐',后='')
def short(p,ji):
    q=re.sub(r'(上|中|下|之|[一二三四五六七八九十]|[甲乙丙丁戊己庚辛壬癸])+$','',p); q=re.sub(r'^汉孝','孝',q); d=ji[:2] if ji.startswith('后') else ji[0]
    for a,b in (('高皇后','吕后'),('光武','汉光武帝'),('王莽','王莽'),('淮阳王','更始帝'),('邵陵厉公','魏齐王曹芳'),('高贵乡公','魏高贵乡公曹髦'),('则天','武则天'),('昭宣','唐哀帝'),('海西公','晋废帝司马奕'),('营阳王','宋少帝'),('苍梧王','宋后废帝'),('东昏侯','齐东昏侯'),('临海王','陈废帝'),('长城公','陈后主'),('始皇帝','秦始皇'),('二世皇帝','秦二世'),('太祖高皇帝','汉高祖' if d=='汉' else '齐高帝'),('均王','后梁末帝'),('潞王','后唐末帝'),('齐王','后晋出帝'),('隐皇帝','后汉隐帝')):
        if a in q: return b
    if d in('周','秦'): return d+re.sub('^秦','',q)
    if d=='唐' or d.startswith('后'): return d+q[:2]
    m=re.search(r'(孝?)([^孝祖宗]{1,2})皇?帝$',q); return d+m.group(2)+'帝' if m else d+q
rl=re.compile(r'^(?!.*[，。！？；：])(.{2,16})$'); RU=[]; W=[]; era=''; ru=''
for v in out:
    ys=[]; vf=re.sub(r'[上中下之止一二三四五六七八九十]+.*$','',v['ys'][0][0]); first=v['ys'][0][0]
    for a,(p,num,y,ps) in enumerate(v['ys']):
        if a==0 and v['n']!=1:
            # 卷首标题里的帝王：到“皇帝/王/公/侯/后”为止
            m=re.match(r'.*(皇帝|王莽|王|公|侯|皇后)',p); r0=short(m.group(0) if m else p,v['ji']); ru=r0
        if v['n']==1 and a==0: ru='周威烈王'
        if v['n']<=16: era={'前':'前','中':'中','后':'后'}.get(p[-1:],'') if v['n']>=14 and p[-1:] in '前中后' and '皇帝' in p else (era if v['n']>=14 and not (p and num=='元') else '')
        else:
            t=re.sub(r'.*(皇帝|王莽|王|公|侯|皇后)','',p); t=re.sub(r'^(上之上|上之中|上之下|中之上|中之中|中之下|中之止|下之上|下之中|下之下|上上|上中|上下|中|上|下|[一二三四五六七八九十]+|[甲乙丙丁戊己庚辛壬癸])(?=..)','',t) if p!=t or p.startswith('太祖') else t
            if t.startswith('大通') and y in range(529,535): t='中大通'
            if t=='大同' and y==546: t='中大同'
            if t and t not in('上','中','下'): era=t
        keep=[]; mark=None
        for l in ps:
            if len(l)<=18 and re.search(r'(皇帝|王|公|侯|皇后|莽|均王)[上中下之一二三四五六七八九十甲]*$',l) and not re.search(r'[，。！？；：]',l): mark=l
            else: keep.append(l)
        ys.append(dict(y=y,era=era,num=num,ru=ru,gz=gz(y),p=keep))
        if mark: ru=short(mark,v['ji'])
    W.append(dict(n=v['n'],ji=v['ji'],ys=ys))
for a,b in ((192,'唐太宗'),):
    for z in W[a-1]['ys']:
        if z['era']=='贞观': z['ru']=b
print(len(log))
sq=[]; 
for v in W:
    for z in v['ys']:
        t=(z['ru'],z['era']); 
        if not sq or sq[-1][1]!=t: sq.append((z['y'],t,v['n']))
print(' '.join(f"{a}{t[0]}/{t[1]}@{n}" for a,t,n in sq))
json.dump(W,open('vols.json','w'),ensure_ascii=False)
