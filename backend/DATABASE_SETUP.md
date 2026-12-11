# Local database setup

The starter backend uses SQLAlchemy and can connect to SQLite or PostgreSQL.
SQLite is the default so the database connection can be tested without
installing a database server. PostgreSQL can be selected with `DATABASE_URL`
when a local PostgreSQL server is available.

## Test the default local database

1. From the project root, copy `.env.example` to `.env`.
2. Open PowerShell in the `backend` directory and run:

   ```powershell
   .venv\Scripts\Activate.ps1
   uvicorn app.main:app --reload
   ```

3. In a second PowerShell window, check the connection:

   ```powershell
   Invoke-RestMethod http://127.0.0.1:8000/api/v1/database/health
   ```

   A working connection returns:

   ```json
   {"status":"connected"}
   ```

The check executes `SELECT 1`. The SQLite database file is created in the
backend working directory. This starter does not create application tables yet.

## Use PostgreSQL

Install and start PostgreSQL, create a database, and set `DATABASE_URL` in the
project-root `.env` file. For example:

```text
DATABASE_URL=postgresql+psycopg://evidencehub:change-me@localhost:5432/evidencehub
```

Replace the example credentials with your local PostgreSQL credentials, then
restart the backend and call the same health-check URL. Keep `.env` private;
it is excluded from Git.
