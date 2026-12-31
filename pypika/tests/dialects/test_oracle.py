import unittest

from pypika import OracleQuery, Table
from pypika.analytics import Count


class SelectTests(unittest.TestCase):
    def test_groupby_alias_False_does_not_group_by_alias_with_standard_query(self):
        t = Table('table1')
        col = t.abc.as_('a')
        q = OracleQuery.from_(t).select(col, Count('*')).groupby(col)

        self.assertEqual('SELECT abc a,COUNT(\'*\') FROM table1 GROUP BY abc', str(q))

    def test_groupby_alias_False_does_not_group_by_alias_when_subqueries_are_present(self):
        t = Table('table1')
        subquery = OracleQuery.from_(t).select(t.abc)
        col = subquery.abc.as_('a')
        q = OracleQuery.from_(subquery).select(col, Count('*')).groupby(col)

        self.assertEqual('SELECT sq0.abc a,COUNT(\'*\') FROM (SELECT abc FROM table1) sq0 GROUP BY sq0.abc', str(q))

    def test_limit_query(self):
        t = Table('table1')
        limit = 5
        q = OracleQuery.from_(t).select(t.test).limit(limit)

        self.assertEqual(f'SELECT test FROM table1 FETCH NEXT {limit} ROWS ONLY', str(q))

    def test_offset_query(self):
        t = Table('table1')
        offset = 5
        q = OracleQuery.from_(t).select(t.test).offset(offset)

        self.assertEqual(f'SELECT test FROM table1 OFFSET {offset} ROWS', str(q))

    def test_limit_offset_query(self):
        t = Table('table1')
        limit = 5
        offset = 5
        q = OracleQuery.from_(t).select(t.test).limit(limit).offset(offset)

        self.assertEqual(f'SELECT test FROM table1 OFFSET {offset} ROWS FETCH NEXT {limit} ROWS ONLY', str(q))

    def test_fetch_next_method_deprecated(self):
        with self.assertWarns(DeprecationWarning):
            t = Table('table1')
            limit = 5
            q = OracleQuery.from_(t).select(t.test).fetch_next(limit)

            self.assertEqual(f'SELECT test FROM table1 FETCH NEXT {limit} ROWS ONLY', str(q))


class InsertTests(unittest.TestCase):
    def test_insert_single_row(self):
        q = OracleQuery.into(Table('abc')).insert(1, 'a')

        self.assertEqual("INSERT INTO abc VALUES (1,'a')", str(q))

    def test_insert_multiple_rows_uses_insert_all(self):
        q = OracleQuery.into(Table('abc')).insert(1, 'a').insert(2, 'b')

        self.assertEqual("INSERT ALL INTO abc VALUES (1,'a') INTO abc VALUES (2,'b') SELECT 1 FROM DUAL", str(q))

    def test_insert_multiple_rows_with_columns(self):
        q = OracleQuery.into(Table('abc')).columns('foo', 'bar').insert(1, 'a').insert(2, 'b')

        self.assertEqual(
            "INSERT ALL INTO abc (foo,bar) VALUES (1,'a') INTO abc (foo,bar) VALUES (2,'b') SELECT 1 FROM DUAL",
            str(q),
        )

    def test_insert_multiple_rows_in_one_call(self):
        q = OracleQuery.into(Table('abc')).columns('foo').insert((1,), (2,), (3,))

        self.assertEqual(
            "INSERT ALL INTO abc (foo) VALUES (1) INTO abc (foo) VALUES (2) INTO abc (foo) VALUES (3) SELECT 1 FROM DUAL",
            str(q),
        )
