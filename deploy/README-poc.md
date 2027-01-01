# PoC support services and backup
- `poc-services.compose.yml`: mail catcher + dummy bank / payment gateway / invoice reader / GST portal (log screen on :18090). Built from this repo.
- `backup.sh`: backs up what GitHub does not hold (ERPNext database and files, Studio data, dummy service log).
GitHub holds the software and these files; the configuration and test data live in the database, so run `backup.sh` regularly and copy the result off the server.

## Added 1 Jan: VAT portal, e-Jeevan Pramaan, specification reader, e-BG (dummy, no login)
Same service, same log screen (port 18090). Rebuild with `docker compose -p poc-services build --no-cache poc-external && docker compose -p poc-services up -d`.
- `GET /vat/rate/<state>`; `POST /vat/return` {state, period} returns a receipt (FRS 930).
- `GET /jeevan/verify/<id>`: valid for ids like `JP-XXXXXX` (FRS 941).
- `POST /spec/read` {text: "Category: ...\nSub Category: ..."} returns the fields and an index code (FRS 427).
- `POST /ebg/issue`, `GET /ebg/<id>`, `POST /ebg/<id>/update` keep an e-BG with its history (FRS 895).
