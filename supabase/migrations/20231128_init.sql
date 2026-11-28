-- 2023-11-28 initial migration for Smart Study
-- Create users table and add user_id FK to existing tables

-- 1. Users table (for simple email/password auth)
CREATE TABLE IF NOT EXISTS public.users (
    id SERIAL PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    hashed_password TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now()
);

-- 2. Add user_id column to existing tables (adjust table names if they differ)
-- Example for documents table
ALTER TABLE IF EXISTS public.documents
    ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES public.users(id) NOT NULL DEFAULT 1;

-- Add user_id to other tables that hold user‑specific data
ALTER TABLE IF EXISTS public.document_chunks
    ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES public.users(id) NOT NULL DEFAULT 1;

ALTER TABLE IF EXISTS public.quiz_sessions
    ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES public.users(id) NOT NULL DEFAULT 1;

ALTER TABLE IF EXISTS public.chat_messages
    ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES public.users(id) NOT NULL DEFAULT 1;

-- You can adjust or extend the list of tables as needed.
