# Garments Production Tracking System

## Run locally

1. Install the dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env` and set `FLASK_SECRET_KEY` to a long, random value.
   Keep `.env` private; it is excluded from version control.
3. Start the app:

   ```powershell
   python app.py
   ```

## Database schema changes

The application uses PostgreSQL. Existing databases should be upgraded with
versioned SQL migrations; do not use `drop_all()` or recreate production tables.
To apply the current integrity migration, first check that there are no duplicate
garment-job sequence numbers or multiple primary contacts for the same customer.
Then run (psql prompts for the password):

```powershell
psql "host=$env:DB_HOST port=$env:DB_PORT dbname=$env:DB_NAME user=$env:DB_USER" -v ON_ERROR_STOP=1 -f migrations/sql/001_enforce_workflow_uniqueness.sql
```

The migration adds the per-garment-type sequence uniqueness rule and enforces at
most one primary contact per customer. It preserves existing rows. A fresh
database can be created from the SQLAlchemy models with `db.create_all()` after
the required environment variables are configured, but `create_all()` does not
upgrade an existing schema.
