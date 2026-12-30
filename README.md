<img src="docs/fluencia.png" width="720" alt="Fluencia: conversa, leitura e cartões para aprender idiomas">

# Fluencia

Treino de idiomas para Windows 10 e 11, em uma janela discreta com quatro abas:

- **Conversa:** transcreve sua fala e sugere como continuar.
- **Leitura:** abre livros em PDF, uma frase por vez, com tradução, dicas e expressões marcadas.
- **Histórico:** guarda as conversas e avalia seus erros.
- **Cartões:** baralhos com repetição espaçada, como no Anki, criados da leitura e das conversas.

Por padrão, tudo roda no seu computador.

## Instalar

1. Instale o [Ollama](https://ollama.com/download), que roda a IA no seu computador.
2. Baixe e execute o [Fluencia-Instalador.exe](https://github.com/NathanCamini/fluencia/releases/latest/download/Fluencia-Instalador.exe).
3. Abra o **Fluencia** pelo ícone. Na primeira vez, ele baixa os modelos de voz e de IA, cerca de 5 GB.

O tradutor de livros é um modelo maior, baixado quando você adiciona o primeiro PDF: 15 GB em computadores com 24 GB de memória ou mais, 5 GB com 16 GB. Com menos memória, vale o mesmo modelo da conversa.

O instalador não tem assinatura digital, então o Windows pode exibir um aviso. Escolha **Mais informações** e **Executar assim mesmo**.

## Usar

**Conversa:** aperte **Iniciar** e diga o tema e o idioma, como “Vou falar sobre minhas férias em inglês”. O texto aparece no topo, e, a cada pausa, aparecem uma pergunta para puxar o assunto e duas falas prontas para você dizer. Ao encerrar, a sessão vai para o **Histórico**, onde **Avaliar** mostra as correções.

**Leitura:** arraste um PDF para a aba e tire as páginas que não quer, como a capa e o índice. O livro é traduzido em segundo plano enquanto você lê. PDFs escaneados precisam passar por OCR antes. Deixe o app aberto, mesmo escondido, e o computador não suspende enquanto houver livro sendo traduzido. Com o leitor em uso, a tradução do livro espera, e as frases abertas recebem uma versão rápida, refeita depois.

**Cartões:** na Leitura, **Adicionar ao baralho** (`A`) cria um cartão com a frase; no modo parágrafo, clique antes na frase. No Histórico, **Criar cartões** aceita um trecho, a sessão inteira ou as correções da avaliação, e pergunta se vai a sua fala, a versão corrigida ou as duas. Na aba, **Estudar** mostra os cartões do dia.

**Importar baralhos:** na aba Cartões, **Importar baralho** (`I`), ou arraste o arquivo para a janela. Aceita `.apkg` e `.colpkg` de qualquer versão do Anki, `.txt`, `.csv` e `.tsv` com as diretivas do Anki, e os baralhos do Anki aberto, com o AnkiConnect. Antes de gravar, escolha o que fazer com notas repetidas, se o progresso vem junto e o baralho de destino. Áudios, imagens, modelos e lacunas (cloze) aparecem como no Anki e saem de novo na exportação.

**Exportar para o Anki:** na aba Cartões, um clique salva em Downloads o `.apkg` (com o progresso) ou o `.csv`. **Enviar ao Anki aberto** exige o complemento [AnkiConnect](https://ankiweb.net/shared/info/2055492159) no Anki do computador; reenviar atualiza as notas, sem repetir.

| Atalho | Onde | Ação |
| --- | --- | --- |
| Ctrl Alt Space | Qualquer programa | Mostrar ou esconder o Fluencia |
| Ctrl 1, 2, 3 e 4 | Todas as abas | Conversa, Leitura, Histórico e Cartões |
| Enter | Conversa | Iniciar |
| Espaço | Conversa | Pausar ou continuar |
| Esc | Conversa | Encerrar a sessão; sem sessão, esconder a janela |
| Ctrl M | Conversa | Alternar com a barra compacta |
| Ctrl O | Leitura | Adicionar PDF |
| ← e → | Leitura | Frase anterior e próxima |
| T | Leitura | Ver ou ocultar a tradução |
| D | Leitura | Ver ou ocultar as dicas |
| A | Leitura | Adicionar ao baralho |
| Esc | Leitura | Voltar à biblioteca |
| Ctrl S | Histórico | Salvar a edição da transcrição |
| Enter, A, B e I | Cartões | Estudar, adicionar, ver os cartões e importar |
| Espaço | Estudo | Mostrar a resposta; depois, responder Bom |
| 1, 2, 3 e 4 | Estudo | Errei, Difícil, Bom e Fácil |
| R | Estudo | Ouvir o áudio do cartão |
| Ctrl Z | Estudo | Desfazer a última resposta |
| E, - e @ | Estudo | Editar, deixar para amanhã e suspender |
| Ctrl Enter | Novo cartão | Adicionar |
| Ctrl G | Novo cartão | Gerar o verso com IA |

Só o `Ctrl Alt Space` funciona com outro programa em foco. **Sempre visível**, **Configurações** e **Sair** ficam no ícone perto do relógio.

Para mover a janela, arraste de qualquer ponto. Para redimensionar, arraste pela borda; o tamanho vale para todas as abas.

O que mudou em cada versão está em [NOVIDADES.md](NOVIDADES.md).

## Atualizar

Quando houver versão nova, o app mostra o botão **Atualizar**. Para procurar na hora, use **Procurar atualização** no menu do ícone perto do relógio.

## Configurar

Clique com o botão direito no ícone perto do relógio e escolha **Configurações**. Salve, feche o app em **Sair** e abra de novo.

| Opção | Para que serve |
| --- | --- |
| `REALTIME_PROVIDER`, `REALTIME_MODEL` | Sugestões da conversa e dicas da leitura |
| `REVIEW_PROVIDER`, `REVIEW_MODEL` | Avaliação das conversas |
| `BOOK_PROVIDER`, `BOOK_MODEL` | Tradução do livro; vazio usa o melhor modelo local que cabe na memória |
| `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | Chaves, só para quem trocar o Ollama por outro provedor |
| `NATIVE_LANGUAGE_CODE`, `NATIVE_LANGUAGE_NAME` | Seu idioma, usado nas traduções, dicas e avaliações |
| `WHISPER_MODEL`, `LIVE_MODEL`, `WHISPER_DEVICE` | Transcrição da voz |
| `HOTKEY`, `PAUSE_MS`, `INPUT_DEVICE` | Atalho global, duração da pausa e microfone |

Provedores: `ollama`, `gemini`, `anthropic` e `openai`. A avaliação também aceita `claude_code`.

As conversas, os livros, os cartões, as configurações e o log ficam em `%LOCALAPPDATA%\Fluencia`; os áudios e as imagens dos cartões, na pasta `media`.

## Executar pelo código

Exige Git e Python 3.12.

```powershell
git clone https://github.com/NathanCamini/fluencia.git
cd fluencia
.\setup.bat
.\run.bat
```

Nesse caso, a configuração é o arquivo `.env` da própria pasta, e `update.bat` baixa a versão nova. Para testar só a IA: `.venv\Scripts\python -m app.check`

```text
fluencia/
├── main.py                 # entrada, instância única, log
├── requirements.txt
├── .env.example            # configuração padrão
├── app/
│   ├── config.py           # leitura das configurações
│   ├── ai.py               # IA compartilhada: preparo e prioridade
│   ├── llm.py              # pedidos à IA, da conversa, da leitura e dos cartões
│   ├── providers.py        # Ollama, Gemini, Claude, ChatGPT, Claude Code
│   ├── prompts.py
│   ├── languages.py        # nomes e detecção de idioma
│   ├── db.py               # SQLite: conversas, livros, traduções, dicas, cartões
│   ├── system.py           # memória, disco e suspensão do computador
│   ├── controller.py       # fluxo da conversa
│   ├── audio.py, stt.py    # microfone, VAD e Whisper
│   ├── hotkey.py, updater.py, check.py, selftest.py, version.py
│   ├── reading/
│   │   ├── controller.py   # biblioteca, posição e fila de tradução
│   │   ├── pdf.py          # texto e parágrafos do PDF
│   │   ├── segment.py      # divisão em frases e palavras
│   │   └── phrasal.py      # detecção local de expressões
│   ├── cards/
│   │   ├── srs.py          # agendamento SM-2, igual ao do Anki
│   │   ├── store.py        # baralhos, notas, filas de estudo e busca
│   │   ├── markup.py       # negrito e riscado, para HTML
│   │   ├── notetypes.py    # tipos de nota, do app e importados
│   │   ├── render.py       # modelos, filtros e lacunas, como no Anki
│   │   ├── package.py      # leitura de .apkg e .colpkg
│   │   ├── textfile.py     # leitura de .txt, .csv e .tsv
│   │   ├── importer.py     # duplicatas, progresso e gravação
│   │   ├── media.py        # pasta de áudios e imagens
│   │   ├── player.py       # áudio dos cartões
│   │   ├── export.py       # .apkg e .csv
│   │   ├── anki_connect.py # troca com o Anki aberto
│   │   └── controller.py   # pedidos à IA, importação e exportação
│   └── ui/
│       ├── window.py       # janela com abas, arraste e confirmação
│       ├── talk.py         # aba Conversa e barra compacta
│       ├── reading.py      # aba Leitura
│       ├── pages.py        # escolha das páginas do PDF
│       ├── history.py      # aba Histórico
│       ├── cards/          # aba Cartões: baralhos, estudo, navegador, criação e importação
│       ├── shell.py        # passagem entre abas e janelas
│       ├── tray.py         # ícone perto do relógio
│       └── theme.py, widgets.py
└── packaging/              # instalador e arquivos de teste
```

Cada envio de código à `main` gera, testa e publica uma versão em [Releases](https://github.com/NathanCamini/fluencia/releases) pelo GitHub Actions.
