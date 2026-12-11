# Just Eat Own E-Bike Availability Monitor

This project checks the Just Eat courier application form for the exact visible vehicle option `Own E-Bike` and sends a notification when it is detected.

## Important behaviour

- It checks one pass per configured city each time the workflow runs.
- It does not submit an application.
- It does not accept or reject cookie consent.
- It does not tick consent checkboxes or answer personal declarations such as age/referral questions.
- If a step requires a personal choice, the check stops for that city and logs the reason.
- Use the website manually to complete any application steps.
- Respect Just Eat's website terms and avoid excessive requests. The default GitHub schedule is every 15 minutes; GitHub may delay scheduled runs.

## Local setup

1. Install Python 3.11 or newer.
2. In this folder, create a virtual environment:
   - Windows: `py -m venv .venv`
   - Activate: `.venv\\Scripts\\activate`
3. Install dependencies: `python -m pip install -r requirements.txt`
4. Install browser: `python -m playwright install chromium`
5. Copy `config.example.json` to `config.json` and fill in your own details.
6. Run: `python bot.py`

Keep `config.json` private. It is ignored by Git.

## GitHub Actions setup

1. Push the files to the repository, preserving `.github/workflows/` exactly.
2. Open repository Settings → Secrets and variables → Actions → New repository secret.
3. Create a secret named `BOT_CONFIG_JSON`.
4. Paste the complete JSON contents of your private `config.json` as the secret value.
5. Open Actions and manually run `Just Eat E-Bike Availability Monitor` once to test it.
6. The scheduled workflow then runs approximately every 15 minutes.

Never commit `config.json`, bot tokens, API keys, or phone details to GitHub.
