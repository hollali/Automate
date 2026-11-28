# Hacker News Scraper and Emailer

`Automate.py` scrapes Hacker News and several certified tech news feeds, then emails the top stories as an HTML message.

## What it does

- Fetches Hacker News plus configured RSS/Atom feeds with a timeout and a User-Agent.
- Extracts story titles and links, numbering them without gaps, and de-duplicates by link.
- Escapes titles and URLs, drops non-HTTP(S) links, and sends a UTF-8 HTML email over SMTP with STARTTLS.
- Applies keyword filters and optional de-duplication against already-sent links.
- Retries transient network failures and never sends an empty email.
- Reads all credentials from environment variables — nothing is stored in source.

## Requirements

- Python 3.x
- `requests` and `beautifulsoup4` (install with `pip install -r requirements.txt`)

## Setup

1. Clone the repository and install dependencies:

    ```bash
    git clone https://github.com/hollali/Automate.git
    cd Automate
    pip install -r requirements.txt
    ```

2. Create a Gmail **App Password** in your Google Account security settings (requires 2-Step Verification). A regular account password will not work with SMTP login.

3. Export your settings:

    ```bash
    export EMAIL_FROM="your_email@gmail.com"
    export EMAIL_TO="recipient@example.com,another@example.com"
    export EMAIL_PASSWORD="your_app_password"
    ```

    `EMAIL_TO` accepts one address or a comma-separated list. Optional overrides: `SMTP_SERVER` (default `smtp.gmail.com`) and `SMTP_PORT` (default `587`).

4. Run the script:

    ```bash
    ./Automate.py
    ```

   To automate it, schedule it with cron; make sure the environment variables are available to the cron job, for example:

    ```cron
    0 8 * * * cd /path/to/Automate && EMAIL_FROM="you@gmail.com" EMAIL_TO="me@example.com" EMAIL_PASSWORD="app_password" ./Automate.py
    ```

## Options and settings

`--dry-run` prints the digest without sending and does not require mail credentials:

```bash
./Automate.py --dry-run
./Automate.py --max-stories 20 --feed-limit 5
./Automate.py --include "python,ai" --exclude "crypto" --plain-text
```

| Option | Purpose |
| --- | --- |
| `--max-stories N` | Limit the final digest (0 means no limit). |
| `--feed-limit N` | Limit stories taken from each feed (0 skips feeds). |
| `--include`, `--exclude` | Comma-separated keywords matched against titles and links. |
| `--plain-text` | Add a plain-text part alongside the HTML body. |
| `--dry-run` | Print the HTML digest instead of sending it. |
| `--no-dedup-db` | Ignore the sent-links database. |

Optional environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `NEWS_FEEDS` | Built-in list | Comma-separated RSS/Atom feed URLs. |
| `FEED_LIMIT` | `8` | Per-feed limit. |
| `MAX_STORIES` | `40` | Final digest limit. |
| `INCLUDE_KEYWORDS`, `EXCLUDE_KEYWORDS` | empty | Comma-separated filters. |
| `PLAIN_TEXT` | `false` | Set to `1`, `true`, or `yes` to include plain text. |
| `SENT_DB` | `sent_stories.sqlite3` | SQLite file of already-sent links. |

## CI/CD

Two GitHub Actions workflows are included:

- **CI** (`.github/workflows/ci.yml`): on pushes and pull requests to `main`, lints with Ruff and runs the unit tests on Python 3.11–3.14.
- **CD** (`.github/workflows/daily-email.yml`): runs `Automate.py` every day at 08:00 **UTC** and on manual trigger from the Actions tab.

To enable the scheduled email, add these repository secrets under **Settings → Secrets and variables → Actions**:

| Secret | Value |
| --- | --- |
| `EMAIL_FROM` | Sender Gmail address |
| `EMAIL_TO` | Recipient address(es), comma-separated |
| `EMAIL_PASSWORD` | Gmail App Password |

GitHub may disable scheduled workflows in repositories with no activity for 60 days. Each run uses a fresh runner, so the scheduled job passes `--no-dedup-db`; de-duplication is only useful when `SENT_DB` persists between runs.

## License

MIT — see [LICENSE](LICENSE).
