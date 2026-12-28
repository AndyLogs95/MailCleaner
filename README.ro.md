# MailCleaner

[English](README.md) · **Română**

Face ordine în Gmail **fără ca mailurile să plece de pe PC-ul tău**: le sortează pe importanță și
subiecte cu un model AI care rulează local. Gratuit și open source.

> **Versiune de lucru.** Merge pe Windows, din codul sursă. Interfața e în română.
> Un installer e în lucru.
>
> **Limită cunoscută:** pe 136 de mailuri ale unei singure persoane, modelul local implicit și regulile
> din program au găsit 50 din cele 58 marcate importante de Claude. Fără alertele Google repetate au fost
> 20 din 28. Unele reguli au fost scrise după aceste mailuri, deci la tine poate fi mai puțin. Deocamdată nu te baza doar pe el ca să observi ce e important.

## Ce face

- Pune etichete pe importanță (`Ordine/…`) și pe subiect (`Subiecte/Bani și facturi`, `Subiecte/Muncă și joburi` etc.).
- Sortează mailurile noi sau tot Inboxul, chiar și cu zeci de mii de mailuri.
- Propune ce poți șterge: reclame și notificări mai vechi de 30 de zile.
- Caută mailuri bune ajunse din greșeală în Spam.
- Ține cont de ce ai răspuns că e important când sortează mailuri asemănătoare.
- Lucrează cu mai multe conturi și poate anula tot ce a schimbat.

## Reguli de siguranță

- **Nu șterge nimic definitiv.** Mută în Coș doar ce ceri tu, iar Gmail păstrează Coșul 30 de zile.
- **Nu propune la șters** facturi, contracte, comenzi, mailuri cu atașamente sau cu date de logare.
  Le caută după cuvinte în tot textul, deci verifică totuși lista înainte să ștergi.
- **Modelul local nu mută nimic în Spam.** Ce i se pare suspect primește `Ordine/5 De verificat` și decizi tu.
- **Simularea** îți arată rezultatul fără să schimbe ceva.

## Ce pleacă de pe PC

| Mod | Cine citește mailurile |
|---|---|
| `local` (implicit) | doar modelul de pe PC-ul tău |
| `abonament` | Anthropic, prin Claude Code, din abonamentul tău |
| `api` | Anthropic, cu cheia ta, plătit separat |

Programul vorbește mereu cu Gmail, pentru că acolo sunt mailurile. Nu are server propriu și nu
trimite statistici.

## Instalare

Ai nevoie de Windows 10 sau 11 și de [Python 3.13](https://www.python.org/downloads/).

### 1. Programul

Descarcă proiectul (**Code → Download ZIP**), dezarhivează-l, deschide un terminal în folder și rulează:

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

### 2. Modelul AI local

Instalează [Ollama](https://ollama.com/download), apoi descarcă modelul (cam 4,7 GB):

```powershell
ollama pull qwen2.5:7b
```

Merge bine pe o placă video cu 8 GB. Fără placă video merge și pe procesor, dar mult mai încet.
Pentru alt model, schimbă `model_local` în `config.toml`.

### 3. Conectează Gmail

1. Dublu-clic pe `Interfata.cmd` și apasă **+ Adaugă cont**.
2. Pornește [verificarea în doi pași](https://myaccount.google.com/signinoptions/twosv), dacă nu o ai deja.
3. Creează o [parolă de aplicație](https://myaccount.google.com/apppasswords) cu numele `MailCleaner`.
4. Scrie adresa ta și cele 16 litere. Parola obișnuită nu merge aici.

Începe cu **Simulează**.

Parola de aplicație dă acces la tot contul de mail. Windows o păstrează criptată în Credential Manager,
iar programul o trimite doar la Google. O poți anula oricând din aceeași pagină Google.

> Conectarea aceasta e nouă. Pe un cont real, citirea merge, iar un mail a fost etichetat, mutat în Coș
> și în Spam și readus exact cum era. Sortarea unui Inbox întreg pe calea asta nu e încă testată.

<details>
<summary>Cont de firmă sau școală ori Protecție avansată: folosește Google Cloud</summary>

Acolo nu există parole de aplicație. Îți poți face propria aplicație Google, dacă organizația permite:

1. Intră pe <https://console.cloud.google.com> și creează un proiect, de exemplu `MailCleaner`.
2. Caută **Gmail API** și apasă **Enable**.
3. Deschide **Google Auth Platform**, apasă **Get started**, alege **External** și completează adresa ta.
4. La **Audience → Test users**, adaugă fiecare adresă Gmail pe care vrei s-o sortezi.
5. La **Clients**, creează un client de tip **Desktop app** și descarcă fișierul JSON.
6. Pune fișierul în folderul programului, cu numele `credentials.json`.
7. Apasă **+ Adaugă cont**, apoi **conectarea prin Google Cloud**. Google avertizează că aplicația nu e
   verificată; e aplicația ta, deci apasă **Continue**.

Accesul acesta nu permite ștergerea definitivă, dar expiră după 7 zile, cât timp aplicația e în modul „Testing”.

</details>

## Folosire

- **Fă ordine acum:** sortează mailurile noi din ultimele 30 de zile, cel mult 50 la o rulare.
- **Sortează tot Inboxul:** evaluează expeditorii pe grupuri. Reclamele și notificările vechi primesc
  `Ordine/6 De șters` și ies din Inbox, la fel și newsletterele vechi. Prin Google Cloud se citesc cam
  270 de mailuri pe minut, deci 17.000 durează peste o oră; cu parolă de aplicație e mai rapid. Dacă o oprești, continuă de unde a rămas.
- **De șters:** te uiți peste listă și le ștergi pe toate odată sau doar pe cele bifate.
- **Verifică Spam:** arată ce pare bun. Nu mută nimic, decizi tu.
- **Anulează ultima rulare:** pune totul la loc.

Din terminal:

```powershell
.\mailcleaner.cmd run            # simulare
.\mailcleaner.cmd run --aplica   # sortează mailurile noi
.\mailcleaner.cmd tot            # sortează tot Inboxul
.\mailcleaner.cmd spam           # caută mailuri bune în Spam
.\mailcleaner.cmd undo           # anulează ultima rulare (--tot pentru toate)
.\mailcleaner.cmd --help         # toate comenzile
```

Rulare automată la fiecare oră: `powershell -ExecutionPolicy Bypass -File .\programeaza.ps1`
(cu `-Opreste` o oprești).

## Setări

La prima pornire, `config.example.toml` se copiază în `config.toml`. Acolo alegi modelul și
scrii expeditorii care sunt mereu importanți, niciodată spam sau mereu spam.

Pentru Claude în loc de modelul local: `mod = "abonament"`, după `claude.cmd auth login`, sau
`mod = "api"`, cu cheia în `.env` (vezi `.env.example`).

## Fișiere private

`conturi/`, `config.toml`, `credentials.json`, `.env` și `mailcleaner.log` conțin accesul la mail
sau date din mailuri. Git le ignoră. Nu le trimite nimănui și nu le pune în rapoarte de erori.
Parolele de aplicație nu sunt în aceste fișiere, dar cheile de la Google Cloud sunt, necriptate. Nu folosi programul pe un PC împărțit cu alții.

## Pentru dezvoltatori

```powershell
.venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest -q
```

Testele folosesc un Gmail simulat și nu au nevoie de cont.

## Licență și răspundere

[Licența MIT](LICENSE): poți folosi, modifica și distribui programul gratuit.

Este oferit „așa cum este”, fără nicio garanție. Sortarea automată poate greși, așa că verifică
înainte să ștergi și păstrează o copie a mailurilor importante. Îl folosești pe răspunderea ta.
MailCleaner nu este făcut, sponsorizat sau aprobat de Google, Anthropic ori Ollama.
