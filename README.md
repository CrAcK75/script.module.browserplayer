# Browser Player (script.module.browserplayer)

**Modulo Kodi in Python con cui altri add-on riproducono in Chrome o Edge, a schermo intero, le pagine web con un video che Kodi non può riprodurre.**

Versione 1.0.0~beta1, per Kodi 21 (Omega) e 22 (Piers) su Windows. Licenza GPL v3 o successiva ([src/LICENSE](src/LICENSE)). Autore: CrAcK75. Copyright (C) 2027 CrAcK75. Il progetto non è .NET: gli strumenti di sviluppo sono in Python (ruff, pyright, pytest). Dipende solo da `xbmc.python` 3.0.1.

Il telecomando continua a funzionare come in Kodi: stop, pausa, salti e volume. Alla fine Kodi torna in primo piano. È nato in World Live TV 2, che lo usa per i film di Rakuten TV.

## Usarlo in un add-on

In `addon.xml`:

```xml
<import addon="script.module.browserplayer" version="1.0.0~beta1"/>
```

Nella rotta che riproduce un titolo:

```python
import sys

import browserplayer

if browserplayer.is_supported():
    browserplayer.play_resolved(int(sys.argv[1]), "https://sito.example/player/film")
```

| Funzione | Scopo |
|---|---|
| `is_supported()` | vero su Windows, tranne nel Kodi del Microsoft Store; va chiesto prima, per offrire altro negli altri sistemi |
| `play_resolved(handle, page, is_live=False, page_script="")` | riproduce la pagina come risposta di un plugin all'elemento scelto in Kodi |
| `play(page, start, is_live=False, page_script="")` | come sopra, ma è `start(list_item)` ad avviare in Kodi l'elemento ricevuto; serve a chi fa altro prima di `setResolvedUrl` |

- `page`: la pagina deve far partire il video da sola.
- `is_live`: toglie i salti nei canali live.
- `page_script`: JavaScript da eseguire una volta quando il video è partito, per esempio per scegliere i sottotitoli.
- Le due funzioni ritornano quando la riproduzione è finita. Danno `False` solo se non c'era nulla da riprodurre: sistema non supportato, oppure né Chrome né Edge installati; nel secondo caso l'utente è già stato avvisato.
- Solo queste tre funzioni sono pubbliche: il resto del pacchetto può cambiare a ogni versione.

## Tasti

| Tasto | Effetto |
|---|---|
| Stop, Indietro, `Backspace`, `Esc`, `X` | chiude il browser e torna a Kodi, sulla voce di partenza |
| Play/Pausa, `Spazio`, `P` | mette in pausa e riprende |
| sinistra, destra | salta di 10 secondi |
| giù, su | il salto grande di Kodi: 10 minuti, o un decimo del video se dura meno di 20 minuti |
| `R`, `F` (anche `Ctrl+Maiusc+B`, `Ctrl+Maiusc+F`) | al posto di riavvolgimento e avanzamento veloce, salta di un minuto |
| `+`, `-`, `F10`, `F9`, `F8` | volume di Kodi e muto |
| tasti volume di Windows | volume di Windows, come in ogni programma |

Nei canali live i salti non ci sono. Pausa, salti, volume e Stop dati a Kodi, per esempio da un'app sul telefono, valgono anche per il browser. Il video ha sempre il volume di Kodi, che appare per 2 secondi in alto a destra quando cambia. Un salto non supera mai la fine del video.

## Architettura

Il codice è in `src/lib/browserplayer/`.

| Modulo | Contenuto |
|---|---|
| `__init__.py` | le tre funzioni pubbliche; si importa su ogni sistema |
| `player.py` | tiene insieme il browser e Kodi: tasti, pausa, salti, volume, fine |
| `browser.py` | apre, comanda e chiude il browser; non usa Kodi, tranne il registro |
| `devtools.py` | parla con il browser con il protocollo DevTools, solo su `127.0.0.1` |
| `win32.py` | chiamate a Windows: tasti, finestre, processi |
| `kodi.py` | testi, cartelle, registro e richieste JSON-RPC |

- **Video nero.** Mentre il browser è aperto Kodi riproduce `resources/black.avi`, nero e muto, creato da `tools/make_black_video.py`: è ciò che vedono le app di controllo e il PVR. Resta sempre vicino a 90 secondi, così non finisce e Kodi non propone di riprenderlo.
- **Profilo.** Il browser usa un profilo proprio in `userdata/addon_data/script.module.browserplayer/browser`, lo stesso per tutti gli add-on e separato da quello dell'utente, il cui browser resta aperto.
- **Chiusura.** Il browser si chiude anche se Kodi si interrompe.
- **Tasti.** Sono riservati all'add-on solo mentre il suo browser è in primo piano.

## Sviluppo

I comandi per creare i due ambienti (Python 3.15 e 3.8, quello di Kodi 21 su Windows) e per i controlli sono in [AGENTS.md](AGENTS.md#commands). `python tools\build.py -h` elenca le opzioni: `--zip` crea il pacchetto in `dist/`, `--deploy` sostituisce l'add-on nella cartella di Kodi.

I test non aprono né Kodi né il browser. Dopo una modifica a `player.py`, `browser.py` o `win32.py` va provato un video vero in Kodi su Windows.

## Pubblicazione

L'Action [publish.yml](.github/workflows/publish.yml) parte quando si invia un tag `v*`: esegue i controlli e pubblica nel sito di World Live TV, con gli strumenti di World Live TV 2, la cui copia deve stare accanto a questa. Una beta va in `repo_dev/`, una versione stabile in `repo/` e `repo_dev/`.

1. Porta la versione in `src/addon.xml` (con le novità in `<news>`), in `pyproject.toml` (`1.0.0b1`) e in questo file.
2. Esegui i controlli, poi fai il commit in `develop`.
3. Crea il tag (`1.0.0~beta1` diventa `v1.0.0-beta1`) e invialo con il ramo.

**Ordine:** chi dichiara questo modulo in `addon.xml` si pubblica dopo, nello stesso canale: Kodi cerca una dipendenza solo lì.

**Una volta sola, su GitHub:** il repository `script.module.browserplayer` e i segreti `PAGES_DEPLOY_KEY` (scrittura nel sito) e `WLTV_DEPLOY_KEY` (lettura di World Live TV 2), come per Favourites Manager.

## Limiti noti

- Kodi non sa quanto del video è stato visto e non propone di riprenderlo.
- Se il video non parte entro 2 minuti il browser si chiude e appare un messaggio.
- Alla fine del video il browser si chiude dopo circa 15 secondi, per non scambiare la fine di una pubblicità per quella del film.
