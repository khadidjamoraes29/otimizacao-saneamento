# Formulação e interpretação

A rede é um grafo dirigido com nós N e trechos A. Cada trecho possui capacidade u, custo unitário c e, opcionalmente, fração de perda l. As quantidades são fluxos médios em m³/h, considerando uma condição estática de operação.

Variáveis:

- `x_ij`: fluxo enviado pelo trecho i→j.
- `p_i`: produção/injeção no nó i, limitada pela oferta `s_i`. Nos demais nós, `s_i = 0`.
- `d_i`: demanda informada, positiva apenas nos consumidores.

O problema principal é:

```text
minimizar Z = Σ_(i,j) c_ij · x_ij

sujeito a:
  Σ_(j,i) (1 - l_ji) · x_ji + p_i - Σ_(i,j) x_ij = d_i   para todo nó i
  0 ≤ p_i ≤ s_i
  0 ≤ x_ij ≤ u_ij                                         se ativo
  x_ij = 0                                                se inativo
```

Sem perdas, é o fluxo de custo mínimo clássico. Com perdas fixas por trecho, torna-se uma extensão linear de fluxo com atenuação. Perdas são aplicadas ao volume recebido; a capacidade e o custo incidem no volume enviado. A demanda representa água efetivamente entregue.

Não há obrigação de produzir toda a oferta disponível. Os nós consumidores podem redistribuir fluxo, desde que recebam seu consumo líquido. O modelo permite fontes múltiplas e arcos paralelos. Cada arco tem capacidade independente: cadastrar dois sentidos de uma mesma tubulação não impõe uma capacidade compartilhada entre eles. Para essa situação, é necessário estender as restrições.

## Inviabilidade

Se a demanda integral não puder ser atendida, introduz-se `h_i`, com `0 ≤ h_i ≤ d_i`, na conservação:

```text
entrada recebida + produção - saída + h_i = d_i
```

Primeiro minimiza-se `Σ h_i`; depois fixa-se o déficit total mínimo e minimiza-se o custo de transporte. O segundo problema garante o menor custo para o maior atendimento possível.

No modo estrito, esses fluxos são apenas diagnósticos e `cost_per_h` permanece nulo. `diagnostic_cost_per_h` registra o custo desse atendimento parcial. Com `--allow-shortage`, a mesma solução é aceita como `partial` e o custo é reportado no campo principal. Os critérios não priorizam bairros nem garantem distribuição proporcional do déficit. Empates podem resultar em alocações diferentes com o mesmo valor ótimo.

O código verifica os resíduos da conservação e os limites de cada variável antes de exportar resultados, com tolerância absoluta de 10⁻⁶ m³/h. As matrizes do problema são esparsas. Custos negativos e entradas não finitas são rejeitados.

## Exemplo do documento

As demandas somam 450 m³/h e a oferta máxima é 500 m³/h. A solução-base tem:

| Trecho | Fluxo (m³/h) | Capacidade | Custo unitário | Custo por hora |
| --- | ---: | ---: | ---: | ---: |
| R→A | 0 | 100 | 2,5 | 0 |
| R→C | 50 | 100 | 2,4 | 120 |
| R→E | 400 | 400 | 0,9 | 360 |
| E→A | 150 | 150 | 0,8 | 120 |
| E→B | 120 | 160 | 0,7 | 84 |
| E→C | 130 | 180 | 1,1 | 143 |
| Total | | | | **827** |

A capacidade R→E restringe o uso das rotas pela estação. Com capacidade de 500 m³/h, todos os 450 m³/h passam por E e o custo cai a 807. A economia operacional é de 20 unidades relativas por hora; ela não inclui custo de implantação da ampliação.

Sem R→E, só é possível entregar os 200 m³/h das ligações diretas R→A e R→C. O déficit mínimo é 250 m³/h. O bairro B fica desconectado da fonte.

## Limites de interpretação

Custos precisam ter a mesma unidade em todos os trechos. Se forem R$/m³, o objetivo resulta em R$/h. Custos relativos do exemplo não devem ser apresentados como reais. Comparações de custo entre cenários com volumes atendidos diferentes devem considerar explicitamente a cobertura e o déficit.

Trechos saturados atingiram seu limite na solução. Isso não prova, por si só, que ampliá-los reduz custo ou déficit; use cenários para avaliar esse efeito.

O modelo não representa pressão, cotas, curvas de bombas, perda de carga, armazenamento entre períodos, manobras de válvulas, contaminantes, horários tarifários ou decisões discretas de instalação. Dados agregados anuais geram condições médias estimadas, não uma previsão operacional horária.

Referências conceituais do documento: Ahuja, Magnanti e Orlin, *Network Flows* (1993); Hillier e Lieberman, *Introduction to Operations Research*. Implementação: [Programação Linear com HiGHS no SciPy](https://docs.scipy.org/doc/scipy/reference/optimize.linprog-highs.html).
