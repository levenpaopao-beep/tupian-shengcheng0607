CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    status TEXT NOT NULL CHECK (status IN ('active', 'disabled')),
    parent_user_id BIGINT REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS account_balances (
    user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    balance_cents BIGINT NOT NULL CHECK (balance_cents >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS account_ark_keys (
    user_id BIGINT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    api_key TEXT NOT NULL,
    split_item_id TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    updated_by BIGINT REFERENCES users(id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS price_settings (
    id BIGSERIAL PRIMARY KEY,
    image_price_cents BIGINT NOT NULL CHECK (image_price_cents > 0),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_by BIGINT REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS billing_ledger (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id),
    type TEXT NOT NULL CHECK (type IN ('recharge', 'reserve', 'settle', 'refund', 'admin_adjust')),
    amount_cents BIGINT NOT NULL,
    balance_after_cents BIGINT NOT NULL CHECK (balance_after_cents >= 0),
    plan_id BIGINT,
    description TEXT NOT NULL DEFAULT '',
    created_by BIGINT REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS generation_plans (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id),
    status TEXT NOT NULL CHECK (status IN ('draft', 'reserved', 'running', 'completed', 'failed', 'cancelled')),
    product_root TEXT NOT NULL DEFAULT '',
    product_names_json TEXT NOT NULL DEFAULT '[]',
    model_names_json TEXT NOT NULL DEFAULT '[]',
    scene_names_json TEXT NOT NULL DEFAULT '[]',
    estimated_image_count INTEGER NOT NULL CHECK (estimated_image_count > 0),
    success_image_count INTEGER NOT NULL DEFAULT 0 CHECK (success_image_count >= 0),
    failed_image_count INTEGER NOT NULL DEFAULT 0 CHECK (failed_image_count >= 0),
    unit_price_cents BIGINT NOT NULL CHECK (unit_price_cents >= 0),
    reserved_amount_cents BIGINT NOT NULL CHECK (reserved_amount_cents >= 0),
    final_amount_cents BIGINT NOT NULL DEFAULT 0 CHECK (final_amount_cents >= 0),
    refund_amount_cents BIGINT NOT NULL DEFAULT 0 CHECK (refund_amount_cents >= 0),
    settled BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ
);

DO $$
BEGIN
    UPDATE generation_plans
    SET estimated_image_count = GREATEST(success_image_count + failed_image_count, 1)
    WHERE estimated_image_count <= 0;

    ALTER TABLE generation_plans
        DROP CONSTRAINT IF EXISTS generation_plans_estimated_image_count_check;
    ALTER TABLE generation_plans
        ADD CONSTRAINT generation_plans_estimated_image_count_check
        CHECK (estimated_image_count > 0);
END $$;

DO $$
BEGIN
    UPDATE price_settings
    SET image_price_cents = 1
    WHERE image_price_cents <= 0;

    ALTER TABLE price_settings
        DROP CONSTRAINT IF EXISTS price_settings_image_price_cents_check;
    ALTER TABLE price_settings
        ADD CONSTRAINT price_settings_image_price_cents_check
        CHECK (image_price_cents > 0);
END $$;

DO $$
BEGIN
    ALTER TABLE billing_ledger
        ADD CONSTRAINT billing_ledger_plan_id_fkey
        FOREIGN KEY (plan_id) REFERENCES generation_plans(id);
EXCEPTION WHEN duplicate_object THEN
    NULL;
END $$;

DO $$
BEGIN
    ALTER TABLE users
        ADD COLUMN parent_user_id BIGINT REFERENCES users(id);
EXCEPTION WHEN duplicate_column THEN
    NULL;
END $$;

CREATE TABLE IF NOT EXISTS generation_records (
    id BIGSERIAL PRIMARY KEY,
    plan_id BIGINT NOT NULL REFERENCES generation_plans(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id),
    product_name TEXT NOT NULL DEFAULT '',
    style_name TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL DEFAULT '',
    scene_name TEXT NOT NULL DEFAULT '',
    view TEXT NOT NULL DEFAULT '',
    output_path TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'success', 'failed')),
    error_message TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ
);

DROP INDEX IF EXISTS idx_price_settings_one_active;
CREATE UNIQUE INDEX IF NOT EXISTS idx_price_settings_one_active_per_admin ON price_settings(created_by) WHERE active;
CREATE INDEX IF NOT EXISTS idx_billing_ledger_user_created ON billing_ledger(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_generation_plans_user_created ON generation_plans(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_generation_records_plan ON generation_records(plan_id);
CREATE INDEX IF NOT EXISTS idx_generation_records_user_created ON generation_records(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_users_parent ON users(parent_user_id);
CREATE INDEX IF NOT EXISTS idx_account_ark_keys_split_item ON account_ark_keys(split_item_id);

CREATE TABLE IF NOT EXISTS account_image_keys (
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL CHECK (provider IN ('openai', 'openai_official')),
    api_key TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    updated_by BIGINT REFERENCES users(id),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, provider)
);

ALTER TABLE account_image_keys ADD COLUMN IF NOT EXISTS base_url TEXT NOT NULL DEFAULT 'https://api.openai.com/v1';

-- Independent official channel; retain existing keys and their composite identities.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid = 'account_image_keys'::regclass AND conname = 'account_image_keys_provider_check' AND position('openai_official' in pg_get_constraintdef(oid)) = 0) THEN
        ALTER TABLE account_image_keys DROP CONSTRAINT account_image_keys_provider_check;
        ALTER TABLE account_image_keys ADD CONSTRAINT account_image_keys_provider_check CHECK (provider IN ('openai', 'openai_official'));
    END IF;
END $$;
