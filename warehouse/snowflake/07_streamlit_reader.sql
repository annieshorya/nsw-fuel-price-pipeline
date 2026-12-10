-- =====================================================================
-- 07_streamlit_reader.sql  —  service user for the hosted Streamlit dashboard
--
-- A dedicated user (not your own) so the hosted app's key can only read the
-- marts and can be revoked on its own. TYPE = SERVICE: key-pair login only,
-- no password, no MFA prompt. Run as ACCOUNTADMIN after 06_powerbi_access.sql
-- (which creates the read-only BI_READER role).
--
-- Key pair (outside the repo):
--   openssl genrsa 2048 | openssl pkcs8 -topk8 -nocrypt -out streamlit_reader.p8
--   openssl rsa -in streamlit_reader.p8 -pubout -out streamlit_reader.pub
-- Paste streamlit_reader.pub below without the BEGIN/END lines; the .p8 goes into
-- the Streamlit app's secrets (see dashboard/README.md).
-- =====================================================================

USE ROLE ACCOUNTADMIN;

CREATE USER IF NOT EXISTS STREAMLIT_READER
  TYPE              = SERVICE
  DEFAULT_ROLE      = BI_READER
  DEFAULT_WAREHOUSE = FUEL_WH
  COMMENT           = 'Hosted Streamlit dashboard (read-only, MARTS only)';

ALTER USER STREAMLIT_READER SET RSA_PUBLIC_KEY = '<streamlit_reader.pub body>';

GRANT ROLE BI_READER TO USER STREAMLIT_READER;

-- Guard rails for a public app: no query runs longer than a minute.
ALTER USER STREAMLIT_READER SET STATEMENT_TIMEOUT_IN_SECONDS = 60;

-- Check: RSA_PUBLIC_KEY_FP should match the key's fingerprint.
DESC USER STREAMLIT_READER;

-- Revoke later:  ALTER USER STREAMLIT_READER UNSET RSA_PUBLIC_KEY;   (or DROP USER STREAMLIT_READER;)
