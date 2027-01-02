import json
W=json.load(open('vols.json'))
for v in W:
    n=v['n']
    if n==17:
        for z in v['ys']:
            if z['era']=='建元': z['y']=-140+('元二三四五六'.index(z['num']))
    if n==50:
        for k,z in enumerate(v['ys']): z['y']=116+k
    for z in v['ys']:
        r=z['ru'].replace('皇帝','帝'); y=z['y']
        if r=='汉帝': r='汉冲帝'
        if r=='汉建武': r='汉光武帝'
        if r=='梁中大通': r='梁武帝'
        if y==125: r='汉安帝'
        if 126<=y<=144: r='汉顺帝'
        if 373<=y<=396: r='晋孝武帝'
        if 454<=y<=464: r='宋孝武帝'
        if 847<=y<=859: r='唐宣宗'
        z['ru']=r; a=(y if y>0 else y+1)-4; z['gz']='甲乙丙丁戊己庚辛壬癸'[a%10]+'子丑寅卯辰巳午未申酉戌亥'[a%12]
import re
for v in W:
    for z in v['ys']:
        for i,p in enumerate(z['p']):
            p=re.sub('[\ue000-\uf8ff〓]','□',p)
            for a,b in (('□爵','㬭'),('□逢','㻱'),('□旦','䭔'),('文□弁','文㺹'),('指□一','指㧑一'),('抑□谦','㧑谦'),('太原□秋','太原防秋')): p=p.replace(a,b) if a!='抑□谦' else p.replace('抑□谦','抑㧑谦')
            if v['n']==136: p=p.replace('□之','㝢之')
            z['p'][i]=p
ys=[z['y'] for v in W for z in v['ys']]; print(len(ys),[(a,b) for a,b in zip(ys,ys[1:]) if not 0<=b-a<=1][-3:],sum(len(p) for v in W for z in v['ys'] for p in z['p']))
json.dump(W,open('vols.json','w'),ensure_ascii=False)
