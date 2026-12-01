# Run the app locally

## You need

- MySQL 8.0.16 or newer, running, with the `mysql` command available
- Python 3.9.2 or newer
- Node.js 22.12 or newer

Start every step in the main project folder (the one with this file).

## 1. Set up the database (first time only)

```bash
cd media-tracker/sql
mysql -u root -p
```

Enter your own MySQL root password, then run:

```sql
SOURCE run_all.sql;
exit
```

Running this again resets the app's data.

## 2. Start the API

**Mac or Linux**

```bash
cd api
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python app.py
```

**Windows (Command Prompt)**

```bat
cd api
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python app.py
```

Leave this window open.

## 3. Start the frontend

Open a **second** terminal in the main project folder:

```bash
cd frontend
npm ci
npm run dev
```

Leave this window open too.

## 4. Open the app

Go to **http://localhost:5173** and pick a name from **Who Are You?** There is no password.

To stop the app, press **Ctrl+C** in both terminals.

## Next time

Make sure MySQL is running, then use two terminals:

| Terminal | Mac or Linux | Windows (Command Prompt) |
|---|---|---|
| 1 | `cd api`, then `.venv/bin/python app.py` | `cd api`, then `.venv\Scripts\python app.py` |
| 2 | `cd frontend`, then `npm run dev` | `cd frontend`, then `npm run dev` |

## If something goes wrong

- **No names or media show up:** make sure the API is running, then open http://127.0.0.1:5001/api/health. It should show `"ok": true`.
- **"The database isn't reachable":** make sure MySQL is running, step 1 is done, and `api/.env` exists.
- **Port already in use:** the app may already be running in another terminal. Stop it with Ctrl+C. If Vite shows a different address, use that one.
