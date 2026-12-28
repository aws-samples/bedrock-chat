"""Runs the usage analysis queries on DuckDB, on rows in the DynamoDB export format.

Needs `pip install duckdb`, which is not a dependency of the project. Without it the
tests are skipped. No AWS access is needed.
"""

import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.append(".")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")

try:
    import duckdb
except ImportError:
    duckdb = None

from app.repositories import usage_analysis
from app.repositories.models.custom_bot import BotMetaWithStackInfo

# Same types as in cdk/lib/constructs/usage-analysis.ts, only the columns used here.
IMAGE = (
    "STRUCT(PK STRUCT(S VARCHAR), SK STRUCT(S VARCHAR), BotId STRUCT(S VARCHAR),"
    " CreateTime STRUCT(N VARCHAR), TotalPrice STRUCT(N DECIMAL(20, 10)))"
)
COLUMNS = {
    "datehour": "VARCHAR",
    "Keys": "STRUCT(PK STRUCT(S VARCHAR), SK STRUCT(S VARCHAR))",
    "OldImage": IMAGE,
    "NewImage": IMAGE,
}


def row(datehour, user, conv, old, new, bot=None, created="1", old_created=None):
    """One exported line. `old` and `new` are running totals, None if there is no image."""
    keys = {"PK": {"S": user}, "SK": {"S": f"{user}#CONV#{conv}"}}

    def image(total, create_time):
        item = {
            **keys,
            "CreateTime": {"N": create_time},
            "TotalPrice": {"N": total},
        }
        return {**item, "BotId": {"S": bot}} if bot else item

    line = {"datehour": datehour, "Keys": keys}
    if old is not None:
        line["OldImage"] = image(old, old_created or created)
    if new is not None:
        line["NewImage"] = image(new, created)
    return line


class FakeAthena:
    """Runs the unchanged query text on DuckDB and answers in the shape of Athena."""

    def __init__(self, rows):
        self.connection = duckdb.connect()
        database = usage_analysis.USAGE_ANALYSIS_DATABASE
        table = f"{database}.{usage_analysis.USAGE_ANALYSIS_TABLE}"
        columns = ", ".join(f"{name} {type_}" for name, type_ in COLUMNS.items())
        self.connection.execute(f"CREATE SCHEMA {database}")
        self.connection.execute(f"CREATE TABLE {table} ({columns})")
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "export.json")
            with open(path, "w") as file:
                file.write("\n".join(json.dumps(line) for line in rows))
            self.connection.execute(
                f"INSERT INTO {table} SELECT * FROM read_json("
                f"'{path}', format='newline_delimited', columns={COLUMNS})"
            )

    def start_query_execution(self, QueryString, **_):
        result = self.connection.execute(QueryString)
        header = tuple(column[0] for column in result.description)
        self.result = [header, *result.fetchall()]
        return {"QueryExecutionId": "id"}

    def get_query_execution(self, **_):
        return {"QueryExecution": {"Status": {"State": "SUCCEEDED"}}}

    def get_query_results(self, **_):
        return {
            "ResultSet": {
                "Rows": [
                    {
                        "Data": [
                            {} if value is None else {"VarCharValue": str(value)}
                            for value in values
                        ]
                    }
                    for values in self.result
                ]
            }
        }


async def fake_find_bots(bot_ids):
    return {
        bot_id: BotMetaWithStackInfo(
            id=bot_id,
            title=bot_id,
            description="",
            create_time=1,
            last_used_time=1,
            sync_status="SUCCEEDED",
            owner_user_id="owner",
            published_api_stack_name=None,
            published_api_datetime=None,
            shared_scope="all",
            shared_status="shared",
        )
        for bot_id in bot_ids
    }


async def fake_find_users(user_ids):
    return [{"id": user_id, "email": f"{user_id}@example.com"} for user_id in user_ids]


# Bot A: one conversation that costs 1.00 a day from 28 November to 3 December.
# Bot B: one conversation that costs 4.00 on 2 December.
DAYS = ["11/28", "11/29", "11/30", "12/01", "12/02", "12/03"]
TWO_BOTS = [
    row(f"2026/{day}/10", "alice", "a", str(i) if i else None, str(i + 1), "A")
    for i, day in enumerate(DAYS)
] + [row("2026/12/02/12", "bob", "b", None, "4", "B")]


@unittest.skipIf(duckdb is None, "duckdb is not installed")
class TestPeriodCost(unittest.IsolatedAsyncioTestCase):
    async def bots(self, rows, from_, to_, limit=20):
        self.athena = FakeAthena(rows)
        with (
            patch.object(usage_analysis, "athena", self.athena),
            patch.object(usage_analysis, "_find_bots_by_ids", fake_find_bots),
        ):
            bots = await usage_analysis.find_bots_sorted_by_price(limit, from_, to_)
        return [(bot.id, round(bot.total_price, 6)) for bot in bots]

    async def users(self, rows, from_, to_, limit=20):
        self.athena = FakeAthena(rows)
        with (
            patch.object(usage_analysis, "athena", self.athena),
            patch.object(usage_analysis, "_find_cognito_users_by_ids", fake_find_users),
        ):
            users = await usage_analysis.find_users_sorted_by_price(limit, from_, to_)
        return [(user.id, round(user.total_price, 6)) for user in users]

    async def check(self, rows, from_, to_, expected):
        """Every fixture uses one user per bot, so both queries must agree.

        The query itself must return no other rows, because they use up the limit.
        """
        names = {"A": "alice", "B": "bob"}
        self.assertEqual(await self.bots(rows, from_, to_), expected)
        self.assertEqual(len(self.athena.result) - 1, len(expected))
        self.assertEqual(
            await self.users(rows, from_, to_),
            [(names[bot], price) for bot, price in expected],
        )
        self.assertEqual(len(self.athena.result) - 1, len(expected))

    async def test_only_the_cost_of_the_period_is_counted(self):
        await self.check(TWO_BOTS, "2026120300", "2026120323", [("A", 1)])

    async def test_bots_are_ranked_by_the_cost_of_the_period(self):
        await self.check(TWO_BOTS, "2026120100", "2026123123", [("B", 4), ("A", 3)])

    async def test_conversation_started_in_the_period_counts_in_full(self):
        await self.check(TWO_BOTS, "2026110100", "2026113023", [("A", 3)])
        await self.check(TWO_BOTS, "2026110100", "2026123123", [("A", 6), ("B", 4)])

    async def test_single_days_add_up_to_the_whole_period(self):
        total = 0.0
        for day in DAYS:
            date = "2026" + day.replace("/", "")
            total += dict(await self.bots(TWO_BOTS, f"{date}00", f"{date}23"))["A"]
        self.assertEqual(total, 6)

    async def test_several_conversations_are_summed(self):
        rows = [
            row("2026/12/03/10", "alice", "1", "5", "5.25", "A"),
            row("2026/12/03/11", "alice", "1", "5.25", "5.75", "A"),
            row("2026/12/03/10", "alice", "2", None, "0.5", "A"),
        ]
        await self.check(rows, "2026120300", "2026120323", [("A", 1.25)])

    async def test_deleted_conversation_keeps_its_cost(self):
        rows = [
            row("2026/12/03/10", "alice", "1", "5", "6", "A"),
            row("2026/12/03/12", "alice", "1", "6", None, "A"),
        ]
        await self.check(rows, "2026120300", "2026120323", [("A", 1)])

    async def test_reused_id_of_a_deleted_conversation_starts_from_zero(self):
        rows = [
            # Deleted at 11 and used again at 12
            row("2026/12/03/10", "alice", "1", "5", "6", "A"),
            row("2026/12/03/11", "alice", "1", "6", None, "A"),
            row("2026/12/03/12", "alice", "1", None, "0.5", "A", created="2"),
            # Deleted and used again within one export
            row("2026/12/03/10", "bob", "2", "9", "2", "B", "2", old_created="1"),
        ]
        await self.check(rows, "2026120300", "2026120323", [("B", 2), ("A", 1.5)])

    async def test_change_without_cost_is_listed_with_zero(self):
        rows = [row("2026/12/03/10", "alice", "1", "5", "5", "A")]
        await self.check(rows, "2026120300", "2026120323", [("A", 0)])

    async def test_missing_export_inside_the_period_is_recovered(self):
        rows = [
            row("2026/12/03/10", "alice", "1", "5", "6", "A"),
            # The export of 11, from 6 to 8, is missing
            row("2026/12/03/12", "alice", "1", "8", "9", "A"),
        ]
        await self.check(rows, "2026120300", "2026120323", [("A", 4)])

    async def test_copied_conversation_is_not_counted_twice(self):
        rows = [
            row("2026/12/03/10", "alice", "1", "5", "6", "A"),
            # Copied to a new table by docs/migration/migrate_v2_v3.py: no old image
            row("2026/12/03/12", "alice", "1", None, "6", "A"),
        ]
        await self.check(rows, "2026120300", "2026120323", [("A", 1)])

    async def test_conversation_without_bot_does_not_use_up_the_limit(self):
        rows = TWO_BOTS + [row("2026/12/03/10", "carol", "c", None, "50")]
        period = ("2026120100", "2026123123")
        self.assertEqual(await self.bots(rows, *period, limit=1), [("B", 4)])
        self.assertEqual(await self.users(rows, *period, limit=1), [("carol", 50)])


if __name__ == "__main__":
    unittest.main()
