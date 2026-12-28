# MailCleaner

Pune mailurile din Gmail pe categorii și mută spamul sigur în Spam. Nu șterge nimic definitiv.

| Etichetă | Ce conține |
|---|---|
| `Ordine/1 Important` | cere o acțiune sau are consecințe |
| `Ordine/2 De citit` | util, fără grabă |
| `Ordine/3 Notificări` | comenzi, livrări, conturi |
| `Ordine/4 Newsletter` | promoții și abonamente |
| `Ordine/5 De verificat` | posibil spam, decizi tu |

## Instalare (o singură dată)

### 1. Accesul la Gmail

1. Intră pe <https://console.cloud.google.com> și creează un proiect, de exemplu `MailCleaner`.
2. Caută **Gmail API** și apasă **Enable**.
3. Deschide **Google Auth Platform**, apasă **Get started**, alege **External** și completează adresa ta.
4. La **Audience**, apasă **Publish app**. Dacă butonul e blocat, adaugă adresa ta la
   **Test users**. Programul merge la fel, dar trebuie să rulezi `login` din nou la 7 zile.
5. La **Clients**, creează un client de tip **Desktop app** și descarcă fișierul JSON.
6. Pune fișierul în acest folder, cu numele `credentials.json`.

### 2. Claude

Implicit, programul folosește abonamentul tău, prin Claude Code. Conectează-l o singură dată:

```powershell
claude.cmd auth login
```

Consumul intră în aceleași limite ca restul folosirii tale. Dacă limita e atinsă, programul
se oprește și continuă la o rulare următoare. Abonamentul e doar pentru uzul tău personal.
Pe un PC fără Claude Code: `npm.cmd install -g @anthropic-ai/claude-code`.

Alternativa este o cheie API, plătită separat: pune `mod = "api"` în `config.toml`, copiază
`.env.example` ca `.env` și scrie cheia după `ANTHROPIC_API_KEY=`.

### 3. Conectarea

```powershell
.\mailcleaner.cmd login
```

Google avertizează că aplicația nu e verificată. E normal, e aplicația ta:
**Advanced**, apoi **Go to MailCleaner**.

## Interfața

Dublu-clic pe `Interfata.cmd`. Se deschide în browser și merge numai pe acest PC.

- **Conturi:** „+ Adaugă cont” deschide conectarea Google. Fiecare adresă nouă trebuie pusă
  înainte la **Test users** în Google Cloud (pasul 1). „Deconectează” șterge de pe PC conectarea
  și istoricul contului, nu și mailurile.
- **Sortare:** simulezi, faci ordine sau anulezi ultima rulare, pe un cont sau pe toate.
- **Sortează tot Inboxul:** pentru căsuțe vechi și mari. Claude evaluează expeditorii pe grupuri
  și pune etichete de importanță (`Ordine/…`) și de temă (`Subiecte/…`). Reclamele și notificările
  mai vechi de 30 de zile primesc `Ordine/6 De șters` și ies din Inbox, ca și newsletterele vechi.
  Nu șterge nimic. Google permite cam 270 de mailuri citite pe minut, deci 17.000 durează peste o oră.
  Dacă o oprești, continuă de unde a rămas. Merge numai cu `mod = "abonament"`.
- **Ștergere rapidă:** la „De șters”, butonul „Șterge-le pe toate” le mută pe toate în Coș dintr-odată.
- **De păstrat:** facturile, contractele, comenzile, mailurile cu atașamente și cele cu date de
  logare nu sunt propuse la șters, iar „Șterge” pe un filtru întreg sare peste ele.
- **Verifică Spam:** Claude caută mailuri bune ajunse în Spam. Nu mută nimic, decizi tu.
- **Mailuri:** le filtrezi, le cauți, le selectezi și le muți în altă categorie, la spam sau în Coș.
  Gmail golește Coșul după 30 de zile; până atunci le poți scoate de acolo.

## Folosire din terminal

```powershell
.\mailcleaner.cmd login          # adaugă un cont sau îl reconectează
.\mailcleaner.cmd conturi        # conturile conectate
.\mailcleaner.cmd run            # simulare, nu schimbă nimic
.\mailcleaner.cmd run --aplica   # pune etichete și mută spamul
.\mailcleaner.cmd tot            # sortează tot Inboxul, pe subiecte (durează)
.\mailcleaner.cmd spam           # caută mailuri bune în Spam
.\mailcleaner.cmd undo           # anulează ultima rulare (--tot pentru toate)
.\mailcleaner.cmd jurnal         # ultimele schimbări și motivul lor
```

Comenzile lucrează pe toate conturile. Pentru unul singur, adaugă `--cont adresa@gmail.com`.

Rulare automată, la fiecare oră:

```powershell
powershell -ExecutionPolicy Bypass -File .\programeaza.ps1
powershell -ExecutionPolicy Bypass -File .\programeaza.ps1 -Opreste
```

Modelul, limita pe rulare și listele de expeditori se schimbă în `config.toml`.

## Cum decide

1. Listele tale din `config.toml`.
2. Reguli locale pentru promoțiile și notificările sociale evidente.
3. Claude, pentru restul. Primește expeditorul, Reply-To, subiectul, data, numele atașamentelor
   și începutul textului. Nu primește atașamentele.

Un mail ajunge în Spam numai dacă Claude e sigur și nu i-ai scris niciodată expeditorului.
Mailurile din `mereu_spam` se mută direct. Un mail anulat cu `undo` nu mai este procesat.

## Fișiere private

`credentials.json`, `.env` și folderul `conturi` dau acces la conturile tale. `conturi` și
`mailcleaner.log` conțin și expeditori și subiecte. Nu le trimite nimănui; Git le ignoră.

## Instalare pe alt PC și teste

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt pytest
.venv\Scripts\python -m pytest -q
```

## Licență și răspundere

Program gratuit și open source, sub [licența MIT](LICENSE). Îl poți folosi, modifica și distribui.

Este oferit „așa cum este”, fără nicio garanție. Sortarea automată poate greși: verifică „De șters”
și Spam înainte să golești ceva și păstrează o copie a mailurilor importante. Îl folosești pe
răspunderea ta. MailCleaner nu este făcut, sponsorizat sau aprobat de Google ori Anthropic.
