# Novidades

## 29 de dezembro de 2026: conversa mais rápida e páginas do livro

### Conversa

- **Uma pergunta e duas falas.** A cada pausa, a primeira linha traz uma pergunta para puxar o assunto. As outras duas são falas suas, já no idioma do treino, prontas para dizer em voz alta.
- **Aparecem uma a uma.** Você não espera mais as três ficarem prontas para ler a primeira.
- **A conversa vem antes do livro.** Ao iniciar a conversa, a tradução do livro para na hora e libera a memória do computador. Ela volta sozinha 3 minutos depois que você termina.

### Leitura

- **Escolha as páginas.** Ao adicionar um PDF, o app mostra todas as páginas. Clique nas que não quer, como a capa e o índice. Com `Shift`, o clique vale para o intervalo; `Espaço` tira ou devolve a página marcada, e `Enter` adiciona o livro.
- **Texto mais limpo.** O título e o autor repetidos no alto ou no pé das páginas não entram mais, e linhas curtas não quebram a frase no meio.
- Os livros que já estavam na biblioteca não mudam. Para aproveitar, exclua o livro e adicione o PDF de novo.

## 29 de dezembro de 2026: janela do mesmo tamanho em todas as abas

- A janela não muda mais de tamanho ao trocar de aba: todas usam o maior tamanho. Se você redimensionar pela borda, o novo tamanho vale para todas e continua ao reabrir o app.

## 29 de dezembro de 2026: importar baralhos do Anki

- **Importar baralho** (`I`) na aba Cartões, ou arraste o arquivo para a janela: `.apkg` e `.colpkg` de qualquer versão do Anki, `.txt`, `.csv` e `.tsv`.
- **Buscar no Anki aberto** traz os baralhos direto do Anki do computador, com o complemento AnkiConnect (código 2055492159).
- Antes de gravar, você escolhe: atualizar, ignorar ou duplicar as notas que já existem; manter o progresso do Anki ou começar do zero; manter os baralhos do arquivo ou juntar tudo em um.
- Em textos e planilhas, clique no cabeçalho de cada coluna para dizer o que ela é: frente, verso, etiquetas, baralho.
- Os cartões importados aparecem com o modelo original: imagens, formatação, vários campos e lacunas (cloze). O áudio toca sozinho; `R` repete, e **Mais ▾** desliga.
- Em **Ver cartões**, a nota importada abre em **Ver**; **Editar** mostra todos os campos.
- A exportação leva tudo de volta: modelos, áudios, imagens e progresso.
- O instalador ficou maior, cerca de 190 MB, por causa do motor que mostra os cartões.

## 29 de dezembro de 2026: aba Cartões e tradutor melhor

### Cartões (`Ctrl 4`)

- Baralhos com repetição espaçada nas mesmas regras do Anki (SM-2). A lista mostra os cartões do dia: novos, a aprender e a revisar. `::` no nome cria um baralho dentro de outro.
- **Estudar** (`Enter`): `Espaço` mostra a resposta, e `1` a `4` respondem Errei, Difícil, Bom e Fácil, cada um com o próximo intervalo. `Ctrl Z` desfaz, `E` edita, `-` deixa para amanhã e `@` suspende.
- **Ver cartões** (`B`): busca com a sintaxe do Anki (`tag:leitura is:due`), edição, etiquetas, troca de baralho, suspensão e exclusão, também em grupo.
- **Adicionar** (`A`): escreva a frente e peça o verso à IA com `Ctrl G`.
- **Baralho ▾**, **Opções**: limites por dia, etapas e intervalos.

### Criar cartões do que você lê e fala

- Na Leitura, **Adicionar ao baralho** (`A`) já traz a frase, a tradução, as notas e as expressões marcadas. No modo parágrafo, clique antes na frase.
- No Histórico, **Criar cartões** aceita um trecho, a sessão inteira (um cartão só ou um por frase) ou as correções da avaliação. Você escolhe entre **Como falei**, **Versão corrigida** e **Comparar as duas**.

### Levar para o Anki

- Um clique, para um baralho ou todos: `.apkg` com o progresso, `.csv` ou envio direto ao Anki aberto, que exige o complemento AnkiConnect (código 2055492159). Os arquivos vão para Downloads.
- Reimportar o `.apkg` ou reenviar ao Anki não repete cartões.

### Tradução de livros

- Um modelo maior e mais natural, só para os livros, escolhido pela memória do computador: Gemma 4 26B com 24 GB ou mais. O download, de 15 GB, começa quando houver um livro para traduzir.
- Ele é mais lento: a biblioteca mostra o tempo restante. Deixe o app aberto, mesmo escondido; o computador não suspende enquanto traduz.
- Com o leitor em uso, a tradução do livro espera 3 minutos sem atividade, e as frases abertas recebem uma versão rápida, refeita depois.
- **Traduzir de novo** refaz os livros que já estavam prontos.

## 29 de dezembro de 2026: aba Leitura

O projeto lendo_idiomas agora faz parte do Fluencia, que passa a ter uma janela única com três abas: **Conversa**, **Leitura** e **Histórico** (`Ctrl 1`, `Ctrl 2` e `Ctrl 3`). Cada aba guarda o próprio tamanho.

### Leitura

- Arraste um livro em PDF para a aba, ou use **Adicionar PDF** (`Ctrl O`). O idioma é detectado pelo texto, e você pode escolhê-lo antes.
- O livro inteiro é traduzido em segundo plano, a partir do ponto em que você está. Dá para pausar e retomar, e a tradução continua de onde parou ao reabrir o app.
- Leia uma frase ou um parágrafo por vez. As expressões ficam sublinhadas com pontinhos coloridos: clique para ver o significado.
- **Ver tradução** (`T`) e **Dicas** (`D`) aparecem só quando você pede.
- Livros, posição, traduções e dicas ficam no mesmo banco de dados do histórico.

### Conversa e leitura

- Ao ir para a Leitura com uma sessão de fala aberta, o Fluencia pergunta se você quer encerrar. Se confirmar, o microfone desliga e a sessão é salva.
- A tradução do livro espera enquanto você conversa ou avalia uma sessão.

### Inteligência artificial

- Tudo continua local, com o Ollama. Em **Configurações**, as duas partes também aceitam Gemini, Claude e ChatGPT com a sua chave.
- `BOOK_PROVIDER` e `BOOK_MODEL` definem a IA que traduz o livro. Vazios, usam a mesma das sugestões.
- Com uma IA paga, a tradução do livro inteiro só começa quando você clica em **Traduzir livro**.

## 29 de dezembro de 2026: atualização pelo app

- **Atualizar pelo app.** Quando há versão nova, o Fluencia avisa e mostra o botão **Atualizar** na janela principal. Um clique baixa, instala e reabre o app. O histórico e as configurações são mantidos.
- O app procura versões novas ao abrir e a cada 6 horas. Para procurar na hora, clique com o botão direito no ícone perto do relógio e escolha **Procurar atualização**.
- A atualização só começa fora de uma sessão, de uma avaliação ou de uma edição.

## 28 de dezembro de 2026

### Janelas

- **Histórico sempre na frente.** Abre por cima de tudo e continua na frente mesmo quando você clica na janela principal.
- **Mover de qualquer lugar.** Clique e arraste em qualquer ponto, inclusive botões, listas e textos. Um clique sem arrastar funciona como antes. As exceções são a barra de rolagem e o texto durante a edição.
- **Copiar.** Como arrastar agora move a janela, o histórico ganhou um botão que copia a avaliação ou a transcrição aberta.

### Atalho global

- `Ctrl Alt Space` mostra ou esconde o Fluencia de qualquer programa. Esconder não encerra a sessão: o microfone continua ouvindo.
- Para trocar, clique com o botão direito no ícone perto do relógio, abra **Configurações** e mude `HOTKEY`, por exemplo `HOTKEY=ctrl+shift+f`. Vazio desliga.
- Se outro programa já usar a combinação, o Fluencia avisa ao abrir.

### Pausa

- **Pausar** (ou `Espaço`) desliga o microfone sem encerrar a sessão. **Continuar** retoma com o mesmo tema, idioma e texto.
- A frase dita logo antes da pausa ainda é transcrita.

### Editar a transcrição

1. No histórico, abra a sessão e clique em **Ver transcrição** e **Editar**.
2. Corrija o que o app entendeu errado, com uma frase por linha. Para tirar uma frase, apague a linha.
3. Clique em **Salvar** (`Ctrl S`) e depois em **Avaliar**. `Esc` cancela a edição.
