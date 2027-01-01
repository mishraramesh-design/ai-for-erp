# PoC support services and backup
- `poc-services.compose.yml`: mail catcher + dummy bank / payment gateway / invoice reader / GST portal (log screen on :18090). Built from this repo.
- `backup.sh`: backs up what GitHub does not hold (ERPNext database and files, Studio data, dummy service log).
GitHub holds the software and these files; the configuration and test data live in the database, so run `backup.sh` regularly and copy the result off the server.
