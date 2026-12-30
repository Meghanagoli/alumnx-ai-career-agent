-- Run once in the Supabase SQL editor. Safe to run again.
create extension if not exists vector;

create table if not exists kb_chunks (
  id serial primary key,
  section text not null,
  page int not null,
  content text not null,
  embedding vector(768) not null,
  search tsvector generated always as (to_tsvector('english', section || ' ' || content)) stored
);
create index if not exists kb_chunks_search on kb_chunks using gin (search);
-- No vector index: exact search over about 40 chunks is fast and more accurate.

create table if not exists conversations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null,
  title text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists conversations_user on conversations (user_id, updated_at desc);

create table if not exists messages (
  id bigserial primary key,
  conversation_id uuid not null references conversations (id) on delete cascade,
  query_id uuid not null,
  role text not null check (role in ('user', 'assistant')),
  content text not null,
  category text,
  payload jsonb not null default '{}',
  created_at timestamptz not null default now()
);
create index if not exists messages_conversation on messages (conversation_id, id);

create table if not exists resume_profiles (
  user_id uuid primary key,
  profile jsonb not null,
  updated_at timestamptz not null default now()
);

-- Human Provided: one rating per assistant reply.
create table if not exists human_feedback (
  message_id bigint primary key references messages (id) on delete cascade,
  conversation_id uuid not null references conversations (id) on delete cascade,
  rating text not null check (rating in ('happy', 'neutral', 'not_happy')),
  created_at timestamptz not null default now()
);
create index if not exists human_feedback_conversation on human_feedback (conversation_id);

-- AI Evaluated: one row per conversation, only when it has no human rating.
create table if not exists ai_sentiment (
  conversation_id uuid primary key references conversations (id) on delete cascade,
  sentiment text not null check (sentiment in ('happy', 'neutral', 'not_happy')),
  reason text not null,
  last_message_id bigint not null,
  created_at timestamptz not null default now()
);

create table if not exists answer_cache (
  key text primary key,
  answer text not null,
  sources jsonb not null default '[]',
  created_at timestamptz not null default now()
);

-- Every request, Gemini call, MCP call, retrieval, cache hit and blocked request.
create table if not exists call_logs (
  id bigserial primary key,
  query_id uuid,
  conversation_id uuid,
  user_id uuid,
  kind text not null check (kind in ('request', 'resume', 'gemini', 'mcp', 'retrieval', 'cache', 'blocked')),
  stage text not null,
  model text,
  input_tokens int not null default 0,
  output_tokens int not null default 0,
  cost_usd numeric(12, 8) not null default 0,
  latency_ms int not null default 0,
  ok boolean not null default true,
  detail jsonb not null default '{}',
  created_at timestamptz not null default now()
);
create index if not exists call_logs_user on call_logs (user_id, created_at);
create index if not exists call_logs_conversation on call_logs (conversation_id);
create index if not exists call_logs_time on call_logs (created_at);

-- The browser's public Supabase key must not read these tables. With row level
-- security on and no policies, only the backend's database connection can.
alter table kb_chunks enable row level security;
alter table conversations enable row level security;
alter table messages enable row level security;
alter table resume_profiles enable row level security;
alter table human_feedback enable row level security;
alter table ai_sentiment enable row level security;
alter table answer_cache enable row level security;
alter table call_logs enable row level security;
