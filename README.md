# Fluência

Treino de conversação em idiomas para Windows 10 e 11. O app transcreve sua fala, sugere como continuar e avalia a sessão depois. Por padrão, tudo roda no seu computador.

## Instalar

No PowerShell:

```powershell
winget install -e --id Git.Git
winget install -e --id Python.Python.3.12
winget install -e --id Microsoft.VCRedist.2015+.x64
winget install -e --id Ollama.Ollama
```

Feche e reabra o PowerShell:

```powershell
git clone https://github.com/NathanCamini/fluencia.git "$HOME\fluencia"
cd "$HOME\fluencia"
.\setup.bat
.\run.bat
```

## Usar

1. Aperte **Iniciar** e diga o tema e o idioma, como “Vou falar sobre minhas férias em inglês”.
2. Fale. O texto aparece no topo, e as sugestões mudam a cada pausa.
3. Aperte **Encerrar**. Em **Histórico**, use **Avaliar** para receber as correções.

| Atalho | Ação |
| --- | --- |
| Enter | Iniciar |
| Esc | Encerrar a sessão, ou ocultar a janela |
| Ctrl H | Histórico |
| Ctrl M | Alternar entre a janela e a barra compacta |

Os atalhos funcionam com a janela do app em foco. **Sempre visível** e **Sair** ficam no ícone perto do relógio.

## Atualizar

Feche o app e execute `update.bat`.

## Configurar

As opções ficam no arquivo `.env`, criado pelo `setup.bat`: provedor de IA, modelos de voz, microfone e duração da pausa. Depois de trocar um modelo, execute `setup.bat` de novo para baixá-lo.

Para testar só a IA: `.venv\Scripts\python -m app.check`

O histórico e o log ficam em `%LOCALAPPDATA%\Fluencia`, fora desta pasta.
