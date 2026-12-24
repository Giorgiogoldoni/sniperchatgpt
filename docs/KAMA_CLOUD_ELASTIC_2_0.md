# KAMA CLOUD ELASTIC 2.0 — SniperChatGPT

**Stato: integrazione pianificata / ricerca; nessun segnale operativo abilitato.**

## Fonte normativa

Il repository master è [PredictorChatGPT](https://github.com/Giorgiogoldoni/PREDICTORCHATGPT). La specifica vincolante è [KAMA CLOUD ELASTIC 2.0](https://github.com/Giorgiogoldoni/PREDICTORCHATGPT/blob/main/docs/KAMA_CLOUD_ELASTIC_2_0.md), variante di ingresso `two_25`. Il motore e le regole devono essere replicati senza divergenze non approvate nel master.

## Perimetro locale

Solo modulo sperimentale adattato agli ETP a leva/inversi e commodity. Validazione separata per categoria, attenzione a reset giornalieri, path dependency e rischio di perdita amplificata. Non sostituisce TF o MR paper.

## Regole comuni

- Nuvola composta da 19 KAMA, periodi 5–95 a passi di 5.
- Larghezza logaritmica: `log(max(KAMA) / min(KAMA))`.
- Colore da breadth delle pendenze logaritmiche a 5 sedute: verde/rosso con soglia 60% e almeno 15 componenti valide; altrimenti neutro.
- Ingresso `two_25`: 25% al primo restringimento confermato in rosso, 25% al successivo restringimento in rosso, +50 punti percentuali alla conferma verde, con tetto 100%. Le tranche rosse non eseguite vengono annullate; se è entrato solo il primo 25%, la conferma verde porta al 75%.
- Segnale alla chiusura ed esecuzione all'apertura successiva.
- Le uscite sono ancora sperimentali e non promosse: nessun segnale SELL viene abilitato per effetto della sola presenza di questo protocollo.
- Pendenza e velocità sono diagnostiche; non cambiano la regola di uscita finché il master non approva una variante.

## Controlli prima dell'attivazione

1. Verifica dell'universo, ticker, listing, valuta e serie OHLC adjusted.
2. Test di parità del motore rispetto a PredictorChatGPT.
3. Backtest per ETF e per sottocategoria, Buy & Hold su date identiche.
4. Holdout cronologico congelato e registro prospettico.
5. Report di rendimento, drawdown, esposizione, turnover, operazioni vincenti/perdenti e costi realistici.
6. Nessun sistema preesistente viene modificato o sovrascritto.

Questo documento registra il perimetro di integrazione; non certifica che il motore locale, il backtest o l'aggiornamento dati siano già stati eseguiti.
