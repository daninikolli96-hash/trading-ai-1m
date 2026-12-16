# Nikolli FX 6.8 · EUR/USD

Simulazione con un solo flusso di quotazioni. Nessun ordine e nessun collegamento a un conto. Le percentuali misurano la direzione del prezzo e non il rendimento.

## Inizia qui

- **Hai uno ZIP completo della 6.7 o della 6.8?** Apri «Verifica un archivio ZIP» e seleziona il file intero. Il controllo funziona senza chiave, verifica gli esiti di Gradient Boosting sulle quotazioni e lascia intatto il registro. Se usi un server, il file viene elaborato sul server. Per mantenere i dati sul tuo computer usa l’avvio locale.
- **Vuoi avviare una raccolta?** Conserva lo ZIP della sessione precedente. Ferma l’altra simulazione sulla stessa chiave, inserisci la chiave Twelve Data nel campo protetto e premi «Avvia simulazione». Controlla che la schermata mostri Nikolli FX 6.8. Non scrivere mai la chiave nel codice, in chat o su GitHub.
- **Per salvare tutto**, premi «Prepara archivio completo» e poi «Scarica archivio completo». Lo ZIP include le quotazioni, gli eventi e verifica68.csv. Ripeti la preparazione per aggiornare la copia.

## Esecuzione

Per Windows o Mac estrai lo ZIP in una cartella scrivibile. Con Python 3.11–3.13 già installato, apri AVVIA-Windows.bat o AVVIA-Mac.command. In alternativa esegui `python avvia.py` (su Mac o Linux `python3 avvia.py`). Al primo avvio viene creato .venv68 e vengono scaricate le dipendenze. Mantieni acceso il computer e lascia aperto il processo.

Con Streamlit usa app.py alla radice del progetto e requirements.txt. Per eseguire da terminale con le dipendenze già presenti usa `python -m streamlit run app.py`. Il processo può sospendersi e il disco locale può essere cancellato dall'hosting. La chiusura del browser non garantisce né l'arresto né la continuità del servizio.

Per un processo autonomo su un host privato, esegui `python worker.py` con TWELVE_DATA_API_KEY nell'ambiente del solo processo di raccolta. Per visualizzare il suo registro, esegui Streamlit con FX_EXTERNAL=1 e lo stesso percorso FX_DB. Proteggi l'accesso al pannello. Su server condivisi evita di impostare una chiave globale accessibile ai visitatori.

## Come leggere la verifica automatica

Il segnale originale resta congelato. Modello, variabili, soglie, strategie e durate seguono la 6.7. Il database della 6.8 è separato. A parità di percorso e chiave la 6.8 copia le candele di addestramento 6.7 disponibili sullo stesso disco. Altrimenti prepara un nuovo modello con lo stesso algoritmo. L'identificativo consente di distinguere i campioni.

| Metodo | Ingresso e uscita |
|---|---|
| Originale | Ultimo prezzo ricevuto alla scadenza, con età massima di 3 secondi ed etichetta temporale coerente. |
| Recupero | Stesso ingresso e stessi esiti accettati. Per le sole uscite escluse cerca il prezzo coerente più recente nei 3 secondi precedenti la scadenza. |
| Dopo 30 s | Segnale identico. Entrambi gli orari sono spostati di 30 secondi con filtro originale. |
| Primo prezzo | Esperimento separato. Primo prezzo coerente ricevuto dal segnale entro 8 secondi. Il timer parte da quella ricezione. L’uscita usa il primo prezzo coerente dal termine del timer entro altri 8 secondi. |

Il quarto metodo misura durate effettive di 60–68, 180–188 o 300–308 secondi. Non sostituisce le verifiche a durata fissa. La finestra è esplorativa, scelta dopo aver esaminato la disponibilità dei prezzi. Occorrono dati nuovi. In verifica68.csv, seconds_actual è l’intervallo tra le ricezioni ed extra_seconds è lo scarto della ricezione finale dalla scadenza pianificata. Gli orari sono secondi Unix UTC. Quelli del fornitore possono indicare soltanto il minuto. La latenza di mercato è sconosciuta.

Il controllo tecnico considera i primi 200 segnali GB e include un segnale dopo 330 secondi quando esiste una ricezione almeno a quell’ora. Servono almeno 160 terne complete, compresi i pari. Nessun segnale successivo sostituisce i casi mancanti. Il confronto comune fra durate considera le terne senza pareggi. Le percentuali per durata comprendono tutti gli esiti direzionali disponibili, anche oltre i 200. Le copie successive della stessa sessione si sovrappongono e non vanno sommate.

## Connessione e ripartenza

Una sola raccolta per chiave nella stessa cartella locale. Su server diversi il blocco non è condiviso. Dopo una caduta di un flusso attivo il primo tentativo parte dopo un secondo. In caso di connessioni brevi senza dati l’attesa cresce fino a 30 secondi. In caso di rifiuto esplicito, la pausa cresce da 60 a 900 secondi. La sorveglianza locale richiede una nuova connessione dopo 20 secondi senza primo prezzo o 30 senza aggiornamenti. Durante le pause le scadenze prive di prezzi restano escluse. Le candele storiche aiutano gli indicatori, mai il prezzo di verifica.

Il pannello segnala le chiusure ricorrenti fra 30 e 32 secondi. I messaggi di controllo non certificano la continuità delle quotazioni. Vedi la [guida al flusso Twelve Data](https://support.twelvedata.com/en/articles/5620516-how-to-stream-the-data).

## Controlli riproducibili

- `python -m unittest discover -v` esegue i test senza chiave.
- `python audit68.py archivio.zip` verifica il registro GB e stampa il riepilogo senza connettersi. Accetta un singolo modello, con file CSV coerenti e meno di 180 MB decompressi.
- `python build68.py ../app.py` genera una variante a file unico in una cartella diversa. Evita di sovrascrivere il sorgente modulare.
