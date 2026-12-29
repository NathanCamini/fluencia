"""Detecção local de expressões, mostrada enquanto a IA ainda não analisou a frase."""

import re

from .segment import Token

PHRASAL_VERBS = {
    "break down": "quebrar (máquina); desabar emocionalmente",
    "break up": "terminar (relacionamento); dispersar",
    "break in": "arrombar, invadir",
    "bring up": "criar (filhos); mencionar um assunto",
    "bring about": "provocar, causar",
    "call off": "cancelar",
    "call on": "visitar; pedir a alguém (para falar)",
    "carry on": "continuar",
    "carry out": "realizar, executar",
    "catch up": "alcançar; pôr em dia",
    "come across": "encontrar por acaso; parecer",
    "come back": "voltar",
    "come in": "entrar",
    "come on": "vamos!; começar a funcionar",
    "come out": "sair; ser revelado",
    "come up": "surgir (assunto/problema)",
    "cut off": "cortar, interromper, isolar",
    "figure out": "entender, descobrir",
    "fill in": "preencher; substituir alguém",
    "find out": "descobrir",
    "get along": "dar-se bem",
    "get away": "escapar, fugir",
    "get back": "voltar; recuperar",
    "get by": "virar-se, sobreviver com pouco",
    "get in": "entrar (em carro, lugar)",
    "get off": "descer (de veículo); sair",
    "get on": "subir (em veículo); progredir",
    "get out": "sair",
    "get over": "superar",
    "get up": "levantar-se",
    "give away": "dar de graça; revelar (segredo)",
    "give in": "ceder, render-se",
    "give up": "desistir",
    "go ahead": "prosseguir",
    "go away": "ir embora",
    "go back": "voltar",
    "go off": "disparar (alarme); explodir; estragar",
    "go on": "continuar; acontecer",
    "go out": "sair; apagar (luz/fogo)",
    "go over": "revisar",
    "go through": "passar por (dificuldade); examinar",
    "grow up": "crescer, amadurecer",
    "hang on": "esperar um pouco; segurar firme",
    "hang out": "passar o tempo, sair com amigos",
    "hang up": "desligar (telefone)",
    "hold on": "esperar; segurar",
    "hold back": "conter, reprimir",
    "keep on": "continuar",
    "keep up": "acompanhar o ritmo; manter",
    "let down": "decepcionar",
    "let in": "deixar entrar",
    "look after": "cuidar de",
    "look for": "procurar",
    "look forward": "aguardar com expectativa (to)",
    "look into": "investigar",
    "look out": "tomar cuidado",
    "look up": "procurar (informação); melhorar",
    "make out": "distinguir, entender; dar uns amassos",
    "make up": "inventar; fazer as pazes; compor",
    "pass away": "falecer",
    "pass out": "desmaiar; distribuir",
    "pick up": "pegar, buscar; aprender aos poucos",
    "point out": "apontar, observar",
    "put away": "guardar",
    "put off": "adiar; desanimar",
    "put on": "vestir; ligar; fingir",
    "put out": "apagar (fogo); incomodar",
    "put up": "hospedar; montar; erguer",
    "run away": "fugir",
    "run into": "encontrar por acaso; colidir",
    "run out": "acabar, esgotar (of)",
    "set off": "partir (viagem); disparar",
    "set up": "montar, organizar, fundar",
    "settle down": "acalmar-se; estabelecer-se",
    "show up": "aparecer, comparecer",
    "shut up": "calar a boca",
    "sit down": "sentar-se",
    "stand up": "levantar-se; dar bolo",
    "stand out": "destacar-se",
    "take off": "decolar; tirar (roupa)",
    "take on": "assumir; contratar",
    "take over": "assumir o controle",
    "take up": "começar (hobby); ocupar (espaço/tempo)",
    "think over": "pensar bem, refletir",
    "throw away": "jogar fora",
    "turn down": "recusar; abaixar (volume)",
    "turn off": "desligar",
    "turn on": "ligar",
    "turn out": "revelar-se, acabar sendo",
    "turn up": "aparecer; aumentar (volume)",
    "wake up": "acordar",
    "work out": "resolver; malhar; dar certo",
    "write down": "anotar",
}

_IRREGULAR = {
    "break": "broke broken",
    "bring": "brought",
    "come": "came",
    "cut": "cut",
    "find": "found",
    "get": "got gotten",
    "give": "gave given",
    "go": "went gone goes",
    "grow": "grew grown",
    "hang": "hung",
    "hold": "held",
    "keep": "kept",
    "let": "let",
    "make": "made",
    "put": "put",
    "run": "ran run",
    "set": "set",
    "shut": "shut",
    "sit": "sat",
    "stand": "stood",
    "take": "took taken",
    "think": "thought",
    "throw": "threw thrown",
    "wake": "woke woken",
    "write": "wrote written",
}
_BASE_FORM = {form: verb for verb, forms in _IRREGULAR.items() for form in forms.split()}
_VERBS = {key.split()[0] for key in PHRASAL_VERBS}
_PARTICLES = {key.split()[1] for key in PHRASAL_VERBS}
_GERMAN_PREFIXES = set(
    "an auf aus ab mit zu ein vor nach zurück weg los fest hin her um bei weiter fort heim "
    "zusammen vorbei herein hinaus heraus ".split()
)


def _base_form(word: str) -> str:
    """Infinitivo do verbo em inglês, ou vazio se ele não estiver na lista."""
    word = re.sub(r"['’]s$", "", word.lower())
    if word in _VERBS or word in _BASE_FORM:
        return _BASE_FORM.get(word, word)
    candidates = []
    if word.endswith("ies"):
        candidates.append(word[:-3] + "y")
    if word.endswith("es"):
        candidates.append(word[:-2])
    if word.endswith("s"):
        candidates.append(word[:-1])
    if word.endswith("ed"):
        candidates += [word[:-2], word[:-1], word[:-3]]
    if word.endswith("ing"):
        candidates += [word[:-3], word[:-3] + "e", word[:-4]]
    return next((c for c in candidates if c in _VERBS), "")


def detect(text: str, tokens: list[Token], language: str) -> list[dict]:
    if language == "en":
        return _english(tokens)
    if language == "de":
        return _german(text, tokens)
    return []


def _english(tokens: list[Token]) -> list[dict]:
    found = []
    for i, token in enumerate(tokens):
        verb = _base_form(token.text)
        for following in tokens[i + 1 : i + 4] if verb else []:
            key = f"{verb} {following.text.lower()}"
            if following.text.lower() in _PARTICLES and key in PHRASAL_VERBS:
                found.append(
                    {
                        "words": [token.text, following.text],
                        "kind": "phrasal_verb",
                        "meaning": f"{key}: {PHRASAL_VERBS[key]}",
                    }
                )
                break
    return found


def _german(text: str, tokens: list[Token]) -> list[dict]:
    return [
        {
            "words": [token.text],
            "kind": "separable_verb",
            "meaning": f"“{token.text}” no fim da oração costuma ser o prefixo de um verbo separável. "
            "Junte-o ao verbo conjugado para achar o significado.",
        }
        for token in tokens
        if token.text in _GERMAN_PREFIXES and re.match(r"\s*(?:[.,;:!?…»\"”]|$)", text[token.end :])
    ]
