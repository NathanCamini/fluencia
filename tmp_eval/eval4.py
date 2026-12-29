import sys,time; sys.path.insert(0,".")
import app.llm as L; from app.config import load_config
import os; os.environ["REVIEW_MODEL"]=sys.argv[1]; llm=L.LLM(load_config())
for lang,t in [("inglês","Last summer I have went to the beach with my family."),("inglês","We stayed during one week in a hotel, and the food was very good."),("inglês","I am agree with you, but it depends of the price."),("espanhol","No me gusta las películas de miedo."),("espanhol","Ayer fuimos a comer y la comida estuvo mucho buena."),("inglês","I really enjoyed the movie."),("inglês","So yesterday I go to the market for buy some fruits\nand then I meeted my friend Ana\nshe have a new job in a bank and she is very happy with this"),("espanhol","Yo soy muy cansado porque trabajé todo el dia."),("alemão","Ich bin gestern nach Hause gegangen und habe geschlaft."),("francês","Je suis allé au plage avec mes amis.")]:
    s=time.time(); r=llm.correct(t,lang); print(f"[{lang}] {t}\n  C: {r.corrected}\n  E: {r.explanation}\n  T: {r.translation} ({time.time()-s:.0f}s)",flush=True)
for lang,t in [("inglês","to call it a day"),("inglês","hope"),("inglês","He had given up hope of ever finding his way back home."),("línguas estrangeiras","meter la pata"),("línguas estrangeiras","aufgeben"),("línguas estrangeiras","desistir"),("inglês","take off"),("inglês","to let the cat out of the bag"),("inglês","break a leg"),("alemão","Ich verstehe nur Bahnhof")]:
    s=time.time(); r=llm.explain(t,lang); print(f"[{lang}] {t}\n  T: {r.translation}\n  N: {r.notes} ({time.time()-s:.0f}s)",flush=True)
print("fim")
