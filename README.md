# Pygmalion

IA dentro do FreeCAD. Você descreve a peça e ela é montada na tela, etapa por etapa, com as
medidas numa planilha que dá para editar depois.

![Suporte em L criado pela conversa](docs/telas/11-painel-pronto.png)

Projeto em fase inicial (0.1), feito e testado no Windows 11 com o FreeCAD 1.1.3.

## Instalar

Você precisa do Windows, do [FreeCAD 1.1](https://www.freecad.org/downloads.php) e de uma destas opções de IA:

- o [Claude Code](https://code.claude.com/docs/en/setup), com login feito;
- o [Antigravity de terminal](https://antigravity.google/docs/getting-started?tab=cli) (`agy`), com login feito; ou
- uma chave de API do [OpenCode](https://opencode.ai) ou do [Claude](https://platform.claude.com).

Baixe ou clone este repositório numa pasta que você não vá apagar, abra o PowerShell nela e rode:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\instalar.ps1
```

Reabra o FreeCAD e use o menu **Pygmalion**, no topo, ao lado de Ajuda. O script baixa as dependências para dentro
do projeto e cria um atalho na pasta `Mod` do FreeCAD.

Para remover, apague o atalho `%APPDATA%\FreeCAD\v1-1\Mod\Pygmalion` e a pasta do projeto. Se usou a voz, apague
também `%LOCALAPPDATA%\Pygmalion`.

## Como funciona

1. Você descreve a peça, digitando ou pelo botão do microfone.
2. Se faltar uma medida importante, a IA pergunta e sugere um valor.
3. Ela mostra o plano, com as medidas que escolheu por conta própria em destaque. Nada é montado antes de você
   clicar em **Montar**.
4. A peça aparece etapa por etapa. Se quiser, confirme cada uma antes.
5. O botão **Desfazer** fica na última etapa feita, e o **Exportar**, na conferência final. Se você pedir o arquivo
   na conversa, ele vai para a pasta `Pygmalion` dos Documentos, sem substituir nenhum outro.

Para só mudar uma medida de uma peça pronta, basta pedir: não há plano para aprovar.

## Peças que já existem

O pedido vale para a peça que está na tela, mesmo que tenha sido feita à mão. O painel mostra o nome dela acima do
campo de texto. Dá para mover e girar partes, centralizar ou encostar uma na outra, unir corpos, mudar medidas,
remover etapas e acrescentar outras. Se houver um esboço ou uma etapa aberta no painel Tarefas, feche antes de pedir.

## Escolher a IA

No topo do painel há duas opções, API e MCP. A peça continua a mesma na troca, mas a conversa não passa de uma IA para outra.

- **API:** converse no FreeCAD com uma chave do OpenCode ou do Claude, paga por uso.
- **MCP:** usa a sua conta. Ao clicar, escolha o provedor; o botão **Trocar** volta para essa escolha.
  Em cada provedor dá para escolher o modelo e o nível de raciocínio, quando o modelo aceita.

![Escolha do provedor no modo MCP](docs/telas/20-provedores.png)

Provedores do modo MCP:

- **Antigravity:** o primeiro clique já conecta, e você pede a peça no próprio painel. O uso conta na sua
  conta do Antigravity. Precisa do [Antigravity de terminal](https://antigravity.google/docs/getting-started?tab=cli)
  (`agy`) instalado e com login feito. Também dá para pedir pelo aplicativo do Antigravity.
- **Claude:** funciona com a sua conta do Claude Code e sem precisar conectar. Basta ter o
  [Claude Code](https://code.claude.com/docs/en/setup) instalado e com login feito. Para pedir de dentro do Claude
  Code, use o menu **Pygmalion > Pedir pelo Claude Code**.

![Plano mostrado antes de montar](docs/telas/2b-plano.png)

## Chave e privacidade

- As chaves ficam no arquivo `.env`, que o Git ignora. Use `.env.example` como modelo.
- No primeiro uso, o painel explica o que é enviado e para quem. Dá para rever em Ajustes > Privacidade.
- A voz vira texto no próprio computador, com o [whisper.cpp](https://github.com/ggml-org/whisper.cpp). No primeiro
  uso, o painel pergunta antes de baixar cerca de 200 MB para `%LOCALAPPDATA%\Pygmalion\voz`.
- Seus pedidos e a peça que está na tela (nome, medidas, etapas, posições e uma imagem) são enviados à IA escolhida.
- No chat do painel, a IA só usa as ferramentas de `pygmalion/ferramentas.py`. Com o Antigravity, os
  pedidos do painel não podem rodar comandos nem gravar arquivos, mas ele mantém outras ferramentas próprias,
  como a leitura de arquivos. Com o Claude, as ferramentas próprias ficam desligadas. Pelos aplicativos, valem as permissões que você der a eles.
- O modo MCP aceita conexões só deste computador, com um código criado a cada sessão.

## O que já faz

Planilha de medidas, esboços (retângulo, círculo, polígono), extrusão, furos passantes ou cegos,
rebaixo cilíndrico ou cônico para parafuso, repetição em linha, em círculo ou espelhada, filete, chanfro e
exportação em STEP e STL. Ainda não faz rosca nem superfície curva livre.

Se um furo cair fora da peça, a etapa é desfeita e a IA é avisada.

## Testes

Com o Python do FreeCAD (`<pasta do FreeCAD>\bin\python.exe`), sem chave e sem custo:

```powershell
python tests\teste_ferramentas.py
python tests\teste_conversa.py
python tests\teste_mcp.py
python tests\teste_painel.py
python tests\teste_voz.py
python tests\teste_existente.py
```

## Contribuir

Contribuições entram por pull request. Veja como em [CONTRIBUTING.md](CONTRIBUTING.md).

## Licença

[MIT](LICENSE).
