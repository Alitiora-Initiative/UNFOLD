from app.db_migrations import split_sql_statements


def test_postgres_statement_splitter_ignores_semicolons_in_comments_and_literals():
    script = """-- semicolon ; inside a line comment
    CREATE TABLE sample (id INTEGER, note TEXT);
    INSERT INTO sample (id, note) VALUES (1, 'a;b');
    /* comment ; with nested /* nested ; */ still a comment */
    UPDATE sample SET note = 'escaped '' quote; still text' WHERE id = 1;
    """
    statements = split_sql_statements(script)
    assert len(statements) == 3
    assert statements[0].startswith("-- semicolon")
    assert "VALUES (1, 'a;b')" in statements[1]
    assert "escaped '' quote; still text" in statements[2]


def test_postgres_statement_splitter_keeps_plpgsql_dollar_quoted_bodies_whole():
    script = """CREATE FUNCTION sample_count() RETURNS INTEGER
    LANGUAGE plpgsql AS $body$
    DECLARE n INTEGER;
    BEGIN
        SELECT COUNT(*) INTO n FROM sample;
        IF n > 0 THEN
            RAISE NOTICE 'rows; found';
        END IF;
        RETURN n;
    END;
    $body$;
    SELECT sample_count();
    """
    statements = split_sql_statements(script)
    assert len(statements) == 2
    assert "SELECT COUNT(*) INTO n FROM sample;" in statements[0]
    assert "RAISE NOTICE 'rows; found';" in statements[0]
    assert statements[1] == "SELECT sample_count()"


def test_postgres_statement_splitter_supports_named_and_empty_dollar_tags():
    script = "DO $$ BEGIN PERFORM 1; PERFORM 2; END $$; DO $tag$ BEGIN PERFORM 3; END $tag$;"
    statements = split_sql_statements(script)
    assert len(statements) == 2
    assert "PERFORM 1; PERFORM 2;" in statements[0]
    assert "PERFORM 3;" in statements[1]


def test_postgres_statement_splitter_rejects_unterminated_lexical_regions():
    import pytest

    malformed_scripts = [
        "SELECT 'unterminated",
        'SELECT "unterminated',
        "/* unterminated block comment",
        "DO $body$ BEGIN PERFORM 1;",
    ]
    for script in malformed_scripts:
        with pytest.raises(ValueError, match="unterminated"):
            split_sql_statements(script)
