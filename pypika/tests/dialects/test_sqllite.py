import sqlite3
import unittest

from pypika import AliasedQuery, QmarkParameter, Query, Table, Tables
from pypika import functions as fn
from pypika.dialects import SQLLiteQuery


class SelectTests(unittest.TestCase):
    table_abc = Table("abc")

    def test_bool_true_as_one(self):
        q = SQLLiteQuery.from_("abc").select(True)

        self.assertEqual('SELECT 1 FROM "abc"', str(q))

    def test_bool_false_as_zero(self):
        q = SQLLiteQuery.from_("abc").select(False)

        self.assertEqual('SELECT 0 FROM "abc"', str(q))

    def test_backslashes_in_values_are_literal(self):
        # SQLite treats a backslash as a literal character in string literals,
        # so values are left untouched
        q = SQLLiteQuery.update(self.table_abc).set("foo", "bar\\")

        self.assertEqual('UPDATE "abc" SET "foo"=\'bar\\\'', str(q))


class PaginationTests(unittest.TestCase):
    def test_pagination_executes_in_sqlite(self):
        table = Table("abc")
        query = SQLLiteQuery.from_(table).select(table.id).orderby(table.id)
        cases = [
            (query.offset(2), [(3,), (4,)]),
            (query.offset(0), [(1,), (2,), (3,), (4,)]),
            (query.offset(10), []),
            (query.limit(2).offset(1), [(2,), (3,)]),
            (query.limit(0).offset(1), []),
            (query.limit(2).offset(0), [(1,), (2,)]),
            (query.offset(2).limit(None), [(3,), (4,)]),
        ]
        with sqlite3.connect(":memory:") as connection:
            connection.execute("CREATE TABLE abc (id INTEGER)")
            connection.executemany("INSERT INTO abc VALUES (?)", [(1,), (2,), (3,), (4,)])
            for paginated_query, expected in cases:
                with self.subTest(sql=str(paginated_query)):
                    self.assertEqual(expected, connection.execute(str(paginated_query)).fetchall())

    def test_offset_only_does_not_change_the_limit(self):
        query = SQLLiteQuery.from_("abc").select("id").offset(2)
        self.assertEqual('SELECT "id" FROM "abc" LIMIT -1 OFFSET 2', str(query))
        self.assertEqual('SELECT "id" FROM "abc" LIMIT 1 OFFSET 2', str(query.limit(1)))


class SetOperationTests(unittest.TestCase):
    table_a, table_b, table_c = Tables("a", "b", "c")

    def setUp(self):
        self.a, self.b, self.c = (
            SQLLiteQuery.from_(table).select(table.id) for table in (self.table_a, self.table_b, self.table_c)
        )
        self.connection = sqlite3.connect(":memory:")
        self.addCleanup(self.connection.close)
        for table, ids in (("a", (1, 2, 3)), ("b", (2, 3, 4)), ("c", (3, 4, 5))):
            self.connection.execute(f"CREATE TABLE {table} (id INTEGER)")
            self.connection.executemany(f"INSERT INTO {table} VALUES (?)", [(id_,) for id_ in ids])

    def assert_ids(self, expected, query):
        with self.subTest(sql=str(query)):
            self.assertEqual(expected, sorted(id_ for id_, in self.connection.execute(str(query))))

    def test_operands_are_not_parenthesised(self):
        self.assertEqual('SELECT "id" FROM "a" UNION SELECT "id" FROM "b"', str(self.a + self.b))
        self.assertEqual(
            'SELECT "id" FROM "a" UNION ALL SELECT "id" FROM "b" EXCEPT SELECT "id" FROM "c"',
            str(self.a.union_all(self.b).except_of(self.c)),
        )

    def test_operations(self):
        self.assert_ids([1, 2, 3, 4], self.a.union(self.b))
        self.assert_ids([1, 2, 2, 3, 3, 4], self.a.union_all(self.b))
        self.assert_ids([2, 3], self.a.intersect(self.b))
        self.assert_ids([1], self.a.except_of(self.b))

    def test_clauses_of_an_operand_do_not_apply_to_the_whole_query(self):
        first = self.a.orderby(self.table_a.id).limit(1)
        last = self.b.orderby(self.table_b.id).limit(1)

        self.assertEqual(
            'SELECT "id" FROM "a" UNION ALL SELECT * FROM (SELECT "id" FROM "b" ORDER BY "id" LIMIT 1)',
            str(self.a * last),
        )
        self.assert_ids([1, 2, 2, 3], self.a * last)
        self.assert_ids([1, 2, 3, 4], first * self.b)
        self.assert_ids([1, 2], first * last)
        self.assert_ids([1, 2, 3], self.a * self.b.limit(0))
        self.assert_ids([1, 2, 3], self.a * self.b.offset(3))
        self.assert_ids([1, 2, 2, 3, 3, 4], self.a.orderby(self.table_a.id) * self.b.orderby(self.table_b.id))

    def test_clauses_of_the_whole_query(self):
        query = (self.a * self.b.limit(3)).orderby(self.table_a.id)

        self.assert_ids([1, 2], query.limit(2))
        self.assert_ids([2, 3], query.limit(2).offset(2))
        self.assert_ids([3, 4], query.offset(4))

    def test_order_of_the_whole_query_by_a_selected_column(self):
        self.connection.execute("CREATE TABLE d (id INTEGER, size INTEGER)")
        self.connection.executemany("INSERT INTO d VALUES (?, ?)", [(11, 3), (12, 2), (13, 1)])
        a, d = self.table_a, Table("d")
        x = d.as_("x")
        joined = SQLLiteQuery.from_(a).join(d).on(a.id == d.size)
        swapped = SQLLiteQuery.from_(d).select(d.size, d.id)
        aliased = SQLLiteQuery.from_(x).select(x.id, x.size).limit(3)

        # The second operand has its "id" in the other position
        for query, position, expected in (
            (joined.select(a.id, d.id).union(aliased).orderby(d.id), 2, (13, 1)),
            (joined.select(d.id, a.id).union(swapped).orderby(d.id), 1, (1, 13)),
            (joined.select(d.id.as_("key"), d.size).union(swapped).orderby(d.id), 1, (1, 13)),
            (aliased.union(SQLLiteQuery.from_(x).select(x.size, x.id)).orderby(x.id), 1, (1, 13)),
            (aliased.union(SQLLiteQuery.from_(x).select(x.size, x.id)).orderby("id"), 1, (1, 13)),
            (SQLLiteQuery.from_(d).select(d.size.as_("id"), d.id.as_("key")).union(swapped).orderby("id"), 1, (1, 13)),
        ):
            with self.subTest(sql=str(query)):
                self.assertTrue(str(query).endswith(f" ORDER BY {position}"))
                self.assertEqual(expected, self.connection.execute(str(query.limit(1))).fetchone())

    def test_order_of_the_whole_query_by_anything_else(self):
        a, b = self.table_a, self.table_b
        joined = SQLLiteQuery.from_(a).join(b).on(a.id == b.id)

        for query, orderby in (
            (self.a.union(self.b).orderby(a.size), '"size"'),
            (self.a.union(self.b).orderby(a.id + 1), '"id"+1'),
            (SQLLiteQuery.from_(a).select(fn.Sum(a.id)).union(self.b).orderby(fn.Sum(a.size)), 'SUM("size")'),
            (SQLLiteQuery.from_(a).select(fn.Sum(a.id)).union(self.b).orderby(a.SUM), '"SUM"'),
            (SQLLiteQuery.from_(a).select(a.id.as_("x")).union(self.b).orderby(a.id.as_("x")), '"x"'),
            (SQLLiteQuery.from_(a).select("*").union(self.b).orderby(a.id), '"id"'),
            (joined.select(a.star, b.id).union(joined.select(a.star, b.id)).orderby(b.id), '"id"'),
        ):
            with self.subTest(sql=str(query)):
                self.assertTrue(str(query).endswith(f" ORDER BY {orderby}"))

    def test_nested_operand_keeps_its_grouping(self):
        self.assertEqual(
            'SELECT "id" FROM "a" EXCEPT SELECT * FROM (SELECT "id" FROM "b" UNION SELECT "id" FROM "c")',
            str(self.a.except_of(self.b.union(self.c))),
        )
        self.assert_ids([1], self.a.except_of(self.b.union(self.c)))
        self.assert_ids([1, 2, 2, 3], self.a * (self.b + self.c).orderby(self.table_b.id).limit(1))

    def test_mixed_operations_apply_from_left_to_right(self):
        self.assertEqual(
            'SELECT "id" FROM "a" UNION SELECT "id" FROM "b" INTERSECT SELECT "id" FROM "c"',
            str(self.a.union(self.b).intersect(self.c)),
        )
        self.assert_ids([3, 4], self.a.union(self.b).intersect(self.c))
        self.assert_ids([1, 2, 3, 4], self.a.union(self.b.intersect(self.c)))

    def test_cte_belongs_to_its_operand(self):
        selected = AliasedQuery("a")
        with_cte = SQLLiteQuery.with_(self.c, "a").from_(selected).select(selected.id)

        self.assert_ids([1, 2, 3, 3, 4, 5], with_cte * self.a)
        self.assert_ids([1, 2, 3, 3, 4, 5], self.a * with_cte)

    def test_inside_another_query(self):
        query = self.a * self.b.limit(0)
        aliased = query.as_("x")

        self.assert_ids([1, 2, 3], SQLLiteQuery.from_(query).select("id"))
        self.assert_ids([2, 3], self.b.where(self.table_b.id.isin(query)))
        self.assert_ids([2, 3], self.b.join(aliased).on(aliased.id == self.table_b.id))
        self.assert_ids([1, 2, 3], SQLLiteQuery.with_(query, "x").from_(AliasedQuery("x")).select("id"))

    def test_mixed_with_the_generic_query_class(self):
        generic = Query.from_("a").select("id") + Query.from_("b").select("id")

        self.assert_ids([1, 2, 3, 4], SQLLiteQuery.from_(generic).select("id"))
        self.assert_ids([1, 2, 3, 4], Query.from_(self.a + self.b).select("id"))

    def test_parameters_keep_their_order(self):
        parameter = QmarkParameter()
        query = (self.a.where(self.table_a.id > 1) * self.b.where(self.table_b.id > 3).limit(1)).intersect(
            self.c.where(self.table_c.id < 5)
        )

        sql = query.get_sql(parameter=parameter)

        self.assertEqual([1, 3, 5], parameter.get_parameters())
        self.assertEqual([(3,), (4,)], sorted(self.connection.execute(sql, parameter.get_parameters())))

    def test_unwrapped_operands_stay_as_they_are(self):
        cte = SQLLiteQuery.with_(self.c, "x", wrap_set_operation_queries=False).from_(AliasedQuery("x")).select("id")

        self.assertEqual(
            'WITH x AS (SELECT "id" FROM "c") SELECT "x"."id" FROM x UNION SELECT "id" FROM "a" ORDER BY "id"',
            str(cte.union(self.a).orderby(self.table_a.id)),
        )


class ReplaceTests(unittest.TestCase):
    def test_normal_replace(self):
        query = SQLLiteQuery.into("abc").replace("v1", "v2", "v3")
        expected_output = "REPLACE INTO \"abc\" VALUES ('v1','v2','v3')"
        self.assertEqual(expected_output, str(query))

    def test_replace_subquery(self):
        query = SQLLiteQuery.into("abc").replace(SQLLiteQuery.from_("def").select("f1", "f2"))
        expected_output = 'REPLACE INTO "abc" VALUES ((SELECT "f1","f2" FROM "def"))'
        self.assertEqual(expected_output, str(query))

    def test_insert_or_replace(self):
        query = SQLLiteQuery.into("abc").insert_or_replace("v1", "v2", "v3")
        expected_output = "INSERT OR REPLACE INTO \"abc\" VALUES ('v1','v2','v3')"
        self.assertEqual(expected_output, str(query))
