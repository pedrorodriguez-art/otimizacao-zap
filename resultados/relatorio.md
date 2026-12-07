# Relatório do simulador de atendimento com IA no WhatsApp

Simulação com dados fictícios. Preços de dezembro de 2026; latência e qualidade são hipóteses até o teste
com conversas reais. Cada configuração rodou com 5 sementes (42, 43, 44, 45, 46);
os valores são a média e o "±" é o desvio-padrão entre sementes. Câmbio padrão: US$ 1 = R$ 5,70.
Custos por caso vêm de uma conversa isolada (cache frio, sem franquia do WhatsApp); o mês tem
450 conversas e 300 avisos de andamento, com a franquia de 1.000 mensagens aplicada.

## 1. Versão ingênua contra todas as técnicas (Claude)

| Configuração | Mês (média ± desvio) | IA no mês | WhatsApp no mês | Melhor caso | Caso médio | Pior caso | Chamadas à IA | Descartadas | Resolução | Inadequadas |
|---|---|---|---|---|---|---|---|---|---|---|
| ingênua | R$ 736,67 ± 0,36 | R$ 642,30 | R$ 84,47 | R$ 0,49 | R$ 1,39 | R$ 10,44 | 3.906 | 0 | 94,4% | 4,2% |
| todas | R$ 65,15 ± 0,81 | R$ 14,04 | R$ 41,21 | R$ 0,08 | R$ 0,33 | R$ 0,72 | 1.508 | 290 | 98,3% | 3,8% |

Calibração da versão ingênua: melhor caso R$ 0,49 (referência R$ 0,52),
caso médio R$ 1,39 (R$ 1,42), pior caso R$ 10,44
(R$ 9,94) e mês R$ 737 (R$ 750).

![Custo por tipo de conversa](custo_por_caso.png)

## 2. Cada técnica sozinha

| Configuração | Mês (média ± desvio) | IA no mês | WhatsApp no mês | Melhor caso | Caso médio | Pior caso | Chamadas à IA | Descartadas | Resolução | Inadequadas |
|---|---|---|---|---|---|---|---|---|---|---|
| ingênua | R$ 736,67 ± 0,36 | R$ 642,30 | R$ 84,47 | R$ 0,49 | R$ 1,39 | R$ 10,44 | 3.906 | 0 | 94,4% | 4,2% |
| só H1 | R$ 537,64 ± 2,55 | R$ 481,29 | R$ 46,45 | R$ 0,36 | R$ 1,39 | R$ 6,87 | 3.196 | 404 | 95,5% | 5,0% |
| só H2 | R$ 340,54 ± 0,40 | R$ 255,43 | R$ 75,21 | R$ 0,19 | R$ 0,82 | R$ 4,92 | 1.840 | 0 | 98,5% | 3,1% |
| só H3 | R$ 228,60 ± 0,69 | R$ 134,22 | R$ 84,47 | R$ 0,29 | R$ 0,60 | R$ 2,44 | 3.906 | 0 | 94,4% | 4,2% |
| só H4 | R$ 316,14 ± 0,25 | R$ 221,77 | R$ 84,47 | R$ 0,30 | R$ 0,87 | R$ 3,48 | 3.984 | 0 | 94,8% | 3,9% |
| só H5 | R$ 408,04 ± 1,52 | R$ 313,67 | R$ 84,47 | R$ 0,33 | R$ 0,42 | R$ 6,96 | 4.059 | 0 | 95,0% | 4,4% |
| só H6 | R$ 731,52 ± 0,36 | R$ 642,30 | R$ 79,32 | R$ 0,49 | R$ 1,35 | R$ 10,44 | 3.906 | 0 | 94,4% | 4,2% |

## 3. Ablação: todas menos uma

| Configuração | Mês (média ± desvio) | IA no mês | WhatsApp no mês | Melhor caso | Caso médio | Pior caso | Chamadas à IA | Descartadas | Resolução | Inadequadas |
|---|---|---|---|---|---|---|---|---|---|---|
| todas | R$ 65,15 ± 0,81 | R$ 14,04 | R$ 41,21 | R$ 0,08 | R$ 0,33 | R$ 0,72 | 1.508 | 290 | 98,3% | 3,8% |
| todas menos H1 | R$ 101,45 ± 0,39 | R$ 16,33 | R$ 75,21 | R$ 0,13 | R$ 0,33 | R$ 1,33 | 2.054 | 0 | 98,6% | 3,3% |
| todas menos H2 | R$ 71,63 ± 0,52 | R$ 18,84 | R$ 42,89 | R$ 0,09 | R$ 0,33 | R$ 0,76 | 3.273 | 333 | 94,8% | 4,9% |
| todas menos H3 | R$ 87,04 ± 1,13 | R$ 35,93 | R$ 41,21 | R$ 0,08 | R$ 0,33 | R$ 1,16 | 1.508 | 290 | 98,3% | 3,8% |
| todas menos H4 | R$ 92,55 ± 0,17 | R$ 42,98 | R$ 39,67 | R$ 0,08 | R$ 0,35 | R$ 1,32 | 1.582 | 368 | 98,3% | 3,7% |
| todas menos H5 | R$ 77,66 ± 0,19 | R$ 28,56 | R$ 39,20 | R$ 0,08 | R$ 0,41 | R$ 0,77 | 1.513 | 394 | 98,4% | 3,5% |
| todas menos H6 | R$ 66,82 ± 0,81 | R$ 14,04 | R$ 42,88 | R$ 0,08 | R$ 0,33 | R$ 0,76 | 1.508 | 290 | 98,3% | 3,8% |

![Cascata do pior caso](cascata_pior_caso.png)

## 4. Sensibilidade (todas as técnicas ligadas)

| Parâmetro | Valor | Mês | Caso médio | Pior caso | Latência p50 / p95 | Resolução |
|---|---|---|---|---|---|---|
| espera h1 | espera H1 × 0,5 | R$ 73,78 | R$ 0,33 | R$ 0,83 | 10,4 s / 33,2 s | 98,0% |
| espera h1 | espera H1 × 1 | R$ 65,15 | R$ 0,33 | R$ 0,72 | 17,4 s / 38,0 s | 98,3% |
| espera h1 | espera H1 × 2 | R$ 58,03 | R$ 0,33 | R$ 0,56 | 27,1 s / 45,8 s | 98,3% |
| ansiosos | ansiosos 5% | R$ 52,69 | R$ 0,33 | R$ 0,72 | 17,3 s / 22,8 s | 98,0% |
| ansiosos | ansiosos 10% | R$ 65,15 | R$ 0,33 | R$ 0,72 | 17,4 s / 38,0 s | 98,3% |
| ansiosos | ansiosos 20% | R$ 89,71 | R$ 0,33 | R$ 0,72 | 17,7 s / 39,6 s | 98,0% |
| cache | cache 5 min | R$ 65,15 | R$ 0,33 | R$ 0,72 | 17,4 s / 38,0 s | 98,3% |
| cache | cache 1 h (gravação 2×) | R$ 69,10 | R$ 0,34 | R$ 0,80 | 17,4 s / 38,0 s | 98,3% |
| cambio | câmbio R$ 5,00 | R$ 57,15 | R$ 0,29 | R$ 0,63 | 17,4 s / 38,0 s | 98,3% |
| cambio | câmbio R$ 5,50 | R$ 62,87 | R$ 0,32 | R$ 0,70 | 17,4 s / 38,0 s | 98,3% |
| cambio | câmbio R$ 6,00 | R$ 68,58 | R$ 0,34 | R$ 0,76 | 17,4 s / 38,0 s | 98,3% |
| cambio | câmbio R$ 6,50 | R$ 74,30 | R$ 0,37 | R$ 0,82 | 17,4 s / 38,0 s | 98,3% |

## 5. Fornecedores (R$ por conversa e no mês: ingênua → todas as técnicas)

Embaixo de cada valor, a estimativa feita à mão ("ref.").

| Fornecedor | Melhor caso | Caso médio | Pior caso | Mês | Resolução |
|---|---|---|---|---|---|
| Claude | 0,49 → 0,08 <br><sub>ref. 0,52 → 0,08</sub> | 1,39 → 0,33 <br><sub>ref. 1,42 → 0,22</sub> | 10,44 → 0,72 <br><sub>ref. 9,94 → 0,62</sub> | 737 → 65 <br><sub>ref. 750 → 52</sub> | 94,4% → 98,3% |
| GPT-6 | 0,49 → 0,08 <br><sub>ref. 0,52 → 0,08</sub> | 1,39 → 0,33 <br><sub>ref. 1,42 → 0,22</sub> | 10,44 → 0,75 <br><sub>ref. 9,94 → 0,63</sub> | 737 → 66 <br><sub>ref. 750 → 53</sub> | 94,4% → 98,3% |
| Gemini | 0,39 → 0,08 <br><sub>ref. 0,42 → 0,08</sub> | 1,13 → 0,33 <br><sub>ref. 1,15 → 0,24</sub> | 8,11 → 0,72 <br><sub>ref. 7,73 → 0,62</sub> | 576 → 66 <br><sub>ref. 588 → 54</sub> | 94,4% → 98,3% |
| Grok | 0,47 → 0,08 <br><sub>ref. 0,50 → 0,08</sub> | 1,36 → 0,37 <br><sub>ref. 1,39 → 0,27</sub> | 10,31 → 0,98 <br><sub>ref. 9,82 → 0,86</sub> | 723 → 83 <br><sub>ref. 737 → 69</sub> | 94,4% → 98,3% |
| Muse | 0,34 → 0,08 <br><sub>ref. 0,36 → 0,08</sub> | 0,98 → 0,36 <br><sub>ref. 1,00 → 0,27</sub> | 6,88 → 0,76 <br><sub>ref. 6,57 → 0,72</sub> | 489 → 71 <br><sub>ref. 500 → 63</sub> | 94,4% → 98,4% |
| DeepSeek | 0,23 → 0,08 <br><sub>ref. 0,24 → 0,08</sub> | 0,67 → 0,31 <br><sub>ref. 0,68 → 0,22</sub> | 4,16 → 0,56 <br><sub>ref. 3,99 → 0,50</sub> | 306 → 56 <br><sub>ref. 310 → 46</sub> | 94,4% → 98,3% |
| Maritaca S5 | 0,13 → 0,08 <br><sub>ref. 0,13 → 0,08</sub> | 0,38 → 0,31 <br><sub>ref. 0,38 → 0,23</sub> | 1,53 → 0,49 <br><sub>ref. 1,51 → 0,48</sub> | 123 → 53 <br><sub>ref. 129 → 47</sub> | 94,4% → 98,4% |
| Maritaca S5 br-sp | 0,14 → 0,08 <br><sub>ref. 0,14 → 0,08</sub> | 0,40 → 0,31 <br><sub>ref. 0,40 → 0,23</sub> | 1,65 → 0,52 <br><sub>ref. 1,63 → 0,50</sub> | 131 → 54 <br><sub>ref. 137 → 48</sub> | 94,4% → 98,4% |

![Custo contra qualidade](custo_x_qualidade.png)

## 6. Conclusões

- Com as seis técnicas, o mês no Claude cai de R$ 737 para
  R$ 65 (91% a menos),
  e a taxa de resolução vai de 94,4% para 98,3%.
  Nenhuma tentativa de manipulação teve sucesso em nenhuma configuração
  (0 casos).
- Sozinha, a técnica que mais economiza é H3
  (mês de R$ 229). Dentro do conjunto, a que mais faz falta é
  H1: sem ela o mês sobe R$ 36.
- Com as técnicas, os fornecedores ficam entre R$ 53 e R$ 83 por mês, porque o
  WhatsApp e a transcrição (cerca de R$ 51 no mês) passam a ser a maior parte da conta.
- Diferenças em relação à estimativa à mão: a versão ingênua fica perto da referência (todas dentro de 15%).
  Na versão otimizada, o caso médio sai mais caro que os R$ 0,22 da estimativa porque o
  prospect manda "Olá" e só depois grava um áudio de 1 minuto: a espera de 15 s do H1 não segura o
  cumprimento, que vira uma resposta (e um balão) a mais; além disso, a confirmação final também recebe um
  balão. No pior caso, as mensagens que chegam enquanto a IA responde geram chamadas descartadas
  (5,8 por conversa em média), que a estimativa à mão não contava.
