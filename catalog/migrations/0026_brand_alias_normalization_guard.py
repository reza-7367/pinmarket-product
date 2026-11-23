from django.db import migrations


FORWARD_SQL = r"""
DO $$
BEGIN
    IF current_setting('server_version_num')::integer < 180000 THEN
        RAISE EXCEPTION
            'PinMarket BrandAlias normalization requires PostgreSQL 18 or newer (casefold and pg_unicode_fast)';
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM pg_catalog.pg_collation
         WHERE collname = 'pg_unicode_fast'
           AND collprovider = 'b'
    ) THEN
        RAISE EXCEPTION
            'PinMarket BrandAlias normalization requires the built-in pg_unicode_fast collation';
    END IF;
END;
$$;

CREATE OR REPLACE FUNCTION catalog_normalize_brand_alias_fn(value text)
RETURNS text
LANGUAGE plpgsql
IMMUTABLE
STRICT
AS $$
DECLARE
    normalized text;
    whitespace_pattern text;
BEGIN
    normalized := casefold(
        normalize(value, NFKC) COLLATE pg_catalog.pg_unicode_fast
    );

    -- Match Python str.split() whitespace semantics, including the four
    -- additional C0 separators (U+001C..U+001F) and Unicode White_Space.
    -- NFKC already maps compatibility spaces such as NBSP and U+2000 spaces
    -- to U+0020, but retaining the complete set makes the contract explicit.
    whitespace_pattern :=
          '['
        || chr(9) || '-' || chr(13)
        || chr(28) || '-' || chr(32)
        || chr(133)
        || chr(160)
        || chr(5760)
        || chr(8192) || '-' || chr(8202)
        || chr(8232)
        || chr(8233)
        || chr(8239)
        || chr(8287)
        || chr(12288)
        || ']+';

    normalized := regexp_replace(
        normalized COLLATE pg_catalog.pg_unicode_fast,
        whitespace_pattern,
        ' ',
        'g'
    );

    RETURN btrim(normalized);
END;
$$;

CREATE OR REPLACE FUNCTION catalog_brand_alias_normalization_guard_fn()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    canonical_alias text;
BEGIN
    canonical_alias := catalog_normalize_brand_alias_fn(NEW.alias);

    IF canonical_alias = '' THEN
        RAISE EXCEPTION 'BrandAlias alias must not be empty after normalization'
            USING ERRCODE = '23514';
    END IF;

    IF char_length(canonical_alias) > 200 THEN
        RAISE EXCEPTION 'BrandAlias normalized alias exceeds 200 characters'
            USING ERRCODE = '23514';
    END IF;

    -- The database is authoritative: even direct SQL writes that omit or
    -- forge normalized_alias are canonicalized before uniqueness is checked.
    NEW.normalized_alias := canonical_alias;
    RETURN NEW;
END;
$$;

CREATE TRIGGER catalog_brand_alias_normalization_guard
BEFORE INSERT OR UPDATE OF alias, normalized_alias
ON catalog_brandalias
FOR EACH ROW
EXECUTE FUNCTION catalog_brand_alias_normalization_guard_fn();
"""

REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS catalog_brand_alias_normalization_guard
ON catalog_brandalias;
DROP FUNCTION IF EXISTS catalog_brand_alias_normalization_guard_fn();
DROP FUNCTION IF EXISTS catalog_normalize_brand_alias_fn(text);
"""


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0025_product_brand_revision"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
