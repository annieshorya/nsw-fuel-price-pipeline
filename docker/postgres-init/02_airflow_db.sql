-- Separate database for Airflow's own metadata (runs only when the pgdata volume is first created).
-- On an existing volume, run once:  docker exec fuel-postgres psql -U fuel -d fuel -c "CREATE DATABASE airflow"
CREATE DATABASE airflow;
