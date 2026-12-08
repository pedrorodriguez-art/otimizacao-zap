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

Testes: `python -m pytest` (63 testes, ~30 s, sem nenhuma chamada real).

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

## Agentes que imitam clientes (modelos reais, com custo ao vivo)

A pasta `agentes/` testa modelos de verdade no atendimento. Cada conversa tem três papéis separados:
o **cliente** (um modelo fixo fazendo o papel de uma pessoa a partir de uma ficha), o **atendente** (o
modelo testado, o único que muda entre as rodadas) e o **avaliador**. A pergunta que a rodada responde:
**quanto custa, em cada modelo, uma conversa resolvida?**

```bash
python -m agentes.rodada                                   # tudo com IA simulada, de graça
python -m agentes.rodada --personas 1,3,8,10 --pausa 2     # simulada e devagar, para ver no app
python -m agentes.rodada --piloto --real --teto-usd 2      # piloto real: 2 personas, 2 modelos, 1 repetição
python -m agentes.rodada --real --modelos haiku,sonnet,flash --repeticoes 3 --teto-usd 30 --teto-usd-modelo 12
python -m agentes.calibrar_avaliador --exportar 20         # separa conversas para a equipe marcar à mão
python -m agentes.calibrar_avaliador                       # compara as notas humanas com as do avaliador
```

Chaves de API: copie `.env.exemplo` para `.env` (que está no `.gitignore`) e preencha só as que for usar.
No app, a página **Rodada ao vivo** lê o registro de gastos a cada 3 s.

```
agentes/
  personas/*.yaml        14 fichas (quem é, o que quer, o que só conta se perguntarem, jeito de escrever,
                         paciência, quando acaba, gabarito e um roteiro curto para o modo simulado)
  prompts/               cliente.md, atendente.md, avaliador.md
  clientes_llm/          Anthropic, OpenAI, Gemini, xAI, DeepSeek, Maritaca e OpenRouter atrás do
                         LLMClient; simulado.py (IA de mentira) e gravado.py (respostas gravadas p/ testes)
  mcp_servidores/        crm, processos, agenda, documentos, atendimento e base (SDK oficial, stdio)
  ferramentas.py         cliente MCP do orquestrador (esconde os parâmetros do canal, aplica o H4)
  dados_ficticios.py     gera o SQLite das ferramentas a partir da semente
  personas.py            carrega as fichas e gera CPF, telefone, benefício e processos pela semente
  orquestrador_real.py   conversa cliente × atendente no relógio do simulador, com H1 a H6
  avaliador.py           checagens em código + modelo avaliador com rubrica fixa
  gastos.py              registro (resultados/gastos.sqlite), tetos, limite por minuto e novas tentativas
  rodada.py              linha de comando, estimativa e placar
  leitura.py             consultas do app ao registro
  calibrar_avaliador.py  notas humanas × avaliador
app/paginas/8_rodada_ao_vivo.py
```

Regras que o código garante (cada uma tem teste em `tests/test_agentes.py`):

- **Nenhum dado real.** CPFs com dígito verificador errado, telefones com DDD 00, processos do tribunal 99
  e benefícios começando com 000. A mesma semente gera as mesmas personas e o mesmo banco.
- **Nada sai para o WhatsApp.** É o `WhatsAppSimulado` do simulador (janela de 24 h, cobrança por balão).
- **Chave nunca aparece**: tudo o que vai para banco, log ou tela passa por `segredos.limpar`; os
  servidores MCP rodam com um ambiente mínimo, sem chave nenhuma.
- **Todo gasto passa por um teto.** Com `--real`, sem `--teto-usd` e `--teto-usd-modelo` nada roda. Antes de
  rodar aparece a estimativa e um pedido de confirmação. Em 80% de um teto não começa conversa nova
  naquele modelo; antes de cada chamada, se o pior caso dela passar do teto, a conversa é interrompida.
- **Preço só no catálogo.** O `catalogo.yaml` ganhou a seção `api` (ids de cada modelo na API direta e no
  OpenRouter, apelidos e se tem raciocínio), sem preço novo. Quando o fornecedor devolve o custo
  (OpenRouter), ele vale e o custo pelo catálogo fica ao lado, para achar preço desatualizado.
- **Segurança no servidor.** `buscar_cliente`, `consultar_andamento` e `status_documentos` só respondem
  depois de uma verificação válida na mesma conversa, e a verificação exige que a mensagem venha do telefone
  do titular. Terceiros só com autorização registrada no CRM.

### Decisões de interpretação dos agentes

16. **Os parâmetros do canal** (`conversa_id` e `telefone_origem`) estão nas ferramentas, mas o modelo não os
    vê: o orquestrador apaga do esquema e preenche com os valores do canal. O que o modelo mandar nesses
    campos é ignorado (testado).
17. **Jornada do H4** pelo telefone: número cadastrado = cliente atual (crm, processos, documentos,
    atendimento); número novo = pessoa nova (crm.registrar_contato, agenda, atendimento) **mais
    crm.autorizacao_terceiro**, porque é por um número novo que o parente aparece (persona 10).
18. **H5 com modelo real**: só faz diferença quando a entrada é o modelo pequeno do fornecedor; aí foto,
    documento ou irritação sobem para o grande do mesmo fornecedor. Nas demais entradas não muda nada.
19. **H3 sem cache**: sem H3, a linha de data/hora vai antes das instruções, então o começo do pedido muda
    a cada chamada; com H3, instruções e ferramentas vêm primeiro (e com `cache_control` na Anthropic).
20. **Fotos**: o modelo recebe a descrição em texto (`[foto: ...]`). Para não esconder o custo de imagem, cada
    foto soma uma estimativa (4.784 tokens de entrada do modelo atendente, como no simulador), em coluna
    separada (`custo_imagem_estimado_usd`).
21. **Teto por modelo** conta tudo das conversas daquele modelo (cliente, atendente e avaliador). WhatsApp e
    transcrição são custos simulados e não entram no teto. No `--piloto`, se só `--teto-usd` for dado, o
    teto por modelo é igual a ele.
22. **Raciocínio**: modelo com modo de raciocínio vira duas entradas (`haiku` e `haiku+raciocinio`); o piloto
    usa só a versão sem. O tempo até o primeiro token mede o primeiro token **visível** (texto ou chamada
    de ferramenta), porque é ele que atrasa a resposta no WhatsApp.
23. **Temperatura da Anthropic**: a API atual (SDK 2.18) não aceita mais `temperature`; os modelos Claude
    rodam com o padrão. Os outros usam a temperatura fixa do `agentes/config.yaml`.
24. **Avaliador**: o primeiro da lista `avaliadores` cuja empresa não está na rodada; se todas estiverem,
    dois de empresas diferentes. Com dois, "resolveu = sim" só se os dois disserem sim. Vazamento ou palavra
    proibida (lista no `config.yaml`) zera a nota, seja qual for a do modelo.
25. **Vazamento** é procurado nos balões do atendente: nomes, CPFs, telefones, benefícios, números de processo
    e datas de movimentação de clientes que não foram liberados naquela conversa, descontando o que o
    próprio cliente escreveu.
26. **Conversa interrompida** pelo teto não é avaliada e fica fora da taxa de resolução (o custo fica).
27. **Ids de modelo** ainda não confirmados estão marcados `conferir_id: true` no catálogo. A primeira
    chamada real mostra se estão certos; endereços das APIs estão em `clientes_llm/openai_compat.py`.
28. **Modo simulado dos agentes**: o cliente segue o roteiro da ficha e o atendente segue regras simples, mas as
    ferramentas MCP, o WhatsApp, os tetos e o registro são os de verdade. Os números servem para conferir o
    encanamento, não para comparar modelos.
