# MailCleaner

**English** · [Română](README.ro.md)

Tidies up Gmail **without your mail leaving your PC**: a local AI model sorts it by importance and
topic. Free and open source.

> **Work in progress.** Runs on Windows from source. The interface and the Gmail labels are in
> Romanian for now. An installer, English and German are planned.
>
> **Known limit:** on 136 mails from one mailbox owner, the default local model together with the
> built-in rules found 50 of the 58 mails that Claude marked as important. Without repeated Google
> alerts it was 20 of 28. Some rules were written after
> looking at these mails, so expect less on yours. Do not rely on it alone to notice important mail yet.

## What it does

- Labels mail by importance (`Ordine/…`) and topic (`Subiecte/…`, such as money, work, shopping).
- Sorts new mail or the whole inbox, even with tens of thousands of messages.
- Suggests what to delete: ads and notifications older than 30 days.
- Looks for good mail that landed in Spam by mistake.
- Follows your answers about what is important when it sorts similar mail.
- Handles several accounts and can undo everything it changed.

## Safety rules

- **It never deletes permanently.** Only what you choose goes to Trash, which Gmail keeps for 30 days.
- **It does not suggest deleting** invoices, contracts, orders, or mail with attachments or login
  details. It finds them by searching for words in the full text, so still look over the list first.
- **The local model never moves mail to Spam.** What it suspects gets `Ordine/5 De verificat` for you to check.
- **A dry run** (`Simulează`) shows the result without changing anything.

## What leaves your PC

| Mode | Who reads your mail |
|---|---|
| `local` (default) | only the model on your PC |
| `abonament` | Anthropic, through Claude Code and your own plan |
| `api` | Anthropic, with your own key, billed separately |

The program always talks to Gmail, because that is where your mail is. It has no server of its own
and sends no statistics.

## Install

You need Windows 10 or 11 and [Python 3.13](https://www.python.org/downloads/).

### 1. The program

Download the project (**Code → Download ZIP**), unzip it, open a terminal in the folder and run:

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

### 2. The local AI model

Install [Ollama](https://ollama.com/download), then download the model (about 4.7 GB):

```powershell
ollama pull qwen2.5:7b
```

It runs well on a graphics card with 8 GB. Without one it runs on the processor, but much slower.
To use another model, change `model_local` in `config.toml`.

### 3. Connect Gmail

1. Double-click `Interfata.cmd` and press **+ Adaugă cont** (add account).
2. Turn on [2-Step Verification](https://myaccount.google.com/signinoptions/twosv) if you do not have it.
3. Create an [app password](https://myaccount.google.com/apppasswords) named `MailCleaner`.
4. Enter your address and the 16 letters. Your normal password does not work here.

Begin with **Simulează** (dry run).

An app password gives access to the whole mailbox. Windows keeps it encrypted in Credential Manager
and the program sends it only to Google. You can remove it at any time on the same Google page.

> This way of connecting is new. On a real mailbox, reading works, and one mail was labelled, moved to
> Trash and Spam and restored exactly. Sorting a whole inbox this way is not tested yet.

<details>
<summary>Work or school account, or Advanced Protection: use Google Cloud instead</summary>

App passwords are not available there. You can create your own Google app, if your organization allows it:

1. Open <https://console.cloud.google.com> and create a project, for example `MailCleaner`.
2. Search for **Gmail API** and press **Enable**.
3. Open **Google Auth Platform**, press **Get started**, choose **External** and enter your address.
4. Under **Audience → Test users**, add every Gmail address you want to sort.
5. Under **Clients**, create a client of type **Desktop app** and download the JSON file.
6. Put the file in the program folder and name it `credentials.json`.
7. Press **+ Adaugă cont**, then **conectarea prin Google Cloud**. Google warns that the app is not
   verified; it is your own app, so press **Continue**.

This access cannot delete mail permanently, but it expires after 7 days while your app is in "Testing" mode.

</details>

## Buttons

| Button | What it does |
|---|---|
| **Simulează** | dry run, changes nothing |
| **Fă ordine acum** | sorts new mail from the last 30 days, at most 50 per run |
| **Sortează tot Inboxul** | sorts the whole inbox; much faster with an app password than through Google Cloud |
| **Verifică Spam** | shows good mail found in Spam, moves nothing |
| **Anulează ultima rulare** | undoes the last run |

`.\mailcleaner.cmd --help` lists the terminal commands.

## Settings

On first start, `config.example.toml` is copied to `config.toml`. Choose the model there, and list
senders that are always important, never spam or always spam.

To use Claude instead of the local model, set `mod = "abonament"` after `claude.cmd auth login`, or
`mod = "api"` with a key in `.env` (see `.env.example`).

## Private files

`conturi/`, `config.toml`, `credentials.json`, `.env` and `mailcleaner.log` hold access to your
mail or data from it. Git ignores them. Do not share them or attach them to bug reports.
App passwords are not in these files, but Google Cloud access keys are, unencrypted. Do not use the program on a PC you share with others.

## Development

```powershell
.venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest -q
```

The tests use a simulated Gmail and need no account.

## License and liability

[MIT license](LICENSE): use, change and share it for free.

It is provided "as is", without any warranty. Automatic sorting makes mistakes, so check before you
delete and keep a copy of important mail. You use it at your own risk. MailCleaner is not made,
sponsored or endorsed by Google, Anthropic or Ollama.
