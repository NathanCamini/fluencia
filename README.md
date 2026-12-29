# Fluencia

Treino de idiomas para Windows 10 e 11, em uma janela discreta com três abas:

- **Conversa:** transcreve sua fala e sugere como continuar.
- **Leitura:** abre livros em PDF, uma frase por vez, com tradução, dicas e expressões marcadas.
- **Histórico:** guarda as conversas e avalia seus erros.

Por padrão, tudo roda no seu computador.

## Instalar

1. Instale o [Ollama](https://ollama.com/download), que roda a IA no seu computador.
2. Baixe e execute o [Fluencia-Instalador.exe](https://github.com/NathanCamini/fluencia/releases/latest/download/Fluencia-Instalador.exe).
3. Abra o **Fluencia** pelo ícone. Na primeira vez, ele baixa os modelos de voz e de IA, cerca de 5 GB.

O instalador não tem assinatura digital, então o Windows pode exibir um aviso. Escolha **Mais informações** e **Executar assim mesmo**.

## Usar

**Conversa:** aperte **Iniciar** e diga o tema e o idioma, como “Vou falar sobre minhas férias em inglês”. O texto aparece no topo, e as sugestões mudam a cada pausa. Ao encerrar, a sessão vai para o **Histórico**, onde **Avaliar** mostra as correções.

**Leitura:** arraste um PDF para a aba. O livro é traduzido em segundo plano enquanto você lê. PDFs escaneados precisam passar por OCR antes.

| Atalho | Onde | Ação |
| --- | --- | --- |
| Ctrl Alt Space | Qualquer programa | Mostrar ou esconder o Fluencia |
| Ctrl 1, 2 e 3 | Todas as abas | Conversa, Leitura e Histórico |
| Enter | Conversa | Iniciar |
| Espaço | Conversa | Pausar ou continuar |
| Esc | Conversa | Encerrar a sessão; sem sessão, esconder a janela |
| Ctrl M | Conversa | Alternar com a barra compacta |
| Ctrl O | Leitura | Adicionar PDF |
| ← e → | Leitura | Frase anterior e próxima |
| T | Leitura | Ver ou ocultar a tradução |
| D | Leitura | Ver ou ocultar as dicas |
| Esc | Leitura | Voltar à biblioteca |
| Ctrl S | Histórico | Salvar a edição da transcrição |

Só o `Ctrl Alt Space` funciona com outro programa em foco. **Sempre visível**, **Configurações** e **Sair** ficam no ícone perto do relógio.

Para mover a janela, arraste de qualquer ponto. Para redimensionar, arraste pela borda.

O que mudou em cada versão está em [NOVIDADES.md](NOVIDADES.md).

## Atualizar

Quando houver versão nova, o app mostra o botão **Atualizar**. Para procurar na hora, use **Procurar atualização** no menu do ícone perto do relógio.

## Configurar

Clique com o botão direito no ícone perto do relógio e escolha **Configurações**. Salve, feche o app em **Sair** e abra de novo.

| Opção | Para que serve |
| --- | --- |
| `REALTIME_PROVIDER`, `REALTIME_MODEL` | Sugestões da conversa e dicas da leitura |
| `REVIEW_PROVIDER`, `REVIEW_MODEL` | Avaliação das conversas |
| `BOOK_PROVIDER`, `BOOK_MODEL` | Tradução do livro; vazio usa a IA das sugestões |
| `GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | Chaves, só para quem trocar o Ollama por outro provedor |
| `NATIVE_LANGUAGE_CODE`, `NATIVE_LANGUAGE_NAME` | Seu idioma, usado nas traduções, dicas e avaliações |
| `WHISPER_MODEL`, `LIVE_MODEL`, `WHISPER_DEVICE` | Transcrição da voz |
| `HOTKEY`, `PAUSE_MS`, `INPUT_DEVICE` | Atalho global, duração da pausa e microfone |

Provedores: `ollama`, `gemini`, `anthropic` e `openai`. A avaliação também aceita `claude_code`.

As conversas, os livros, as configurações e o log ficam em `%LOCALAPPDATA%\Fluencia`.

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
│   ├── llm.py              # pedidos à IA, da conversa e da leitura
│   ├── providers.py        # Ollama, Gemini, Claude, ChatGPT, Claude Code
│   ├── prompts.py
│   ├── languages.py        # nomes e detecção de idioma
│   ├── db.py               # SQLite: conversas, livros, traduções, dicas
│   ├── controller.py       # fluxo da conversa
│   ├── audio.py, stt.py    # microfone, VAD e Whisper
│   ├── hotkey.py, updater.py, check.py, selftest.py, version.py
│   ├── reading/
│   │   ├── controller.py   # biblioteca, posição e fila de tradução
│   │   ├── pdf.py          # texto e parágrafos do PDF
│   │   ├── segment.py      # divisão em frases e palavras
│   │   └── phrasal.py      # detecção local de expressões
│   └── ui/
│       ├── window.py       # janela com abas, arraste e confirmação
│       ├── talk.py         # aba Conversa e barra compacta
│       ├── reading.py      # aba Leitura
│       ├── history.py      # aba Histórico
│       ├── shell.py        # passagem entre abas e janelas
│       ├── tray.py         # ícone perto do relógio
│       └── theme.py, widgets.py
└── packaging/              # instalador e arquivos de teste
```

Cada envio de código à `main` gera, testa e publica uma versão em [Releases](https://github.com/NathanCamini/fluencia/releases) pelo GitHub Actions.
