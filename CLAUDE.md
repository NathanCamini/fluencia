# Fluencia

App desktop para Windows 10/11 (Python 3.12, PySide6) que ajuda a aprender idiomas: conversa, leitura de PDF,
histórico e cartões. A estrutura das pastas e os atalhos estão no `README.md`.

## Regras

- Código e nomes em inglês; textos da interface, comentários, docstrings, commits e documentação em português do Brasil.
- Visual minimalista e escuro, no estilo do Raycast. Reaproveite `app/ui/widgets.py`, `window.py` e `theme.py`.
- IA local (Ollama) por padrão. Gemini, Claude e ChatGPT são opcionais, com chave da pessoa.
- Sem dependência nova, a não ser que a issue peça ou que não haja outro caminho; nesse caso, explique.
- Mudança enxuta: nada além do pedido, sem refatorar o que está em volta.
- O repositório é público: nada de chaves, dados pessoais ou caminhos de quem usa.
- Não altere `.github/`, `app/version.py` nem o número da versão: a versão nasce no workflow.

## Armadilhas

- O SQLite principal (`app/db.py`, `CardStore`) só é usado na thread principal. Trabalho pesado vai para uma thread, com
  conexão própria (`app/cards/importer.py: connect`), e volta por sinal com `QueuedConnection`.
- O banco dos usuários já existe: tabela nova com `CREATE TABLE IF NOT EXISTS`, coluna nova em `COLUMNS_ADDED`. Nunca apague dados.
- `Signal(int)` tem 32 bits; ids de baralhos, notas e cartões são maiores. Use `Signal(object)`.
- Nada de filtro de eventos no `QApplication`: ele recebe objetos do motor de páginas e derruba o app. Veja `WindowMover`.
- Todo diálogo herda de `Dialog` (`app/ui/window.py`); sem isso, abre atrás da janela no Windows.
- O app encerra por `leave()` (`app/system.py`). Configurações precisam estar gravadas antes.
- `app/cards/srs.py`, `render.py`, `package.py` e `export.py` foram conferidos contra o Anki oficial. Mude com cuidado.

## Verificações

```bash
python -m pyflakes app main.py packaging/test/telas.py
python packaging/test/telas.py /tmp/telas   # abre o app sem tela e salva uma imagem de cada aba
```

Abra as imagens da parte que mudou e confira o visual. Se a mudança criar uma tela, inclua-a em `telas.py`.

O teste completo (instalador, teclado, janelas e atualização) roda no Windows a cada envio, pelo workflow **Instalador**.
Ele usa `app/selftest.py`: amplie-o quando a mudança depender do Windows.

## Documentação

- `NOVIDADES.md` é o que a pessoa lê ao atualizar. Descreva a mudança no topo, com a data e os atalhos, em linguagem simples.
- `README.md`: atualize quando mudar uso, atalho, configuração ou estrutura.
