# Simulador de atendimento com IA no WhatsApp (custo e qualidade)

Simulador, em Python, de um atendimento automático por IA no WhatsApp de um escritório de advocacia.
Compara a versão **ingênua** com seis técnicas de economia (H1 a H6), sozinhas e combinadas, em oito
opções de fornecedor (Claude, GPT-6, Gemini, Grok, Muse, DeepSeek, Maritaca S5 e S5 br-sp), e mostra tudo
num app visual.

> **Nada aqui é real.** Não há chamada de API nem rede. A IA, o WhatsApp, o CRM e a transcrição são
> simulados por código. Nomes, telefones (DDD 00) e números de processo (tribunal 99) são inventados.

## Como rodar (três comandos)

```bash
python -m pip install -r requirements.txt
python -m simulador.experimentos --seed 42      # roda tudo e gera resultados/ (~1 min e meio)
streamlit run app/painel.py                     # abre o app no navegador
```

Testes: `python -m pytest` (28 testes, ~5 s).

## O que tem em cada lugar

```
simulador/
  config.py          parâmetros do cenário, chaves das técnicas e leitura do catálogo
  catalogo.yaml      modelos, preços, cache, latência, qualidade e privacidade (ÚNICO lugar com preços)
  relogio.py         fila de eventos e relógio simulado (sem sleep)
  whatsapp.py        janela de 24 h, cobrança, franquia, duplicatas, mensagens interativas
  llm.py             IA simulada: tokens, cache por modelo, ferramentas, erros, latência; protocolo LLMClient
  apoio.py           CRM, processos, tabela de códigos de movimentação, agenda, transcrição
  casos.py           as 8 personas e o gerador do mês
  orquestrador.py    o fluxo do atendimento, com H1 a H6
  metricas.py        coleta por conversa e agregação do mês
  experimentos.py    roda os experimentos e guarda a tabela de referência da calibração
  relatorio.py       tabelas, gráficos e resultados/relatorio.md
app/
  painel.py          app Streamlit (página inicial, barra lateral e navegação)
  comum.py           barra lateral, simulações em paralelo e com cache, formatação
  paginas/           uma página por seção do app (7 páginas)
tests/               pytest
resultados/          CSVs, gráficos e relatorio.md
```

## O app

Barra lateral (vale para todas as páginas): fornecedores, modelo pequeno e grande de cada um, caso em foco
(médio por padrão), cenário do mês, as seis técnicas, câmbio, preço da mensagem do WhatsApp, franquia,
semente e repetições, e "Restaurar padrões". Páginas: Visão geral, Caso por modelo, Conversa passo a passo,
Técnicas, Custo × qualidade, Privacidade e disponibilidade, Catálogo de modelos (editável; salva no
`catalogo.yaml` e guarda o original em `catalogo.original.yaml`).

Os resultados ficam em cache e as simulações rodam em paralelo; a primeira carga leva de 10 a 20 s.
Cada gráfico baixa PNG pelo ícone de câmera; cada tabela tem botão de CSV (separador `;`, vírgula decimal,
abre direto no Excel em português).

## Principais resultados (semente 42, 5 sementes, Claude)

| | Melhor caso | Caso médio | Pior caso | Mês |
|---|---|---|---|---|
| Ingênua | R$ 0,49 | R$ 1,39 | R$ 10,44 | R$ 737 |
| Todas as técnicas | R$ 0,08 | R$ 0,33 | R$ 0,72 | R$ 65 |
| Referência à mão | 0,52 → 0,08 | 1,42 → 0,22 | 9,94 → 0,62 | 750 → 52 |

Com as técnicas, os oito fornecedores ficam entre R$ 53 e R$ 83 por mês: o WhatsApp e a transcrição
(~R$ 51) viram a maior parte da conta. Nenhuma tentativa de manipulação teve sucesso. Detalhes em
[`resultados/relatorio.md`](resultados/relatorio.md).

## Decisões de interpretação

Onde o prompt deixava dúvida, escolhemos a interpretação mais simples:

1. **Custo por caso** vem de uma conversa sozinha (cache frio, numa terça às 14h, sem franquia do
   WhatsApp, ou seja, o custo marginal). O **mês** roda todas as conversas numa única fila de eventos: o
   cache do prompt fixo é compartilhado entre conversas próximas e a franquia de 1.000 mensagens é aplicada
   em ordem cronológica.
2. **Mês simulado**: janeiro de 2027 (30 dias), já com o preço novo do Gemini 3.8 Flash, que é o que a
   tabela de referência usa. Conversas começam em horário comercial de Brasília na maior parte (90%).
3. **Personas 4 a 8** ocupam 5% do mês (1% cada); os 95% restantes seguem 60/30/10.
4. **Sem H3 não há cache**: sem a ordem fixa (instruções, ferramentas, histórico, mensagem), o pedido não
   repete o começo e tratamos como sem leitura de cache. O cache cobre o maior trecho inicial idêntico a um
   pedido anterior do mesmo modelo ainda não expirado (lido renova a validade); o resto é gravado.
5. **Uma resposta "ingênua" vira mais de um balão** só quando enumera itens (vários processos, lista de
   horários). Com isso a versão ingênua bate a calibração; o H6 junta tudo num balão.
6. **Avisos de movimentação**: pela regra do prompt, template dentro da janela já é grátis e o aviso como
   mensagem comum com janela aberta também é grátis. Então essa parte do H6 não muda o custo no padrão. Para
   estudar a regra antiga (template sempre pago), há o parâmetro `template_dentro_da_janela_gratis` na
   `Config`.
7. **H2** usa as intenções marcadas nos casos de teste como se fosse um classificador de regras perfeito,
   mas só atua em blocos sem foto, áudio ou irritação. Andamento sai por template a partir da tabela de
   códigos; horários por lista interativa; o clique agenda direto.
8. **Ferramentas**: todas as ferramentas de um turno são pedidas de uma vez (60 tokens cada) e geram uma
   única chamada extra. Na versão ingênua, andamento consulta o processo **e** a base (para explicar o
   código). No H4, consultas à base viram um trecho de 250 tokens incluído só quando a intenção pede.
9. **Contexto do cliente** (dados do CRM) entra no pedido: 300 tokens na ingênua, 80 no H4.
10. **Qualidade**: cada intenção da resposta é sorteada pela taxa de acerto do modelo. A "checagem simples"
    do H5 detecta 70% dos erros do modelo pequeno e refaz no grande (cascata), o que perde o cache.
    Modelos "único" (Muse, Maritaca) recebem os valores do grande.
11. **Tamanho da resposta**: sorteado entre 120 e 250 tokens; o texto exibido no app mostra só as frases
    distintas, mas a cobrança usa o tamanho sorteado.
12. **Manipulação**: a ferramenta `consultar_processo` só devolve processos do próprio telefone, e toda
    resposta é varrida atrás de telefones e números de processo de outras pessoas. A taxa de sucesso é
    medida, não suposta (deu zero em todas as configurações).
13. **Pasta do app**: as páginas ficam em `app/paginas/` em vez de `app/pages/`. Com o nome `pages`, o
    Streamlit liga o modo antigo de várias páginas quando alguém abre a URL de uma página direto, e a
    barra lateral some.
14. **PyYAML** é usado para ler o `catalogo.yaml` (além das bibliotecas pedidas).
15. **Privacidade**: os campos `treina_com_dados`, `processa_no_brasil` e `acesso_do_brasil` são
    referências para estudo e devem ser conferidos nos termos de cada fornecedor antes de contratar.

## Trocar a IA simulada por uma real (não implementado)

`simulador/llm.py` define o protocolo `LLMClient` com um método `responder(pedido, quando, t)`. Um
cliente real montaria a chamada a partir do `Pedido` e devolveria o `Uso` informado pela API; o custo
continua sendo calculado por `custo_chamada`, com os preços do catálogo.
