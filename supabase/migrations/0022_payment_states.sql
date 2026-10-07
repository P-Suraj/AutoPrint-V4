-- AutoPrint V4 — 0022 a job can wait for the customer's online payment
--
-- One new job state, "awaiting_payment": the order was sent to a shop that takes payment online and the customer
-- has not paid yet. The shop never sees such a job (0023). It is a file of its own because PostgreSQL does not let
-- a new enumeration value be used in the same transaction that adds it, and every migration file is one transaction.
--
-- Nothing uses the value until 0023 is applied and a shop has online payments switched on (all are off).
-- Safe to run twice.

ALTER TYPE ap.job_status ADD VALUE IF NOT EXISTS 'awaiting_payment';
