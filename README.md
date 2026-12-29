# Fluência

Treino de conversação em idiomas para Windows 10 e 11. O app transcreve sua fala, sugere como continuar e avalia a sessão depois. Por padrão, tudo roda no seu computador.

## Instalar

1. Instale o [Ollama](https://ollama.com/download), que roda a IA no seu computador.
2. Em [Actions](https://github.com/NathanCamini/fluencia/actions/workflows/instalador.yml), abra a execução mais recente com o sinal verde. No fim da página, em **Artifacts**, baixe **Fluencia-Instalador**.
3. Extraia o arquivo e execute `Fluencia-Instalador.exe`.
4. Abra o **Fluência** pelo ícone. Na primeira vez, ele baixa os modelos de voz e de IA, cerca de 5 GB.

O instalador não tem assinatura digital, então o Windows pode exibir um aviso. Escolha **Mais informações** e **Executar assim mesmo**.

## Usar

1. Aperte **Iniciar** e diga o tema e o idioma, como “Vou falar sobre minhas férias em inglês”.
2. Fale. O texto aparece no topo, e as sugestões mudam a cada pausa.
3. Aperte **Encerrar**. Em **Histórico**, use **Avaliar** para receber as correções.

| Atalho | Ação |
| --- | --- |
| Ctrl Alt Space | Mostrar ou esconder o Fluência, de qualquer programa |
| Enter | Iniciar |
| Espaço | Pausar ou continuar |
| Esc | Encerrar a sessão; sem sessão, esconder a janela |
| Ctrl H | Histórico |
| Ctrl M | Alternar entre a janela e a barra compacta |
| Ctrl S | Salvar a edição da transcrição |

Só o `Ctrl Alt Space` funciona com outro programa em foco. **Sempre visível**, **Configurações** e **Sair** ficam no ícone perto do relógio.

Para mover uma janela, arraste de qualquer ponto. Para redimensionar, arraste pela borda.

O que mudou em cada versão está em [NOVIDADES.md](NOVIDADES.md).

## Atualizar

Baixe o instalador novo do mesmo jeito e execute por cima. O histórico e as configurações são mantidos.

## Configurar

Clique com o botão direito no ícone perto do relógio e escolha **Configurações**: provedor de IA, modelos de voz, microfone, atalho global e duração da pausa. Salve, feche o app em **Sair** e abra de novo.

O histórico, as configurações e o log ficam em `%LOCALAPPDATA%\Fluencia`.

## Executar pelo código

Exige Git e Python 3.12.

```powershell
git clone https://github.com/NathanCamini/fluencia.git
cd fluencia
.\setup.bat
.\run.bat
```

Nesse caso, a configuração é o arquivo `.env` da própria pasta, e `update.bat` baixa a versão nova. Para testar só a IA: `.venv\Scripts\python -m app.check`

Cada envio à `main` gera e testa o instalador no GitHub Actions, onde ele fica por 14 dias. Uma tag `v*` também o publica em Releases, sem prazo.
