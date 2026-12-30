import sys,time; old=sys.argv[1]=="old"; sys.path.insert(0,"tmp_eval/old" if old else ".")
import app.llm as L; from app.config import load_config
llm=L.LLM(load_config()); llm.warm_up()
A=[("Minhas férias na praia","inglês",["Last summer I traveled to the beach with my family.","We stayed there for one week.","The weather was great.","My brother learned how to surf.","At night we ate fish in a small restaurant.","The hotel was cheap but very clean.","I want to go back next year."]),
("Meu trabalho","inglês",["I work as a developer in a big company.","I like my job but the meetings are very long.","My team has six people.","We use Python every day.","I would like to work from home more.","My boss is very friendly."]),
("Minha cidade","espanhol",["Vivo en una ciudad pequeña en el sur de Brasil.","En invierno hace mucho frío.","La gente es muy tranquila.","Hay muchas fábricas en la región.","Los domingos todo está cerrado."])]
F=[];T=[]
for topic,lang,talk in A:
    asked=[]
    for i in range(1,len(talk)+1):
        s=time.time(); f=[]; t="\n".join(talk[:i])
        it=llm.suggest(topic,lang,t) if old else llm.suggest(topic,lang,t,asked[-5:],lambda x:f.append(time.time()-s)); d=time.time()-s
        asked.append(it[0]); F.append(f[0] if f else d); T.append(d); print(f"[{lang}] …{talk[i-1]!r} ({F[-1]:.1f}s / {d:.1f}s)",*it,sep="\n   - ",flush=True)
    print("perguntas diferentes:",len(set(asked)),"de",len(asked))
F.sort();T.sort();print(f"MEDIANA {'antiga' if old else 'nova'} primeira {F[len(F)//2]:.1f}s todas {T[len(T)//2]:.1f}s")
