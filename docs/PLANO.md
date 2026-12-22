# Plano do Pygmalion

Criar peças paramétricas no FreeCAD conversando com uma IA e vendo cada etapa na tela.

## Várias IAs, a mesma peça

| | Antigravity ou Claude (MCP), principal | Chat no painel (API) |
|---|---|---|
| Onde se conversa | No painel; o aplicativo do Antigravity e o Claude Code também servem | Dentro do FreeCAD |
| Como se paga | Conta do aplicativo, dentro dos limites dela | Por uso da API |
| Precisa de | `agy` com login (conecta no primeiro clique), ou Claude Code com login | Chave do OpenCode ou do Claude |
| O painel mostra | Conversa e etapas ao vivo | Conversa, etapas e gasto |

- Os dois usam `pygmalion/ferramentas.py`, então peça, planilha e desfazer são os mesmos.
- Só um modo comanda por vez; durante uma etapa, a troca fica bloqueada.
- A conversa não passa de um modo para o outro; a peça, sim.

## Como o MCP funciona

1. O painel chama o programa oficial, `agy` ou `claude`, com o pedido e sem tocar no login dele
   (`pygmalion/agy.py` e `pygmalion/claude_code.py`). Esse programa, ou outro aplicativo, inicia `servidor_mcp.py`.
2. O servidor fala com o painel só dentro do computador, com um código secreto criado a cada sessão.
3. O painel executa a ferramenta no FreeCAD, mostra a etapa e devolve medidas, erros e imagem.

O FreeCAD precisa estar aberto, com o painel no modo MCP.

## Etapas

| # | Entrega | Situação |
|---|---|---|
| 1 | Painel, ferramentas básicas, API do Claude e do OpenCode | Construída; falta testar com chave real |
| 2 | MCP e troca de modo | Testada com o Claude Code e o `agy`; falta o aplicativo do Antigravity |
| 3a | Confiança: os cinco itens abaixo | Pronta; testada com o `agy` |
| 3b | Filete, chanfro, rebaixo, padrões, STEP/STL | Pronta; testada com o `agy` |
| 3c | Alterar peças que já existem | Pronta; testada com o `agy` |
| 4 | OpenAI e Gemini pela API | A fazer, se ainda fizer falta |
| 5 | Voz nos dois modos, transcrita no computador | Pronta; falta testar com fala humana |

### Etapa 3a

1. Contar os furos: se um deles cair fora da peça, a etapa falha e volta.
2. Aviso de privacidade no primeiro uso: o que vai para a IA e para quem.
3. Mostrar o plano e as medidas antes de montar, com uma aprovação. Confirmar cada etapa é opcional.
4. Perguntar medidas críticas que faltarem, como posição de furos e encaixes.
5. Botão "Desfazer" na última etapa feita.

O plano é cobrado pelo painel, não só pedido à IA: sem aprovação, as ferramentas que criam formas são recusadas.
Mudar medidas de uma peça pronta dispensa plano. Pedidos de outro aplicativo também esperam a aprovação no painel.

### Depois, conforme o uso

Usar a face selecionada como contexto; histórico por documento; receitas de peças; fotos e desenhos de
referência.
