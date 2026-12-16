# Nikolli FX 6.7 • Esperimento EUR/USD

Solo simulazione. App Streamlit separata con database locale distinto. Nessuna chiave nel codice. Non avviare due raccolte contemporaneamente con la stessa chiave per questa prova.

## Protocollo per un campione nuovo

1. Conservare il registro originale. Una sola connessione per entrambi gli orari, nessuna richiesta aggiuntiva per il secondo orario. Alla decisione si congelano le direzioni, inclusi WAIT. In parallelo si simula lo stesso segnale con ingresso e uscita 30 secondi dopo. La durata resta 1, 3 o 5 minuti.
2. Usare l'ultima quotazione già ricevuta entro 3 secondi, senza recuperare prezzi successivi. Rimane il controllo dell'etichetta temporale. Le scadenze si misurano sul server alla ricezione. La latenza di mercato rimane ignota.
3. Contare i primi 200 segnali direzionali GB in ordine cronologico. Per ogni orario servono almeno 160 terne di prezzi valide, inclusi i pari. Evidenziare subito se la soglia è impossibile. Dopo l'ultimo segnale attendere 330 secondi e almeno una nuova quotazione. La copertura tecnica non misura il valore predittivo.
4. Su ogni durata confrontare solo le coppie con due esiti direzionali, indicando anche sempre BUY e sempre SELL. EMA è secondaria. Non modificare la regola durante il test. Se la raccolta supera la soglia, servirà una verifica predittiva separata su più giornate nuove.

## Controlli

Il pulsante Aggiorna statistiche ricalcola il confronto. Lo ZIP contiene il registro originale e ritardo30.csv. Gli stati Ingresso e Attesa sono provvisori. Il registro eventi separa invio heartbeat, eventuale evento heartbeat, primo pong di rete e chiusure. Un evento assente da solo non identifica la causa. Il vecchio confronto al secondo 04 è separato e riguarda anche proposte non emesse.

Per avvio in ambiente configurato usare streamlit run app.py. Per i test locali usare python -m unittest discover -v. Per il controllo di un archivio con un solo modello usare python check67.py archivio.zip. La raccolta usa disco locale e può interrompersi se il server si sospende. Nessun ordine o accesso a broker.
