import sys,time,threading,os,subprocess
old=sys.argv[1]=="old"; sys.path.insert(0,"tmp_eval/old" if old else ".")
os.environ["BOOK_MODEL"]="gemma4:e4b-it-qat"
import app.llm as L; from app.config import load_config
llm=L.LLM(load_config()); ps=lambda: print(subprocess.run(["ollama","ps"],capture_output=True,text=True).stdout)
C=[("Minhas férias na praia","inglês",""),("Minha viagem","inglês","We arrived late at the hotel and the receptionist told us that"),("Comida","espanhol","A mí me gusta cocinar, sobre todo cuando"),("Meu trabalho","inglês","The biggest problem in my team is"),
("Minhas férias na praia","inglês","Last summer I traveled to the beach with my family.\nWe stayed there for one week and the weather was great."),
("Minhas férias na praia","inglês","Last summer I traveled to the beach with my family.\nEvery morning we walked to"),
("Meu trabalho como programador","inglês","I work as a developer in a big company.\nI like my job but sometimes the meetings are very long."),
("Entrevista de emprego","inglês","Hello my name is Carlos and I have five years of experience in sales.\nI want this job because"),
("Um filme que eu vi","inglês","Yesterday I watched a movie about a man who lives alone on Mars."),
("Meu fim de semana","espanhol","El sábado fui al mercado con mi hermana.\nCompramos muchas frutas."),
("Minha cidade","francês","J'habite dans une petite ville au sud du Brésil."),
("Meu dia","alemão","Heute bin ich um sieben Uhr aufgestanden und habe Kaffee getrunken."),
("Estudar inglês","inglês","I study English every day. I use an app and I watch videos.\nThe most difficult part is speaking."),
("Meu cachorro","inglês","I have a dog, his name is Thor.\nHe is very funny and he likes to eat my shoes."),
("Futebol","inglês","I play soccer with my friends every Friday night.")]
llm.warm_up(); q=n=0; T=[]; F=[]
for rep in range(2):
  for topic,lang,t in C:
    s=time.time(); first=[]
    items=llm.suggest(topic,lang,t) if old else llm.suggest(topic,lang,t,lambda i:first.append(time.time()-s))
    d=time.time()-s; T.append(d); F.append(first[0] if first else d)
    print(f"[{lang}] …{t[-60:]!r} ({F[-1]:.1f}s / {d:.1f}s)",*items,sep="\n   - ",flush=True)
    if not old: n+=2; q+=sum(i.rstrip().endswith(("?","？")) for i in items[1:]); assert len(items)==3,items
T.sort();F.sort(); print(f"\nMEDIANA primeira {F[len(F)//2]:.1f}s  todas {T[len(T)//2]:.1f}s; continuações em forma de pergunta: {q}/{n}")

print("== conversa que cresce"); talk=["Last summer I traveled to the beach with my family.","We stayed there for one week.","The weather was great.","Every day we woke up early and we walked to","My brother learned how to surf.","At night we ate fish in a small restaurant.","The last day was sad because","I want to go back next year."]; F=[];T=[]
ctx=llm.extract_context("Vou falar sobre minhas férias na praia em inglês")
for i in range(0,len(talk)+1):
    s=time.time(); f=[]; it=llm.suggest(ctx.topic,"inglês","\n".join(talk[:i]),lambda x:f.append(time.time()-s)); d=time.time()-s; F.append(f[0]);T.append(d)
    print(f"[inglês] …{(talk[i-1] if i else '')!r} ({f[0]:.1f}s / {d:.1f}s)",*it,sep="\n   - ",flush=True)
F.sort();T.sort();print(f"MEDIANA crescendo primeira {F[4]:.1f}s todas {T[4]:.1f}s")
print("fim")
