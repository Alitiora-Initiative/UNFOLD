from app.db_migrations import split_sql_statements


def test_split_sql_statements_ignores_semicolons_in_comments_and_literals():
    sql = """-- a comment with a ; must not create a statement
CREATE TABLE sample (value TEXT);
INSERT INTO sample (value) VALUES ('one;two'), ('it''s;still one value');
/* nested ; comment /* inner ; */ outer ; comment */
DO $migration$
BEGIN
    INSERT INTO sample (value) VALUES ('inside;body');
    PERFORM 1;
END
$migration$;
SELECT "semi;quoted" FROM sample;
"""
    statements = split_sql_statements(sql)

    assert len(statements) == 4
    assert statements[0].lstrip().startswith("-- a comment")
    assert "'one;two'" in statements[1]
    assert "it''s;still one value" in statements[1]
    assert "PERFORM 1;" in statements[2]
    assert 'SELECT "semi;quoted" FROM sample' in statements[3]


def test_split_sql_statements_handles_dollar_quotes_and_multiple_tag_names():
    sql = """SELECT $$left;right$$;
SELECT $tag$body;with;semicolons$tag$;
SELECT 3;
"""
    assert split_sql_statements(sql) == [
        "SELECT $$left;right$$",
        "SELECT $tag$body;with;semicolons$tag$",
        "SELECT 3",
    ]
